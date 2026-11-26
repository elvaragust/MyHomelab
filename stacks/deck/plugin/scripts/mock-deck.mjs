// Smoke test without a Stream Deck: pretends to be the Stream Deck app (WebSocket server), starts the built
// plugin, shows it some keys, presses them, and prints what the plugin sends back.
// Usage: DECK_API_TOKEN=... node scripts/mock-deck.mjs
import { spawn } from "node:child_process";
import { WebSocketServer } from "ws";

const UUID = "com.example.homelab";
const globalSettings = { apiUrl: process.env.DECK_API_URL ?? "http://127.0.0.1:8765", apiToken: process.env.DECK_API_TOKEN ?? "" };
const keys = [
	{ context: "k-overview", action: `${UUID}.metric`, settings: { metric: "overview" } },
	{ context: "k-cpu", action: `${UUID}.metric`, settings: {} },
	{ context: "k-service", action: `${UUID}.service`, settings: { container: "doplarr" } },
	{ context: "k-command", action: `${UUID}.command`, settings: {} },
	{ context: "k-pc-cpu", action: `${UUID}.pc`, settings: { metric: "cpu" } },
	{ context: "k-pc-disk", action: `${UUID}.pc`, settings: { metric: "disk", drive: "/" } },
	{ context: "k-pc-net", action: `${UUID}.pc`, settings: { metric: "netdown" } },
	{ context: "k-pc-gpu", action: `${UUID}.pc`, settings: { metric: "gpu" } },
	{ context: "k-ping", action: `${UUID}.ping`, settings: { host: "1.1.1.1" } },
	{ context: "k-ping-lan", action: `${UUID}.ping`, settings: { host: "192.168.1.1:80", label: "ROUTER" } },
	{ context: "k-counter", action: `${UUID}.counter`, settings: { label: "DEATHS", count: 3 } },
	{ context: "k-timer", action: `${UUID}.timer`, settings: { minutes: "0.05" } },
	{ context: "k-stopwatch", action: `${UUID}.timer`, settings: { mode: "stopwatch" } },
	{ context: "k-clock", action: `${UUID}.clock`, settings: {} },
	{ context: "k-power", action: `${UUID}.power`, settings: { command: "shutdown" } },
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const counts = {};
const texts = {};
const other = [];

const server = new WebSocketServer({ port: 0, host: "127.0.0.1" });
await new Promise((r) => server.once("listening", r));
const info = {
	application: { font: "Arial", language: "en", platform: "windows", platformVersion: "10.0", version: "7.1.0" },
	plugin: { uuid: UUID, version: "0.1.0.0" },
	devicePixelRatio: 1,
	colors: {},
	devices: [{ id: "dev1", name: "Stream Deck", size: { columns: 5, rows: 3 }, type: 0 }],
};
const child = spawn(process.execPath, ["bin/plugin.js", "-port", String(server.address().port), "-pluginUUID", UUID, "-registerEvent", "registerPlugin", "-info", JSON.stringify(info)], {
	cwd: `${UUID}.sdPlugin`,
	stdio: "inherit",
});

server.on("connection", async (ws) => {
	const send = (msg) => ws.send(JSON.stringify(msg));
	const keyEvent = (event, key) => send({ event, action: key.action, context: key.context, device: "dev1", payload: { settings: key.settings, coordinates: { column: 0, row: 0 }, controller: "Keypad", isInMultiAction: false, state: 0 } });
	ws.on("message", (raw) => {
		const msg = JSON.parse(raw);
		if (msg.event === "getGlobalSettings") send({ event: "didReceiveGlobalSettings", id: msg.id, payload: { settings: globalSettings } });
		else if (msg.event === "setImage") {
			counts[msg.context] = (counts[msg.context] ?? 0) + 1;
			const svg = decodeURIComponent(msg.payload.image.split(",")[1]);
			texts[msg.context] = [...svg.matchAll(/<text[^>]*>([^<]*)</g)].map((m) => m[1]).join(" | ");
		} else if (msg.event === "setSettings") other.push(`setSettings ${msg.context} ${JSON.stringify(msg.payload)}`);
		else other.push(`${msg.event}${msg.context ? ` ${msg.context}` : ""}${msg.payload?.url ? ` ${msg.payload.url}` : ""}`);
	});
	await sleep(300);
	for (const key of keys) keyEvent("willAppear", key);
	await sleep(7000);
	console.log("--- after 7 s");
	for (const key of keys) console.log(key.context.padEnd(12), String(counts[key.context] ?? 0).padStart(2), "images |", texts[key.context]);
	const byContext = Object.fromEntries(keys.map((k) => [k.context, k]));
	const tap = (context) => { keyEvent("keyDown", byContext[context]); keyEvent("keyUp", byContext[context]); };
	tap("k-counter"); tap("k-counter"); tap("k-timer"); tap("k-stopwatch"); tap("k-power");   // power: a tap must do nothing
	await sleep(4500);
	console.log("--- gaming keys after taps + 4.5 s");
	for (const context of ["k-counter", "k-timer", "k-stopwatch", "k-power"]) console.log(context.padEnd(12), "|", texts[context]);
	keyEvent("keyDown", byContext["k-counter"]); await sleep(1200); keyEvent("keyUp", byContext["k-counter"]);
	await sleep(300);
	console.log("counter after hold:", texts["k-counter"]);
	keyEvent("keyDown", keys[0]); keyEvent("keyUp", keys[0]);           // metric: opens the dashboard
	keyEvent("keyDown", keys[3]);                                          // command: jellyfin scan
	keyEvent("keyDown", keys[2]); await sleep(1300); keyEvent("keyUp", keys[2]);   // service: hold → restart
	await sleep(1500);
	console.log("during restart:", texts["k-service"]);
	await sleep(34000);
	console.log("after restart :", texts["k-service"]);
	console.log("--- other events from plugin:", other.join(", "));
	for (const key of keys) keyEvent("willDisappear", key);
	await sleep(300);
	child.kill();
	server.close();
	process.exit(0);
});
