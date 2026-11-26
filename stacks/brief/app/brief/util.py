from __future__ import annotations

import calendar as _cal
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import TZ, USER_AGENT

log = logging.getLogger("brief")

_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=True,
        )
    return _client


def get(url: str, *, params: dict | None = None, headers: dict | None = None, retries: int = 2) -> httpx.Response:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = client().get(url, params=params, headers=headers)
            if r.status_code == 429 and attempt < retries:
                wait = float(r.headers.get("Retry-After", "5") or 5)
                time.sleep(min(wait, 30))
                continue
            r.raise_for_status()
            return r
        except (httpx.HTTPError, ValueError) as e:  # noqa: PERF203
            last = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last}")


def get_json(url: str, **kw: Any) -> Any:
    return get(url, **kw).json()


def get_text(url: str, **kw: Any) -> str:
    return get(url, **kw).text


def struct_to_dt(st) -> datetime | None:
    """feedparser's *_parsed (struct_time, UTC) → aware datetime in local TZ."""
    if not st:
        return None
    try:
        return datetime.fromtimestamp(_cal.timegm(st), tz=timezone.utc).astimezone(TZ)
    except (OverflowError, ValueError):
        return None


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        s = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ)
    except ValueError:
        return None


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(s: str | None, limit: int = 300) -> str:
    if not s:
        return ""
    s = _WS_RE.sub(" ", _TAG_RE.sub(" ", s)).strip()
    s = s.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'").replace("&nbsp;", " ")
    return s if len(s) <= limit else s[: limit - 1].rsplit(" ", 1)[0] + "…"


def find_key(obj: Any, *names: str) -> Any:
    """Depth-first search for the first dict key in *names* (case-insensitive). Used for API payloads
    whose exact shape we don't want to hard-code."""
    want = {n.lower() for n in names}
    stack = [obj]
    while stack:
        cur = stack.pop(0)
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k.lower() in want:
                    return v
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return None
