import streamDeck, { SingletonAction, type DidReceiveSettingsEvent, type KeyAction, type WillAppearEvent, type WillDisappearEvent } from "@elgato/streamdeck";
import type { JsonObject } from "@elgato/utils";

import { renderKey, toDataUri, type KeyView } from "./render";

type Entry<T extends JsonObject> = { action: KeyAction<T>; settings: T };

/**
 * Base for keys that redraw themselves from live data. Tracks which keys are on screen (with their
 * settings), and only sends an image to Stream Deck when it actually changed.
 */
export abstract class LiveKey<T extends JsonObject> extends SingletonAction<T> {
	protected readonly visible = new Map<string, Entry<T>>();
	readonly #lastImage = new Map<string, string>();

	/** What the key with these settings should show right now. */
	protected abstract view(settings: T, id: string): KeyView;
	/** The key came on screen (or its settings changed): start whatever data source it needs. */
	protected abstract attach(settings: T): void;
	/** Reverse of {@link attach}. */
	protected abstract detach(settings: T): void;

	override async onWillAppear(ev: WillAppearEvent<T>): Promise<void> {
		if (!ev.action.isKey()) return;
		const previous = this.visible.get(ev.action.id);
		if (previous) this.detach(previous.settings); // appeared twice without disappearing → keep the count balanced
		this.visible.set(ev.action.id, { action: ev.action, settings: ev.payload.settings });
		this.attach(ev.payload.settings);
		await this.draw(ev.action.id);
	}

	override onWillDisappear(ev: WillDisappearEvent<T>): void {
		const entry = this.visible.get(ev.action.id);
		if (!entry) return;
		this.detach(entry.settings);
		this.visible.delete(ev.action.id);
		this.#lastImage.delete(ev.action.id);
	}

	override async onDidReceiveSettings(ev: DidReceiveSettingsEvent<T>): Promise<void> {
		const entry = this.visible.get(ev.action.id);
		if (!entry) return;
		this.detach(entry.settings);
		entry.settings = ev.payload.settings;
		this.attach(entry.settings);
		await this.draw(ev.action.id);
	}

	/** Redraws every visible key of this action. */
	refresh(): void {
		for (const id of this.visible.keys()) void this.draw(id);
	}

	protected async draw(id: string): Promise<void> {
		const entry = this.visible.get(id);
		if (!entry) return;
		// Nothing in here may throw: draw() is called fire-and-forget, and an unhandled rejection would
		// take the whole plugin down. Unexpected data shows an error key and is logged instead.
		try {
			let image: string;
			try {
				image = toDataUri(renderKey(this.view(entry.settings, id)));
			} catch (err) {
				streamDeck.logger.error(`could not draw key: ${err instanceof Error ? (err.stack ?? err.message) : String(err)}`);
				image = toDataUri(renderKey({ label: "ERROR", value: "!", sub: "see plugin log", level: "bad" }));
			}
			if (this.#lastImage.get(id) === image) return;
			this.#lastImage.set(id, image);
			await entry.action.setImage(image);
		} catch (err) {
			this.#lastImage.delete(id);
			streamDeck.logger.error(`setImage failed: ${err instanceof Error ? err.message : String(err)}`);
		}
	}
}

/** Opens a page in the default browser; an unusable address flashes the alert icon instead of failing silently. */
export async function openPage(action: { showAlert(): Promise<void> }, url: string): Promise<void> {
	try {
		if (!/^https?:\/\//i.test(url)) {
			streamDeck.logger.warn(`not opening "${url}": only http(s) addresses are allowed`);
			await action.showAlert();
			return;
		}
		await streamDeck.system.openUrl(url);
	} catch (err) {
		streamDeck.logger.error(`could not open ${url}: ${err instanceof Error ? err.message : String(err)}`);
	}
}

/** showOk / showAlert that can never reject (they are only feedback). */
export async function flash(action: { showOk(): Promise<void>; showAlert(): Promise<void> }, ok: boolean): Promise<void> {
	try {
		await (ok ? action.showOk() : action.showAlert());
	} catch (err) {
		streamDeck.logger.warn(`key feedback failed: ${err instanceof Error ? err.message : String(err)}`);
	}
}
