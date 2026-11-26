"""Google Calendar + Tasks (read-only) via plain REST. Token: /state/google-token.json written by
`python -m brief google-auth` (one-time). Produces today's/tomorrow's events and a 10-day "coming up"
list (birthdays, holidays, events, tasks)."""
from __future__ import annotations

import json
import time
from urllib.parse import quote
from datetime import date, datetime, timedelta
from typing import Any

from ..config import STATE, TZ, env, now, today
from ..util import client, parse_iso

TOKEN_FILE = STATE / "google-token.json"
SCOPES = "https://www.googleapis.com/auth/calendar.readonly https://www.googleapis.com/auth/tasks.readonly"
LOOKAHEAD_DAYS = 10


# ---------------------------------------------------------------- auth
def _load_token() -> dict[str, Any]:
    if not TOKEN_FILE.exists():
        raise RuntimeError("Google not authorized yet → docker compose exec brief python -m brief google-auth")
    return json.loads(TOKEN_FILE.read_text())


def access_token() -> str:
    tok = _load_token()
    if tok.get("expires_at", 0) - 120 > time.time() and tok.get("access_token"):
        return tok["access_token"]
    r = client().post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": tok["client_id"],
            "client_secret": tok["client_secret"],
            "refresh_token": tok["refresh_token"],
            "grant_type": "refresh_token",
        },
    )
    if r.status_code != 200:
        raise RuntimeError(f"Google token refresh failed ({r.status_code}): {r.text[:200]} — re-run google-auth")
    data = r.json()
    tok["access_token"] = data["access_token"]
    tok["expires_at"] = time.time() + int(data.get("expires_in", 3600))
    TOKEN_FILE.write_text(json.dumps(tok))
    return tok["access_token"]


def _api(url: str, params: dict | None = None) -> Any:
    r = client().get(url, params=params, headers={"Authorization": f"Bearer {access_token()}"})
    if r.status_code != 200:
        raise RuntimeError(f"Google API {url.split('/v')[0].rsplit('/', 1)[-1]} → {r.status_code}: {r.text[:200]}")
    return r.json()


def exchange_code(code: str, redirect_uri: str) -> None:
    r = client().post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": env("GOOGLE_CLIENT_ID"),
            "client_secret": env("GOOGLE_CLIENT_SECRET"),
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    r.raise_for_status()
    data = r.json()
    if "refresh_token" not in data:
        raise RuntimeError("Google returned no refresh_token — revoke the app at myaccount.google.com/permissions and retry")
    TOKEN_FILE.write_text(
        json.dumps(
            {
                "client_id": env("GOOGLE_CLIENT_ID"),
                "client_secret": env("GOOGLE_CLIENT_SECRET"),
                "refresh_token": data["refresh_token"],
                "access_token": data["access_token"],
                "expires_at": time.time() + int(data.get("expires_in", 3600)),
                "scopes": data.get("scope", SCOPES),
            }
        )
    )
    TOKEN_FILE.chmod(0o600)


# ---------------------------------------------------------------- events
def _event_kind(ev: dict[str, Any], cal: dict[str, Any]) -> str:
    cid = cal.get("id", "")
    summary = (cal.get("summary") or "").lower()
    if ev.get("eventType") == "birthday" or "contacts@group.v.calendar.google.com" in cid:
        return "birthday"
    if "holiday" in cid or "holiday" in summary or "frídagar" in summary:
        return "holiday"
    return "event"


def _norm(ev: dict[str, Any], cal: dict[str, Any]) -> dict[str, Any]:
    start, end = ev.get("start", {}), ev.get("end", {})
    all_day = "date" in start
    if all_day:
        s_date = date.fromisoformat(start["date"])
        e_date = date.fromisoformat(end["date"]) - timedelta(days=1)
        s_dt = e_dt = None
    else:
        s_dt, e_dt = parse_iso(start.get("dateTime")), parse_iso(end.get("dateTime"))
        s_date = (s_dt or now()).date()
        e_date = (e_dt or s_dt or now()).date()
    return {
        "title": ev.get("summary") or "(untitled)",
        "calendar": cal.get("summary") or cal.get("id"),
        "kind": _event_kind(ev, cal),
        "all_day": all_day,
        "date": s_date.isoformat(),
        "end_date": e_date.isoformat(),
        "start": s_dt.strftime("%H:%M") if s_dt else None,
        "end": e_dt.strftime("%H:%M") if e_dt else None,
        "location": ev.get("location"),
        "status": "declined" if any(a.get("self") and a.get("responseStatus") == "declined" for a in ev.get("attendees", [])) else "ok",
    }


def _tasks(today_: date, horizon: date) -> tuple[list[dict], list[dict]]:
    overdue, due_soon = [], []
    lists = _api("https://tasks.googleapis.com/tasks/v1/users/@me/lists", {"maxResults": 50}).get("items", [])
    for tl in lists:
        items = _api(
            f"https://tasks.googleapis.com/tasks/v1/lists/{quote(tl['id'], safe='')}/tasks",
            {"showCompleted": "false", "showHidden": "false", "maxResults": 100, "dueMax": f"{horizon.isoformat()}T23:59:59Z"},
        ).get("items", [])
        for t in items:
            if not t.get("due"):
                continue
            due = date.fromisoformat(t["due"][:10])
            row = {"title": t.get("title") or "(untitled)", "list": tl.get("title"), "date": due.isoformat(), "days": (due - today_).days, "kind": "task"}
            (overdue if due < today_ else due_soon).append(row)
    return overdue, due_soon


def collect() -> dict[str, Any]:
    t = today()
    horizon = t + timedelta(days=LOOKAHEAD_DAYS)
    t_min = datetime.combine(t, datetime.min.time(), tzinfo=TZ)
    t_max = datetime.combine(horizon + timedelta(days=1), datetime.min.time(), tzinfo=TZ)

    cals = _api("https://www.googleapis.com/calendar/v3/users/me/calendarList", {"minAccessRole": "reader"}).get("items", [])
    events: list[dict[str, Any]] = []
    for cal in cals:
        if cal.get("selected") is False:
            continue
        page = None
        while True:
            res = _api(
                f"https://www.googleapis.com/calendar/v3/calendars/{quote(cal['id'], safe='')}/events",
                {
                    "timeMin": t_min.isoformat(),
                    "timeMax": t_max.isoformat(),
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "maxResults": 250,
                    **({"pageToken": page} if page else {}),
                },
            )
            events.extend(_norm(ev, cal) for ev in res.get("items", []) if ev.get("status") != "cancelled")
            page = res.get("nextPageToken")
            if not page:
                break

    events = [e for e in events if e["status"] != "declined"]
    events.sort(key=lambda e: (e["date"], e["start"] or "00:00"))

    def on(day: date) -> list[dict]:
        return [e for e in events if e["date"] <= day.isoformat() <= e["end_date"]]

    overdue, due_soon = [], []
    try:
        overdue, due_soon = _tasks(t, horizon)
    except RuntimeError as e:  # Tasks is optional — surface but don't lose the calendar
        due_soon = [{"title": f"(tasks unavailable: {e})", "kind": "task", "date": t.isoformat(), "days": 0}]

    seen: set[tuple] = set()
    upcoming: list[dict] = []
    for e in events:
        if e["date"] <= t.isoformat():
            continue
        key = (e["title"], e["date"])
        if key in seen:
            continue
        seen.add(key)
        upcoming.append({**e, "days": (date.fromisoformat(e["date"]) - t).days})
    upcoming.extend(x for x in due_soon if x["days"] > 0)
    upcoming.sort(key=lambda e: (e["date"], e.get("start") or ""))

    return {
        "calendars": [c.get("summary") for c in cals if c.get("selected") is not False],
        "today": on(t),
        "tomorrow": on(t + timedelta(days=1)),
        "today_kinds": sorted({e["kind"] for e in on(t)}),
        "tasks_today": [x for x in due_soon if x["days"] == 0],
        "tasks_overdue": overdue,
        "upcoming": upcoming,
        "lookahead_days": LOOKAHEAD_DAYS,
    }
