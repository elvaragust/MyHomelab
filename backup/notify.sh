#!/usr/bin/env bash
# Send a message to the Discord alert channel. Usage: notify.sh "text"
# Used by notify-failure@.service (OnFailure= of systemd units) and anything else that needs to shout.
set -euo pipefail
WEBHOOK=$(grep -E '^DISCORD_ALERT_WEBHOOK=' /srv/homelab/.env | cut -d= -f2-)
[[ -n "$WEBHOOK" ]] || { echo "DISCORD_ALERT_WEBHOOK not set" >&2; exit 1; }
MSG=${1:-"(empty alert)"}
curl -fsS --max-time 15 -H 'Content-Type: application/json' \
  -d "$(jq -n --arg c "$MSG" '{username: "homelab", content: $c}')" "$WEBHOOK" >/dev/null
