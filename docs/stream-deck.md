# Stream Deck

The Stream Deck (15 keys, model 20GAA9902) is plugged into the Windows desktop `desktop-pc`. A custom plugin
there draws live keys for the homelab and for the PC itself.

```
Stream Deck ── USB ── desktop (Stream Deck app + "Homelab" plugin)
                          │  every 5 s, over Tailscale, bearer token
                          ▼
                   http://homelab:8765  deck-api (stacks/deck/api/app.py)
                          │  docker networks
                          ▼
        Docker (read-only proxy), Jellyfin, Radarr, Sonarr, Seerr, Minecraft, /proc, disks
```

- **Homelab side:** `stacks/deck/` — `deck-api` container + `deck-socket-proxy` (restart-only Docker access).
- **PC side:** `stacks/deck/plugin/` — plugin source (TypeScript, Elgato SDK v3). PC stats are read locally by the plugin.

## Install on the desktop (once)

1. Stream Deck app **7.1 or newer** (Settings → General → check for updates). Tailscale must be connected.
2. In a browser on the desktop open **http://homelab:8765/plugin** → a `.streamDeckPlugin` file downloads →
   double-click it → Install. A "Homelab" category appears in the action list on the right.
3. Drag any **Homelab metric** onto a key. In its settings, under *Connection*:
   - API address: leave empty (`http://homelab:8765`)
   - API token: on the server run `grep DECK_API_TOKEN /srv/homelab/.env` and paste the value.
   The token is stored once for all homelab keys.

Update later: open the same link again and install over the old version.

## Key types

| Action | What it shows | Press | Hold 1 s |
|---|---|---|---|
| **Homelab metric** | one of: overall health, CPU, RAM, CPU temp, SSD, 4 TB disk, containers, Jellyfin streams, downloads, Seerr requests, Minecraft players, backup age | opens the matching page (overridable) | – |
| **Homelab service** | one container: UP / DOWN / SICK + uptime | opens a page (optional) | restarts it (allowlist only) |
| **Homelab command** | Jellyfin library scan | runs it | – |
| **PC metric** | CPU, RAM, GPU usage / memory (any card), GPU temp (NVIDIA only), disk space, download / upload speed, uptime | Task Manager | – |
| **Ping** | latency in ms to a host (`1.1.1.1`, the router, `host:port` of a game server) with a graph | measures now | – |
| **Counter** | a number with your label (deaths, wins) — survives restarts | +1 (or your step) | reset to 0 |
| **Timer / stopwatch** | countdown (minutes, `0.5` = 30 s) or stopwatch; alert icon when time is up | start / pause | reset |
| **Clock** | time + date, 24 h or 12 h | – | – |
| **PC power** | lock, sleep, restart or shut down | nothing (safety) | runs it |

GPU: with an NVIDIA card the plugin uses `nvidia-smi` (PATH, `System32`, or the old NVSMI folder). Without it, it
reads Windows' own GPU counters (same source as Task Manager) through one hidden PowerShell process — usage and
memory work for AMD/Intel too, temperature does not.

Colours: green = fine, amber = warning, red = problem, blue = active, grey = idle. `OFFLINE` = the desktop cannot
reach the API (Tailscale off, server down); `SETUP` = token not entered.

"Overall health" turns red when: a container is down or unhealthy, a disk is ≥ 90 % full, the CPU is ≥ 85 °C,
the last successful backup is > 5 days old, or a data source stopped answering. The first problem is shown on the key.

### Suggested layout (5 × 3)

| | | | | |
|---|---|---|---|---|
| Overall health | Lab CPU | Lab RAM | 4 TB disk | Backup age |
| Jellyfin streams | Downloads | Requests | Minecraft | Service: jellyfin |
| PC CPU | PC RAM | PC GPU | PC disk C: | Download speed |

### What gamers usually put on a deck — and where to get it

Built into the Stream Deck app (no plugin): media play/pause/skip, volume, launch a game or app (System → Open),
websites, **Hotkey** keys, multi-actions, folders/pages, and automatic profile switching per game (profile settings).
Useful hotkeys to bind: `Win+Alt+G` (Xbox Game Bar: save last 30 s), `Win+Alt+R` (record), `Win+Alt+PrtScn`
(screenshot), `Alt+F10` / `Alt+F9` (NVIDIA instant replay / record), `Win+Shift+S` (snip), `Ctrl+Shift+Esc`.

From the Stream Deck Marketplace (free, install inside the app): **Discord** (mute, deafen, push-to-talk, switch
voice channel), **OBS Studio** / **Twitch** (scenes, record, clip, chat), **Volume Controller** and an audio-device
switcher (per-app volume, headset ↔ speakers), **Spotify**, **HWiNFO** (CPU/GPU temperatures and FPS — needs the
HWiNFO app running), Philips Hue / smart-home plugins. These talk to the apps directly, which is why they are not
rebuilt in the Homelab plugin.

## Changing things

- **Which containers can be restarted:** `DECK_RESTARTABLE` in `stacks/deck/compose.yaml` (+ the dropdown in
  `plugin/com.example.homelab.sdPlugin/ui/homelab-service.html`), then `docker compose up -d deck-api`.
- **New data on a key:** add a collector in `api/app.py`, a field in `plugin/src/homelab-client.ts` (`Snapshot`),
  a case in `plugin/src/views.ts`, an `<option>` in `ui/homelab-metric.html`.
- **New command:** endpoint in `api/app.py` (`do_POST`) + a line in `plugin/src/actions/homelab-command.ts`.
- **Rebuild the plugin** (on the server — Node is in `~/.local`):
  ```bash
  cd /srv/homelab/stacks/deck/plugin
  npm ci                 # first time / after a fresh clone
  npm run pack           # icons → type-check → bundle → validate → dist/*.streamDeckPlugin (served at /plugin)
  DECK_API_TOKEN=$(grep '^DECK_API_TOKEN=' /srv/homelab/.env | cut -d= -f2) npm run preview   # build/preview.png
  DECK_API_TOKEN=$(grep '^DECK_API_TOKEN=' /srv/homelab/.env | cut -d= -f2) npm run smoke     # fake Stream Deck app
  ```
  Bump `Version` in `manifest.json` when installing over an existing version.
- **Plugin log on the desktop:** `%APPDATA%\Elgato\StreamDeck\Plugins\com.example.homelab.sdPlugin\logs\`.

## Security notes

- The API is published on the tailnet only (`tailscale serve --bg --http=8765 http://127.0.0.1:8765`); every
  `/v1` call needs the bearer token. `/plugin` and `/healthz` need no token (nothing secret in them).
- The API can only *restart* containers, only the ones in `DECK_RESTARTABLE`, at most once a minute each.
  Its Docker proxy refuses everything except stop/restart/kill; listing goes through the existing read-only proxy.
- Minecraft: a paused server wakes on any connection to 25565, so the API never pings it while
  `<world>/.paused` exists.

## Ideas not built yet

- Download speed and a pause/resume key for qBittorrent (needs a Web UI login for the API, or an auth bypass
  for the docker subnet).
- Pending-update count from Diun, CrowdSec ban count, VPN exit country and forwarded port.
- "Who is watching what" detail page; approve / decline the oldest Seerr request from a key.
- Minecraft: whitelist-add or "say" via rcon; wake the server before joining.
- Start a backup now (needs a way to trigger the systemd unit from the container).
- PC: GPU stats for AMD/Intel cards, CPU temperature (needs LibreHardwareMonitor), per-app volume, default audio
  device switch, a key that runs a Claude Code prompt and shows the result.
- Automatic profile switching per app (game → game page), alerts that flash a key when the health key turns red.
