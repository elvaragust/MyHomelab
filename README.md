<div align="center">

# 🏠 MyHomelab

**One box. 25+ containers. A media server, a download pipeline, monitoring, a Minecraft server,<br>
a Stream Deck control panel and a personal morning newspaper, all defined in this repo.**

![Debian](https://img.shields.io/badge/Debian_13-A81D33?style=for-the-badge&logo=debian&logoColor=white)
![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white)
![Tailscale](https://img.shields.io/badge/Tailscale-242424?style=for-the-badge&logo=tailscale&logoColor=white)
![Caddy](https://img.shields.io/badge/Caddy-1F88C0?style=for-the-badge&logo=caddy&logoColor=white)
![Jellyfin](https://img.shields.io/badge/Jellyfin-00A4DC?style=for-the-badge&logo=jellyfin&logoColor=white)
![Cloudflare](https://img.shields.io/badge/Cloudflare-F38020?style=for-the-badge&logo=cloudflare&logoColor=white)

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Bash](https://img.shields.io/badge/Bash-4EAA25?style=flat-square&logo=gnubash&logoColor=white)
![systemd](https://img.shields.io/badge/systemd-30D475?style=flat-square&logo=linux&logoColor=black)
![restic](https://img.shields.io/badge/restic_backups-00ADD8?style=flat-square)
![CrowdSec](https://img.shields.io/badge/CrowdSec-6B46C1?style=flat-square)
![Discord](https://img.shields.io/badge/Discord_alerts-5865F2?style=flat-square&logo=discord&logoColor=white)

</div>

> [!NOTE]
> **This is a sanitized public copy of my real config.** The files and folders match what runs on the server.
> Domains are `example.com`, IPs and hostnames are placeholders, and every secret lives in a `.env` file
> that was never committed (see [`.env.example`](.env.example) for the empty template).

---

## ✨ Highlights

| | Feature | What it does |
|:-:|---|---|
| 🎬 | **Media server** | Jellyfin with **Intel QuickSync** hardware transcoding (HEVC 10-bit + HDR tone-mapping, ~10× realtime on an iGPU) |
| 🤖 | **Hands-off downloads** | Request → Seerr / Discord bot → Radarr/Sonarr → qBittorrent **locked inside a VPN** → hardlinked into the library |
| 🛡️ | **Security first** | Only port 443 + the game port are open. Admin UIs are reachable **only over Tailscale**. CrowdSec bans scanners at the proxy |
| 📊 | **Monitoring** | Uptime Kuma, SMART disk health, a Homepage dashboard, image-update alerts, and a dead-man's switch, all reporting to Discord |
| 💾 | **Backups** | restic → Google Drive twice a week with retention + integrity checks. **The restore has been tested** |
| ⛏️ | **Minecraft** | Custom NeoForge modpack built by a script, auto-pauses when empty, firewall only lets in players from my country |
| 🎛️ | **Stream Deck plugin** | My own TypeScript plugin: live server stats on the keys, hold a key to restart a service |
| 📰 | **Morning newspaper** | A self-built daily brief: weather, calendar, Garmin health, news, security news and a training plan, written by an LLM, served as a mobile web app |

---

## 🗺️ Architecture

```mermaid
flowchart LR
    subgraph Internet["🌍 Internet"]
        friends["👥 Friends<br/>(smart TVs, phones)"]
        players["🎮 Minecraft players"]
    end

    subgraph Tailnet["🔐 Tailscale (admin only)"]
        me["🧑‍💻 Me<br/>laptop / desktop / phone"]
    end

    router["📡 Router<br/>forwards only :443 + :25565"]

    subgraph Box["🖥️ Debian 13 server"]
        caddy["🔒 Caddy + CrowdSec<br/>HTTPS / Let's Encrypt"]
        jelly["🎬 Jellyfin"]
        seerr["📝 Seerr"]
        mc["⛏️ Minecraft"]
        admin["⚙️ Admin UIs<br/>*arr · qBittorrent · Kuma · Homepage"]
    end

    friends --> router --> caddy
    caddy --> jelly & seerr
    players --> router --> mc
    me -.-> admin
```

### 🔄 How a movie request flows

```mermaid
flowchart LR
    A["💬 /request in Discord<br/>or Seerr web UI"] --> B["📝 Seerr"]
    B --> C["🎞️ Radarr / 📺 Sonarr"]
    C --> D["🔎 Prowlarr<br/>+ FlareSolverr"]
    C --> E["⬇️ qBittorrent"]
    E -. "only through" .-> V["🛡️ Gluetun VPN<br/>WireGuard + port forwarding"]
    E --> F["🔗 Hardlink into<br/>/data/media"]
    F --> G["🎬 Jellyfin"]
    G --> H["🔔 Discord: 'Now available!'"]
```

Torrents and the library live on the **same filesystem**, so imports are instant hardlinks (no copying, no
double disk usage). If the VPN tunnel drops, qBittorrent has **no internet at all**. That was tested with a leak test.

---

## 🧱 What's running

<table>
<tr><th>Stack</th><th>Services</th><th>Reachable from</th></tr>
<tr><td>🔒 <a href="stacks/caddy"><b>caddy</b></a></td>
<td>Caddy (custom build with CrowdSec bouncer) · CrowdSec · Cloudflare DDNS</td><td>🌍 Public :443</td></tr>
<tr><td>🎬 <a href="stacks/jellyfin"><b>jellyfin</b></a></td>
<td>Jellyfin + Intro Skipper, Jellyfin Enhanced, Playback Reporting, TMDb Box Sets, Trakt</td><td>🌍 Public (HTTPS)</td></tr>
<tr><td>⬇️ <a href="stacks/downloads"><b>downloads</b></a></td>
<td>Gluetun · qBittorrent · Prowlarr · Radarr · Sonarr · Bazarr · FlareSolverr · Cleanuparr · Seerr · Doplarr (Discord bot) · deunhealth · <b>Janitor</b> (my own bot)</td><td>🔐 Tailnet (Seerr public)</td></tr>
<tr><td>📊 <a href="stacks/monitoring"><b>monitoring</b></a></td>
<td>Uptime Kuma · Scrutiny · Homepage · Diun · Healthchecks heartbeat · Docker socket-proxy</td><td>🔐 Tailnet</td></tr>
<tr><td>⛏️ <a href="stacks/minecraft"><b>minecraft</b></a></td>
<td>itzg/minecraft-server, Better MC 5 + Create Aeronautics (NeoForge 1.21.1)</td><td>🌍 Public :25565 (geo-allowlisted)</td></tr>
<tr><td>🎛️ <a href="stacks/deck"><b>deck</b></a></td>
<td>deck-api (Python, stdlib only) + Stream Deck plugin (TypeScript)</td><td>🔐 Tailnet + token</td></tr>
<tr><td>📰 <a href="stacks/brief"><b>brief</b></a></td>
<td>Daily brief collectors, renderer, web app + workout logger</td><td>🔐 Tailnet</td></tr>
</table>

Every image tag is **pinned** to a specific version. Diun announces new releases in Discord and I update deliberately.

---

## 🛠️ Things I built myself

<details>
<summary><b>📰 Daily brief: a personal morning newspaper</b> (<code>stacks/brief</code>)</summary>

<br>

Every morning at 07:00 a systemd timer runs a pipeline:

1. **Collect** (Python, in a container): weather, Google Calendar + "coming up in 10 days", Garmin sleep / HRV /
   Body Battery vs a 7-day baseline, phone screen time (pushed by a phone app to an HMAC-signed webhook),
   what's new in Jellyfin / Seerr, local + world news clustered by how many outlets carry them, security news,
   and tech news (HN, Lobsters, LWN, GitHub trending).
2. **Write**: an LLM turns the JSON into short editorial text, constrained by a JSON schema ([`schema.json`](stacks/brief/schema.json), [`prompt.md`](stacks/brief/prompt.md)).
3. **Deliver**: renders a **newspaper-style mobile web app (PWA)** with a black-and-white image for every story,
   plus a teaser in Discord.

It also includes a **training engine** (`training.py`): a 4-day upper/lower split with an exercise library,
4-week periodisation blocks, e1RM-based weight suggestions with progressive overload, recovery-aware readiness, and
a `/log` page for logging sets at the gym.

📖 [docs/daily-brief.md](docs/daily-brief.md)
</details>

<details>
<summary><b>🎛️ Stream Deck plugin: the homelab on physical keys</b> (<code>stacks/deck</code>)</summary>

<br>

- **deck-api**: a small dependency-free Python service exposing health, CPU/RAM/disk, Jellyfin streams, downloads, requests,
  Minecraft players and backup status, behind a bearer token and reachable only over Tailscale.
- **Plugin** (TypeScript, Elgato SDK): renders live mini-graphs on the keys. Hold-to-confirm restart keys,
  ping keys, PC stats, timers, counters, a clock and power controls.
- Uses a restart-only Docker socket proxy, so the API can never create or delete containers.

📖 [docs/stream-deck.md](docs/stream-deck.md)
</details>

<details>
<summary><b>🧹 Janitor: a Discord bot that asks before deleting</b> (<code>stacks/downloads/janitor</code>)</summary>

<br>

Once a day it finds media that hasn't been touched for a year and posts it in Discord with
**🗑️ Delete / ⏳ Keep 1 year / ♾️ Keep forever** buttons. The disk stays tidy and nothing disappears silently.
</details>

<details>
<summary><b>⛏️ Minecraft modpack builder + geo firewall</b> (<code>stacks/minecraft</code>, <code>system/</code>)</summary>

<br>

- [`build_pack.py`](stacks/minecraft/pack/build_pack.py) takes an upstream modpack, bumps the loader, updates and removes
  specific mods, pre-fills the server address and outputs one `.mrpack`. The server installs from that file and
  players import the same one.
- The server **auto-pauses** when empty. Scanner bots kept waking it 400+ times a day, so
  [`mc-blocklist.sh`](system/mc-blocklist.sh) adds an iptables `DOCKER-USER` chain that only lets in IP ranges from
  my country (from RIPE data) plus LAN/tailnet.
</details>

<details>
<summary><b>🛡️ VPN port-forward self-healing</b> (<code>stacks/downloads</code>)</summary>

<br>

The VPN's forwarded port changes over time. Gluetun pushes the new port to qBittorrent instantly, a healthcheck
re-syncs every 60 s, and `deunhealth` restarts qBittorrent if its network namespace dies. Recovery after a VPN restart
is about 3 minutes with no manual work.
</details>

---

## 💾 Backups & recovery

```mermaid
flowchart LR
    T["⏰ systemd timer<br/>Wed + Sun 04:00"] --> S["⏸️ stop SQLite apps<br/>Minecraft: save-off + flush"]
    S --> R["📦 restic snapshot<br/>/srv/appdata · /srv/games · .env"]
    R --> G["☁️ Google Drive<br/>(rclone, drive.file scope)"]
    R --> C["✅ prune + check<br/>keep 4 / 4w / 6m"]
    R -. on failure .-> D["🔔 Discord"]
```

- **Backed up:** configs, databases and game worlds. **Not backed up:** media, which can be downloaded again.
- **Disaster recovery:** [docs/disaster-recovery.md](docs/disaster-recovery.md) rebuilds the whole server from a
  blank disk using this repo + one restic restore.

---

## 📁 Repo structure

```text
MyHomelab/
├── 🐳 compose.yaml            # root project: includes every stack below
├── 🔑 .env.example            # all variables, no values (real .env is gitignored)
├── 📋 PLAN.md                 # decisions + phased build checklist (phase 0 → 8)
├── 📚 homelab.md              # original research report that led to the plan
├── 💾 backup/                 # restic script, systemd service/timer, Discord failure hook
├── 📖 docs/                   # base OS setup, disaster recovery, Stream Deck, daily brief
├── ⚙️ system/                 # host-level systemd drop-ins + Minecraft geo-firewall
└── 📦 stacks/
    ├── caddy/                 # reverse proxy, CrowdSec, DDNS, modpack download page
    ├── jellyfin/              # media server + helper script
    ├── downloads/             # VPN, torrent client, *arr apps, Seerr, Discord bots
    ├── monitoring/            # Kuma, Scrutiny, Homepage, Diun, heartbeat
    ├── minecraft/             # server + modpack builder
    ├── deck/                  # Stream Deck API + plugin source
    └── brief/                 # daily brief app (Python) + prompt/schema
```

---

## 🖥️ Hardware

| | |
|---|---|
| 🧠 **Machine** | Lenovo ThinkStation P320 (refurbished workstation) |
| ⚡ **CPU / GPU** | Xeon E3-1275 v6, 4C/8T · Intel HD P630 iGPU for QuickSync |
| 🧮 **RAM** | 32 GB |
| 💽 **Storage** | 500 GB SSD (OS, configs, worlds) · 4 TB HDD (`/data`, media) |
| 🌐 **Network** | Wired gigabit · public IPv4 with DDNS · Tailscale |

**Design choices:** plain ext4 with no RAID, because media can be replaced and the important data is covered by
backups. I use the iGPU instead of the Quadro because the Quadro overheated and needs a proprietary driver. One
`/data` filesystem in the [TRaSH Guides](https://trash-guides.info) layout makes hardlinks work.

---

## 🚀 Spin it up (roughly)

```bash
git clone https://github.com/elvaragust/MyHomelab /srv/homelab && cd /srv/homelab
cp .env.example .env && nano .env          # fill in your own domain, tokens, keys
docker compose up -d                       # everything
docker compose up -d jellyfin caddy        # …or just what you want
```

Full step-by-step from a bare Debian install: [docs/phase-1-base-os.md](docs/phase-1-base-os.md) →
[docs/disaster-recovery.md](docs/disaster-recovery.md).

<div align="center">
<br>

**⭐ If this gave you ideas for your own homelab, a star is appreciated!**

</div>
