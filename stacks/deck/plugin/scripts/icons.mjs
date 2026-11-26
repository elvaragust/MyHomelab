// Generates the plugin's static PNG icons from inline SVG (run by `npm run build`).
import { Resvg } from "@resvg/resvg-js";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const root = "com.example.homelab.sdPlugin/imgs";

// 24×24 line glyphs, drawn in the given colour.
const glyphs = {
	plugin: `<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 7h.01M7 17h.01"/>`,
	metric: `<path d="M3 12h4l3-8 4 16 3-8h4"/>`,
	service: `<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 12l3 3 5-6"/>`,
	command: `<path d="M8 5l11 7-11 7z"/>`,
	pc: `<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M8 20h8M12 16v4"/>`,
	ping: `<path d="M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0M12 19h.01M2 8.5a14 14 0 0 1 20 0"/>`,
	counter: `<path d="M12 5v14M5 12h14"/>`,
	timer: `<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/>`,
	clock: `<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>`,
	power: `<path d="M12 3v9M6.3 6.3a8 8 0 1 0 11.4 0"/>`,
};

function svg(glyph, size, { stroke, background, pad }) {
	const inner = 24 + pad * 2;
	return (
		`<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="${-pad} ${-pad} ${inner} ${inner}">` +
		(background ? `<rect x="${-pad}" y="${-pad}" width="${inner}" height="${inner}" fill="${background}"/>` : "") +
		`<g fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${glyphs[glyph]}</g></svg>`
	);
}

function write(file, glyph, size, options) {
	const target = path.join(root, file);
	mkdirSync(path.dirname(target), { recursive: true });
	writeFileSync(target, new Resvg(svg(glyph, size, options)).render().asPng());
}

// Action-list + category icons: white glyph on transparent. Key + marketplace images: glyph on dark.
for (const [name, base] of [["category-icon", 28], ["marketplace", 288]]) {
	const options = name === "marketplace" ? { stroke: "#38bdf8", background: "#0b0f17", pad: 8 } : { stroke: "#ffffff", pad: 1 };
	write(`plugin/${name}.png`, "plugin", base, options);
	write(`plugin/${name}@2x.png`, "plugin", base * 2, options);
}
for (const name of ["metric", "service", "command", "pc", "ping", "counter", "timer", "clock", "power"]) {
	write(`actions/${name}/icon.png`, name, 20, { stroke: "#ffffff", pad: 1 });
	write(`actions/${name}/icon@2x.png`, name, 40, { stroke: "#ffffff", pad: 1 });
	write(`actions/${name}/key.png`, name, 72, { stroke: "#38bdf8", background: "#0b0f17", pad: 10 });
	write(`actions/${name}/key@2x.png`, name, 144, { stroke: "#38bdf8", background: "#0b0f17", pad: 10 });
}
console.log("icons written");
