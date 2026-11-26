#!/usr/bin/env python3
"""deck-api — small status/control API for the Stream Deck plugin on the owner's desktop.

Standard library only. A background thread collects everything every few seconds and the HTTP
handlers serve the cached snapshot, so a slow app never blocks a key refresh.

  GET  /healthz                       no auth, liveness
  GET  /plugin                        no auth, downloads the packed Stream Deck plugin (no secrets in it)
  GET  /v1/status                     Bearer token → full snapshot (see collect())
  POST /v1/actions/restart/<name>     Bearer token → restart one container from DECK_RESTARTABLE
  POST /v1/actions/jellyfin-scan      Bearer token → Jellyfin library refresh

A collector that fails is reported under "errors" in the snapshot (and logged) instead of being hidden.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("deck-api")

TOKEN = os.environ.get("DECK_API_TOKEN", "")
PORT = int(os.environ.get("PORT", "8765"))
INTERVAL = float(os.environ.get("COLLECT_INTERVAL", "5"))
RESTARTABLE = frozenset(n for n in os.environ.get("DECK_RESTARTABLE", "").replace(" ", "").split(",") if n)
RESTART_COOLDOWN = 60.0

DOCKER_RO = os.environ.get("DOCKER_RO_URL", "http://socket-proxy:2375")
DOCKER_RW = os.environ.get("DOCKER_RESTART_URL", "http://deck-socket-proxy:2375")
JELLYFIN_URL = os.environ.get("JELLYFIN_URL", "http://jellyfin:8096")
RADARR_URL = os.environ.get("RADARR_URL", "http://radarr:7878")
SONARR_URL = os.environ.get("SONARR_URL", "http://sonarr:8989")
SEERR_URL = os.environ.get("SEERR_URL", "http://seerr:5055")
MC_HOST = os.environ.get("MC_HOST", "minecraft")
MC_PORT = int(os.environ.get("MC_PORT", "25565"))
MC_PAUSED_MARKER = Path(os.environ.get("MC_PAUSED_MARKER", "/mc/.paused"))
DATA_PATH = os.environ.get("DATA_PATH", "/data")
BACKUP_STAMP = Path(os.environ.get("BACKUP_STAMP", "/state/backup-last-success"))
PLUGIN_DIR = Path(os.environ.get("PLUGIN_DIR", "/plugin"))

CONTAINER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")


# ---------------------------------------------------------------- helpers
def http_json(url: str, headers: dict[str, str] | None = None, *, method: str = "GET", timeout: float = 4.0) -> Any:
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    return json.loads(body) if body else None


def read_text(path: str | Path) -> str:
    return Path(path).read_text(encoding="ascii", errors="replace")


# ---------------------------------------------------------------- collectors
_cpu_prev: tuple[int, int] | None = None


def collect_host() -> dict[str, Any]:
    """CPU %, memory, load, uptime, CPU package temperature. /proc and /sys show host values in a container."""
    global _cpu_prev
    fields = [int(x) for x in read_text("/proc/stat").splitlines()[0].split()[1:]]
    idle, total = fields[3] + fields[4], sum(fields[:8])
    cpu = None
    if _cpu_prev and total > _cpu_prev[1]:
        cpu = round(100 * (1 - (idle - _cpu_prev[0]) / (total - _cpu_prev[1])), 1)
    _cpu_prev = (idle, total)

    mem = {}
    for line in read_text("/proc/meminfo").splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            mem[key] = int(rest.split()[0]) * 1024
    used = mem["MemTotal"] - mem["MemAvailable"]

    temp = None
    for hw in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if read_text(hw / "name").strip() == "coretemp":
                temp = round(int(read_text(hw / "temp1_input")) / 1000)
                break
        except OSError:
            continue

    return {
        "cpu_pct": cpu,
        "mem_pct": round(100 * used / mem["MemTotal"], 1),
        "mem_used_gb": round(used / 2**30, 1),
        "mem_total_gb": round(mem["MemTotal"] / 2**30, 1),
        "load1": float(read_text("/proc/loadavg").split()[0]),
        "uptime_s": int(float(read_text("/proc/uptime").split()[0])),
        "temp_c": temp,
    }


def _disk(path: str) -> dict[str, Any]:
    st = os.statvfs(path)
    total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    return {"pct": round(100 * (1 - free / total), 1), "free_gb": round(free / 2**30), "total_gb": round(total / 2**30)}


def collect_disks() -> dict[str, Any]:
    # "/" inside the container is overlayfs on the SSD → statvfs reports the SSD's numbers.
    return {"ssd": _disk("/"), "data": _disk(DATA_PATH)}


def collect_containers() -> dict[str, Any]:
    rows = http_json(f"{DOCKER_RO}/containers/json?all=1")
    items = {}
    for row in rows:
        name = row["Names"][0].lstrip("/")
        status = row.get("Status", "")
        health = "unhealthy" if "(unhealthy)" in status else "healthy" if "(healthy)" in status else None
        items[name] = {"state": row.get("State"), "health": health, "status": status}
    down = sorted(n for n, c in items.items() if c["state"] != "running")
    unhealthy = sorted(n for n, c in items.items() if c["health"] == "unhealthy")
    return {
        "total": len(items),
        "running": len(items) - len(down),
        "down": down,
        "unhealthy": unhealthy,
        "restartable": sorted(RESTARTABLE),
        "items": items,
    }


def _jellyfin_headers() -> dict[str, str]:
    return {"Authorization": f'MediaBrowser Token="{os.environ["JELLYFIN_API_KEY"]}"'}


def collect_jellyfin() -> dict[str, Any]:
    sessions = http_json(f"{JELLYFIN_URL}/Sessions?ActiveWithinSeconds=300", _jellyfin_headers())
    playing = [s for s in sessions if s.get("NowPlayingItem")]
    now = []
    for s in playing:
        item = s["NowPlayingItem"]
        title = item.get("SeriesName") or item.get("Name") or "?"
        now.append({"user": s.get("UserName"), "title": title, "paused": bool(s.get("PlayState", {}).get("IsPaused"))})
    transcodes = sum(1 for s in playing if s.get("TranscodingInfo") and not s["TranscodingInfo"].get("IsVideoDirect", True))
    return {"streams": len(playing), "transcodes": transcodes, "now": now}


def _arr_queue(base: str, key_env: str) -> tuple[int, int, int, int]:
    """(items in queue, items still downloading, total bytes, bytes left). Finished items wait in the
    queue until they are imported / seeded, so 'in queue' alone says little."""
    data = http_json(f"{base}/api/v3/queue?pageSize=500", {"X-Api-Key": os.environ[key_env]})
    records = data.get("records", [])
    busy = [r for r in records if int(r.get("sizeleft") or 0) > 0]
    size = sum(int(r.get("size") or 0) for r in busy)
    left = sum(int(r.get("sizeleft") or 0) for r in busy)
    return int(data.get("totalRecords", len(records))), len(busy), size, left


def collect_downloads() -> dict[str, Any]:
    m_queue, m_busy, m_size, m_left = _arr_queue(RADARR_URL, "RADARR_API_KEY")
    s_queue, s_busy, s_size, s_left = _arr_queue(SONARR_URL, "SONARR_API_KEY")
    size, left = m_size + s_size, m_left + s_left
    return {
        "downloading": m_busy + s_busy,
        "queued": m_queue + s_queue,
        "movies": m_busy,
        "episodes": s_busy,
        "pct": round(100 * (1 - left / size)) if size else None,
        "left_gb": round(left / 2**30, 1),
    }


def collect_requests() -> dict[str, Any]:
    data = http_json(f"{SEERR_URL}/api/v1/request/count", {"X-Api-Key": os.environ["SEERR_API_KEY"]})
    return {"pending": int(data.get("pending", 0)), "processing": int(data.get("processing", 0))}


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _read_varint(sock: socket.socket) -> int:
    value = 0
    for shift in range(0, 35, 7):
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError("minecraft closed the connection")
        value |= (chunk[0] & 0x7F) << shift
        if not chunk[0] & 0x80:
            return value
    raise ValueError("varint too long")


def _mc_ping() -> dict[str, Any]:
    """Minecraft Server List Ping (handshake → status request → JSON)."""
    host = MC_HOST.encode()
    handshake = b"\x00" + _varint(767) + _varint(len(host)) + host + struct.pack(">H", MC_PORT) + _varint(1)
    with socket.create_connection((MC_HOST, MC_PORT), timeout=3) as sock:
        sock.settimeout(3)
        sock.sendall(_varint(len(handshake)) + handshake + b"\x01\x00")
        _read_varint(sock)  # packet length
        _read_varint(sock)  # packet id
        remaining = _read_varint(sock)
        if remaining > 4_000_000:
            raise ValueError("status reply too large")
        buf = bytearray()
        while len(buf) < remaining:
            chunk = sock.recv(min(65536, remaining - len(buf)))
            if not chunk:
                raise ConnectionError("minecraft closed the connection")
            buf += chunk
    return json.loads(buf)


def collect_minecraft() -> dict[str, Any]:
    # A paused server wakes on ANY connection to 25565, so never ping while the marker file exists.
    if MC_PAUSED_MARKER.exists():
        return {"state": "paused", "players": 0, "max": None, "names": []}
    try:
        players = _mc_ping().get("players", {})
    except (OSError, ValueError) as exc:
        return {"state": "offline", "players": 0, "max": None, "names": [], "detail": str(exc)}
    names = [p.get("name") for p in players.get("sample", []) if p.get("name")]
    return {"state": "online", "players": int(players.get("online", 0)), "max": players.get("max"), "names": names}


def collect_backup() -> dict[str, Any]:
    """backup.sh touches the stamp file after every successful run."""
    try:
        ts = BACKUP_STAMP.stat().st_mtime
    except FileNotFoundError:
        return {"last_success": None, "age_h": None}
    return {"last_success": int(ts), "age_h": round((time.time() - ts) / 3600, 1)}


COLLECTORS: dict[str, Callable[[], dict[str, Any]]] = {
    "host": collect_host,
    "disks": collect_disks,
    "containers": collect_containers,
    "jellyfin": collect_jellyfin,
    "downloads": collect_downloads,
    "requests": collect_requests,
    "minecraft": collect_minecraft,
    "backup": collect_backup,
}

_snapshot: dict[str, Any] = {"ts": 0, "errors": {"startup": "first collection still running"}}
_snapshot_lock = threading.Lock()
_last_errors: dict[str, str] = {}


def problems(snap: dict[str, Any]) -> list[str]:
    """Short human-readable list the 'overview' key shows; empty = all good."""
    out = [f"{name}: no data" for name in snap.get("errors", {})]
    containers = snap.get("containers") or {}
    out += [f"{n} down" for n in containers.get("down", [])]
    out += [f"{n} unhealthy" for n in containers.get("unhealthy", [])]
    for label, disk in (snap.get("disks") or {}).items():
        if disk["pct"] >= 90:
            out.append(f"{label} disk {disk['pct']:.0f}%")
    temp = (snap.get("host") or {}).get("temp_c")
    if temp is not None and temp >= 85:
        out.append(f"CPU {temp}°C")
    age = (snap.get("backup") or {}).get("age_h")
    if age is not None and age > 24 * 5:  # runs Wed + Sun → longest normal gap is 4 days
        out.append(f"backup {age / 24:.0f}d old")
    return out


def collect() -> dict[str, Any]:
    snap: dict[str, Any] = {"ts": int(time.time()), "errors": {}}

    def run(name: str) -> tuple[str, dict[str, Any] | None, str | None]:
        try:
            return name, COLLECTORS[name](), None
        except Exception as exc:  # one broken source must not take the others down; it is reported below
            return name, None, f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=len(COLLECTORS)) as pool:
        for name, value, error in pool.map(run, COLLECTORS):
            if error is None:
                snap[name] = value
                if _last_errors.pop(name, None):
                    log.info("collector %s recovered", name)
            else:
                snap["errors"][name] = error
                if _last_errors.get(name) != error:  # log once per distinct error, not every 5 s
                    log.warning("collector %s failed: %s", name, error)
                    _last_errors[name] = error
    snap["problems"] = problems(snap)
    return snap


def collector_loop() -> None:
    global _snapshot
    while True:
        started = time.monotonic()
        try:
            snap = collect()
            with _snapshot_lock:
                _snapshot = snap
        except Exception:
            log.exception("collection cycle crashed")
        time.sleep(max(1.0, INTERVAL - (time.monotonic() - started)))


# ---------------------------------------------------------------- actions
_last_restart: dict[str, float] = {}
_restarting: set[str] = set()
_restart_lock = threading.Lock()


class ActionError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


def action_restart(name: str) -> dict[str, Any]:
    if not CONTAINER_NAME_RE.match(name) or name not in RESTARTABLE:
        raise ActionError(HTTPStatus.FORBIDDEN, f"'{name}' is not in DECK_RESTARTABLE")
    with _restart_lock:
        if name in _restarting:
            raise ActionError(HTTPStatus.TOO_MANY_REQUESTS, f"{name} is already restarting")
        wait = RESTART_COOLDOWN - (time.monotonic() - _last_restart.get(name, -RESTART_COOLDOWN))
        if wait > 0:
            raise ActionError(HTTPStatus.TOO_MANY_REQUESTS, f"restarted {name} moments ago, wait {wait:.0f}s")
        _restarting.add(name)
    log.info("restarting container %s", name)
    try:
        http_json(f"{DOCKER_RW}/containers/{name}/restart", method="POST", timeout=90)  # no ?t= → each container keeps its own stop timeout
    except urllib.error.HTTPError as exc:
        raise ActionError(HTTPStatus.BAD_GATEWAY, f"docker answered {exc.code} restarting {name}") from exc
    except OSError as exc:
        raise ActionError(HTTPStatus.BAD_GATEWAY, f"docker unreachable: {exc}") from exc
    else:
        with _restart_lock:
            _last_restart[name] = time.monotonic()  # the cooldown only counts restarts that happened
    finally:
        with _restart_lock:
            _restarting.discard(name)
    return {"ok": True, "restarted": name}


def action_jellyfin_scan() -> dict[str, Any]:
    try:
        http_json(f"{JELLYFIN_URL}/Library/Refresh", _jellyfin_headers(), method="POST", timeout=10)
    except urllib.error.HTTPError as exc:
        raise ActionError(HTTPStatus.BAD_GATEWAY, f"jellyfin answered {exc.code}") from exc
    except OSError as exc:
        raise ActionError(HTTPStatus.BAD_GATEWAY, f"jellyfin unreachable: {exc}") from exc
    log.info("jellyfin library scan started")
    return {"ok": True}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "deck-api"
    protocol_version = "HTTP/1.1"
    timeout = 15  # seconds a connection may sit idle before its thread is released

    def log_message(self, fmt: str, *args: Any) -> None:  # only actions and warnings are worth logging
        pass

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        supplied = self.headers.get("Authorization", "")
        if hmac.compare_digest(supplied.encode(), f"Bearer {TOKEN}".encode()):
            return True
        self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "missing or wrong bearer token"})
        return False

    def _drain_body(self) -> bool:
        """Actions take no body. Read a small one so keep-alive stays in sync; refuse anything else."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= 4096:
            self.close_connection = True
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "bad Content-Length"})
            return False
        if length:
            self.rfile.read(length)
        return True

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path == "/plugin":
            self._send_plugin()
        elif path == "/v1/status":
            if self._authorized():
                with _snapshot_lock:
                    snap = _snapshot
                self._send_json(HTTPStatus.OK, snap)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if not path.startswith("/v1/actions/"):
            self.close_connection = True
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        if not self._authorized():
            self.close_connection = True  # body (if any) was not read
            return
        if not self._drain_body():
            return
        action = path.removeprefix("/v1/actions/")
        try:
            if action.startswith("restart/"):
                result = action_restart(action.removeprefix("restart/"))
            elif action == "jellyfin-scan":
                result = action_jellyfin_scan()
            else:
                raise ActionError(HTTPStatus.NOT_FOUND, "unknown action")
        except ActionError as exc:
            log.warning("action %s refused/failed: %s", action, exc)
            self._send_json(exc.status, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, result)

    def _send_plugin(self) -> None:
        files = sorted(PLUGIN_DIR.glob("*.streamDeckPlugin"), key=lambda p: p.stat().st_mtime)
        if not files:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "plugin has not been built yet"})
            return
        data = files[-1].read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", f'attachment; filename="{files[-1].name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(TOKEN) < 24:
        raise SystemExit("DECK_API_TOKEN is missing or too short (need 24+ characters) — set it in .env")
    threading.Thread(target=collector_loop, name="collector", daemon=True).start()
    log.info("deck-api listening on :%d, restartable: %s", PORT, ", ".join(sorted(RESTARTABLE)) or "(none)")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
