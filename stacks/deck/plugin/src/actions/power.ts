import streamDeck, { action, type KeyDownEvent, type KeyUpEvent, type WillDisappearEvent } from "@elgato/streamdeck";
import { execFile } from "node:child_process";

import { HoldTracker } from "../hold";
import { flash, LiveKey } from "../live-key";
import type { KeyView, Level } from "../render";

type Settings = {
	command?: string;
};

type Command = { value: string; level: Level; file: string; args: string[] };

/** Windows commands. All of them need a one-second hold, so a stray touch mid-game does nothing. */
const COMMANDS: Record<string, Command> = {
	lock: { value: "LOCK", level: "info", file: "rundll32.exe", args: ["user32.dll,LockWorkStation"] },
	// SetSuspendState via .NET really sleeps; the classic rundll32 powrprof call hibernates instead on many PCs.
	sleep: {
		value: "SLEEP",
		level: "info",
		file: "powershell.exe",
		args: [
			"-NoLogo",
			"-NoProfile",
			"-NonInteractive",
			"-Command",
			"Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)",
		],
	},
	restart: { value: "REBOOT", level: "warn", file: "shutdown.exe", args: ["/r", "/t", "0"] },
	shutdown: { value: "OFF", level: "bad", file: "shutdown.exe", args: ["/s", "/t", "0"] },
};

function commandOf(settings: Settings): Command {
	return COMMANDS[settings.command ?? ""] ?? COMMANDS.lock!;
}

/** Lock, sleep, restart or shut down this PC — hold the key for one second. */
@action({ UUID: "com.example.homelab.power" })
export class PowerKey extends LiveKey<Settings> {
	readonly #hold = new HoldTracker();

	protected view(settings: Settings): KeyView {
		const command = commandOf(settings);
		return { label: "PC", value: command.value, sub: "hold 1 s", level: command.level };
	}

	protected attach(): void {}

	protected detach(): void {}

	override onKeyDown(ev: KeyDownEvent<Settings>): void {
		const id = ev.action.id;
		this.#hold.down(id, () => {
			// Read the settings now: they may have changed while the key was held.
			const command = commandOf(this.visible.get(id)?.settings ?? ev.payload.settings);
			if (process.platform !== "win32") {
				streamDeck.logger.warn(`power key "${command.value}" only works on Windows`);
				void flash(ev.action, false);
				return;
			}
			execFile(command.file, command.args, { windowsHide: true, timeout: 20_000 }, (err) => {
				if (err) streamDeck.logger.error(`${command.value} failed: ${err.message}`);
				void flash(ev.action, !err);
			});
		});
	}

	override onKeyUp(ev: KeyUpEvent<Settings>): void {
		this.#hold.up(ev.action.id);
	}

	override onWillDisappear(ev: WillDisappearEvent<Settings>): void {
		this.#hold.cancel(ev.action.id);
		super.onWillDisappear(ev);
	}
}
