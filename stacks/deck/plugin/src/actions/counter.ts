import streamDeck, { action, type KeyDownEvent, type KeyUpEvent, type WillDisappearEvent } from "@elgato/streamdeck";

import { HoldTracker } from "../hold";
import { LiveKey } from "../live-key";
import type { KeyView } from "../render";

type Settings = {
	label?: string;
	count?: number;
	/** Added per press (text field → may arrive as a string). */
	step?: number | string;
};

function stepOf(settings: Settings): number {
	const step = Number(settings.step);
	return Number.isFinite(step) && step !== 0 ? Math.trunc(step) : 1;
}

/** Death / win / kill counter: press adds one, hold for a second resets to zero. The count survives restarts. */
@action({ UUID: "com.example.homelab.counter" })
export class CounterKey extends LiveKey<Settings> {
	readonly #hold = new HoldTracker();

	protected view(settings: Settings): KeyView {
		return { label: settings.label?.trim() || "COUNT", value: String(settings.count ?? 0), level: "info" };
	}

	protected attach(): void {}

	protected detach(): void {}

	override onKeyDown(ev: KeyDownEvent<Settings>): void {
		const id = ev.action.id;
		this.#hold.down(id, () => void this.#save(id, () => 0));
	}

	override async onKeyUp(ev: KeyUpEvent<Settings>): Promise<void> {
		const id = ev.action.id;
		if (this.#hold.up(id)) await this.#save(id, (settings) => (settings.count ?? 0) + stepOf(settings));
	}

	override onWillDisappear(ev: WillDisappearEvent<Settings>): void {
		this.#hold.cancel(ev.action.id);
		super.onWillDisappear(ev);
	}

	async #save(id: string, next: (settings: Settings) => number): Promise<void> {
		const entry = this.visible.get(id);
		if (!entry) return;
		entry.settings = { ...entry.settings, count: next(entry.settings) };
		await this.draw(id);
		try {
			await entry.action.setSettings(entry.settings);
		} catch (err) {
			streamDeck.logger.error(`could not save counter: ${err instanceof Error ? err.message : String(err)}`);
		}
	}
}
