import streamDeck from "@elgato/streamdeck";

import { History } from "./render";

/** Plugin-wide settings, edited in any homelab key's settings panel ("Connection"). */
export type GlobalSettings = {
	apiUrl?: string;
	apiToken?: string;
};

export type ContainerInfo = { state: string; health: "healthy" | "unhealthy" | null; status: string };

/** Shape of GET /v1/status (stacks/deck/api/app.py). A section is missing when its collector failed. */
export type Snapshot = {
	ts: number;
	errors: Record<string, string>;
	problems: string[];
	host?: {
		cpu_pct: number | null;
		mem_pct: number;
		mem_used_gb: number;
		mem_total_gb: number;
		load1: number;
		uptime_s: number;
		temp_c: number | null;
	};
	disks?: Record<"ssd" | "data", { pct: number; free_gb: number; total_gb: number }>;
	containers?: {
		total: number;
		running: number;
		down: string[];
		unhealthy: string[];
		restartable: string[];
		items: Record<string, ContainerInfo>;
	};
	jellyfin?: { streams: number; transcodes: number; now: { user: string | null; title: string; paused: boolean }[] };
	downloads?: { downloading: number; queued: number; movies: number; episodes: number; pct: number | null; left_gb: number };
	requests?: { pending: number; processing: number };
	minecraft?: { state: "paused" | "online" | "offline"; players: number; max: number | null; names: string[] };
	backup?: { last_success: number | null; age_h: number | null };
};

export type HomelabState =
	| { kind: "unconfigured" }
	| { kind: "loading" }
	| { kind: "error"; message: string }
	| { kind: "ok"; snap: Snapshot };

const DEFAULT_URL = "http://homelab:8765";
const POLL_MS = 5000;
const TIMEOUT_MS = 4000;

class HomelabClient {
	state: HomelabState = { kind: "loading" };
	readonly cpuHistory = new History();
	readonly memHistory = new History();

	#settings: GlobalSettings = {};
	#listeners = new Set<() => void>();
	#watchers = 0;
	#timer: NodeJS.Timeout | undefined;
	#polling = false;
	#lastError = "";

	/** Call once after the plugin connected to Stream Deck. */
	async init(): Promise<void> {
		streamDeck.settings.onDidReceiveGlobalSettings<GlobalSettings>((ev) => {
			this.#settings = ev.settings;
			void this.poll();
		});
		this.#settings = await streamDeck.settings.getGlobalSettings<GlobalSettings>();
		void this.poll();
	}

	/** Registers a callback that runs after every poll. */
	onUpdate(listener: () => void): void {
		this.#listeners.add(listener);
	}

	/** A homelab key became visible → poll while at least one is on screen. */
	retain(): void {
		if (++this.#watchers === 1) {
			void this.poll();
			this.#timer = setInterval(() => void this.poll(), POLL_MS);
		}
	}

	release(): void {
		this.#watchers = Math.max(0, this.#watchers - 1);
		if (this.#watchers === 0 && this.#timer) {
			clearInterval(this.#timer);
			this.#timer = undefined;
		}
	}

	get #base(): string {
		return (this.#settings.apiUrl?.trim() || DEFAULT_URL).replace(/\/+$/, "");
	}

	async poll(): Promise<void> {
		if (this.#polling) return;
		this.#polling = true;
		try {
			this.state = await this.#fetchState().catch((err: unknown): HomelabState => ({ kind: "error", message: describe(err) }));
			if (this.state.kind === "ok") {
				this.cpuHistory.push(this.state.snap.host?.cpu_pct);
				this.memHistory.push(this.state.snap.host?.mem_pct);
			}
			const message = this.state.kind === "error" ? this.state.message : "";
			if (message !== this.#lastError) {
				// Log each distinct failure once instead of every 5 seconds.
				if (message) streamDeck.logger.warn(`homelab API: ${message}`);
				else streamDeck.logger.info("homelab API reachable again");
				this.#lastError = message;
			}
		} finally {
			this.#polling = false;
		}
		for (const listener of this.#listeners) {
			try {
				listener();
			} catch (err) {
				streamDeck.logger.error(`key refresh failed: ${err instanceof Error ? err.message : String(err)}`);
			}
		}
	}

	async #fetchState(): Promise<HomelabState> {
		const token = this.#settings.apiToken?.trim();
		if (!token) return { kind: "unconfigured" };
		try {
			const res = await fetch(`${this.#base}/v1/status`, {
				headers: { Authorization: `Bearer ${token}` },
				signal: AbortSignal.timeout(TIMEOUT_MS),
			});
			if (res.status === 401) return { kind: "error", message: "wrong token" };
			if (!res.ok) return { kind: "error", message: `HTTP ${res.status}` };
			const snap = (await res.json()) as Snapshot | null;
			if (!snap || typeof snap !== "object" || !Array.isArray(snap.problems) || typeof snap.errors !== "object") {
				return { kind: "error", message: "bad reply" };
			}
			return { kind: "ok", snap };
		} catch (err) {
			return { kind: "error", message: describe(err) };
		}
	}

	/** Runs a POST /v1/actions/<path>. Rejects with a readable message when the API refuses or is down. */
	async act(path: string): Promise<void> {
		const token = this.#settings.apiToken?.trim();
		if (!token) throw new Error("API token not set");
		const res = await fetch(`${this.#base}/v1/actions/${path}`, {
			method: "POST",
			headers: { Authorization: `Bearer ${token}` },
			signal: AbortSignal.timeout(95_000), // a container restart can take up to ~30 s to stop + start
		});
		if (!res.ok) {
			const body = (await res.json().catch(() => null)) as { error?: string } | null;
			throw new Error(body?.error ?? `HTTP ${res.status}`);
		}
		void this.poll();
	}
}

function describe(err: unknown): string {
	if (err instanceof Error) {
		if (err.name === "TimeoutError") return "timeout";
		const cause = (err as { cause?: { code?: string } }).cause;
		return cause?.code ?? err.message;
	}
	return String(err);
}

export const homelab = new HomelabClient();
