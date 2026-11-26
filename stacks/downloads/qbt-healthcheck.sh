#!/bin/sh
# qBittorrent healthcheck (runs inside the qbittorrent container, i.e. in gluetun's network namespace).
# 1) Keep qBittorrent's listen port equal to the port Gluetun got from ProtonVPN (port file written by gluetun).
# 2) Fail if there is no internet through the VPN → deunhealth restarts qbittorrent, which then re-joins
#    gluetun's (new) network namespace after a gluetun container restart.
PORT_FILE=/gluetun/forwarded_port
API=http://127.0.0.1:8080/api/v2/app

if [ -s "$PORT_FILE" ]; then
  want=$(tr -dc '0-9' < "$PORT_FILE")
  have=$(curl -s --max-time 5 "$API/preferences" | grep -o '"listen_port":[0-9]*' | cut -d: -f2)
  if [ -n "$want" ] && [ "$want" != "$have" ]; then
    curl -s --max-time 5 --data "json={\"listen_port\":$want,\"random_port\":false,\"upnp\":false}" "$API/setPreferences" >/dev/null
    echo "listen port $have -> $want"
  fi
fi

curl -sf --max-time 10 -o /dev/null https://1.1.1.1/cdn-cgi/trace || { echo "no internet via VPN"; exit 1; }
