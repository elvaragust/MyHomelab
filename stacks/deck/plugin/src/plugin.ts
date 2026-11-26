import streamDeck from "@elgato/streamdeck";

import { ClockKey } from "./actions/clock";
import { CounterKey } from "./actions/counter";
import { HomelabCommandKey } from "./actions/homelab-command";
import { HomelabMetricKey } from "./actions/homelab-metric";
import { HomelabServiceKey } from "./actions/homelab-service";
import { PcMetricKey } from "./actions/pc-metric";
import { PingKey } from "./actions/ping";
import { PowerKey } from "./actions/power";
import { TimerKey } from "./actions/timer";
import { homelab } from "./homelab-client";

// "info" keeps the API token out of the log file ("trace" would record every message, settings included).
streamDeck.logger.setLevel("info");

streamDeck.actions.registerAction(new HomelabMetricKey());
streamDeck.actions.registerAction(new HomelabServiceKey());
streamDeck.actions.registerAction(new HomelabCommandKey());
streamDeck.actions.registerAction(new PcMetricKey());
streamDeck.actions.registerAction(new PingKey());
streamDeck.actions.registerAction(new CounterKey());
streamDeck.actions.registerAction(new TimerKey());
streamDeck.actions.registerAction(new ClockKey());
streamDeck.actions.registerAction(new PowerKey());

streamDeck
	.connect()
	.then(() => homelab.init())
	.catch((err: unknown) => streamDeck.logger.error(`startup failed: ${err instanceof Error ? err.message : String(err)}`));
