"""Tech: Hacker News (Algolia), Techmeme, Lobste.rs, Ars Technica, LWN, GitHub trending."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

import feedparser

from ..config import now
from ..util import get_json, get_text, strip_html, struct_to_dt

log = logging.getLogger("brief.tech")

RSS = {
    "Techmeme": ("https://www.techmeme.com/feed.xml", 15),
    "Ars Technica": ("https://feeds.arstechnica.com/arstechnica/index", 15),
    "LWN": ("https://lwn.net/headlines/rss", 10),
    "GitHub trending": ("https://mshibanami.github.io/GitHubTrendingRSS/daily/all.xml", 10),
}


def _hn() -> list[dict[str, Any]]:
    since = int(time.time()) - 26 * 3600
    data = get_json(
        "https://hn.algolia.com/api/v1/search",
        params={"tags": "story", "numericFilters": f"created_at_i>{since},points>80", "hitsPerPage": 30},
    )
    hits = sorted(data.get("hits", []), key=lambda h: -(h.get("points") or 0))
    return [
        {
            "title": h.get("title"),
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "hn": f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "points": h.get("points"),
            "comments": h.get("num_comments"),
        }
        for h in hits[:20]
    ]


def _lobsters() -> list[dict[str, Any]]:
    return [
        {"title": s.get("title"), "url": s.get("url") or s.get("comments_url"), "score": s.get("score"), "tags": s.get("tags", [])[:4]}
        for s in get_json("https://lobste.rs/hottest.json")[:12]
    ]


def _rss(name: str, url: str, limit: int) -> list[dict[str, Any]]:
    since = now() - timedelta(hours=26)
    feed = feedparser.parse(get_text(url))
    out = []
    for e in feed.entries:
        dt = struct_to_dt(e.get("published_parsed") or e.get("updated_parsed"))
        if dt and dt < since and name != "GitHub trending":
            continue
        out.append({"title": (e.get("title") or "").strip(), "url": e.get("link"), "summary": strip_html(e.get("summary"), 200)})
        if len(out) >= limit:
            break
    return out


def collect() -> dict[str, Any]:
    out: dict[str, Any] = {"errors": []}
    for name, fn in {"hacker_news": _hn, "lobsters": _lobsters}.items():
        try:
            out[name] = fn()
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{name}: {e}"[:160])
    for name, (url, limit) in RSS.items():
        try:
            out[name.lower().replace(" ", "_")] = _rss(name, url, limit)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{name}: {e}"[:160])
    return out
