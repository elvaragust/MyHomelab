"""Render the HTML edition (the newspaper) from input.json + the model's summary."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import images
from .config import env, now

FIRST_EDITION = date(2026, 11, 25)
TEMPLATES = Path(__file__).parent / "templates"

_env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)


def _fmt_date(s: str | None, fmt: str = "%a %-d %b") -> str:
    try:
        return date.fromisoformat(s or "").strftime(fmt)
    except ValueError:
        return s or ""


def _hm(minutes: float | None) -> str:
    if minutes is None:
        return "—"
    m = int(minutes)
    return f"{m // 60}h {m % 60:02d}m"


def _r(x: Any) -> str:
    try:
        return str(int(round(float(x))))
    except (TypeError, ValueError):
        return "—"


_env.filters.update({"d": _fmt_date, "hm": _hm, "r": _r})

_MEDIA = __import__("json").loads((Path(__file__).parent / "exercise_media.json").read_text())["exercises"]


def _with_media(tr: dict[str, Any] | None) -> dict[str, Any] | None:
    if not tr:
        return tr
    return {**tr, "exercises": [{**e, "media": _MEDIA.get(e["key"])} for e in tr.get("exercises", [])]}


ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]


def build(inp: dict[str, Any], summ: dict[str, Any], usage: dict[str, Any] | None, run_dir: Path) -> str:
    day = date.fromisoformat(inp["date"])
    sections = inp.get("sections", {})
    news = sections.get("news") or {}

    iceland = list(summ.get("iceland") or [])
    world = list(summ.get("world") or [])
    clusters = (news.get("iceland") or {}).get("clusters", []) + (news.get("world") or {}).get("clusters", [])
    lead = iceland[0] if iceland else (world[0] if world else None)
    rest_iceland = iceland[1:] if iceland and lead is iceland[0] else iceland
    rest_world = world[1:] if world and lead is world[0] else world

    img_dir = run_dir / "img"
    # every news story gets a photo (article image, else an illustration of its subject)
    images.attach_photos(([lead] if lead else []) + rest_iceland + rest_world, clusters, img_dir, 30)
    watch = sections.get("watch") or {}
    trending = ((watch.get("seerr") or {}).get("trending") or [])[:6]
    images.attach_posters(trending, img_dir, 6)

    cal = sections.get("calendar") or {}
    garmin = sections.get("garmin") or {}
    screen = sections.get("screen_time") or {}
    top_apps = screen.get("top_apps") or []
    max_app = max((a.get("minutes") or 0 for a in top_apps), default=0) or 1

    errors = dict(inp.get("errors") or {})
    for sec in ("tech", "watch", "security"):
        for e in (sections.get(sec) or {}).get("errors") or []:
            errors[f"{sec}"] = (errors.get(sec, "") + "; " + e).strip("; ")
    for grp in ("world", "iceland"):
        for e in (news.get(grp) or {}).get("feeds_failed") or []:
            errors[f"feed"] = (errors.get("feed", "") + "; " + e).strip("; ")

    issue = (day - FIRST_EDITION).days + 1
    volume = ROMAN[min(max(day.year - FIRST_EDITION.year, 0), 9)]
    ctx = {
        "paper_name": env("BRIEF_PAPER_NAME", "Morgunpósturinn"),
        "tagline": env("BRIEF_TAGLINE", "Printed nightly in Reykjavík for a readership of one"),
        "day": day,
        "date_long": day.strftime("%A %-d %B %Y"),
        "issue": issue,
        "volume": volume,
        "printed_at": now().strftime("%H:%M"),
        "weather": sections.get("weather"),
        "day_summary": summ.get("day_summary") or "",
        "lead": lead,
        "lead_section": "Innlent" if lead and iceland and lead is iceland[0] else "Erlent",
        "iceland": rest_iceland,
        "world": rest_world,
        "security": summ.get("security") or [],
        "security_screened": (sections.get("security") or {}).get("n_candidates", 0),
        "tech": summ.get("tech") or [],
        "cal": cal,
        "garmin": garmin,
        "body_insight": summ.get("body_insight") or "",
        "training": _with_media(sections.get("training")),
        "training_note": summ.get("training_note") or "",
        "public_url": env("BRIEF_PUBLIC_URL", "").rstrip("/"),
        "screen": screen,
        "top_apps": top_apps,
        "max_app": max_app,
        "screen_insight": summ.get("screen_insight") or "",
        "watch": watch,
        "trending": trending,
        "errors": errors,
        "notes": summ.get("notes") or [],
        "usage": usage or {},
        "no_model": not summ,
    }
    return _env.get_template("paper.html.j2").render(**ctx)
