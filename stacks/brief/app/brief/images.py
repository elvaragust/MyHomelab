"""Newspaper photos: resolve an image for a story (feed thumbnail, else the article's og:image), download it,
convert to black-and-white newsprint and store it inside the edition folder (runs/<date>/img/)."""
from __future__ import annotations

import hashlib
import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps

from .util import client

log = logging.getLogger("brief.images")

OG_RE = re.compile(r"""<meta[^>]+(?:property|name)=["'](?:og:image|twitter:image)(?::secure_url)?["'][^>]+content=["']([^"']+)["']""", re.I)
OG_RE2 = re.compile(r"""<meta[^>]+content=["']([^"']+)["'][^>]+(?:property|name)=["'](?:og:image|twitter:image)["']""", re.I)
MAX_W = 1000
TIMEOUT = 8.0


def og_image(url: str) -> str | None:
    try:
        r = client().get(url, timeout=TIMEOUT, headers={"Accept": "text/html"})
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return None
        head = r.text[:200_000]
        m = OG_RE.search(head) or OG_RE2.search(head)
        if not m:
            return None
        img = m.group(1).replace("&amp;", "&")
        return img if img.startswith("http") else None
    except Exception as e:  # noqa: BLE001
        log.info("og:image %s: %s", url[:80], e)
        return None


def newsprint(data: bytes, max_w: int = MAX_W) -> bytes:
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im).convert("L")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
    im = ImageOps.autocontrast(im, cutoff=1)
    im = ImageEnhance.Contrast(im).enhance(1.12)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=78, optimize=True, progressive=True)
    return out.getvalue()


def fetch_bw(url: str, dest_dir: Path, key: str) -> str | None:
    """Download `url`, convert, save as dest_dir/<key>.jpg; return the file name or None."""
    try:
        r = client().get(url, timeout=TIMEOUT)
        if r.status_code != 200 or len(r.content) < 2000:
            return None
        name = f"{key}.jpg"
        (dest_dir / name).write_bytes(newsprint(r.content))
        return name
    except Exception as e:  # noqa: BLE001
        log.info("image %s: %s", url[:80], e)
        return None


def wiki_image(query: str) -> tuple[str, str] | None:
    """Lead image of the best-matching English Wikipedia article (skips logos/maps/flags rendered from SVG)."""
    if not query:
        return None
    try:
        r = client().get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrlimit": 5,
                    "prop": "pageimages", "piprop": "thumbnail", "pithumbsize": 1000, "pilicense": "free"},
            timeout=TIMEOUT,
        )
        pages = sorted((r.json().get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        for p in pages:
            src = (p.get("thumbnail") or {}).get("source", "")
            if src and ".svg" not in src.lower() and (p.get("thumbnail") or {}).get("width", 0) >= 300:
                return src, f"Wikipedia: {p.get('title')}"
    except Exception as e:  # noqa: BLE001
        log.info("wiki image %r: %s", query, e)
    return None


def openverse_image(query: str) -> tuple[str, str] | None:
    """Creative Commons photo from Openverse (anonymous API)."""
    if not query:
        return None
    try:
        r = client().get("https://api.openverse.org/v1/images/", params={"q": query, "page_size": 5, "category": "photograph", "mature": "false"}, timeout=TIMEOUT)
        for it in r.json().get("results", []):
            if it.get("url") and (it.get("width") or 0) >= 400:
                return it["url"], f"{it.get('creator') or 'Openverse'} ({(it.get('license') or 'cc').upper()})"
    except Exception as e:  # noqa: BLE001
        log.info("openverse %r: %s", query, e)
    return None


def attach_photos(stories: list[dict[str, Any]], clusters: list[dict[str, Any]], dest_dir: Path, limit: int) -> None:
    """For the first `limit` stories, set story['photo'] = 'img/<file>.jpg' (and story['photo_credit']).
    Feed thumbnails are matched via the cluster that shares the story URL; otherwise og:image of the article."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    by_url: dict[str, dict[str, Any]] = {}
    for c in clusters:
        for u in c.get("links", {}).values():
            by_url[u] = c

    def work(story: dict[str, Any]) -> None:
        url = story.get("url") or ""
        cl = by_url.get(url)
        img = ((cl or {}).get("image") or og_image(url)) if url else None
        if img:
            name = fetch_bw(img, dest_dir, hashlib.sha1(img.encode()).hexdigest()[:12])
            if name:
                story["photo"] = f"img/{name}"
                story["photo_credit"] = story.get("outlet") or ""
                return
        # No usable article photo → illustrative image of the subject (clearly captioned as such).
        q = (story.get("image_query") or "").strip() or story.get("title", "")
        for finder in (wiki_image, openverse_image):
            found = finder(q)
            if not found:
                continue
            src, credit = found
            name = fetch_bw(src, dest_dir, "i" + hashlib.sha1(src.encode()).hexdigest()[:11])
            if name:
                story["photo"] = f"img/{name}"
                story["photo_credit"] = f"Illustration · {credit}"
                return

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(work, stories[:limit]))


def attach_posters(items: list[dict[str, Any]], dest_dir: Path, limit: int) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)

    def work(it: dict[str, Any]) -> None:
        if not it.get("poster"):
            return
        name = fetch_bw(it["poster"], dest_dir, "p" + hashlib.sha1(it["poster"].encode()).hexdigest()[:10])
        if name:
            it["photo"] = f"img/{name}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(work, items[:limit]))
