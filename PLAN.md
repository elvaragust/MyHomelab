# Homelab Plan

Replaces the long-form research in `homelab.md`. This is the working plan: decisions, layout, and phased checklists.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| OS | **Debian 13** + Docker Compose | TrueNAS 25.10+ dropped Pascal (P4000) support; Debian lets us keep NVIDIA's proprietary driver. Familiar to me. |
| Config | All compose files + docs in **this git repo** | Rebuildable server; secrets in `.env` (never committed) |
| Filesystem | **ext4** everywhere, no RAID/ZFS | Media is disposable; only configs + game worlds need protecting → backups, not redundancy |
| GPU | **Intel iGPU (HD P630 QuickSync) only** — P4000 removed | P4000 logged dozens of TDRs (the old 2s freezes) and hit 90.6 °C under load. iGPU needs no proprietary driver. |
| Public | Jellyfin (+ Seerr) via **Caddy + HTTPS** on 443; game servers via direct port forward | Friends use smart TVs (no Tailscale); players are all in Iceland (playit.gg would add latency) |
| Private | Everything admin (SSH, *arr, qBittorrent, monitoring) via **Tailscale only** | Only I administer |
| Downloads | qBittorrent inside **Gluetun** (ProtonVPN or AirVPN, WireGuard + port forwarding) | Torrent traffic never leaves except through the VPN |

## Hardware

Lenovo ThinkStation P320 Tower — Xeon E3-1275 v6 (4c/8t, HD P630 iGPU), 32GB RAM, Intel I219-LM NIC (**must be wired**), Quadro P4000 8GB.

| Drive | Health | Role | Mount |
|---|---|---|---|
| Samsung 860 EVO 500GB SSD | Good — 33k hrs, ~10% wear, 0 errors | Debian, Docker, app configs, game worlds | `/`, `/srv/appdata` |
| Seagate ST4000DM005 4TB HDD | OK — 40k hrs, 0 reallocated/pending/uncorrectable/CRC; no disk errors in Windows logs; some old command timeouts (fresh cable) | Media + torrents (same FS → hardlinks) | `/data` |
| 1TB HDD | Spare drive at home — to install + SMART check | Local backup target (offsite copy on Google Drive) | `/backup` |

### Folder layout (TRaSH Guides style)

```
/srv/appdata/<service>/      # configs, DBs (SSD, backed up)
/srv/games/<server>/         # game worlds (SSD, backed up)
/data/torrents/{movies,tv}   # qBittorrent downloads
/data/media/{movies,tv}      # Jellyfin libraries (hardlinked by Radarr/Sonarr)
```

One `/data` mount shared by qBittorrent, Radarr, Sonarr, Jellyfin → instant moves, no duplicate space.

## Access model

```
Internet ──► Router
              ├─ :443   → Caddy → Jellyfin, Seerr          (friends)
              ├─ :25565 → Minecraft (whitelist on)          (friends)
              └─ nothing else forwarded
Tailscale ──► SSH, qBittorrent, Radarr, Sonarr, Prowlarr,
              Bazarr, Uptime Kuma, Scrutiny, Homepage      (me only)
```

Notes:
- Docker bypasses `ufw`. Admin services bind to `127.0.0.1` / the Tailscale IP, not `0.0.0.0`. The router is the perimeter.
- CrowdSec (or fail2ban) watches Caddy logs.
- Router WAN has a **public IPv4** (no CGNAT) → direct port forwarding works. IP is dynamic → DDNS updater keeps the domain pointed at it.

## Phases

### Phase 0 — Prep & hardware checks
- [x] Check 4TB SMART attributes C5 (pending) + C6 (uncorrectable) = 0
- [x] Diagnose the old ~2s freezes → **P4000 driver TDRs** (nvlddmkm event 153, Aug 2025–Apr 2026)
- [x] PC cleaned (dust) — last TDR logged 8.4.2026
- [x] OCCT GPU stress test → **90.6 °C on Heavy** (cooling inadequate; likely cause of the TDRs)
- [x] Decision: **build without the P4000** (iGPU only). Repaste + re-test later if a GPU is ever wanted.
- [ ] Physically remove the P4000; monitor on motherboard DisplayPort
- [ ] BIOS: keep iGPU enabled alongside the P4000 (IGD / multi-monitor option) so Debian sees both
- [ ] Install the spare 1TB HDD (free bay + SATA data + power), check SMART in CrystalDiskInfo (05/C5/C6 = 0)
- [x] Confirm public IP vs CGNAT → **public IPv4**, router WAN = whatismyip (confirmed; dynamic → DDNS needed; no IPv6)
- [x] Buy domain → **`example.com`** (Cloudflare Registrar, registered 2026-11-05 for 3 years → renew by Nov 2029; WHOIS redacted)
- [ ] Ventoy USB with Debian 13 netinst + Memtest86+
- [x] Memtest86+ — 1 full pass, 0 errors
- [ ] BIOS: latest version, AC power recovery = **Power On**, check iGPU option, disable unused devices
- [x] Router: ethernet cable to server, DHCP reservation (192.168.1.50)
- [ ] Fresh SATA cable for the 4TB drive

### Phase 1 — Base OS & access
- [x] Install Debian 13 (minimal, SSH server only) on the SSD; wipe Windows — text installer (graphical fails with 2 GPUs)
- [x] SSH key auth from laptop (`~/.ssh/homelab_ed25519`, `ssh homelab`); server at 192.168.1.50
- [x] Disable password + root login (`10-hardening.conf`; verified: server only offers `publickey`)
- [x] DHCP reservation for .50 (router; MAC `xx:xx:xx:xx:xx:xx`, interface `eno1`)
- [x] `unattended-upgrades` for security updates (contrib/non-free enabled, timers active)
- [x] Tailscale on the host; verify SSH over Tailscale (server `100.64.0.10`, key expiry disabled; laptop `my-laptop`)
- [ ] New admin machine: Tailscale + new SSH key → then remove the work laptop's 3 keys from `authorized_keys`
- [x] Clone this repo to `/srv/homelab`
- [x] Disable sleep: `systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target` (GDM idle-suspend broke SSH)

### Phase 2 — Storage, Docker, GPU
- [x] Format + mount 4TB as `/data` (ext4, `-m 0`, label `data`, UUID `<uuid>`, `fstab` with `nofail`), folder layout created — 2026-11-06
- [x] `smartctl -t long` on all drives — 2026-11-06: 4TB + SSD both "Completed without error"; 4TB at 40k hrs: 0 reallocated/pending/uncorrectable/CRC
- [x] Docker Engine + compose plugin (official repo) — Docker 29.9.3, Compose v5.7.0; user in `docker` group
- [x] Intel media driver (`intel-media-va-driver-non-free`) — iHD 25.2.3; verified in a container: H.264 + HEVC + HEVC10 encode
- [x] Pass `/dev/dri/renderD128` to Jellyfin container; `/data/media` mounted read-only (**renderD128 = Intel i915**; renderD129 = nouveau/P4000 while it is still installed — device numbers may shift once the P4000 is removed; use `group_add: [render gid]`)
- [x] Shared `PUID/PGID`, `TZ=Atlantic/Reykjavik`, `.env.example` in repo (+ `RENDER_GID=992`)
- [x] Docker starts after `/data` is mounted (`system/docker-wait-for-data.conf` → `docker.service.d/`) — 2026-11-09, after a reboot left containers with an empty `/data`

### Phase 3 — Backups (before anything important exists)
Decided 2026-11-06: no app DBs in git (secrets) — git holds setup only. Script + units in `backup/`.
- [x] restic → offsite **Google Drive** (existing Google One 5 TB family plan; rclone remote `gdrive`, `drive.file` scope → only sees its own folder `homelab-backup-v2`; repo `<repo-id>`; own Google API client since 2026-11-12, old folder `homelab-backup` to be deleted by hand)
- [ ] restic → local `/backup` on the 1TB (once installed) — second repo, same script
- [x] Back up `/srv/appdata` + `/srv/games` + `.env`; **not** `/data`. Excludes Jellyfin cache/transcodes and logs. Jellyfin stopped during backup (consistent SQLite).
- [x] Nightly systemd timer (`homelab-backup.timer`, 04:00 ±15 min), runs as `homelab` + `CAP_DAC_READ_SEARCH`; retention 7d/4w/6m + prune; Sunday `restic check --read-data-subset=5%`
- [x] 2026-11-10: schedule changed to **twice a week** (Wed + Sun 04:00), retention keep-last 4 / 4w / 6m
- [x] Failure alert: `OnFailure=notify-failure@%n.service` → Discord
- [x] **Test a restore** — 2026-11-06: restored Jellyfin config from snapshot `<snapshot>`, SQLite `integrity_check` ok, admin user present
- [ ] RESTIC_PASSWORD stored off-server (password manager) — owner to confirm. Rebuild guide: `docs/disaster-recovery.md`
- [x] Jellyfin Trakt plugin installed 2026-11-13 (watched history off-site) — [ ] owner: link Trakt account under Dashboard → Plugins → Trakt

### Phase 4 — Media server
- [x] Jellyfin with Intel QuickSync — 12.4, libraries Movies (`/data/media/movies`) + Shows (`/data/media/tv`), all "save into media folders"/Nfo OFF (media mounted ro), QSV + HW encode + HEVC + tone mapping on, Known Proxies = caddy. (QSV; HEVC 10-bit decode, HDR tone mapping)
- [x] Verify hardware transcoding — 2026-11-06: 1080p HEVC10 test clip → 720p over the internet: full QSV pipeline (hevc_qsv decode → vpp_qsv → hevc_qsv encode), 270 fps / 9.8× realtime, ~1 core. Test clip in `/data/media/movies/Transcode Test (2026)` — delete before inviting friends.
- [x] Caddy + HTTPS; DDNS updater (`favonia/cloudflare-ddns`, scoped API token); forward 443 — router is a Huawei ONT: "IPv4 Port Mapping", WAN `<WAN interface>`, TCP/UDP 443 → .55. LE cert via TLS-ALPN (first try hit a transient LE 404 → `docker compose restart caddy` fixed it)
- [x] DNS records **DNS-only (grey cloud)** — Cloudflare proxy ToS disallows video streaming: `jellyfin.example.com`, `requests.example.com` (Seerr), `mc.example.com` (Minecraft, Phase 7). Apex left unused.
- [x] Jellyfin user accounts for friends — 2026-11-09: 4 friends (+ Seerr, request + auto-approve) and 2 family households (Jellyfin only). Movies + Shows, 2 streams, no downloads, lockout after 5 tries. Seerr "new Jellyfin sign-in" OFF → only imported users can log in English audio default: `stacks/jellyfin/default-audio.py` (ran `--all` 2026-11-09; run without flags after adding users).
- [x] Jellyfin plugins 2026-11-13: Intro Skipper, Jellyfin Enhanced (Seerr integration), Playback Reporting, TMDb Box Sets, Trakt. Seerr integration on (Jellyfin Enhanced → `http://seerr:5055`, links map to requests.example.com); "Seerr Recommendations" discover page on as a native Home tab (`#/recommendations`).
- [x] 2026-11-13: 2 more family users added (Jellyfin + Seerr, same limits as friends); **media downloading now enabled for all users**
- [x] CrowdSec v1.8.1 on Caddy's access log + Caddy bouncer (custom image `stacks/caddy/Dockerfile`, bouncer v0.14.1) + community blocklist; tailnet/LAN whitelisted. Replay of 3 days of logs: 10 scanner IPs, no false positives

### Phase 5 — Download automation
Stack: `stacks/downloads/` (ProtonVPN Plus, 2-yr plan bought 2026-11-07 → renews Nov 2028 at €83.88/yr — cancel/re-deal reminder).
- [x] Gluetun v3.41.3 (ProtonVPN WireGuard, NAT-PMP key, P2P servers NL/SE/DE) + qBittorrent 5.3.0 in its network namespace
- [x] Port rotation handled: `VPN_PORT_FORWARDING_UP_COMMAND` pushes new port instantly; `qbt-healthcheck.sh` re-syncs every 60s from
      `/gluetun/forwarded_port`; `deunhealth` restarts qbittorrent if its netns dies (gluetun restart). Tested 2026-11-07: recovered in ~3 min.
- [x] **Leak test** — qBittorrent public IP = VPN (Stockholm), bound to `tun0`; `--interface eth0` blocked; tun0 down → no internet; forwarded port reachable from outside
- [x] Admin UIs on 127.0.0.1 → `tailscale serve --bg --http=PORT http://127.0.0.1:PORT` (persistent; operator = homelab). URLs `http://homelab:<port>` or `http://homelab.your-tailnet.ts.net:<port>`: qBittorrent 8080, Prowlarr 9696, Radarr 7878, Sonarr 8989, Seerr 5055
- [x] qBittorrent: own Web UI login, ratio 2 / 7 days → stop, LSD off, queue 3/5/8 (2026-11-07)
- [x] Prowlarr → Radarr + Sonarr (Full Sync); FlareSolverr proxy (tag `flaresolverr` on 1337x, EZTV). Indexers: 1337x, TPB, YTS, EZTV, LimeTorrents, Knaben
      (LimeTorrents won't sync to Radarr: "No results in configured categories" — known quirk, ignored)
- [x] Radarr/Sonarr: Forms login, qBittorrent via host `gluetun:8080` (categories `radarr`/`sonarr`, remove completed), root folders `/data/media/{movies,tv}`, rename + hardlinks on
- [x] End-to-end test 2026-11-07: LOTR FotR via TPB → qBittorrent (VPN, ~43 MB/s) → manual import (title mismatch) → hardlink verified (same inode, 2 links, 5.5 GB used) → Jellyfin. Radarr/Sonarr Connect → Jellyfin (host `jellyfin`, needs `arr` network)
- [ ] Quality profiles via TRaSH (optional tuning)
- [x] Audio language (2026-11-09): custom formats in Radarr + Sonarr, all profiles — `Lang: Original` +100, `Lang: English` +100 (original+English dual audio preferred), `Lang: Unwanted` -10000 (neither English nor original; untagged allowed). Radarr profile language = Any (CFs decide). Upgrades off → existing files not re-grabbed
- [x] Friends' request cap (2026-11-10): Radarr CF `Size: over 25 GB` = -10000 in `HD-1080p`; owner routed to `HD-1080p (no size cap)` by a Seerr override rule
- [x] Seerr v3.5.1 (Jellyfin login; Radarr/Sonarr HD-1080p) — setup done, then `requests.example.com` enabled in Caddy (2026-11-07)
- [x] Discord request bot: doplarr_rs v4.6.0 → Seerr (`/request media <title>`), private bot `homelab`; users must link their Discord ID in Seerr (no fallback user). Tested 2026-11-07 with Dune.
- [x] Seerr → Discord webhook notifications (available / approved / declined / failed / issue reported, @mentions requester). Unreleased requests wait in Radarr (minimum availability: Released) and auto-download on release.
- [x] Bazarr v1.6.2 (http://homelab:6767), wired to Radarr/Sonarr — languages/providers set in UI
- [x] Cleanuparr 2.10.12 (http://homelab:11011): malware blocker + queue cleaner — added 2026-11-11 after fake VisionQuest .zip and .exe releases
- [x] Torrent cleanup: qBittorrent stops at ratio 2 / 7 days → Radarr/Sonarr "Remove Completed" deletes the torrent copy
- [x] Janitor bot (`stacks/downloads/janitor/`): daily, anything whose newest file is ≥ 365 days old (watched or not) → Discord prompt Delete / Keep 1 year / Keep forever. `docker exec janitor python /app/janitor.py --list`

### Phase 6 — Monitoring
- [x] Alerts → private Discord channel `#homelab-alerts` (webhook `DISCORD_ALERT_WEBHOOK`; chose Discord over ntfy — already on the phone). `backup/notify.sh` for scripts
- [x] Uptime Kuma 2.5.9 (http://homelab:3001, SQLite): 8 HTTP monitors (public Jellyfin/Seerr + internal apps + qBittorrent via gluetun), 60s/3 retries
- [x] Uptime Kuma maintenance window: cron `45 3 * * *`, 50 min (backup stops the apps ~04:00–04:20)
- [x] Scrutiny v0.9.5 (http://homelab:8082), threshold = SMART only. 4TB baseline 2026-11-08: Command_Timeout 0/3804/3805 (historic, 40k h), 0 realloc/pending/CRC — alert if it grows → replace SATA cable first
- [x] Homepage v2.7.0 dashboard (http://homelab:3000), config in `stacks/monitoring/homepage/`, Docker via read-only socket-proxy
- [x] `heartbeat` container → Healthchecks.io dead-man's switch (2026-11-10). [ ] owner: create the check + Discord integration, paste `HEALTHCHECK_PING_URL` into `.env`, `docker compose up -d heartbeat`
- [x] diun 4.33.1 — daily 18:00, watches repos for new version tags → Discord; update deliberately

### Phase 7 — Game servers
- [x] itzg/minecraft-server 2026.10.1 (Java 21): custom pack **Better MC 5 v31 + Create Aeronautics** (NeoForge 21.1.228, MC 1.21.1), 10 GB, whitelist (`MC_WHITELIST`/`MC_OPS` in .env) + online-mode. Pack built by `stacks/minecraft/pack/build_pack.py` → `/srv/games/packs/homelab-bmc5-aero.mrpack` (same file for players). Changes vs BMC5: NeoForge bump; Moonlight, Sodium 0.8, Xaero maps, OPAC (+ dependents) updated; ScalableLux, PackAnalytics and Sodium-0.6-only add-ons removed; Sable UDP disabled
- [x] Autopause when empty (10 min) — 2026-11-10
- [ ] Delete the unused Fabric 26.3 test server `/srv/games/minecraft` once happy
- [x] World in `/srv/games/minecraft-bmc5`, backed up nightly with save-off/save-all flush (server stays up)
- [x] Router: TCP 25565 → 192.168.1.50; DNS `mc.example.com` (cloudflare-ddns). Modpack page https://mc.example.com (Caddy). Verified reachable from the internet 2026-11-09
- [ ] Other game servers as needed (one compose file each)

### Phase 8 — Extras (optional)
- [x] Stream Deck (2026-11-12): `stacks/deck/` — `deck-api` (http://homelab:8765, tailnet + token) feeds a custom plugin on the
      Windows desktop: homelab health/CPU/RAM/disks/Jellyfin/downloads/requests/Minecraft/backup keys, hold-to-restart
      service keys, PC stats keys. Guide: `docs/stream-deck.md`. [ ] owner: install the plugin on the desktop + paste the token
- [x] Daily brief (2026-11-25): `stacks/brief/` — weather, Google Calendar + 10-day "coming up", Garmin (official Personal
      API), phone screen time (Life Dashboard Companion → `/ingest`), Seerr/Jellyfin/Sonarr "watch", Iceland + world news,
      major CVEs (KEV/NVD/EPSS + software watchlist), tech; summarised by Sonnet via `claude -p` (subscription, no API key),
      posted to Discord `#daily-brief` at 07:00. Guide: `docs/daily-brief.md`.
      [ ] owner: install `brief.timer`, `tailscale serve --https=8770`, Google OAuth (`brief google-auth`), Life Dashboard on the phone
      [x] training engine + workout logging page `/log` (spine-safe rotation, adapts to recovery + back feel, double progression)
      [ ] Sunday weekly review
- [ ] Spare old laptop as a 2nd node (Debian + Tailscale): AdGuard Home (DNS stays up when the main server is down),
      Uptime Kuma watching the main server from outside, second/offsite backup copy. Check battery isn't swollen.
      ⚠️ Laptop runs hot — check temps when idle on Debian first. Fallback: AdGuard on the main server + free external
      monitor (UptimeRobot / Healthchecks.io).
- [ ] Textarr (chat requests — sends messages to an LLM provider)
- [ ] Immich if photos ever become a thing (then revisit backups)

## Ongoing costs
- ProtonVPN (port forwarding): 2-year plan, €2.49/mo — renew by Nov 2028
- Domain: `example.com` prepaid 3 years (renew by Nov 2029)
- Offsite backup: Google Drive on the owner's existing Google One 5 TB family plan — €0 extra
