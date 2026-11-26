#!/usr/bin/env bash
# Only Icelandic addresses may reach the Minecraft port. Each connection to 25565 — even a server-list
# ping from a scanner bot — wakes the autopaused server for 2 minutes, and bots worldwide ping it all day.
# Docker-published ports bypass ufw/INPUT, so the rules go into Docker's DOCKER-USER chain:
#   DOCKER-USER: tcp dport 25565 → MC-ALLOW;  MC-ALLOW: allowed networks RETURN, everything else DROP.
# Installed as mc-blocklist.service (runs after Docker starts; safe to run again).
#   friend abroad:   add their IP/network to EXTRA_ALLOW, then `sudo systemctl restart mc-blocklist`
#   refresh Iceland: system/mc-allowlist-update.sh (no sudo), then `sudo systemctl restart mc-blocklist`
#   see hits:        sudo iptables -nvL MC-ALLOW
#   turn off:        sudo iptables -D DOCKER-USER -p tcp --dport 25565 -j MC-ALLOW
set -euo pipefail

PORT=25565
LIST="$(dirname "$(readlink -f "$0")")/mc-allow-is.txt"

# LAN, Docker networks, Tailscale — never blocked.
ALWAYS=(192.168.0.0/16 172.16.0.0/12 10.0.0.0/8 100.64.0.0/10)

# Non-Icelandic addresses that should still get in (e.g. a friend travelling): "IP-or-network  # who, when"
EXTRA_ALLOW=(
)

# Networks to drop even though they are Icelandic (a scanner hosted in Iceland).
BLOCKED=(
)

mapfile -t ICELAND < <(grep -oE '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+' "$LIST")
if (( ${#ICELAND[@]} < 50 )); then
  echo "mc-blocklist: $LIST has only ${#ICELAND[@]} networks — refusing to apply (would lock players out)" >&2
  exit 1
fi

iptables -N MC-ALLOW 2>/dev/null || true
iptables -F MC-ALLOW
for net in "${BLOCKED[@]}";     do iptables -A MC-ALLOW -s "$net" -j DROP;   done
for net in "${ALWAYS[@]}" "${EXTRA_ALLOW[@]}" "${ICELAND[@]}"; do
  iptables -A MC-ALLOW -s "$net" -j RETURN
done
iptables -A MC-ALLOW -j DROP

iptables -C DOCKER-USER -p tcp --dport "$PORT" -j MC-ALLOW 2>/dev/null \
  || iptables -I DOCKER-USER -p tcp --dport "$PORT" -j MC-ALLOW

# Remove the per-network rules from the first version of this script (now covered by the allowlist).
for net in 176.65.149.0/24 45.153.34.0/24; do
  while iptables -D DOCKER-USER -s "$net" -p tcp --dport "$PORT" -j DROP 2>/dev/null; do :; done
done

echo "mc-blocklist: port $PORT open to ${#ICELAND[@]} Icelandic networks + ${#EXTRA_ALLOW[@]} extra"
