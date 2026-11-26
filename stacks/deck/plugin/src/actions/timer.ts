import { action, type KeyDownEvent, type KeyUpEvent, type WillDisappearEvent } from "@elgato/streamdeck";

import { HoldTracker } from "../hold";
import { flash, LiveKey } from "../live-key";
import type { KeyView } from "../render";

type Settings = {
	/** "countdown" (default) or "stopwatch". */
	mode?: string;
	/** Countdown length in minutes (text field → may arrive as a string). */
	minutes?: number | string;
	label?: string;
};

/** Running state per key. Lives in memory: it keeps counting while the key is on another page, but not across app restarts. */
type Clock = { running: boolean; startedAt: number; elapsedMs: number; alerted: boolean };

function minutesOf(settings: Settings): number {
	const minutes = Number(settings.minutes);
	return Number.isFinite(minutes) && minutes > 0 ? Math.min(minutes, 24 * 60) : 5;
}

function format(ms: number): string {
	const total = Math.max(0, Math.round(ms / 1000));
	const h = Math.floor(total / 3600);
	const m = Math.floor((total % 3600) / 60);
	const s = total % 60;
	return h > 0 ? `${h}:${String(m).padStart(2, "0")}h` : `${m}:${String(s).padStart(2, "0")}`;
}

/**
 * Countdown (respawn timers, breaks, "food is ready") or stopwatch (speedrun splits, session length).
 * Press = start / pause, hold for a second = reset.
 */
@action({ UUID: "com.example.homelab.timer" })
export class TimerKey extends LiveKey<Settings> {
	readonly #clocks = new Map<string, Clock>();
	readonly #hold = new HoldTracker();
	#ticker: NodeJS.Timeout | undefined;
	#watchers = 0;

	#elapsed(id: string): number {
		const clock = this.#clocks.get(id);
		if (!clock) return 0;
		return clock.elapsedMs + (clock.running ? Date.now() - clock.startedAt : 0);
	}

	protected view(settings: Settings, id: string): KeyView {
		const clock = this.#clocks.get(id);
		const elapsed = this.#elapsed(id);
		const state = clock?.running ? "running" : elapsed > 0 ? "paused" : "ready";
		if (settings.mode === "stopwatch") {
			return { label: settings.label?.trim() || "STOPWATCH", value: format(elapsed), sub: state, level: clock?.running ? "ok" : "idle" };
		}
		const totalMs = minutesOf(settings) * 60_000;
		const left = totalMs - elapsed;
		const label = settings.label?.trim() || "TIMER";
		if (left <= 0) return { label, value: "DONE", sub: "tap to reset", pct: 100, level: "bad" };
		return { label, value: format(left), sub: state, pct: (100 * elapsed) / totalMs, level: clock?.running ? (left < 10_000 ? "warn" : "ok") : "idle" };
	}

	protected attach(): void {
		if (++this.#watchers === 1) this.#ticker = setInterval(() => this.#tick(), 500);
	}

	protected detach(): void {
		this.#watchers = Math.max(0, this.#watchers - 1);
		if (this.#watchers === 0 && this.#ticker) {
			clearInterval(this.#ticker);
			this.#ticker = undefined;
		}
	}

	#tick(): void {
		for (const [id, entry] of this.visible) {
			const clock = this.#clocks.get(id);
			if (!clock?.running) continue;
			if (entry.settings.mode !== "stopwatch" && this.#elapsed(id) >= minutesOf(entry.settings) * 60_000) {
				clock.elapsedMs = this.#elapsed(id);
				clock.running = false;
				if (!clock.alerted) {
					clock.alerted = true;
					void flash(entry.action, false); // the alert triangle = time is up
				}
			}
		}
		this.refresh();
	}

	override onKeyDown(ev: KeyDownEvent<Settings>): void {
		const id = ev.action.id;
		this.#hold.down(id, () => {
			this.#clocks.delete(id);
			void this.draw(id);
		});
	}

	override async onKeyUp(ev: KeyUpEvent<Settings>): Promise<void> {
		const id = ev.action.id;
		if (!this.#hold.up(id)) return;
		const settings = ev.payload.settings;
		const clock = this.#clocks.get(id) ?? { running: false, startedAt: 0, elapsedMs: 0, alerted: false };
		const finished = settings.mode !== "stopwatch" && this.#elapsed(id) >= minutesOf(settings) * 60_000;
		if (finished) {
			this.#clocks.delete(id); // DONE → back to the full time, ready for the next start
		} else if (clock.running) {
			clock.elapsedMs = this.#elapsed(id);
			clock.running = false;
			this.#clocks.set(id, clock);
		} else {
			clock.startedAt = Date.now();
			clock.running = true;
			this.#clocks.set(id, clock);
		}
		await this.draw(id);
	}

	override onWillDisappear(ev: WillDisappearEvent<Settings>): void {
		this.#hold.cancel(ev.action.id);
		super.onWillDisappear(ev);
	}
}
