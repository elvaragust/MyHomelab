"""Build the edition (HTML + photos), then notify Discord: a short post with the lead headlines and the link
(BRIEF_DISCORD_MODE=link, default) or the full set of embeds (=full)."""
from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Any

import httpx

from . import db, paper
from .config import env, now, run_dir
from .render import build as build_embeds

log = logging.getLogger("brief.deliver")


def load_summary(claude_json: dict[str, Any]) -> dict[str, Any]:
    if isinstance(claude_json.get("structured_output"), dict):
        return claude_json["structured_output"]
    text = (claude_json.get("result") or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)


def post(webhook: str, messages: list[dict[str, Any]]) -> None:
    with httpx.Client(timeout=20) as c:
        for i, body in enumerate(messages):
            body = {"username": env("BRIEF_PAPER_NAME", "Morgunpósturinn"), "allowed_mentions": {"parse": []}, **body}
            for _ in range(4):
                r = c.post(webhook, json=body, params={"wait": "true"})
                if r.status_code == 429:
                    wait = float((r.json() or {}).get("retry_after", 2))
                    log.warning("discord 429, waiting %.1fs", wait)
                    time.sleep(wait + 0.5)
                    continue
                if r.status_code >= 400:
                    raise RuntimeError(f"Discord {r.status_code} on message {i}: {r.text[:300]}")
                break
            else:
                raise RuntimeError("Discord kept rate-limiting")
            time.sleep(1.2)


def teaser(inp: dict[str, Any], summ: dict[str, Any], url: str, issue: int) -> dict[str, Any]:
    d = date.fromisoformat(inp["date"])
    w = (inp["sections"].get("weather") or {}).get("today") or {}
    lines = []
    if summ.get("day_summary"):
        lines.append(f"_{summ['day_summary']}_\n")
    for s in (summ.get("iceland") or [])[:2]:
        lines.append(f"🇮🇸 [{s['title']}]({s['url']})")
    for s in (summ.get("world") or [])[:3]:
        lines.append(f"🌍 [{s['title']}]({s['url']})")
    sec = summ.get("security") or []
    if sec:
        lines.append(f"🛡 [{sec[0]['title']}]({sec[0]['url']})")
    cal = inp["sections"].get("calendar") or {}
    if cal.get("today"):
        first = cal["today"][0]
        lines.append(f"🗓 {len(cal['today'])} event{'s' if len(cal['today']) != 1 else ''} today, first **{first['title']}** at {first.get('start') or 'all day'}")
    tr = inp["sections"].get("training")
    if tr:
        name = "Recovery day" if tr["readiness"]["level"] == "recovery" else tr["session"]["name"]
        lines.append(f"🏋️ {name} ({tr['readiness']['level']}) · block {tr['block']} week {tr['week']} {tr['week_label']} · {tr['week_stats']['gym']}/{tr['week_stats']['gym_target']} gym, {tr['week_stats']['walks']} walks")
    g = (inp["sections"].get("garmin") or {}).get("metrics") or {}
    if g.get("sleep_h") or g.get("body_battery_now") is not None:
        bits = []
        if g.get("sleep_h"):
            bits.append(f"sleep {g['sleep_h']:.1f} h")
        if g.get("body_battery_now") is not None:
            bits.append(f"Body Battery {g['body_battery_now']:.0f}")
        lines.append("💤 " + " · ".join(bits))
    errs = inp.get("errors") or {}
    if errs:
        lines.append(f"\n⚠️ missing: {', '.join(errs)}")
    weather = f"{w.get('summary', '')}, {w.get('t_min', 0):.0f}–{w.get('t_max', 0):.0f} °C" if w else ""
    return {
        "embeds": [
            {
                "title": f"No. {issue} — {d.strftime('%A %-d %B')}",
                "url": url,
                "description": "\n".join(lines)[:3900],
                "color": 0x1B1917,
                "footer": {"text": f"{weather} · read the edition →"},
            }
        ]
    }


def deliver(day: date, *, dry_run: bool = False) -> list[dict[str, Any]]:
    d = run_dir(day)
    inp = json.loads((d / "input.json").read_text())
    claude_path = d / "claude.json"
    summ: dict[str, Any] = {}
    usage: dict[str, Any] | None = None
    if claude_path.exists():
        cj = json.loads(claude_path.read_text())
        try:
            summ = load_summary(cj)
        except (ValueError, KeyError) as e:
            inp.setdefault("errors", {})["summary"] = f"model output unusable: {e}"
        usage = {
            "model": next(iter(cj.get("modelUsage") or {"claude": 0})),
            "usage": cj.get("usage"),
            "duration_api_ms": cj.get("duration_api_ms"),
            "notes": summ.get("notes") if isinstance(summ, dict) else None,
        }
    else:
        inp.setdefault("errors", {})["summary"] = "no claude.json — model step skipped"

    html = paper.build(inp, summ, usage, d)
    (d / "index.html").write_text(html)
    issue = (day - paper.FIRST_EDITION).days + 1
    base = env("BRIEF_PUBLIC_URL", "https://homelab.your-tailnet.ts.net:8770").rstrip("/")
    url = f"{base}/editions/{day.isoformat()}/"

    embeds = build_embeds(inp, summ, usage)
    (d / "embeds.json").write_text(json.dumps(embeds, indent=1, ensure_ascii=False))
    mode = env("BRIEF_DISCORD_MODE", "link")
    messages = [{"embeds": [e]} for e in embeds] if mode == "full" else [teaser(inp, summ, url, issue)]
    if dry_run:
        print(f"edition: {d / 'index.html'} ({len(html) // 1024} KB) → {url}")
        return embeds if mode == "full" else [m["embeds"][0] for m in messages]
    webhook = env("DISCORD_BRIEF_WEBHOOK")
    if not webhook:
        raise RuntimeError("DISCORD_BRIEF_WEBHOOK not set")
    post(webhook, messages)
    db.upsert(
        "briefs",
        {"date": day.isoformat(), "sent_at": now().isoformat(), "usage_json": json.dumps(usage), "errors_json": json.dumps(inp.get("errors"))},
    )
    return embeds
