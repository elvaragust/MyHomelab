import streamDeck, { action, type KeyAction, type KeyDownEvent, type KeyUpEvent, type WillDisappearEvent } from "@elgato/streamdeck";

import { homelab } from "../homelab-client";
import { flash, LiveKey, openPage } from "../live-key";
import type { KeyView } from "../render";
import { serviceView } from "../views";

type Settings = {
	container?: string;
	/** Page to open on a short press (optional). */
	url?: string;
};

const HOLD_MS = 1000;

/**
 * Status of one container. Short press opens its page; holding the key for a second restarts the
 * container (only names the API allows — DECK_RESTARTABLE in stacks/deck/compose.yaml).
 */
@action({ UUID: "com.example.homelab.service" })
export class HomelabServiceKey extends LiveKey<Settings> {
	readonly #holdTimers = new Map<string, NodeJS.Timeout>();
	/** Keys whose hold already triggered a restart → the following key-up must not also open the page. */
	readonly #held = new Set<string>();
	readonly #restarting = new Set<string>();

	constructor() {
		super();
		homelab.onUpdate(() => this.refresh());
	}

	protected view(settings: Settings, id: string): KeyView {
		return serviceView(settings.container?.trim() ?? "", homelab.state, this.#restarting.has(id));
	}

	protected attach(): void {
		homelab.retain();
	}

	protected detach(): void {
		homelab.release();
	}

	override onKeyDown(ev: KeyDownEvent<Settings>): void {
		const id = ev.action.id;
		this.#held.delete(id);
		this.#clearHold(id);
		this.#holdTimers.set(
			id,
			setTimeout(() => {
				this.#holdTimers.delete(id);
				this.#held.add(id);
				// Read the name now, not at key-down: the settings may have changed during the hold.
				const container = this.visible.get(id)?.settings.container?.trim() ?? "";
				void this.#restart(ev.action, container);
			}, HOLD_MS),
		);
	}

	override async onKeyUp(ev: KeyUpEvent<Settings>): Promise<void> {
		const id = ev.action.id;
		this.#clearHold(id);
		if (this.#held.delete(id)) return;
		void homelab.poll();
		const url = ev.payload.settings.url?.trim();
		if (url) await openPage(ev.action, url);
	}

	override onWillDisappear(ev: WillDisappearEvent<Settings>): void {
		this.#clearHold(ev.action.id);
		this.#held.delete(ev.action.id);
		super.onWillDisappear(ev);
	}

	#clearHold(id: string): void {
		const timer = this.#holdTimers.get(id);
		if (timer) clearTimeout(timer);
		this.#holdTimers.delete(id);
	}

	async #restart(key: KeyAction<Settings>, container: string): Promise<void> {
		const id = key.id;
		if (!container || this.#restarting.has(id)) return;
		this.#restarting.add(id);
		await this.draw(id);
		let ok = false;
		try {
			await homelab.act(`restart/${encodeURIComponent(container)}`);
			streamDeck.logger.info(`restarted ${container}`);
			ok = true;
		} catch (err) {
			streamDeck.logger.error(`restart of ${container} failed: ${err instanceof Error ? err.message : String(err)}`);
		}
		this.#restarting.delete(id);
		await this.draw(id);
		await flash(key, ok);
	}
}
