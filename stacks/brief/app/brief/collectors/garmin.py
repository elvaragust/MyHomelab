"""Garmin Connect — official Personal API (bearer token from GARMIN_PERSONAL_API_KEY, cached in /state).
Raw responses are stored in sqlite (garmin_daily.raw_json) so the extraction below can be refined
against real data; extraction uses tolerant key search."""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from statistics import mean
from typing import Any

from .. import db
from ..config import STATE, env, now, today, yesterday
from ..util import find_key

log = logging.getLogger("brief.garmin")

TOKEN_CACHE = STATE / "garmin-bearer-token.json"


def _client():
    from garmin_personal_api import GarminPersonalApiClient, PersonalApiAuthenticator  # lazy: optional dep

    key = env("GARMIN_PERSONAL_API_KEY")
    if not key:
        raise RuntimeError("GARMIN_PERSONAL_API_KEY not set")
    with PersonalApiAuthenticator(bearer_token_cache_file=str(TOKEN_CACHE)) as auth:
        token = auth.obtain_token(key)
    return GarminPersonalApiClient(token.access_token)


def _num(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _extract(raw: dict[str, Any]) -> dict[str, Any]:
    m: dict[str, Any] = {}
    sl = raw.get("sleep") or {}
    secs = _num(find_key(sl, "sleepTimeSeconds", "totalSleepSeconds", "sleepTimeInSeconds", "durationInSeconds"))
    m["sleep_h"] = round(secs / 3600, 2) if secs else None
    score = find_key(sl, "overall", "sleepScore", "overallScore")
    m["sleep_score"] = _num(score.get("value") if isinstance(score, dict) else score)
    m["deep_min"] = _num(find_key(sl, "deepSleepSeconds", "deepSleepDurationInSeconds"))
    m["rem_min"] = _num(find_key(sl, "remSleepSeconds", "remSleepDurationInSeconds"))
    m["light_min"] = _num(find_key(sl, "lightSleepSeconds", "lightSleepDurationInSeconds"))
    m["awake_min"] = _num(find_key(sl, "awakeSleepSeconds", "awakeDurationInSeconds"))
    for k in ("deep_min", "rem_min", "light_min", "awake_min"):
        if m[k] is not None:
            m[k] = round(m[k] / 60)

    hrv = raw.get("hrv") or {}
    m["hrv_last_night"] = _num(find_key(hrv, "lastNightAvg", "lastNightAverage", "hrvValue"))
    m["hrv_weekly"] = _num(find_key(hrv, "weeklyAvg", "weeklyAverage"))
    m["hrv_status"] = find_key(hrv, "status", "hrvStatus")

    bb = raw.get("body_battery")
    vals: list[tuple[str, float]] = []
    stack = [bb]
    while stack:  # collect (timestamp, value) pairs wherever they are
        cur = stack.pop()
        if isinstance(cur, dict):
            if "bodyBatteryLevel" in cur or "level" in cur:
                v = _num(cur.get("bodyBatteryLevel", cur.get("level")))
                if v is not None:
                    vals.append((str(cur.get("timestamp") or cur.get("startTimestamp") or ""), v))
            stack.extend(cur.values())
        elif isinstance(cur, list):
            if cur and isinstance(cur[0], list) and len(cur[0]) >= 2 and isinstance(cur[0][-1], (int, float)):
                vals.extend((str(x[0]), float(x[-1])) for x in cur if x[-1] is not None)
            else:
                stack.extend(cur)
    if vals:
        vals.sort()
        m["body_battery_now"] = vals[-1][1]
        m["body_battery_high"] = max(v for _, v in vals)
        m["body_battery_low"] = min(v for _, v in vals)
    else:
        m["body_battery_now"] = _num(find_key(bb, "charged", "bodyBatteryLevel"))

    st = raw.get("stress") or {}
    m["stress_avg"] = _num(find_key(st, "overallStressLevel", "avgStressLevel", "averageStressLevel"))
    steps = raw.get("steps") or {}
    m["steps"] = _num(find_key(steps, "totalSteps", "steps", "stepCount"))
    m["distance_km"] = _num(find_key(steps, "totalDistance", "distanceInMeters"))
    if m["distance_km"]:
        m["distance_km"] = round(m["distance_km"] / 1000, 1)
    hr = raw.get("heart_rate") or {}
    m["resting_hr"] = _num(find_key(hr, "restingHeartRate", "restingHR"))
    m["resting_hr_7d_garmin"] = _num(find_key(hr, "lastSevenDaysAvgRestingHeartRate"))
    vo2_latest = None
    for entry in raw.get("vo2max") or []:  # list of days, oldest first; keep the newest non-null value
        v = _num(find_key(entry, "vo2MaxPreciseValue", "vo2MaxValue"))
        if v:
            vo2_latest = v
    m["vo2max"] = vo2_latest

    acts = []
    for a in raw.get("activities") or []:
        if not isinstance(a, dict):
            continue
        atype = find_key(a.get("activityType") or a, "typeKey", "activityType", "type")
        acts.append(
            {
                "name": a.get("activityName") or a.get("name"),
                "type": atype if isinstance(atype, str) else str(atype),
                "start": a.get("startTimeLocal") or a.get("startTime"),
                "minutes": round((_num(a.get("duration") or a.get("durationInSeconds")) or 0) / 60),
                "km": round((_num(a.get("distance") or a.get("distanceInMeters")) or 0) / 1000, 1),
                "avg_hr": _num(a.get("averageHR") or a.get("averageHeartRateInBeatsPerMinute")),
            }
        )
    m["activities_7d"] = acts
    return m


def _baseline(days: int = 7) -> dict[str, float | None]:
    rows = db.rows_between("garmin_daily", today() - timedelta(days=days), yesterday())
    hist = [db.loads(r["metrics_json"]) or {} for r in rows]
    out: dict[str, float | None] = {}
    for k in ("sleep_h", "sleep_score", "hrv_last_night", "body_battery_high", "stress_avg", "steps", "resting_hr"):
        xs = [h[k] for h in hist if h.get(k) is not None]
        out[k] = round(mean(xs), 1) if xs else None
    out["days"] = len(hist)
    return out


def collect() -> dict[str, Any]:
    c = _client()
    t, y = today(), yesterday()
    raw: dict[str, Any] = {}
    calls = {
        "sleep": lambda: c.get_daily_sleep(t),
        "hrv": lambda: c.get_daily_hrv(t),
        "body_battery": lambda: c.get_daily_body_battery(y, t),
        "stress": lambda: c.get_daily_stress(y, y),
        "steps": lambda: c.get_daily_steps(y, y),
        "heart_rate": lambda: c.get_daily_heart_rate(y),
        "vo2max": lambda: c.get_daily_vo2_max(t - timedelta(days=30), t),
        "activities": lambda: c.search_activities(start_date=t - timedelta(days=7), end_date=t, limit=50),
    }
    partial: dict[str, str] = {}
    sleep_date = t
    with c:
        for name, fn in calls.items():
            try:
                raw[name] = fn()
            except Exception as e:  # noqa: BLE001
                partial[name] = f"{type(e).__name__}: {e}"[:200]
                log.warning("garmin %s: %s", name, e)
        # Watch not synced yet → today's sleep comes back as a shell of nulls; fall back to the previous night.
        if not find_key(raw.get("sleep") or {}, "sleepTimeSeconds"):
            try:
                prev = c.get_daily_sleep(y)
                if find_key(prev or {}, "sleepTimeSeconds"):
                    raw["sleep"], sleep_date = prev, y
            except Exception as e:  # noqa: BLE001
                log.warning("garmin sleep fallback: %s", e)
    if len(partial) == len(calls):
        raise RuntimeError("all Garmin calls failed: " + "; ".join(partial.values())[:300])

    metrics = _extract(raw)
    db.upsert(
        "garmin_daily",
        {"date": t.isoformat(), "metrics_json": json.dumps(metrics), "raw_json": json.dumps(raw, default=str), "fetched_at": now().isoformat()},
    )
    walks = [a for a in metrics["activities_7d"] if a["type"] and "walk" in a["type"].lower()]
    strength = [a for a in metrics["activities_7d"] if a["type"] and any(k in a["type"].lower() for k in ("strength", "training"))]
    return {
        "date_sleep": sleep_date.isoformat(),
        "sleep_is_stale": sleep_date != t,
        "date_activity": y.isoformat(),
        "metrics": {k: v for k, v in metrics.items() if k != "activities_7d"},
        "baseline_7d": _baseline(),
        "activities_7d": metrics["activities_7d"],
        "walks_7d": len(walks),
        "strength_7d": len(strength),
        "partial_failures": partial,
    }
