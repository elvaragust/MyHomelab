// Renders a 5×3 sheet of sample keys to build/preview.png using live homelab data and this machine's stats.
// Usage: DECK_API_TOKEN=... node scripts/preview.mjs   (after `npm run build`)
import { Resvg } from "@resvg/resvg-js";
import { writeFileSync } from "node:fs";
import os from "node:os";

import { homelabMetricView, pcMetricView, renderKey, serviceView } from "../build/preview-lib.js";

const url = process.env.DECK_API_URL ?? "http://127.0.0.1:8765";
let state;
try {
	const res = await fetch(`${url}/v1/status`, { headers: { Authorization: `Bearer ${process.env.DECK_API_TOKEN}` } });
	state = res.ok ? { kind: "ok", snap: await res.json() } : { kind: "error", message: `HTTP ${res.status}` };
} catch (err) {
	state = { kind: "error", message: err.cause?.code ?? err.message };
}

const wave = Array.from({ length: 30 }, (_, i) => 35 + 25 * Math.sin(i / 3) + (i % 4) * 4);
const history = { cpu: wave, mem: wave.map((v) => 40 + v / 6), gpu: wave.map((v) => 100 - v) };
const pc = {
	cpuPct: 23, memPct: Math.round(100 * (1 - os.freemem() / os.totalmem())), memUsedGb: 14, memTotalGb: 32,
	gpu: { util: 61, temp: 64, vramUsedMb: 5300, vramTotalMb: 8192 }, gpuError: null,
	netDown: 4.2e6, netUp: 2.1e5, netError: null, disk: { pct: 71, freeGb: 268, totalGb: 931 }, uptimeS: os.uptime(), history,
};
const offline = { kind: "error", message: "timeout" };

const keys = [
	...["overview", "cpu", "ram", "data", "backup", "jellyfin", "downloads", "requests", "minecraft"].map((m) => homelabMetricView(m, state, history)),
	serviceView("jellyfin", state, false),
	...["cpu", "ram", "gpu", "disk", "netdown"].map((m) => pcMetricView(m, pc, "C:\\")),
	// Extra row: states you only see when something is wrong.
	homelabMetricView("overview", offline, history),
	homelabMetricView("cpu", { kind: "unconfigured" }, history),
	serviceView("radarr", state, true),
	pcMetricView("gpu", { ...pc, gpu: null, gpuError: "no nvidia-smi" }, "C:\\"),
	pcMetricView("uptime", pc, "C:\\"),
];

const cols = 5, cell = 144, gap = 16;
const rows = Math.ceil(keys.length / cols);
const width = cols * cell + (cols + 1) * gap, height = rows * cell + (rows + 1) * gap;
const body = keys.map((view, i) => {
	const x = gap + (i % cols) * (cell + gap), y = gap + Math.floor(i / cols) * (cell + gap);
	return `<svg x="${x}" y="${y}" width="${cell}" height="${cell}">${renderKey(view).replace(/^<svg[^>]*>/, "").replace(/<\/svg>$/, "")}</svg>`;
}).join("");
const sheet = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="#27272a"/>${body}</svg>`;
writeFileSync("build/preview.png", new Resvg(sheet, { font: { loadSystemFonts: true } }).render().asPng());
console.log(`build/preview.png written (${keys.length} keys, homelab state: ${state.kind})`);
