"""CLI: collect | deliver | serve | google-auth | garmin-test | ingest-test."""
from __future__ import annotations

import argparse
import json
import logging
import secrets
import sys
import urllib.parse
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import collectors, db
from .config import env, now, run_dir, today

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("brief")


def cmd_collect(args: argparse.Namespace) -> int:
    only = args.only.split(",") if args.only else None
    sections, errors, timings = collectors.run_all(only)
    if not only or "training" in only:
        from . import training

        try:
            sections["training"] = training.collect(sections.get("garmin"))
        except Exception as e:  # noqa: BLE001
            errors["training"] = f"{type(e).__name__}: {e}"[:300]
    t = today()
    out = {
        "generated_at": now().isoformat(timespec="seconds"),
        "date": t.isoformat(),
        "weekday": t.strftime("%A"),
        "yesterday": (t.fromordinal(t.toordinal() - 1)).isoformat(),
        "sections": sections,
        "errors": errors,
        "timings": timings,
    }
    text = json.dumps(out, ensure_ascii=False, indent=None if not args.pretty else 1, default=str)
    if args.stdout:
        print(text)
    else:
        p = run_dir(t) / "input.json"
        p.write_text(text)
        print(f"{p}  ({len(text) // 1024} KB; errors: {', '.join(errors) or 'none'})")
    return 1 if errors and args.strict else 0


def cmd_deliver(args: argparse.Namespace) -> int:
    from .deliver import deliver

    day = date.fromisoformat(args.date) if args.date else today()
    embeds = deliver(day, dry_run=args.dry_run)
    if args.dry_run:
        for e in embeds:
            print(f"\n=== {e.get('title')} ({len(e.get('description', ''))} chars)\n{e.get('description', '')}")
    else:
        print(f"sent {len(embeds)} embeds for {day}")
    return 0


def cmd_serve(_: argparse.Namespace) -> int:
    from .server import serve

    serve()
    return 0


def cmd_google_auth(args: argparse.Namespace) -> int:
    from .collectors.calendar_google import SCOPES, exchange_code

    cid = env("GOOGLE_CLIENT_ID")
    if not cid or not env("GOOGLE_CLIENT_SECRET"):
        print("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first (docs/daily-brief.md).", file=sys.stderr)
        return 2
    port = args.port
    redirect = f"http://localhost:{port}/"
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
        {"client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state}
    )
    print(
        "\n1. On your laptop open an SSH tunnel so Google's redirect reaches this container:\n"
        f"     ssh -L {port}:127.0.0.1:{port} homelab\n"
        "2. Then open this URL in the laptop's browser and approve:\n\n" + url + "\n\nWaiting for Google…"
    )
    got: dict[str, str] = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] != state or "code" not in q:
                self.send_response(HTTPStatus.BAD_REQUEST)
                self.end_headers()
                self.wfile.write(b"missing code / bad state")
                return
            got["code"] = q["code"][0]
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Done - you can close this tab and go back to the terminal.")

        def log_message(self, *a: object) -> None:
            pass

    srv = HTTPServer(("0.0.0.0", port), H)
    srv.timeout = 600
    while "code" not in got:
        srv.handle_request()
    exchange_code(got["code"], redirect)
    print("Token saved to /state/google-token.json. Test: python -m brief collect --only calendar --stdout --pretty")
    return 0


def cmd_garmin_test(_: argparse.Namespace) -> int:
    from .collectors import garmin

    out = garmin.collect()
    print(json.dumps(out, indent=1, default=str))
    raw = db.row_for("garmin_daily", today())
    if raw:
        print("\n--- raw keys per call:")
        for k, v in (db.loads(raw["raw_json"]) or {}).items():
            print(f"{k}: {type(v).__name__} {list(v)[:12] if isinstance(v, dict) else (len(v) if isinstance(v, list) else v)}")
    return 0


def cmd_ingest_test(args: argparse.Namespace) -> int:
    from .server import ingest

    payload = json.load(open(args.file)) if args.file else json.load(sys.stdin)
    print(ingest(payload))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="brief")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="run collectors → /state/runs/<date>/input.json")
    c.add_argument("--only", help="comma-separated collector names: " + ",".join(collectors.REGISTRY))
    c.add_argument("--stdout", action="store_true")
    c.add_argument("--pretty", action="store_true")
    c.add_argument("--strict", action="store_true", help="exit 1 if any collector failed")
    c.set_defaults(fn=cmd_collect)
    d = sub.add_parser("deliver", help="render + post to Discord")
    d.add_argument("--date")
    d.add_argument("--dry-run", action="store_true", help="print embeds instead of posting")
    d.set_defaults(fn=cmd_deliver)
    sub.add_parser("serve", help="HTTP server (ingest + healthz)").set_defaults(fn=cmd_serve)
    g = sub.add_parser("google-auth", help="one-time Google OAuth")
    g.add_argument("--port", type=int, default=8089)
    g.set_defaults(fn=cmd_google_auth)
    sub.add_parser("garmin-test", help="fetch Garmin once and print raw shapes").set_defaults(fn=cmd_garmin_test)
    i = sub.add_parser("ingest-test", help="feed a payload file through the ingest handler")
    i.add_argument("file", nargs="?")
    i.set_defaults(fn=cmd_ingest_test)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
