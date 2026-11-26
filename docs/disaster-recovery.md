# Disaster recovery — rebuild the homelab from scratch

Scenario: the server (or its SSD) is dead/stolen/burned. Goal: same services, same configs, same watched
history, on new hardware. Media in `/data` is **not** backed up — the *arr apps re-download it.

## What must survive off the server

| Thing | Where it lives | Without it |
|---|---|---|
| GitHub account | `github.com/elvaragust/MyHomelab` | rewrite all compose files by hand |
| Google account (Google One family plan) | Drive folder `homelab-backup-v2` (encrypted restic repo) | no app data |
| **`RESTIC_PASSWORD`** | **password manager** | **backups are unreadable — permanently** |

Nothing else is needed: Cloudflare token, Jellyfin users, Caddy certs etc. are all inside the backup (`.env` + `/srv/appdata`).

## 1. Base OS
- Debian 13 (minimal + SSH server). Create user **`homelab`** (must be UID 1000 — compose uses `PUID=1000`).
- SSH key login, disable password login (see `phase-1-base-os.md`).
- Tailscale: `curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up` — remove the dead `homelab`
  machine in the Tailscale admin console first so the name is free; disable key expiry for the new one.
- Mask sleep: `sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`

## 2. Tools
```bash
sudo -v
sudo apt install -y git restic rclone smartmontools
# Docker (official repo) + Intel QuickSync driver — same as PLAN.md Phase 2
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian trixie stable" | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
  intel-media-va-driver-non-free vainfo intel-gpu-tools
sudo usermod -aG docker homelab      # log out + in afterwards
```
(Needs `contrib non-free` in `/etc/apt/sources.list` for the Intel driver.)

## 3. Setup from GitHub
```bash
sudo mkdir -p /srv/homelab && sudo chown homelab: /srv/homelab
git clone https://github.com/elvaragust/MyHomelab /srv/homelab
```

## 4. Reconnect Google Drive
Over SSH with a tunnel so the Google login opens in your laptop's browser:
```bash
ssh -L 53682:localhost:53682 homelab
rclone config
#  n → name: gdrive → storage: drive → client_id/secret: paste (see below) → scope: drive.file
#  → service_account: Enter → advanced: n → web browser: y → open the link on the laptop,
#  pick the PERSONAL Google account → shared drive: n → y → q
rclone lsd gdrive:            # must show: homelab-backup-v2
```
**Use the owner's own Google API client** — `drive.file` only sees files created by the same Google Cloud
project, so rclone's default client ID (empty client_id) would NOT see the backups. Get the values from
https://console.cloud.google.com (personal Google account) → project `<gcp-project>` → APIs & Services →
Clients → the Desktop client: copy the Client ID and add a new Client secret if the old one isn't saved.
(Own client since 2026-11-12: rclone's shared default key kept hitting Google's rate limit.)

## 5. Restore the data
```bash
export RCLONE_CONFIG=$HOME/.config/rclone/rclone.conf
export RESTIC_REPOSITORY=rclone:gdrive:homelab-backup-v2
read -rsp "restic password: " RESTIC_PASSWORD && export RESTIC_PASSWORD; echo
restic snapshots                                  # pick one; "latest" is usually right
sudo -E restic restore latest --target /          # restores /srv/appdata, /srv/games, /srv/homelab/.env
ls /srv/appdata /srv/homelab/.env
```
Restoring as root (`sudo -E`) keeps the original file owners (Caddy certs are root-owned).

## 6. Fix hardware-specific values in `.env`
```bash
getent group render          # → update RENDER_GID in /srv/homelab/.env if it differs
ls -l /dev/dri/              # Intel = the renderD* whose driver is i915:
for d in /dev/dri/renderD*; do echo "$d $(basename $(readlink -f /sys/class/drm/$(basename $d)/device/driver))"; done
```
If the Intel node isn't `renderD128`, edit `stacks/jellyfin/compose.yaml`.

## 7. Start everything
```bash
cd /srv/homelab && docker compose up -d && docker compose ps
docker logs cloudflare-ddns | tail      # updates DNS to the current home IP automatically
```

## 8. Router (Huawei ONT, http://192.168.1.1)
- New NIC = new MAC → update the **DHCP reservation** so the server gets `192.168.1.50` again.
- Port forward **TCP/UDP 443 → 192.168.1.50** (and 25565 once Minecraft exists) — unchanged if the IP is the same.
- Test from a phone on mobile data: https://jellyfin.example.com

## 9. Re-enable backups
```bash
sudo ln -sf /srv/homelab/backup/homelab-backup.service /srv/homelab/backup/homelab-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now homelab-backup.timer
sudo systemctl start homelab-backup && journalctl -u homelab-backup -n 20
```
New snapshots go into the same repo, next to the old ones.

## 10. Media + storage
- New media disk → format + mount as `/data` (PLAN.md Phase 2), create the TRaSH folder layout.
- Radarr/Sonarr (restored from backup) still know every movie/show → "Search all missing" re-downloads them.

## Practice
Once a year (or after big changes): restore `latest` into a scratch folder and open the Jellyfin DB —
`restic restore latest --target /tmp/restore-test --include /srv/appdata/jellyfin/config`.
