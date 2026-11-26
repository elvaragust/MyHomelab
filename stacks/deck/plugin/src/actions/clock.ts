import { action } from "@elgato/streamdeck";

import { LiveKey } from "../live-key";
import type { KeyView } from "../render";

type Settings = {
	/** "24" (default) or "12". */
	format?: string;
};

const DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];

export function clockView(now: Date, format: string | undefined): KeyView {
	const minutes = String(now.getMinutes()).padStart(2, "0");
	const label = `${DAYS[now.getDay()]} ${now.getDate()} ${MONTHS[now.getMonth()]}`;
	if (format === "12") {
		const hour = now.getHours() % 12 || 12;
		return { label, value: `${hour}:${minutes}`, sub: now.getHours() < 12 ? "AM" : "PM", level: "info" };
	}
	return { label, value: `${String(now.getHours()).padStart(2, "0")}:${minutes}`, level: "info" };
}

/** Time and date — handy when a game runs fullscreen and hides the taskbar. */
@action({ UUID: "com.example.homelab.clock" })
export class ClockKey extends LiveKey<Settings> {
	#ticker: NodeJS.Timeout | undefined;
	#watchers = 0;

	protected view(settings: Settings): KeyView {
		return clockView(new Date(), settings.format);
	}

	protected attach(): void {
		// Checked every second, but the key is only redrawn when the minute changes (same image otherwise).
		if (++this.#watchers === 1) this.#ticker = setInterval(() => this.refresh(), 1000);
	}

	protected detach(): void {
		this.#watchers = Math.max(0, this.#watchers - 1);
		if (this.#watchers === 0 && this.#ticker) {
			clearInterval(this.#ticker);
			this.#ticker = undefined;
		}
	}
}
