"""Each collector is `collect() -> dict`. They run in parallel; a failing one is reported under `errors`
instead of killing the brief (the footer lists what is missing)."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from . import calendar_google, garmin, news, screentime, security, tech, watch, weather

log = logging.getLogger("brief.collect")

REGISTRY: dict[str, Callable[[], dict[str, Any]]] = {
    "weather": weather.collect,
    "calendar": calendar_google.collect,
    "garmin": garmin.collect,
    "screen_time": screentime.collect,
    "watch": watch.collect,
    "news": news.collect,
    "security": security.collect,
    "tech": tech.collect,
}

PER_COLLECTOR_TIMEOUT = 150.0


def run_all(only: list[str] | None = None) -> tuple[dict[str, Any], dict[str, str], dict[str, float]]:
    names = [n for n in REGISTRY if not only or n in only]
    sections: dict[str, Any] = {}
    errors: dict[str, str] = {}
    timings: dict[str, float] = {}
    with ThreadPoolExecutor(max_workers=len(names) or 1) as pool:
        started = {n: time.monotonic() for n in names}
        futures = {n: pool.submit(REGISTRY[n]) for n in names}
        for n, fut in futures.items():
            try:
                sections[n] = fut.result(timeout=PER_COLLECTOR_TIMEOUT)
            except Exception as e:  # noqa: BLE001 — isolation is the point
                log.warning("collector %s failed: %s", n, e)
                errors[n] = f"{type(e).__name__}: {e}"[:300]
            timings[n] = round(time.monotonic() - started[n], 1)
    return sections, errors, timings
