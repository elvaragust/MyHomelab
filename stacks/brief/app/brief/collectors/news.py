"""World + Iceland news from RSS; stories clustered by title similarity and ranked by how many outlets
cover them. The model picks the final top list from the ranked clusters."""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

import feedparser

from ..config import TZ, env, now
from ..util import get_json, get_text, strip_html, struct_to_dt

log = logging.getLogger("brief.news")

WORLD_FEEDS = {
    "BBC": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "DW": "https://rss.dw.com/rdf/rss-en-world",
    "France 24": "https://www.france24.com/en/rss",
    "Google News": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en&gl=IS&ceid=IS:en",
}
ICELAND_FEEDS = {
    "RÚV": "https://www.ruv.is/rss/frettir",
    "RÚV English": "https://www.ruv.is/rss/english",
    "Vísir": "https://www.visir.is/rss/allt",
    "mbl.is": "https://www.mbl.is/feeds/fp/",
    "Iceland Monitor": "https://icelandmonitor.mbl.is/rss/",
    "Grapevine": "https://grapevine.is/feed/",
}

STOP = set(
    "the a an and or of to in on for with as at by from is are was were be been has have had it its this that these those "
    "after over under into about up out new says say said will would could than then amid more most live latest video "
    "og að í á um er við fyrir með sem ekki hefur var eru til af segir vera það þetta hann hún þau".split()
)
_TOK = re.compile(r"[a-záðéíóúýþæö0-9]+")


def tokens(title: str) -> set[str]:
    return {t for t in _TOK.findall(title.lower()) if len(t) > 2 and t not in STOP}


def _fetch(outlet: str, url: str, since: datetime) -> list[dict[str, Any]]:
    try:
        feed = feedparser.parse(get_text(url))
    except Exception as e:  # noqa: BLE001
        log.warning("feed %s failed: %s", outlet, e)
        return [{"_error": f"{outlet}: {e}"[:160]}]
    out = []
    for i, e in enumerate(feed.entries[:80]):
        dt = struct_to_dt(e.get("published_parsed") or e.get("updated_parsed"))
        if dt and dt < since:
            continue
        title = (e.get("title") or "").strip()
        src = outlet
        if outlet == "Google News":
            src = (e.get("source") or {}).get("title") or outlet
            title = re.sub(r"\s+-\s+[^-]+$", "", title)
        if not title:
            continue
        out.append(
            {
                "title": title,
                "url": e.get("link"),
                "outlet": src,
                "published": dt.isoformat(timespec="minutes") if dt else None,
                "summary": strip_html(e.get("summary") or e.get("description"), 240),
                "image": feed_image(e),
                "pos": i,
                "tok": tokens(title),
            }
        )
    return out


def feed_image(e: Any) -> str | None:
    """Best image URL a feed entry carries (media:thumbnail / media:content / enclosure)."""
    cands: list[tuple[int, str]] = []
    for m in (e.get("media_content") or []) + (e.get("media_thumbnail") or []):
        url = m.get("url")
        if url and (m.get("medium") in (None, "image") or (m.get("type") or "").startswith("image")):
            cands.append((int(m.get("width") or 0), url))
    for enc in e.get("enclosures") or []:
        if (enc.get("type") or "").startswith("image") and enc.get("href"):
            cands.append((0, enc["href"]))
    if not cands:
        return None
    return max(cands)[1]


def _guardian(since: datetime) -> list[dict[str, Any]]:
    key = env("GUARDIAN_API_KEY")
    if not key:
        return []
    data = get_json(
        "https://content.guardianapis.com/search",
        params={"section": "world", "from-date": since.date().isoformat(), "order-by": "newest", "page-size": 40, "show-fields": "trailText", "api-key": key},
    )
    out = []
    for i, r in enumerate(data.get("response", {}).get("results", [])):
        dt = struct_to_dt(None) or None
        out.append(
            {
                "title": r.get("webTitle", ""),
                "url": r.get("webUrl"),
                "outlet": "Guardian",
                "published": r.get("webPublicationDate"),
                "summary": strip_html((r.get("fields") or {}).get("trailText"), 240),
                "pos": i,
                "tok": tokens(r.get("webTitle", "")),
            }
        )
    return out


def cluster(items: list[dict[str, Any]], threshold: float = 0.34) -> list[dict[str, Any]]:
    clusters: list[dict[str, Any]] = []
    for it in sorted(items, key=lambda x: x["pos"]):
        best, best_j = None, 0.0
        for c in clusters:
            inter = len(it["tok"] & c["tok"])
            if not inter:
                continue
            j = inter / len(it["tok"] | c["tok"])
            if j > best_j:
                best, best_j = c, j
        if best and best_j >= threshold:
            best["items"].append(it)
            best["tok"] |= it["tok"]
        else:
            clusters.append({"tok": set(it["tok"]), "items": [it]})
    out = []
    for c in clusters:
        outlets = sorted({i["outlet"] for i in c["items"]})
        rep = min(c["items"], key=lambda i: i["pos"])
        top_bonus = sum(1 for i in c["items"] if i["pos"] < 5)
        out.append(
            {
                "title": rep["title"],
                "summary": next((i["summary"] for i in c["items"] if i["summary"]), ""),
                "outlets": outlets,
                "links": {i["outlet"]: i["url"] for i in c["items"] if i["url"]},
                "image": next((i["image"] for i in c["items"] if i.get("image")), None),
                "published": rep["published"],
                "score": len(outlets) * 2 + min(top_bonus, 3),
            }
        )
    out.sort(key=lambda c: -c["score"])
    return out


def _group(feeds: dict[str, str], since: datetime, extra: list[dict] | None = None, keep: int = 20) -> dict[str, Any]:
    items: list[dict] = list(extra or [])
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for res in pool.map(lambda kv: _fetch(kv[0], kv[1], since), feeds.items()):
            for r in res:
                (errors if "_error" in r else items).append(r.get("_error", r))
    clusters = cluster(items)[:keep]
    return {"clusters": clusters, "n_items": len(items), "feeds_failed": errors}


def collect() -> dict[str, Any]:
    since = (now() - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        guardian = _guardian(since)
    except Exception as e:  # noqa: BLE001
        guardian = []
        log.warning("guardian: %s", e)
    return {
        "window_from": since.isoformat(timespec="minutes"),
        "world": _group(WORLD_FEEDS, since, guardian),
        "iceland": _group(ICELAND_FEEDS, since, keep=15),
    }
