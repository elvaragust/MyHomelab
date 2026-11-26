import { action, type KeyUpEvent } from "@elgato/streamdeck";
import net from "node:net";

import { LiveKey } from "../live-key";
import { History, type KeyView } from "../render";

type Settings = {
	/** Host name or IP, optionally with ":port". Default 1.1.1.1 (Cloudflare). */
	host?: string;
	label?: string;
};

const DEFAULT_HOST = "1.1.1.1";
const INTERVAL_MS = 5000;
const TIMEOUT_MS = 2000;
/** The graph's full height. */
const GRAPH_MAX_MS = 150;

type Target = { refs: number; timer: NodeJS.Timeout; ms: number | null; lost: boolean; history: History };

function targetOf(settings: Settings): { key: string; host: string; port: number } {
	const raw = settings.host?.trim() || DEFAULT_HOST;
	const match = /^(.+):(\d{1,5})$/.exec(raw);
	const host = match ? match[1]! : raw;
	const port = match ? Number(match[2]) : 443;
	return { key: `${host}:${port}`, host, port };
}

/** Time to open a TCP connection — close to what `ping` shows, without needing admin rights or ICMP. */
function measure(host: string, port: number): Promise<number | null> {
	return new Promise((resolve) => {
		const started = performance.now();
		const socket = net.connect({ host, port });
		const finish = (value: number | null): void => {
			socket.destroy();
			resolve(value);
		};
		socket.setTimeout(TIMEOUT_MS, () => finish(null));
		socket.once("connect", () => finish(performance.now() - started));
		// A refused connection still proves the host answered, and how fast.
		socket.once("error", (err: NodeJS.ErrnoException) => finish(err.code === "ECONNREFUSED" ? performance.now() - started : null));
	});
}

/** Latency to a host (your router, a game server, 1.1.1.1 …) with a small graph. Press to measure now. */
@action({ UUID: "com.example.homelab.ping" })
export class PingKey extends LiveKey<Settings> {
	readonly #targets = new Map<string, Target>();

	protected view(settings: Settings): KeyView {
		const { key, host } = targetOf(settings);
		const label = settings.label?.trim() || "PING";
		const target = this.#targets.get(key);
		if (!target || (target.ms === null && !target.lost)) return { label, value: "…", sub: host, level: "idle" };
		if (target.lost) return { label, value: "LOST", sub: host, history: target.history.values, level: "bad" };
		const ms = Math.round(target.ms ?? 0);
		return { label, value: String(ms), sub: "ms", history: target.history.values, level: ms < 50 ? "ok" : ms < 100 ? "warn" : "bad" };
	}

	protected attach(settings: Settings): void {
		const { key, host, port } = targetOf(settings);
		const existing = this.#targets.get(key);
		if (existing) {
			existing.refs++;
			return;
		}
		const sample = (): void => void this.#sample(key, host, port);
		this.#targets.set(key, { refs: 1, timer: setInterval(sample, INTERVAL_MS), ms: null, lost: false, history: new History() });
		sample();
	}

	protected detach(settings: Settings): void {
		const { key } = targetOf(settings);
		const target = this.#targets.get(key);
		if (!target || --target.refs > 0) return;
		clearInterval(target.timer);
		this.#targets.delete(key);
	}

	async #sample(key: string, host: string, port: number): Promise<void> {
		const ms = await measure(host, port);
		const target = this.#targets.get(key);
		if (!target) return; // the key went away while measuring
		target.lost = ms === null;
		target.ms = ms;
		target.history.push(ms === null ? 100 : Math.min(100, (ms / GRAPH_MAX_MS) * 100));
		this.refresh();
	}

	override onKeyUp(ev: KeyUpEvent<Settings>): void {
		const { key, host, port } = targetOf(ev.payload.settings);
		void this.#sample(key, host, port);
	}
}
