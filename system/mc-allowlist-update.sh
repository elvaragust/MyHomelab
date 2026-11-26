#!/usr/bin/env bash
# Refreshes system/mc-allow-is.txt — every IPv4 network registered to Iceland, from RIPE (the registry).
# Runs as the normal user (no sudo). Afterwards load it: `sudo systemctl restart mc-blocklist`.
# Iceland's ranges change rarely; run this a few times a year, or when an Icelandic friend can't connect.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
curl -fsS -m 60 'https://stat.ripe.net/data/country-resource-list/data.json?resource=IS&v4_format=prefix' \
  | python3 -c '
import json, sys, ipaddress
v4 = json.load(sys.stdin)["data"]["resources"]["ipv4"]
for n in ipaddress.collapse_addresses(ipaddress.ip_network(x) for x in v4):
    print(n)' > "$tmp"
count=$(wc -l < "$tmp")
(( count >= 50 )) || { echo "only $count networks returned — keeping the old list" >&2; exit 1; }
{ echo "# Iceland IPv4 networks (RIPE country-resource-list), fetched $(date -u +%F) — $count networks"
  echo "# Regenerate with system/mc-allowlist-update.sh"
  cat "$tmp"; } > mc-allow-is.txt
echo "wrote mc-allow-is.txt: $count networks"
