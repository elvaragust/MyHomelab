"""Long-running HTTP server (stdlib) — phone webhook receiver + liveness.

  GET  /healthz    liveness
  POST /ingest     Life Dashboard Companion payloads (HMAC-SHA256 over the raw body in `X-Signature: sha256=<hex>`,
                   secret BRIEF_INGEST_SECRET). Sources: screen_time, health_connect.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import re
import urllib.parse
from pathlib import Path

from . import db
from .config import RUNS, env, now
from .util import parse_iso

log = logging.getLogger("brief.server")
MAX_BODY = 50 * 1024 * 1024
DATA_SOURCES = {"screen_time", "health_connect", "healthkit_ios"}
EDITION_RE = re.compile(r"^/editions/(\d{4}-\d{2}-\d{2})(/.*)?$")
IMG_RE = re.compile(r"^/img/([A-Za-z0-9_-]{1,40}\.jpg)$")


def _verify(body: bytes, header: str | None) -> bool:
    secret = env("BRIEF_INGEST_SECRET").strip().encode()
    if not secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(secret, body, hashlib.sha256).hexdigest()
    got = header[len("sha256=") :].strip().lower()
    return len(got) == len(want) and hmac.compare_digest(got, want)


MEDIA: dict[str, Any] = json.loads((Path(__file__).parent / "exercise_media.json").read_text())["exercises"]
EX_RE = re.compile(r"^/ex/([a-z_]{1,40})/([0-4])\.jpg$")
GIF_RE = re.compile(r"^/ex/([a-z_]{1,40})/anim\.gif$")
STATIC = Path(__file__).parent / "static"


def exercise_image(key: str, frame: str) -> Path | None:
    """Proxy + cache the hand-picked photos (exercise_media.json "images") under /state/exercise-img."""
    imgs = (MEDIA.get(key) or {}).get("images") or []
    n = int(frame)
    if n >= len(imgs):
        return None
    cache = RUNS.parent / "exercise-img"
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{key}_{n}.jpg"
    if not f.exists():
        from .util import client

        r = client().get(imgs[n]["url"], timeout=15)
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image"):
            return None
        import io

        from PIL import Image, ImageOps

        im = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")
        im.thumbnail((900, 900))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80, optimize=True, progressive=True)
        f.write_bytes(buf.getvalue())
    return f


def exercise_gif(key: str) -> Path | None:
    g = (MEDIA.get(key) or {}).get("gif")
    if not g:
        return None
    cache = RUNS.parent / "exercise-img"
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{key}_anim.gif"
    if not f.exists():
        from .util import client

        r = client().get(g["url"], timeout=20)
        if r.status_code != 200 or not r.content.startswith(b"GIF"):
            return None
        f.write_bytes(r.content)
    return f


def _garmin_today() -> dict[str, Any] | None:
    row = db.row_for("garmin_daily", date.today())
    if not row:
        return None
    m = db.loads(row["metrics_json"]) or {}
    return {"metrics": m, "activities_7d": m.get("activities_7d", [])}


def render_log(code: str | None, saved: str | None = None, error: str | None = None) -> str:
    from . import training
    from .paper import _env

    plan = training.plan_today(_garmin_today())
    code = code if code in training.SESSIONS or code == "CORE" else plan["session"]["code"]
    if code == "CORE":
        s = {"code": "CORE", "name": "Core + walk", "focus": "McGill big 3 + an easy walk", "minutes": 15, "conditioning": "30–45 min walk, zone 2"}
        exercises = []
    else:
        sp = training.session_plan(code, plan["readiness"]["level"])
        s = {k: sp[k] for k in ("code", "name", "focus", "minutes", "conditioning")}
        exercises = [{**e, "media": MEDIA.get(e["key"]), "prefill_reps": e.get("reps") or ""} for e in sp["exercises"]]
    core = [{**c, "media": MEDIA.get(c["key"]), "prefill_reps": c.get("reps") or ""} for c in plan["core"]]
    return _env.get_template("log.html.j2").render(
        s=s, exercises=exercises, total_sets=sum(e["sets"] for e in exercises), core=core, plan=plan, suggested=plan["session"]["code"],
        sessions=[(c, training.SESSIONS[c].name) for c in training.ROTATION], date=date.today().isoformat(),
        date_long=date.today().strftime("%A %-d %B"), saved=saved, error=error,
    )


SET_FIELD = re.compile(r"^d_([a-z_]{1,40})_(\d{1,2})$")


def save_log(form: dict[str, list[str]]) -> tuple[str, int]:
    from . import training

    code = (form.get("session") or [""])[0]
    if code not in training.SESSIONS and code != "CORE":
        raise ValueError("unknown session")
    day = (form.get("date") or [date.today().isoformat()])[0]
    date.fromisoformat(day)

    def num(k: str) -> float | None:
        v = (form.get(k) or [""])[0].strip().replace(",", ".")
        if not v:
            return None
        try:
            return float(v)
        except ValueError as e:
            raise ValueError(f"not a number: {v!r}") from e

    sets = []
    for field_name, vals in form.items():  # every ticked set of any library exercise (swaps included)
        m = SET_FIELD.match(field_name)
        if not m or (vals or [""])[0] != "1" or m.group(1) not in training.LIB:
            continue
        key, n = m.group(1), m.group(2)
        reps = num(f"r_{key}_{n}")
        if reps is None:
            continue
        w = num(f"w_{key}_{n}")
        if w is not None and training.LIB[key].kind == "assist":
            w = -abs(w)  # stored negative so "heavier" means less assistance
        sets.append({"exercise": key, "set_no": int(n), "weight": w, "reps": reps, "done": True})
    for field_name, vals in form.items():  # exercise ratings (first time, or changed)
        if field_name.startswith("rate_") and field_name[5:] in training.LIB and (vals or [""])[0].isdigit():
            training.set_rating(field_name[5:], int(vals[0]))
    back = num("back")
    energy = num("energy")
    if back is None:
        raise ValueError("Pick how the back felt (1–5) — it decides tomorrow's dose.")
    if code in training.SESSIONS and not sets:
        raise ValueError("No sets ticked — tap ✓ on each set you did, then save.")
    training.save_workout(day, code, int(back), int(energy) if energy else None, (form.get("notes") or [""])[0], sets)
    return code, len(sets)


def _token_ok(token: str | None) -> bool:
    """Alternative to HMAC: the app's custom header `X-Brief-Token: <BRIEF_INGEST_SECRET>` (tailnet-only, HTTPS)."""
    secret = env("BRIEF_INGEST_SECRET").strip()
    return bool(secret and token) and hmac.compare_digest(token.strip().encode(), secret.encode())


def ingest(payload: dict[str, Any]) -> dict[str, Any]:
    src = payload.get("source")
    seq = int(payload.get("sequence") or 0)
    received = now().isoformat()
    n = 0
    if src == "screen_time":
        for day in payload.get("screen_time", []):
            prev = db.row_for("screen_time", date.fromisoformat(day["date"]))
            if prev and (prev["sequence"] or 0) > seq:
                continue
            apps = [
                {"package": a.get("package"), "name": a.get("name"), "minutes": int(a.get("minutes") or 0)}
                for a in day.get("apps", [])
            ]
            db.upsert(
                "screen_time",
                {"date": day["date"], "total_minutes": int(day.get("total_screen_time_minutes") or 0), "apps_json": json.dumps(apps), "sequence": seq, "received_at": received},
            )
            n += 1
    elif src in ("health_connect", "healthkit_ios"):
        for d in payload.get("daily_totals", []):
            db.upsert(
                "health_connect_daily",
                {"date": d["date"], "steps": d.get("steps"), "distance_m": d.get("distance_meters"), "calories": d.get("calories") or d.get("total_calories"), "received_at": received},
            )
            n += 1
        for s in payload.get("sleep", []) or payload.get("sleep_sessions", []):
            end = parse_iso(s.get("session_end_time") or s.get("end_time"))
            if not end:
                continue
            db.upsert(
                "health_connect_sleep",
                {"date": end.date().isoformat(), "duration_s": int(s.get("duration_seconds") or 0), "stages_json": json.dumps(s.get("stages", [])), "received_at": received},
            )
            n += 1
    else:
        raise ValueError(f"unknown source {src!r}")
    with db.db() as con:
        con.execute("INSERT INTO ingest_log (received_at, source, sequence, bytes) VALUES (?, ?, ?, ?)", (received, src, seq, len(json.dumps(payload))))
    return {"ok": True, "source": src, "rows": n, "keys": sorted(k for k, v in payload.items() if isinstance(v, list) and v)}


class Handler(BaseHTTPRequestHandler):
    server_version = "brief/1"

    def _send(self, status: HTTPStatus, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, ctype: str) -> None:
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=300" if ctype.startswith("image") else "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, to: str) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._send(HTTPStatus.OK, {"ok": True})
            return
        if path == "/ingest":
            self._send(HTTPStatus.OK, {"ok": True, "hint": "POST Life Dashboard payloads here, signed with X-Signature: sha256=<hmac>"})
            return
        g = GIF_RE.match(path)
        if g:
            try:
                f = exercise_gif(g.group(1))
            except Exception as e:  # noqa: BLE001
                log.warning("exercise gif %s: %s", path, e)
                f = None
            if f:
                self._send_file(f, "image/gif")
            else:
                self._send(HTTPStatus.NOT_FOUND, {"error": "no gif"})
            return
        m = EX_RE.match(path)
        if m:
            try:
                f = exercise_image(m.group(1), m.group(2))
            except Exception as e:  # noqa: BLE001
                log.warning("exercise image %s: %s", path, e)
                f = None
            if f:
                self._send_file(f, "image/jpeg")
            else:
                self._send(HTTPStatus.NOT_FOUND, {"error": "no image"})
            return
        if path in ("/manifest.webmanifest", "/icon-192.png", "/icon-512.png"):
            ctype = "application/manifest+json" if path.endswith("webmanifest") else "image/png"
            self._send_file(STATIC / path.lstrip("/"), ctype)
            return
        if path == "/log":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            self._html(render_log(q.get("session", [None])[0], saved=q.get("saved", [None])[0]))
            return
        editions = sorted((p.name for p in RUNS.iterdir() if (p / "index.html").exists()), reverse=True) if RUNS.exists() else []
        if path in ("/", "/latest", "/latest/"):
            if not editions:
                self._send(HTTPStatus.NOT_FOUND, {"error": "no edition yet"})
                return
            self._redirect(f"/editions/{editions[0]}/")
            return
        if path == "/archive":
            items = "".join(
                f'<li><a href="/editions/{e}/">{date.fromisoformat(e).strftime("%A %-d %B %Y")}</a></li>' for e in editions
            )
            body = (
                "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                "<title>Archive</title><style>body{font-family:Georgia,serif;max-width:640px;margin:40px auto;padding:0 16px;"
                "background:#f3eee3;color:#1b1917}h1{font-family:'Playfair Display',Georgia,serif}li{padding:4px 0}"
                "@media(prefers-color-scheme:dark){body{background:#17150f;color:#e8e0cf}}</style>"
                f"<h1>Archive</h1><ul>{items or '<li>No editions yet.</li>'}</ul>"
            ).encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        m = EDITION_RE.match(path)
        if m:
            day, rest = m.group(1), m.group(2) or ""
            if day not in editions:
                self._send(HTTPStatus.NOT_FOUND, {"error": "no such edition"})
                return
            if rest in ("", "/"):
                if not path.endswith("/"):
                    self._redirect(path + "/")
                    return
                self._send_file(RUNS / day / "index.html", "text/html; charset=utf-8")
                return
            im = IMG_RE.match(rest)
            if im and (RUNS / day / "img" / im.group(1)).exists():
                self._send_file(RUNS / day / "img" / im.group(1), "image/jpeg")
                return
        self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _html(self, page: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = page.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/log/swap":
            length = int(self.headers.get("Content-Length") or 0)
            form = urllib.parse.parse_qs(self.rfile.read(min(length, 10_000)).decode("utf-8", "replace"))
            from . import training

            code = (form.get("session") or [""])[0]
            try:
                training.set_choice(code, (form.get("slot") or [""])[0], (form.get("key") or [""])[0])
            except (KeyError, StopIteration, ValueError) as e:
                self._html(render_log(code, error=f"Swap failed: {e}"), HTTPStatus.BAD_REQUEST)
                return
            self._redirect(f"/log?session={code}#slot-{(form.get('slot') or [''])[0]}")
            return
        if self.path == "/log":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 200_000:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "bad length"})
                return
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            try:
                code, n = save_log(form)
            except ValueError as e:
                self._html(render_log(form.get("session", [None])[0], error=str(e)), HTTPStatus.BAD_REQUEST)
                return
            self._redirect(f"/log?session={code}&saved={urllib.parse.quote(f'{n} sets logged')}")
            return
        if self.path != "/ingest":
            self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "bad length"})
            return
        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
        except ValueError:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "not json"})
            return
        src = payload.get("source") if isinstance(payload, dict) else None
        if src not in DATA_SOURCES:
            # The app's "Send Test Ping" (and anything else that carries no data) is answered without a signature;
            # nothing is stored, so this is safe. Real data payloads below must be signed.
            log.info("ingest: ping from %s (source=%r, keys=%s)", self.client_address[0], src, sorted(payload)[:8] if isinstance(payload, dict) else type(payload).__name__)
            self._send(HTTPStatus.OK, {"ok": True, "ping": True, "signed": _verify(body, self.headers.get("X-Signature"))})
            return
        if not (_verify(body, self.headers.get("X-Signature")) or _token_ok(self.headers.get("X-Brief-Token"))):
            sig = self.headers.get("X-Signature")
            log.warning("ingest: bad signature from %s (source=%s, X-Signature=%s, header names=%s)", self.client_address[0], src,
                        "missing" if not sig else f"present, len {len(sig)}", sorted(self.headers.keys()))
            self._send(HTTPStatus.UNAUTHORIZED, {"error": "bad signature — set the signing secret in the app to BRIEF_INGEST_SECRET"})
            return
        try:
            result = ingest(payload)
        except (ValueError, KeyError, TypeError) as e:
            log.warning("ingest: rejected payload: %s", e)
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(e)[:200]})
            return
        log.info("ingest: %s", result)
        self._send(HTTPStatus.OK, result)

    def log_message(self, fmt: str, *args: Any) -> None:  # quieter than the default
        line = fmt % args
        if "/healthz" not in line and "/img/" not in line:
            log.info("%s %s", self.client_address[0], line)


def serve(port: int = 8770) -> None:
    db.db().__enter__  # noqa: B018 — touch to create schema early
    with db.db():
        pass
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log.info("listening on :%d", port)
    srv.serve_forever()
