"""Screen time + Health Connect backup, as received from the phone (server.py /ingest) into sqlite."""
from __future__ import annotations

from datetime import timedelta
from statistics import mean
from typing import Any

from .. import db
from ..config import today, yesterday


def collect() -> dict[str, Any]:
    y = yesterday()
    row = db.row_for("screen_time", y)
    hist = db.rows_between("screen_time", y - timedelta(days=7), y - timedelta(days=1))
    if not row and not hist:
        raise RuntimeError("no screen-time data yet — install Life Dashboard Companion and point it at /ingest")
    apps = db.loads(row["apps_json"]) if row else []
    apps = sorted(apps, key=lambda a: -a.get("minutes", 0))[:8]
    avg = round(mean(r["total_minutes"] for r in hist), 0) if hist else None

    # per-app 7-day averages for the top apps
    app_hist: dict[str, list[int]] = {}
    for r in hist:
        for a in db.loads(r["apps_json"]) or []:
            app_hist.setdefault(a["package"], []).append(a.get("minutes", 0))
    for a in apps:
        xs = app_hist.get(a["package"])
        a["avg_7d"] = round(mean(xs)) if xs else None

    hc = db.row_for("health_connect_daily", y)
    sleep = db.row_for("health_connect_sleep", today())
    return {
        "date": y.isoformat(),
        "total_minutes": row["total_minutes"] if row else None,
        "avg_7d_minutes": avg,
        "days_of_history": len(hist) + (1 if row else 0),
        "top_apps": apps,
        "phone_backup": {
            "steps": hc["steps"] if hc else None,
            "distance_km": round((hc["distance_m"] or 0) / 1000, 1) if hc else None,
            "sleep_h": round((sleep["duration_s"] or 0) / 3600, 1) if sleep else None,
        },
    }
