"""input.json (facts) + claude.json (model text) → Discord embeds. Facts (numbers, dates, lists) are
rendered from the collected data; the model only contributes prose and story picks."""
from __future__ import annotations

from datetime import date
from typing import Any

MAX_DESC = 3900  # Discord: 4096 per embed description, 6000 per message

C = {"today": 0xF1C40F, "coming": 0xE67E22, "cal": 0x3498DB, "body": 0x2ECC71, "train": 0x1ABC9C, "screen": 0x9B59B6,
     "watch": 0xE91E63, "iceland": 0x5DADE2, "world": 0x34495E, "sec": 0xE74C3C, "tech": 0x95A5A6, "foot": 0x7F8C8D}


def clip(s: str, n: int = MAX_DESC) -> str:
    if len(s) <= n:
        return s
    cut = s[: n - 2].rsplit("\n", 1)[0]
    return cut + "\n…"


def embed(title: str, desc: str, color: int, **kw: Any) -> dict[str, Any]:
    e = {"title": title[:256], "description": clip(desc), "color": color}
    e.update(kw)
    return e


def _d(s: str | None) -> str:
    try:
        return date.fromisoformat(s or "").strftime("%a %d %b")
    except ValueError:
        return s or "?"


def _delta(cur: float | None, base: float | None, unit: str = "", invert: bool = False, nd: int = 0) -> str:
    if cur is None:
        return "—"
    txt = f"{cur:.{nd}f}{unit}"
    if base is None:
        return txt
    diff = cur - base
    if abs(diff) < (0.05 * abs(base) if base else 0.5):
        return f"{txt} (≈ avg)"
    good = (diff < 0) if invert else (diff > 0)
    arrow = "↑" if diff > 0 else "↓"
    return f"{txt} ({arrow}{abs(diff):.{nd}f}{unit} vs 7d{' 👍' if good else ''})"


# ---------------------------------------------------------------- sections
def today_embed(inp: dict, summ: dict) -> dict:
    w = (inp["sections"].get("weather") or {})
    d = date.fromisoformat(inp["date"])
    lines = []
    if w:
        t, n = w["today"], w["now"]
        r = lambda x: int(round(x or 0))  # noqa: E731 — avoids "-0"
        lines.append(f"**{t['summary'].capitalize()}**, {r(t['t_min'])}–{r(t['t_max'])} °C, wind {r(t['wind_max_ms'])} m/s (gusts {r(t['gust_max_ms'])}), "
                     f"{t['precip_mm']:.1f} mm{f' ({t['precip_prob']}% chance)' if t.get('precip_prob') is not None else ''}. Now {r(n['t'])} °C, feels {r(n['feels'])}.")
        dl = t["daylight_delta_min"]
        lines.append(f"🌅 {t['sunrise']} → 🌇 {t['sunset']} · {t['daylight']} of daylight ({'+' if dl >= 0 else ''}{dl:.0f} min vs yesterday)")
        if w.get("hours"):
            lines.append(" · ".join(f"{h['h']} {h['t']:.0f}°{'🌧' if h['mm'] >= 0.3 else ''}" for h in w["hours"]))
        tm = w["tomorrow"]
        lines.append(f"Tomorrow: {tm['summary']}, {tm['t_min']:.0f}–{tm['t_max']:.0f} °C, wind {tm['wind_max_ms']:.0f} m/s")
    if summ.get("day_summary"):
        lines.append(f"\n{summ['day_summary']}")
    return embed(f"☀️ {d.strftime('%A %-d %B %Y')}", "\n".join(lines) or "No weather data.", C["today"])


KIND_ICON = {"birthday": "🎂", "holiday": "🎉", "task": "🔔", "event": "📌"}


def coming_up_embed(inp: dict) -> dict | None:
    cal = inp["sections"].get("calendar")
    if not cal:
        return None
    rows = []
    for t in cal.get("tasks_overdue", []):
        rows.append(f"⚠️ **{t['title']}** — overdue {-t['days']} d ({_d(t['date'])})")
    for e in cal.get("upcoming", []):
        days = e["days"]
        when = "tomorrow" if days == 1 else f"in {days} days"
        time_ = f" {e['start']}" if e.get("start") else ""
        rows.append(f"{KIND_ICON.get(e['kind'], '📌')} **{e['title']}** — {_d(e['date'])}{time_} ({when})")
    if not rows:
        return None
    return embed(f"📅 Coming up (next {cal.get('lookahead_days', 10)} days)", "\n".join(rows), C["coming"])


def calendar_embed(inp: dict) -> dict:
    cal = inp["sections"].get("calendar")
    if not cal:
        return embed("🗓 Today", "⚠️ Calendar unavailable — " + inp["errors"].get("calendar", "unknown"), C["cal"])
    lines = []
    for e in cal["today"]:
        icon = KIND_ICON.get(e["kind"], "")
        when = "all day" if e["all_day"] else f"{e['start']}–{e['end']}"
        loc = f" · {e['location']}" if e.get("location") else ""
        lines.append(f"{icon} `{when:>11}` **{e['title']}**{loc}")
    for t in cal.get("tasks_today", []):
        lines.append(f"🔔 `  task     ` **{t['title']}**")
    if not lines:
        lines.append("Nothing scheduled today.")
    if cal["tomorrow"]:
        first = cal["tomorrow"][0]
        lines.append(f"\nTomorrow: {len(cal['tomorrow'])} event(s), first **{first['title']}** at {first.get('start') or 'all day'}")
    return embed("🗓 Today", "\n".join(lines), C["cal"])


def body_embed(inp: dict, summ: dict) -> dict:
    g = inp["sections"].get("garmin")
    if not g:
        return embed("💤 Body", "⚠️ Garmin unavailable — " + inp["errors"].get("garmin", "unknown"), C["body"])
    m, b = g["metrics"], g["baseline_7d"]
    sleep_line = f"**Sleep** {_delta(m.get('sleep_h'), b.get('sleep_h'), ' h', nd=1)}" + (f", score {m['sleep_score']:.0f}" if m.get("sleep_score") else "")
    if m.get("deep_min") is not None:
        sleep_line += f" (deep {m['deep_min']}m · REM {m['rem_min']}m · awake {m['awake_min']}m)"
    if g.get("sleep_is_stale"):
        sleep_line = f"**Sleep** no data last night (watch charging / off wrist?) · night before: {sleep_line.removeprefix('**Sleep** ')}"
    elif m.get("sleep_h") is None:
        sleep_line = "**Sleep** no data (watch charging / off wrist?)"
    rows = [
        sleep_line,
        f"**Body Battery** {_delta(m.get('body_battery_now'), None)} now" + (f" (peak {m['body_battery_high']:.0f}, low {m['body_battery_low']:.0f})" if m.get("body_battery_high") is not None else ""),
        f"**HRV** {_delta(m.get('hrv_last_night'), b.get('hrv_last_night'), ' ms')}" + (f" · {m['hrv_status']}" if m.get("hrv_status") else ""),
        f"**Resting HR** {_delta(m.get('resting_hr'), b.get('resting_hr'), ' bpm', invert=True)} · **Stress** {_delta(m.get('stress_avg'), b.get('stress_avg'), '', invert=True)}",
        f"**Steps yesterday** {_delta(m.get('steps'), b.get('steps'))}" + (f" · {m['distance_km']} km" if m.get("distance_km") else ""),
    ]
    if m.get("vo2max"):
        rows.append(f"**VO₂max** {m['vo2max']:.0f}")
    acts = g.get("activities_7d") or []
    if acts:
        rows.append(f"Last 7 days: {g.get('strength_7d', 0)} strength, {g.get('walks_7d', 0)} walks, {len(acts)} activities total")
        last = acts[0]
        rows.append(f"Latest: {last.get('name') or last.get('type')} · {last.get('minutes')} min" + (f" · {last['km']} km" if last.get("km") else ""))
    if b.get("days", 0) < 3:
        rows.append(f"_(baselines after {3 - b.get('days', 0)} more days of data)_")
    if summ.get("body_insight"):
        rows.append(f"\n{summ['body_insight']}")
    if g.get("partial_failures"):
        rows.append(f"\n⚠️ missing: {', '.join(g['partial_failures'])}")
    return embed("💤 Body", "\n".join(rows), C["body"])


def screen_embed(inp: dict, summ: dict) -> dict:
    s = inp["sections"].get("screen_time")
    if not s:
        return embed("📱 Screen time", "⚠️ " + inp["errors"].get("screen_time", "no data"), C["screen"])
    tot = s.get("total_minutes")
    head = f"**{tot // 60}h {tot % 60:02d}m** yesterday" if tot is not None else "No data for yesterday"
    if s.get("avg_7d_minutes"):
        head += f" (7-day avg {int(s['avg_7d_minutes']) // 60}h {int(s['avg_7d_minutes']) % 60:02d}m)"
    rows = [head]
    for a in s.get("top_apps", [])[:6]:
        avg = f" (avg {a['avg_7d']}m)" if a.get("avg_7d") is not None else ""
        rows.append(f"• {a['name']}: {a['minutes']} min{avg}")
    if summ.get("screen_insight"):
        rows.append(f"\n{summ['screen_insight']}")
    return embed("📱 Screen time", "\n".join(rows), C["screen"])


def watch_embed(inp: dict) -> dict | None:
    w = inp["sections"].get("watch")
    if not w:
        return embed("🍿 Watch", "⚠️ " + inp["errors"].get("watch", "unavailable"), C["watch"])
    rows = []
    new = w.get("new_on_jellyfin") or []
    if new:
        rows.append("**New on Jellyfin**")
        for n in new[:8]:
            rows.append(f"• 🎬 {n['title']} ({n.get('year') or '?'})" if n["kind"] == "movie" else f"• 📺 {n['show']} — {n['episodes']} new ep(s), up to {n['latest']}")
    trend = (w.get("seerr") or {}).get("trending") or []
    if trend:
        rows.append("\n**Trending now**")
        for t in trend[:7]:
            tag = " ✅" if t["status"] == "on Jellyfin" else (" ⏳" if t["status"] in ("requested", "processing", "partly on Jellyfin") else "")
            rows.append(f"• {'🎬' if t['type'] == 'movie' else '📺'} [{t['title']}]({t['url']}) ({t['year']}){tag}")
    airing = w.get("airing_this_week") or []
    if airing:
        rows.append("\n**Airing this week**")
        by_show: dict[str, list[dict]] = {}
        for e in airing:
            by_show.setdefault(e["show"] or "?", []).append(e)
        for show, eps in list(by_show.items())[:8]:
            if len(eps) == 1:
                e = eps[0]
                rows.append(f"• {show} {e['code']} — {e['air']}{' ✅' if e.get('downloaded') else ''}")
            else:
                got = sum(1 for e in eps if e.get("downloaded"))
                rows.append(f"• {show} — {len(eps)} episodes ({eps[0]['code']}–{eps[-1]['code']}), {eps[0]['air'][:6]}{f' · {got}/{len(eps)} ✅' if got else ''}")
    movies = [m for m in (w.get("movies_this_week") or []) if m.get("digital")]
    if movies:
        rows.append("\n**Digital releases this week**")
        rows.extend(f"• {m['title']} ({m['year']}) — {_d(m['digital'])}{' ✅' if m.get('downloaded') else ''}" for m in movies[:6])
    pend = (w.get("seerr") or {}).get("pending_requests")
    if pend:
        rows.append(f"\n{pend} request(s) waiting for approval")
    if w.get("errors"):
        rows.append(f"\n⚠️ {'; '.join(w['errors'])}")
    return embed("🍿 Watch", "\n".join(rows) or "Nothing new.", C["watch"]) if rows else None


def stories_embed(title: str, items: list[dict], color: int, empty: str, with_outlet: bool = True) -> dict:
    rows = []
    for it in items:
        src = f" — _{it['outlet']}_" if with_outlet and it.get("outlet") else ""
        rows.append(f"**[{it['title']}]({it['url']})**{src}\n{it['summary']}")
    return embed(title, "\n\n".join(rows) or empty, color)


def security_embed(summ: dict, inp: dict) -> dict:
    rows = []
    for it in summ.get("security") or []:
        sev = f" `{it['severity']}`" if it.get("severity") else ""
        rows.append(f"**[{it['id']}]({it['url']})**{sev} {it['title']}\n{it['summary']}")
    sec = inp["sections"].get("security") or {}
    if not rows:
        rows.append(f"Nothing major (screened {sec.get('n_candidates', 0)} candidates).")
    return embed("🛡 Security", "\n\n".join(rows), C["sec"])


def footer_embed(inp: dict, usage: dict | None) -> dict:
    errs = inp.get("errors") or {}
    rows = [f"⚠️ **{k}**: {v}" for k, v in errs.items()]
    for sec in ("tech", "watch", "security"):
        for e in (inp["sections"].get(sec) or {}).get("errors") or []:
            rows.append(f"⚠️ {sec}: {e}")
    for grp in ("world", "iceland"):
        for e in ((inp["sections"].get("news") or {}).get(grp) or {}).get("feeds_failed") or []:
            rows.append(f"⚠️ feed: {e}")
    for n in (usage or {}).get("notes") or []:
        rows.append(f"ℹ️ {n}")
    meta = []
    if usage:
        u = usage.get("usage") or {}
        tok_in = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
        meta.append(f"{usage.get('model', 'claude')} · {tok_in:,} in / {u.get('output_tokens', 0):,} out · {usage.get('duration_api_ms', 0) / 1000:.0f}s")
    t = inp.get("timings") or {}
    if t:
        meta.append("collect " + " ".join(f"{k}:{v:.0f}s" for k, v in t.items()))
    return embed("—", "\n".join(rows + ([" · ".join(meta)] if meta else [])) or "All sources OK.", C["foot"])


def build(inp: dict, summ: dict, usage: dict | None) -> list[dict]:
    embeds: list[dict | None] = [
        today_embed(inp, summ),
        coming_up_embed(inp),
        calendar_embed(inp),
        body_embed(inp, summ),
        screen_embed(inp, summ),
        watch_embed(inp),
        stories_embed("🇮🇸 Iceland", summ.get("iceland") or [], C["iceland"], "No Icelandic stories ranked today."),
        stories_embed("🌍 World", summ.get("world") or [], C["world"], "No world stories ranked today."),
        security_embed(summ, inp),
        stories_embed("💻 Tech", summ.get("tech") or [], C["tech"], "Nothing notable.", with_outlet=False),
        footer_embed(inp, usage),
    ]
    return [e for e in embeds if e]
