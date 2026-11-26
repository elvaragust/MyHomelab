from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

STATE = Path(os.environ.get("BRIEF_STATE", "/state"))
RUNS = STATE / "runs"
TZ = ZoneInfo(os.environ.get("TZ", "Atlantic/Reykjavik"))
LAT = float(os.environ.get("BRIEF_LAT", "64.1466"))
LON = float(os.environ.get("BRIEF_LON", "-21.9426"))

USER_AGENT = "homelab-brief/1 (personal daily digest; python-httpx)"

SEERR_URL = os.environ.get("SEERR_URL", "http://seerr:5055")
JELLYFIN_URL = os.environ.get("JELLYFIN_URL", "http://jellyfin:8096")
RADARR_URL = os.environ.get("RADARR_URL", "http://radarr:7878")
SONARR_URL = os.environ.get("SONARR_URL", "http://sonarr:8989")

# Software running on the box / used daily — CVEs touching these are always "major" for us.
SOFTWARE_WATCHLIST = [
    s.strip().lower()
    for s in os.environ.get(
        "BRIEF_SOFTWARE",
        "jellyfin,caddy,docker,moby,containerd,tailscale,wireguard,radarr,sonarr,prowlarr,bazarr,qbittorrent,"
        "seerr,jellyseerr,minecraft,paper,debian,linux kernel,openssh,cloudflare,restic,rclone,sqlite,python,"
        "node.js,nodejs,android,chrome,chromium,firefox,windows,postgresql,redis,nginx,gluetun,protonvpn,"
        "uptime kuma,garmin,discord,home assistant,ffmpeg",
    ).split(",")
    if s.strip()
]


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now().date()


def yesterday() -> date:
    return today() - timedelta(days=1)


def run_dir(day: date | None = None) -> Path:
    d = RUNS / (day or today()).isoformat()
    d.mkdir(parents=True, exist_ok=True)
    return d
