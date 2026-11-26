import streamDeck from "@elgato/streamdeck";
import { execFile, spawn, type ChildProcess } from "node:child_process";
import { statfs } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { History } from "./render";

/** What a visible PC key needs; the expensive sources only run while something asks for them. */
export type PcSource = "basic" | "gpu" | "net" | `disk:${string}`;

/** temp / vramTotalMb are null when the source cannot tell (Windows counters have no temperature). */
export type GpuStats = { util: number; temp: number | null; vramUsedMb: number; vramTotalMb: number | null };
export type DiskStats = { pct: number; freeGb: number; totalGb: number };

const TICK_MS = 2000;
const DISK_EVERY_TICKS = 15;

function run(file: string, args: string[]): Promise<string> {
	return new Promise((resolve, reject) => {
		execFile(file, args, { timeout: 4000, windowsHide: true }, (err, stdout) => (err ? reject(err) : resolve(stdout)));
	});
}

class PcStats {
	cpuPct: number | null = null;
	memPct = 0;
	memUsedGb = 0;
	memTotalGb = 0;
	gpu: GpuStats | null = null;
	/** Why there is no GPU data (shown on the key), e.g. nvidia-smi missing. */
	gpuError: string | null = null;
	/** Bytes per second, all network adapters together. */
	netDown: number | null = null;
	netUp: number | null = null;
	netError: string | null = null;
	readonly disks = new Map<string, DiskStats | { error: string }>();

	readonly cpuHistory = new History();
	readonly memHistory = new History();
	readonly gpuHistory = new History();

	#listeners = new Set<() => void>();
	#wanted = new Map<PcSource, number>();
	#timer: NodeJS.Timeout | undefined;
	#tick = 0;
	#busy = false;
	#cpuPrev: { idle: number; total: number } | null = null;
	#netPrev: { rx: number; tx: number; at: number } | null = null;
	#logged = new Set<string>();
	#gpuMode: "nvidia" | "windows" = "nvidia";
	#nvidiaSmiPath: string | null = null;
	#windowsGpu: WindowsGpuSampler | null = null;

	onUpdate(listener: () => void): void {
		this.#listeners.add(listener);
	}

	retain(source: PcSource): void {
		this.#wanted.set(source, (this.#wanted.get(source) ?? 0) + 1);
		if (!this.#timer) {
			this.#tick = 0;
			void this.#sample();
			this.#timer = setInterval(() => void this.#sample(), TICK_MS);
		}
	}

	release(source: PcSource): void {
		const left = (this.#wanted.get(source) ?? 1) - 1;
		if (left > 0) this.#wanted.set(source, left);
		else this.#wanted.delete(source);
		if (this.#wanted.size === 0 && this.#timer) {
			clearInterval(this.#timer);
			this.#timer = undefined;
			this.#cpuPrev = null;
			this.#netPrev = null;
		}
		if (!this.#wanted.has("gpu")) this.#windowsGpu?.stop();
	}

	#warnOnce(key: string, message: string): void {
		if (this.#logged.has(key)) return;
		this.#logged.add(key);
		streamDeck.logger.warn(message);
	}

	async #sample(): Promise<void> {
		if (this.#busy) return;
		this.#busy = true;
		try {
			this.#sampleCpuAndMemory();
			const jobs: Promise<void>[] = [];
			if (this.#wanted.has("gpu")) jobs.push(this.#sampleGpu());
			if (this.#wanted.has("net")) jobs.push(this.#sampleNet());
			if (this.#tick % DISK_EVERY_TICKS === 0 || this.#hasNewDisk()) jobs.push(this.#sampleDisks());
			await Promise.all(jobs);
			this.#tick++;
		} finally {
			this.#busy = false;
		}
		for (const listener of this.#listeners) {
			try {
				listener();
			} catch (err) {
				streamDeck.logger.error(`key refresh failed: ${err instanceof Error ? err.message : String(err)}`);
			}
		}
	}

	#sampleCpuAndMemory(): void {
		let idle = 0;
		let total = 0;
		for (const cpu of os.cpus()) {
			idle += cpu.times.idle;
			total += cpu.times.user + cpu.times.nice + cpu.times.sys + cpu.times.idle + cpu.times.irq;
		}
		if (this.#cpuPrev && total > this.#cpuPrev.total) {
			this.cpuPct = Math.round(100 * (1 - (idle - this.#cpuPrev.idle) / (total - this.#cpuPrev.total)));
			this.cpuHistory.push(this.cpuPct);
		}
		this.#cpuPrev = { idle, total };

		const totalMem = os.totalmem();
		const used = totalMem - os.freemem();
		this.memPct = Math.round((100 * used) / totalMem);
		this.memUsedGb = used / 2 ** 30;
		this.memTotalGb = totalMem / 2 ** 30;
		this.memHistory.push(this.memPct);
	}

	/**
	 * NVIDIA cards: nvidia-smi (ships with the driver) gives usage, temperature and memory.
	 * Any other card on Windows (AMD, Intel): Windows' own GPU counters give usage and memory, no temperature.
	 */
	async #sampleGpu(): Promise<void> {
		if (this.#gpuMode === "windows") {
			this.#readWindowsGpu();
			return;
		}
		try {
			const out = await this.#runNvidiaSmi();
			const [util, temp, used, total] = (out.trim().split(/\r?\n/)[0] ?? "").split(",").map((v) => Number(v.trim()));
			if ([util, temp, used, total].some((v) => v === undefined || Number.isNaN(v))) {
				throw new Error(`unexpected nvidia-smi output: ${out.trim().slice(0, 80)}`);
			}
			this.gpu = { util: util!, temp: temp!, vramUsedMb: used!, vramTotalMb: total! };
			this.gpuError = null;
			this.gpuHistory.push(util);
		} catch (err) {
			const missing = (err as NodeJS.ErrnoException).code === "ENOENT";
			if (missing && process.platform === "win32") {
				streamDeck.logger.info("nvidia-smi not found, using Windows GPU counters instead (no temperature)");
				this.#gpuMode = "windows";
				this.#readWindowsGpu();
				return;
			}
			this.gpu = null;
			this.gpuError = missing ? "no nvidia-smi" : "gpu error";
			this.#warnOnce("gpu", `GPU stats unavailable: ${err instanceof Error ? err.message : String(err)}`);
		}
	}

	/** Tries PATH first, then the two places the NVIDIA driver installs it. Rejects with ENOENT when none exists. */
	async #runNvidiaSmi(): Promise<string> {
		const args = ["--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"];
		const candidates = this.#nvidiaSmiPath
			? [this.#nvidiaSmiPath]
			: [
					"nvidia-smi",
					path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "nvidia-smi.exe"),
					"C:\\Program Files\\NVIDIA Corporation\\NVSMI\\nvidia-smi.exe",
				];
		let lastError: unknown;
		for (const candidate of candidates) {
			try {
				const out = await run(candidate, args);
				this.#nvidiaSmiPath = candidate;
				return out;
			} catch (err) {
				lastError = err;
				if ((err as NodeJS.ErrnoException).code !== "ENOENT") throw err;
			}
		}
		throw lastError;
	}

	/** Takes the latest line from the background PowerShell sampler (started on first use). */
	#readWindowsGpu(): void {
		this.#windowsGpu ??= new WindowsGpuSampler();
		this.#windowsGpu.ensureRunning();
		const sample = this.#windowsGpu.latest;
		if (sample && "error" in sample) {
			this.gpu = null;
			this.gpuError = "gpu error";
			this.#warnOnce("gpu-windows", `Windows GPU counters failed: ${sample.error}`);
		} else if (sample) {
			this.gpu = sample;
			this.gpuError = null;
			this.gpuHistory.push(sample.util);
		} // else: still starting → the key shows "…"
	}

	/** Total bytes received/sent across all adapters, turned into a rate between two samples. */
	async #sampleNet(): Promise<void> {
		try {
			const counters = process.platform === "win32" ? await netCountersWindows() : await netCountersLinux();
			if (!this.#timer) return; // the last network key went away while netstat was running
			const now = Date.now();
			const prev = this.#netPrev;
			this.#netPrev = { ...counters, at: now };
			if (prev && now > prev.at) {
				const seconds = (now - prev.at) / 1000;
				this.netDown = counterDelta(counters.rx, prev.rx) / seconds;
				this.netUp = counterDelta(counters.tx, prev.tx) / seconds;
			}
			this.netError = null;
		} catch (err) {
			this.netDown = this.netUp = null;
			this.netError = "net error";
			this.#warnOnce("net", `network stats unavailable: ${err instanceof Error ? err.message : String(err)}`);
		}
	}

	#diskSources(): string[] {
		return [...this.#wanted.keys()].filter((s) => s.startsWith("disk:")).map((s) => s.slice(5));
	}

	#hasNewDisk(): boolean {
		return this.#diskSources().some((d) => !this.disks.has(d));
	}

	async #sampleDisks(): Promise<void> {
		for (const disk of this.#diskSources()) {
			try {
				const st = await statfs(disk);
				const total = st.blocks * st.bsize;
				const free = st.bavail * st.bsize;
				if (total <= 0) throw new Error("empty filesystem");
				this.disks.set(disk, { pct: Math.round(100 * (1 - free / total)), freeGb: free / 2 ** 30, totalGb: total / 2 ** 30 });
			} catch (err) {
				this.disks.set(disk, { error: "not found" });
				this.#warnOnce(`disk:${disk}`, `disk ${disk} unavailable: ${err instanceof Error ? err.message : String(err)}`);
			}
		}
	}
}

/**
 * One line per sample: "GPU <usage %> <dedicated memory used, bytes> <dedicated memory total, bytes or 0>",
 * or "ERR <message>".
 */
export function parseWindowsGpuLine(line: string): GpuStats | { error: string } | null {
	const text = line.trim();
	if (text.startsWith("ERR ")) return { error: text.slice(4) };
	const match = /^GPU (\d+) (\d+) (\d+)$/.exec(text);
	if (!match) return null;
	const total = Number(match[3]);
	return { util: Math.min(100, Number(match[1])), temp: null, vramUsedMb: Number(match[2]) / 2 ** 20, vramTotalMb: total > 0 ? total / 2 ** 20 : null };
}

/**
 * GPU usage for any vendor, from the same Windows counters Task Manager uses. One hidden PowerShell process
 * stays running and prints a line every 2 s (starting PowerShell for every sample would cost far more CPU).
 * It exits by itself when the plugin process is gone.
 */
class WindowsGpuSampler {
	latest: GpuStats | { error: string } | null = null;
	#child: ChildProcess | null = null;
	#retryAt = 0;

	ensureRunning(): void {
		if (this.#child || Date.now() < this.#retryAt) return;
		const script = `
$ErrorActionPreference = 'Stop'
$total = 0
try {
  $sizes = Get-ItemProperty -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | ForEach-Object { $_.'HardwareInformation.qwMemorySize' } | Where-Object { $_ -is [int64] -or $_ -is [uint64] -or $_ -is [int32] }
  if ($sizes) { $total = [double](($sizes | Measure-Object -Maximum).Maximum) }
} catch { $total = 0 }
while ($true) {
  if (-not (Get-Process -Id ${process.pid} -ErrorAction SilentlyContinue)) { exit }
  try {
    $util = 0
    $engines = Get-CimInstance -ClassName Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine | Where-Object { $_.Name -like '*engtype_3D*' }
    if ($engines) {
      $util = ($engines | Group-Object { ($_.Name -replace '^pid_\\d+_', '') -replace '_phys_.*$', '' } | ForEach-Object { ($_.Group | Measure-Object -Property UtilizationPercentage -Sum).Sum } | Measure-Object -Maximum).Maximum
    }
    $used = 0
    $memory = Get-CimInstance -ClassName Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory
    if ($memory) { $used = ($memory | Measure-Object -Property DedicatedUsage -Maximum).Maximum }
    [Console]::Out.WriteLine(('GPU {0} {1} {2}' -f [long][math]::Min(100, $util), [long]$used, [long]$total))
  } catch {
    [Console]::Out.WriteLine('ERR ' + ($_.Exception.Message -replace '\\s+', ' '))
  }
  Start-Sleep -Seconds 2
}`;
		const child = spawn(
			"powershell.exe",
			["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", Buffer.from(script, "utf16le").toString("base64")],
			{ windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
		);
		this.#child = child;
		let buffer = "";
		child.stdout?.setEncoding("utf8").on("data", (chunk: string) => {
			buffer += chunk;
			const lines = buffer.split(/\r?\n/);
			buffer = lines.pop() ?? "";
			for (const line of lines) {
				const parsed = parseWindowsGpuLine(line);
				if (parsed) this.latest = parsed;
			}
		});
		let stderr = "";
		child.stderr?.setEncoding("utf8").on("data", (chunk: string) => {
			stderr = (stderr + chunk).slice(-500);
		});
		const ended = (reason: string): void => {
			if (this.#child !== child) return; // stopped on purpose, or already handled
			this.#child = null;
			this.latest = { error: reason };
			this.#retryAt = Date.now() + 60_000;
			streamDeck.logger.warn(`GPU sampler stopped (${reason})${stderr ? `: ${stderr.replace(/\s+/g, " ").trim()}` : ""}`);
		};
		child.on("error", (err) => ended(err.message));
		child.on("exit", (code) => ended(`powershell exited with code ${code}`));
	}

	stop(): void {
		const child = this.#child;
		this.#child = null;
		this.latest = null;
		child?.kill();
	}
}

/** Difference between two readings of a counter that may be 32-bit (netstat -e) and wrap around. */
function counterDelta(now: number, before: number): number {
	if (now >= before) return now - before;
	return before < 2 ** 32 ? now - before + 2 ** 32 : 0; // 0 = a 64-bit counter was reset (adapter restart)
}

/** `netstat -e`: the first row with two big numbers is "Bytes  <received>  <sent>" (labels are localised). */
async function netCountersWindows(): Promise<{ rx: number; tx: number }> {
	const out = await run("netstat", ["-e"]);
	for (const line of out.split(/\r?\n/)) {
		const match = /(\d+)\s+(\d+)\s*$/.exec(line);
		if (match) return { rx: Number(match[1]), tx: Number(match[2]) };
	}
	throw new Error("could not parse netstat -e");
}

/** Only used when developing the plugin on Linux. */
async function netCountersLinux(): Promise<{ rx: number; tx: number }> {
	const { readFile } = await import("node:fs/promises");
	let rx = 0;
	let tx = 0;
	for (const line of (await readFile("/proc/net/dev", "utf8")).split("\n").slice(2)) {
		const [name, rest] = line.split(":");
		if (!rest || name?.trim() === "lo") continue;
		const cols = rest.trim().split(/\s+/).map(Number);
		rx += cols[0] ?? 0;
		tx += cols[8] ?? 0;
	}
	return { rx, tx };
}

export const pc = new PcStats();
