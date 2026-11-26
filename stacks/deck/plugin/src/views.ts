/** Turns raw data into what a key shows. Pure functions — no Stream Deck calls — so they can be previewed and tested. */
import type { HomelabState, Snapshot } from "./homelab-client";
import type { DiskStats, GpuStats } from "./pc-stats";
import { levelFor, type KeyView } from "./render";

export const HOMELAB_METRICS = [
	"overview",
	"cpu",
	"ram",
	"temp",
	"ssd",
	"data",
	"containers",
	"jellyfin",
	"downloads",
	"requests",
	"minecraft",
	"backup",
] as const;
export type HomelabMetric = (typeof HOMELAB_METRICS)[number];

/** Page opened when the key is pressed (overridable per key). Admin UIs are tailnet-only. */
export const HOMELAB_DEFAULT_URLS: Record<HomelabMetric, string> = {
	overview: "http://homelab:3000",
	cpu: "http://homelab:3000",
	ram: "http://homelab:3000",
	temp: "http://homelab:3000",
	ssd: "http://homelab:8082",
	data: "http://homelab:8082",
	containers: "http://homelab:3001",
	jellyfin: "https://jellyfin.example.com",
	downloads: "http://homelab:8080",
	requests: "https://requests.example.com",
	minecraft: "https://mc.example.com",
	backup: "",
};

const LABELS: Record<HomelabMetric, string> = {
	overview: "HOMELAB",
	cpu: "LAB CPU",
	ram: "LAB RAM",
	temp: "LAB TEMP",
	ssd: "LAB SSD",
	data: "LAB DATA",
	containers: "DOCKER",
	jellyfin: "JELLYFIN",
	downloads: "DOWNLOADS",
	requests: "REQUESTS",
	minecraft: "MINECRAFT",
	backup: "BACKUP",
};

/** Key shown instead of data when the API is not configured / unreachable. */
export function homelabUnavailable(label: string, state: HomelabState): KeyView | null {
	switch (state.kind) {
		case "ok":
			return null;
		case "unconfigured":
			return { label, value: "SETUP", sub: "add API token", level: "warn" };
		case "loading":
			return { label, value: "…", level: "idle" };
		case "error":
			return { label, value: "OFFLINE", sub: state.message, level: "bad" };
	}
}

function noData(label: string): KeyView {
	return { label, value: "N/A", sub: "no data", level: "idle" };
}

function gb(value: number): string {
	return value >= 1000 ? `${(value / 1000).toFixed(1)} TB` : `${Math.round(value)} GB`;
}

export function homelabMetricView(
	metric: HomelabMetric,
	state: HomelabState,
	history: { cpu: readonly number[]; mem: readonly number[] },
): KeyView {
	const label = LABELS[metric];
	const unavailable = homelabUnavailable(label, state);
	if (unavailable) return unavailable;
	const snap = (state as { snap: Snapshot }).snap;

	switch (metric) {
		case "overview": {
			const count = snap.problems.length;
			const c = snap.containers;
			if (count === 0) return { label, value: "OK", sub: c ? `${c.running}/${c.total} up` : undefined, level: "ok" };
			return { label, value: String(count), sub: snap.problems[0], level: "bad" };
		}
		case "cpu": {
			const cpu = snap.host?.cpu_pct;
			if (!snap.host || cpu === null || cpu === undefined) return noData(label);
			return { label, value: `${Math.round(cpu)}%`, sub: `load ${snap.host.load1.toFixed(1)}`, history: history.cpu, level: levelFor(cpu, 70, 90) };
		}
		case "ram": {
			const h = snap.host;
			if (!h) return noData(label);
			return {
				label,
				value: `${Math.round(h.mem_pct)}%`,
				sub: `${h.mem_used_gb.toFixed(0)}/${h.mem_total_gb.toFixed(0)} GB`,
				history: history.mem,
				level: levelFor(h.mem_pct, 80, 92),
			};
		}
		case "temp": {
			const t = snap.host?.temp_c;
			if (t === null || t === undefined) return noData(label);
			return { label, value: `${t}°C`, pct: t, level: levelFor(t, 70, 85) };
		}
		case "ssd":
		case "data": {
			const d = snap.disks?.[metric];
			if (!d) return noData(label);
			return { label, value: `${Math.round(d.pct)}%`, sub: `${gb(d.free_gb)} free`, pct: d.pct, level: levelFor(d.pct, 80, 90) };
		}
		case "containers": {
			const c = snap.containers;
			if (!c) return noData(label);
			const broken = [...c.down, ...c.unhealthy];
			return { label, value: `${c.running}/${c.total}`, sub: broken[0] ?? "all running", level: broken.length ? "bad" : "ok" };
		}
		case "jellyfin": {
			const j = snap.jellyfin;
			if (!j) return noData(label);
			if (j.streams === 0) return { label, value: "0", sub: "nobody watching", level: "idle" };
			return { label, value: String(j.streams), sub: j.now[0]?.title, level: j.transcodes ? "warn" : "info" };
		}
		case "downloads": {
			const d = snap.downloads;
			if (!d) return noData(label);
			if (d.downloading === 0) return { label, value: "0", sub: d.queued ? `${d.queued} in queue` : "idle", level: "idle" };
			return { label, value: String(d.downloading), sub: `${d.left_gb} GB left`, pct: d.pct ?? undefined, level: "info" };
		}
		case "requests": {
			const r = snap.requests;
			if (!r) return noData(label);
			return { label, value: String(r.pending), sub: r.pending ? "to approve" : "none pending", level: r.pending ? "warn" : "idle" };
		}
		case "minecraft": {
			const m = snap.minecraft;
			if (!m) return noData(label);
			if (m.state === "paused") return { label, value: "zZ", sub: "paused, empty", level: "idle" };
			if (m.state === "offline") return { label, value: "OFF", sub: "not answering", level: "bad" };
			return { label, value: `${m.players}/${m.max ?? "?"}`, sub: m.names[0] ?? "online", level: m.players ? "ok" : "info" };
		}
		case "backup": {
			const age = snap.backup?.age_h;
			if (age === null || age === undefined) return { label, value: "?", sub: "never ran", level: "warn" };
			const value = age < 48 ? `${Math.round(age)}h` : `${Math.round(age / 24)}d`;
			return { label, value, sub: "since last", level: age > 24 * 5 ? "bad" : "ok" }; // runs Wed + Sun
		}
	}
}

export function serviceView(container: string, state: HomelabState, busy: boolean): KeyView {
	const label = container.toUpperCase() || "SERVICE";
	if (!container) return { label, value: "PICK", sub: "set container", level: "warn" };
	if (busy) return { label, value: "↻", sub: "restarting", level: "warn" };
	const unavailable = homelabUnavailable(label, state);
	if (unavailable) return unavailable;
	const snap = (state as { snap: Snapshot }).snap;
	if (!snap.containers) return noData(label);
	const info = snap.containers.items[container];
	if (!info) return { label, value: "?", sub: "no such name", level: "warn" };
	if (info.state !== "running") return { label, value: "DOWN", sub: info.state, level: "bad" };
	if (info.health === "unhealthy") return { label, value: "SICK", sub: "unhealthy", level: "bad" };
	const uptime = /^Up (.+?)( \(.*\))?$/.exec(info.status)?.[1]?.replace("About ", "~").replace("Less than a", "<1");
	return { label, value: "UP", sub: uptime, level: "ok" };
}

export const PC_METRICS = ["cpu", "ram", "gpu", "gputemp", "vram", "disk", "netdown", "netup", "uptime"] as const;
export type PcMetric = (typeof PC_METRICS)[number];

export type PcData = {
	cpuPct: number | null;
	memPct: number;
	memUsedGb: number;
	memTotalGb: number;
	gpu: GpuStats | null;
	gpuError: string | null;
	netDown: number | null;
	netUp: number | null;
	netError: string | null;
	disk: DiskStats | { error: string } | undefined;
	uptimeS: number;
	history: { cpu: readonly number[]; mem: readonly number[]; gpu: readonly number[] };
};

function rate(bytesPerSecond: number): string {
	const mbit = (bytesPerSecond * 8) / 1e6;
	if (mbit >= 100) return `${Math.round(mbit)}`;
	if (mbit >= 10) return mbit.toFixed(0);
	return mbit.toFixed(1);
}

export function pcMetricView(metric: PcMetric, data: PcData, drive: string): KeyView {
	switch (metric) {
		case "cpu":
			if (data.cpuPct === null) return { label: "CPU", value: "…", level: "idle" };
			return { label: "CPU", value: `${data.cpuPct}%`, history: data.history.cpu, level: levelFor(data.cpuPct, 70, 90) };
		case "ram":
			return {
				label: "RAM",
				value: `${data.memPct}%`,
				sub: `${data.memUsedGb.toFixed(0)}/${data.memTotalGb.toFixed(0)} GB`,
				history: data.history.mem,
				level: levelFor(data.memPct, 80, 92),
			};
		case "gpu":
		case "gputemp":
		case "vram": {
			const label = metric === "gpu" ? "GPU" : metric === "gputemp" ? "GPU TEMP" : "VRAM";
			const g = data.gpu;
			if (!g) return { label, value: data.gpuError ? "N/A" : "…", sub: data.gpuError ?? undefined, level: "idle" };
			const usedGb = `${(g.vramUsedMb / 1024).toFixed(1)}`;
			if (metric === "gpu") {
				const sub = g.temp !== null ? `${g.temp}°C` : `${usedGb} GB mem`;
				return { label, value: `${Math.round(g.util)}%`, sub, history: data.history.gpu, level: "info" };
			}
			if (metric === "gputemp") {
				if (g.temp === null) return { label, value: "N/A", sub: "NVIDIA only", level: "idle" };
				return { label, value: `${g.temp}°C`, pct: g.temp, level: levelFor(g.temp, 75, 87) };
			}
			if (g.vramTotalMb === null) return { label, value: `${usedGb}G`, sub: "in use", level: "info" };
			const pct = (100 * g.vramUsedMb) / g.vramTotalMb;
			return { label, value: `${usedGb}G`, sub: `of ${(g.vramTotalMb / 1024).toFixed(0)} GB`, pct, level: levelFor(pct, 85, 95) };
		}
		case "disk": {
			const label = `DISK ${drive.replace(/[\\/]+$/, "")}`;
			const d = data.disk;
			if (!d) return { label, value: "…", level: "idle" };
			if ("error" in d) return { label, value: "N/A", sub: d.error, level: "warn" };
			return { label, value: `${d.pct}%`, sub: `${gb(d.freeGb)} free`, pct: d.pct, level: levelFor(d.pct, 85, 95) };
		}
		case "netdown":
		case "netup": {
			const label = metric === "netdown" ? "DOWN ↓" : "UP ↑";
			const value = metric === "netdown" ? data.netDown : data.netUp;
			if (value === null) return { label, value: data.netError ? "N/A" : "…", sub: data.netError ?? undefined, level: "idle" };
			return { label, value: rate(value), sub: "Mbit/s", level: value > 125_000 ? "info" : "idle" };
		}
		case "uptime": {
			const hours = data.uptimeS / 3600;
			const value = hours < 48 ? `${Math.floor(hours)}h` : `${Math.floor(hours / 24)}d`;
			return { label: "UPTIME", value, sub: hours < 48 ? `${Math.floor((data.uptimeS % 3600) / 60)} min` : `${Math.floor(hours % 24)} h`, level: "info" };
		}
	}
}
