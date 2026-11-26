/** Draws a key as a 144×144 SVG (Stream Deck scales it to the device's key size). */

export type Level = "ok" | "warn" | "bad" | "info" | "idle";

export type KeyView = {
	/** Small caption at the top, e.g. "CPU". */
	label: string;
	/** The big value in the middle, e.g. "42%". */
	value: string;
	/** Optional small line under the value. */
	sub?: string;
	/** 0–100 → progress bar along the bottom. */
	pct?: number;
	/** Recent 0–100 samples → area graph behind the value. */
	history?: readonly number[];
	level: Level;
};

const COLORS: Record<Level, string> = {
	ok: "#22c55e",
	warn: "#f59e0b",
	bad: "#ef4444",
	info: "#38bdf8",
	idle: "#6b7280",
};

const FONT = "Segoe UI, Arial, Helvetica, sans-serif";

function esc(text: string): string {
	return text
		.toWellFormed() // a lone surrogate would make encodeURIComponent throw
		.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "") // control characters are not allowed in XML
		.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

/** Shortens by whole characters (code points), so an emoji is never cut in half. */
function clip(text: string, max: number): string {
	const chars = Array.from(text);
	return chars.length > max ? `${chars.slice(0, max - 1).join("")}…` : text;
}

function clamp(n: number): number {
	return Math.min(100, Math.max(0, n));
}

function sparkline(history: readonly number[], color: string): string {
	if (history.length < 2) return "";
	const top = 44;
	const bottom = 144;
	const step = 144 / (history.length - 1);
	const points = history.map((v, i) => `${(i * step).toFixed(1)},${(bottom - (clamp(v) / 100) * (bottom - top)).toFixed(1)}`);
	return (
		`<polygon points="0,${bottom} ${points.join(" ")} 144,${bottom}" fill="${color}" fill-opacity="0.22"/>` +
		`<polyline points="${points.join(" ")}" fill="none" stroke="${color}" stroke-opacity="0.7" stroke-width="2"/>`
	);
}

export function renderKey(view: KeyView): string {
	const color = COLORS[view.level];
	const value = clip(view.value, 7);
	const valueSize = value.length <= 3 ? 56 : value.length <= 4 ? 48 : value.length <= 5 ? 40 : 32;
	const hasSub = Boolean(view.sub);
	const valueY = hasSub ? 86 : 94;

	const parts = [
		`<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">`,
		`<rect width="144" height="144" fill="#0b0f17"/>`,
		view.history ? sparkline(view.history, color) : "",
		`<rect x="0" y="0" width="144" height="6" fill="${color}"/>`,
		`<text x="72" y="34" text-anchor="middle" font-family="${FONT}" font-size="21" font-weight="600" fill="#9ca3af">${esc(clip(view.label, 11))}</text>`,
		`<text x="72" y="${valueY}" text-anchor="middle" font-family="${FONT}" font-size="${valueSize}" font-weight="700" fill="#ffffff">${esc(value)}</text>`,
		hasSub
			? `<text x="72" y="116" text-anchor="middle" font-family="${FONT}" font-size="19" fill="#d1d5db">${esc(clip(view.sub ?? "", 13))}</text>`
			: "",
	];
	if (view.pct !== undefined) {
		parts.push(
			`<rect x="12" y="128" width="120" height="8" rx="4" fill="#1f2937"/>`,
			`<rect x="12" y="128" width="${((clamp(view.pct) / 100) * 120).toFixed(1)}" height="8" rx="4" fill="${color}"/>`,
		);
	}
	parts.push(`</svg>`);
	return parts.join("");
}

export function toDataUri(svg: string): string {
	return `data:image/svg+xml;charset=utf8,${encodeURIComponent(svg)}`;
}

/** Colour for "higher is worse" percentages. */
export function levelFor(value: number, warnAt: number, badAt: number): Level {
	return value >= badAt ? "bad" : value >= warnAt ? "warn" : "ok";
}

/** Keeps the last N samples of a series for the area graph. */
export class History {
	readonly #values: number[] = [];
	readonly #size: number;

	constructor(size = 30) {
		this.#size = size;
	}

	push(value: number | null | undefined): void {
		if (value === null || value === undefined || Number.isNaN(value)) return;
		this.#values.push(value);
		if (this.#values.length > this.#size) this.#values.shift();
	}

	get values(): readonly number[] {
		return this.#values;
	}
}
