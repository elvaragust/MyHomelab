import { action, type KeyUpEvent } from "@elgato/streamdeck";

import { homelab } from "../homelab-client";
import { LiveKey, openPage } from "../live-key";
import type { KeyView } from "../render";
import { HOMELAB_DEFAULT_URLS, HOMELAB_METRICS, homelabMetricView, type HomelabMetric } from "../views";

type Settings = {
	metric?: string;
	/** Page to open on press; empty = the default for the metric. */
	url?: string;
};

function metricOf(settings: Settings): HomelabMetric {
	return (HOMELAB_METRICS as readonly string[]).includes(settings.metric ?? "") ? (settings.metric as HomelabMetric) : "overview";
}

/** One homelab number per key: overall health, CPU, RAM, disks, Jellyfin streams, downloads, Minecraft … */
@action({ UUID: "com.example.homelab.metric" })
export class HomelabMetricKey extends LiveKey<Settings> {
	constructor() {
		super();
		homelab.onUpdate(() => this.refresh());
	}

	protected view(settings: Settings): KeyView {
		return homelabMetricView(metricOf(settings), homelab.state, { cpu: homelab.cpuHistory.values, mem: homelab.memHistory.values });
	}

	protected attach(): void {
		homelab.retain();
	}

	protected detach(): void {
		homelab.release();
	}

	override async onKeyUp(ev: KeyUpEvent<Settings>): Promise<void> {
		void homelab.poll(); // a press also refreshes straight away
		const url = ev.payload.settings.url?.trim() || HOMELAB_DEFAULT_URLS[metricOf(ev.payload.settings)];
		if (url) await openPage(ev.action, url);
	}
}
