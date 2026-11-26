import streamDeck, { action, type KeyUpEvent } from "@elgato/streamdeck";
import { spawn } from "node:child_process";
import os from "node:os";

import { flash, LiveKey } from "../live-key";
import { pc, type PcSource } from "../pc-stats";
import type { KeyView } from "../render";
import { PC_METRICS, pcMetricView, type PcMetric } from "../views";

type Settings = {
	metric?: string;
	/** Drive for the "disk" metric, e.g. "C:" or "D:". */
	drive?: string;
	/** What a press does: "taskmgr" (default) or "none". */
	onPress?: string;
};

function metricOf(settings: Settings): PcMetric {
	return (PC_METRICS as readonly string[]).includes(settings.metric ?? "") ? (settings.metric as PcMetric) : "cpu";
}

/** "c", "C:" → "C:\"; anything else (a full path) is used as typed. */
function driveOf(settings: Settings): string {
	const raw = settings.drive?.trim() || "C:";
	const letter = /^([a-zA-Z]):?[\\/]?$/.exec(raw)?.[1];
	return letter ? `${letter.toUpperCase()}:\\` : raw;
}

function sourceOf(settings: Settings): PcSource {
	const metric = metricOf(settings);
	if (metric === "gpu" || metric === "gputemp" || metric === "vram") return "gpu";
	if (metric === "netdown" || metric === "netup") return "net";
	if (metric === "disk") return `disk:${driveOf(settings)}`;
	return "basic";
}

/** One number about this PC per key: CPU, RAM, GPU (NVIDIA), disk space, network speed, uptime. */
@action({ UUID: "com.example.homelab.pc" })
export class PcMetricKey extends LiveKey<Settings> {
	constructor() {
		super();
		pc.onUpdate(() => this.refresh());
	}

	protected view(settings: Settings): KeyView {
		const drive = driveOf(settings);
		return pcMetricView(
			metricOf(settings),
			{
				cpuPct: pc.cpuPct,
				memPct: pc.memPct,
				memUsedGb: pc.memUsedGb,
				memTotalGb: pc.memTotalGb,
				gpu: pc.gpu,
				gpuError: pc.gpuError,
				netDown: pc.netDown,
				netUp: pc.netUp,
				netError: pc.netError,
				disk: pc.disks.get(drive),
				uptimeS: os.uptime(),
				history: { cpu: pc.cpuHistory.values, mem: pc.memHistory.values, gpu: pc.gpuHistory.values },
			},
			drive,
		);
	}

	protected attach(settings: Settings): void {
		pc.retain(sourceOf(settings));
	}

	protected detach(settings: Settings): void {
		pc.release(sourceOf(settings));
	}

	override async onKeyUp(ev: KeyUpEvent<Settings>): Promise<void> {
		if ((ev.payload.settings.onPress ?? "taskmgr") !== "taskmgr") return;
		if (process.platform !== "win32") return;
		const child = spawn("cmd.exe", ["/c", "start", "", "taskmgr.exe"], { detached: true, stdio: "ignore", windowsHide: true });
		child.on("error", (err) => {
			streamDeck.logger.error(`could not open Task Manager: ${err.message}`);
			void flash(ev.action, false);
		});
		child.unref();
	}
}
