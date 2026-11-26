import streamDeck, { action, type KeyDownEvent } from "@elgato/streamdeck";

import { homelab } from "../homelab-client";
import { flash, LiveKey } from "../live-key";
import type { KeyView } from "../render";

type Settings = {
	command?: string;
};

/** API path + what the key shows, per command. Add a line here (and an endpoint in app.py) for new ones. */
const COMMANDS: Record<string, { path: string; label: string; value: string; sub: string }> = {
	"jellyfin-scan": { path: "jellyfin-scan", label: "JELLYFIN", value: "SCAN", sub: "library" },
};
const DEFAULT_COMMAND = "jellyfin-scan";

/** A one-shot command on the homelab, e.g. "scan the Jellyfin library". */
@action({ UUID: "com.example.homelab.command" })
export class HomelabCommandKey extends LiveKey<Settings> {
	readonly #running = new Set<string>();

	protected view(settings: Settings, id: string): KeyView {
		const command = COMMANDS[settings.command ?? ""] ?? COMMANDS[DEFAULT_COMMAND]!;
		if (this.#running.has(id)) return { label: command.label, value: "…", sub: "working", level: "warn" };
		return { label: command.label, value: command.value, sub: command.sub, level: "info" };
	}

	protected attach(): void {
		// Static key: nothing to poll.
	}

	protected detach(): void {}

	override async onKeyDown(ev: KeyDownEvent<Settings>): Promise<void> {
		const id = ev.action.id;
		if (this.#running.has(id)) return;
		const name = ev.payload.settings.command && COMMANDS[ev.payload.settings.command] ? ev.payload.settings.command : DEFAULT_COMMAND;
		this.#running.add(id);
		await this.draw(id);
		let ok = false;
		try {
			await homelab.act(COMMANDS[name]!.path);
			ok = true;
		} catch (err) {
			streamDeck.logger.error(`command ${name} failed: ${err instanceof Error ? err.message : String(err)}`);
		}
		this.#running.delete(id);
		await this.draw(id);
		await flash(ev.action, ok);
	}
}
