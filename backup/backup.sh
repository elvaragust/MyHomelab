#!/usr/bin/env bash
# Twice-weekly (Wed + Sun) restic backup of app configs + game worlds → Google Drive (rclone remote "gdrive").
# Run by homelab-backup.service (as homelab + CAP_DAC_READ_SEARCH so root-owned files are readable).
# Manual run:  sudo systemctl start homelab-backup   |   logs: journalctl -u homelab-backup
set -euo pipefail

REPO_DIR=/srv/homelab

# Load RESTIC_* from .env literally (no shell eval → passwords with $ or quotes are safe)
while IFS='=' read -r key value; do
  case "$key" in RESTIC_REPOSITORY|RESTIC_PASSWORD) export "$key=$value" ;; esac
done < "$REPO_DIR/.env"
: "${RESTIC_PASSWORD:?RESTIC_PASSWORD empty in .env}"
export RCLONE_CONFIG=/home/homelab/.config/rclone/rclone.conf

# What to back up. NOT /data (media is disposable).
PATHS=(/srv/appdata /srv/games "$REPO_DIR/.env")

# Stop services with live SQLite DBs so the copy is consistent (seconds, at night).
# Only touch the ones that are actually running, and restart exactly those.
CANDIDATES=(jellyfin radarr sonarr prowlarr seerr qbittorrent bazarr cleanuparr)
mapfile -t STOP < <(docker ps --format '{{.Names}}' | grep -xF -f <(printf '%s\n' "${CANDIDATES[@]}") || true)
# Minecraft keeps running (players stay online); world saving is paused so the files don't change mid-copy.
MC=$(docker ps --format '{{.Names}}' | grep -x minecraft || true)
# Autopause: with 0 players the Java process is frozen (marker file .paused) — the world is already saved
# and can't change, and rcon would just hang, so skip save-off/save-on.
[ ! -e /srv/games/minecraft-bmc5/.paused ] || MC=
restart() {
  [ ${#STOP[@]} -eq 0 ] || docker start "${STOP[@]}" >/dev/null 2>&1 || true
  [ -z "$MC" ] || timeout 60 docker exec minecraft rcon-cli save-on >/dev/null 2>&1 || true
}
trap restart EXIT
[ ${#STOP[@]} -eq 0 ] || docker stop "${STOP[@]}" >/dev/null 2>&1 || true
if [ -n "$MC" ]; then
  timeout 60 docker exec minecraft rcon-cli save-off >/dev/null
  timeout 120 docker exec minecraft rcon-cli save-all flush >/dev/null
fi

restic backup "${PATHS[@]}" \
  --tag nightly \
  --exclude /srv/appdata/jellyfin/cache \
  --exclude '/srv/appdata/jellyfin/config/transcodes' \
  --exclude '/srv/appdata/jellyfin/config/metadata' \
  --exclude '/srv/appdata/jellyfin/config/data/trickplay' \
  --exclude '/srv/appdata/jellyfin/config/data/attachments' \
  --exclude '/srv/appdata/*/logs' \
  --exclude '/srv/appdata/*/MediaCover' \
  --exclude '/srv/appdata/*/Backups' \
  --exclude '/srv/appdata/gluetun/servers.json' \
  --exclude '/srv/games/*/.cache' \
  --exclude '/srv/games/*/libraries' \
  --exclude '/srv/games/*/versions' \
  --exclude '*.log'

restart; trap - EXIT

# Stream Deck "backup age" key (stacks/deck): mtime of this file = last successful backup.
mkdir -p /srv/appdata/deck && touch /srv/appdata/deck/backup-last-success || true

restic forget --tag nightly --keep-last 4 --keep-weekly 4 --keep-monthly 6 --prune
# Weekly integrity check on Sundays (reads 5% of the data)
if [ "$(date +%u)" = 7 ]; then restic check --read-data-subset=5%; fi
