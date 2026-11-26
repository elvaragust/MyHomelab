/** Tells a short press from a hold (default 1 s) per key. */
export class HoldTracker {
	readonly #timers = new Map<string, NodeJS.Timeout>();
	readonly #fired = new Set<string>();
	readonly #ms: number;

	constructor(ms = 1000) {
		this.#ms = ms;
	}

	/** Call on key-down. `onHold` runs once if the key is still down after the hold time. */
	down(id: string, onHold: () => void): void {
		this.cancel(id);
		this.#timers.set(
			id,
			setTimeout(() => {
				this.#timers.delete(id);
				this.#fired.add(id);
				onHold();
			}, this.#ms),
		);
	}

	/** Call on key-up. Returns true when it was a short press (the hold did not fire). */
	up(id: string): boolean {
		const timer = this.#timers.get(id);
		if (timer) clearTimeout(timer);
		this.#timers.delete(id);
		return !this.#fired.delete(id);
	}

	/** Call when the key leaves the screen. */
	cancel(id: string): void {
		const timer = this.#timers.get(id);
		if (timer) clearTimeout(timer);
		this.#timers.delete(id);
		this.#fired.delete(id);
	}
}
