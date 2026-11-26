"""Seerr trending/popular, new on Jellyfin (last ~25 h), airing/releasing this week (Sonarr/Radarr), open requests."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from ..config import JELLYFIN_URL, RADARR_URL, SEERR_URL, SONARR_URL, env, now, today
from ..util import get_json, parse_iso

log = logging.getLogger("brief.watch")

STATUS = {1: "unknown", 2: "requested", 3: "processing", 4: "partly on Jellyfin", 5: "on Jellyfin"}


SEERR_PUBLIC = "https://requests.example.com"


def seerr_url(kind: str, tmdb_id: Any) -> str | None:
    return f"{SEERR_PUBLIC}/{kind}/{tmdb_id}" if tmdb_id else None


def _seerr(path: str, params: dict | None = None) -> Any:
    return get_json(f"{SEERR_URL}/api/v1{path}", params=params, headers={"X-Api-Key": env("SEERR_API_KEY")})


def _seerr_item(r: dict[str, Any]) -> dict[str, Any]:
    info = r.get("mediaInfo") or {}
    return {
        "type": r.get("mediaType"),
        "title": r.get("title") or r.get("name"),
        "year": (r.get("releaseDate") or r.get("firstAirDate") or "")[:4],
        "rating": r.get("voteAverage"),
        "status": STATUS.get(info.get("status"), "not on Jellyfin"),
        "overview": (r.get("overview") or "")[:140],
        "url": seerr_url("movie" if r.get("mediaType") == "movie" else "tv", r.get("id")),
        "poster": f"https://image.tmdb.org/t/p/w342{r['posterPath']}" if r.get("posterPath") else None,
    }


def _trending() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, path in {"trending": "/discover/trending", "popular_movies": "/discover/movies", "popular_tv": "/discover/tv"}.items():
        res = _seerr(path, {"page": 1})
        out[key] = [_seerr_item(r) for r in res.get("results", [])[:10] if r.get("mediaType") in ("movie", "tv")]
    try:
        reqs = _seerr("/request", {"filter": "pending", "take": 10, "sort": "added"})
        out["pending_requests"] = reqs.get("pageInfo", {}).get("results", len(reqs.get("results", [])))
    except Exception as e:  # noqa: BLE001
        out["pending_requests_error"] = str(e)[:120]
    return out


def _jellyfin_new() -> list[dict[str, Any]]:
    res = get_json(
        f"{JELLYFIN_URL}/Items",
        params={
            "Recursive": "true",
            "IncludeItemTypes": "Movie,Episode",
            "SortBy": "DateCreated",
            "SortOrder": "Descending",
            "Limit": 60,
            "Fields": "DateCreated,ProductionYear,ProviderIds",
        },
        headers={"Authorization": f'MediaBrowser Token="{env("JELLYFIN_API_KEY")}"'},
    )
    cutoff = now() - timedelta(hours=25)
    movies: list[dict[str, Any]] = []
    shows: dict[str, dict[str, Any]] = {}
    for it in res.get("Items", []):
        created = parse_iso(it.get("DateCreated"))
        if not created or created < cutoff:
            continue
        if it.get("Type") == "Movie":
            movies.append({"title": it.get("Name"), "year": it.get("ProductionYear"), "url": seerr_url("movie", (it.get("ProviderIds") or {}).get("Tmdb"))})
        else:
            s = shows.setdefault(it.get("SeriesName") or "?", {"show": it.get("SeriesName"), "episodes": 0, "latest": "", "series_id": it.get("SeriesId")})
            s["episodes"] += 1
            code = f"S{it.get('ParentIndexNumber', 0):02d}E{it.get('IndexNumber', 0):02d}"
            s["latest"] = max(s["latest"], code)
    ids = [s["series_id"] for s in shows.values() if s.get("series_id")]
    if ids:  # episodes don't carry the series' TMDB id → look the series up once
        series = get_json(f"{JELLYFIN_URL}/Items", params={"Ids": ",".join(ids), "Fields": "ProviderIds"},
                          headers={"Authorization": f'MediaBrowser Token="{env("JELLYFIN_API_KEY")}"'})
        tmdb = {it["Id"]: (it.get("ProviderIds") or {}).get("Tmdb") for it in series.get("Items", [])}
        for s in shows.values():
            s["url"] = seerr_url("tv", tmdb.get(s.pop("series_id", None)))
    return [{"kind": "movie", **m} for m in movies] + [{"kind": "show", **s} for s in shows.values()]


def _sonarr_week() -> list[dict[str, Any]]:
    start, end = today(), today() + timedelta(days=7)
    eps = get_json(
        f"{SONARR_URL}/api/v3/calendar",
        params={"start": start.isoformat(), "end": end.isoformat(), "includeSeries": "true"},
        headers={"X-Api-Key": env("SONARR_API_KEY")},
    )
    out = []
    for e in eps:
        air = parse_iso(e.get("airDateUtc"))
        out.append(
            {
                "show": (e.get("series") or {}).get("title"),
                "url": seerr_url("tv", (e.get("series") or {}).get("tmdbId")),
                "code": f"S{e.get('seasonNumber', 0):02d}E{e.get('episodeNumber', 0):02d}",
                "title": e.get("title"),
                "air": air.strftime("%a %d %b %H:%M") if air else e.get("airDate"),
                "date": air.date().isoformat() if air else e.get("airDate"),
                "downloaded": e.get("hasFile"),
            }
        )
    return sorted(out, key=lambda x: x["date"] or "")[:20]


def _radarr_week() -> list[dict[str, Any]]:
    start, end = today(), today() + timedelta(days=7)
    movies = get_json(
        f"{RADARR_URL}/api/v3/calendar",
        params={"start": start.isoformat(), "end": end.isoformat()},
        headers={"X-Api-Key": env("RADARR_API_KEY")},
    )
    lo, hi = start.isoformat(), end.isoformat()
    out = []
    for m in movies:  # Radarr matches any release date (cinema/physical too); keep only digital dates inside the window
        digital = (m.get("digitalRelease") or "")[:10]
        if lo <= digital <= hi:
            out.append({"title": m.get("title"), "year": m.get("year"), "digital": digital, "downloaded": m.get("hasFile"), "url": seerr_url("movie", m.get("tmdbId"))})
    return out[:15]


def collect() -> dict[str, Any]:
    out: dict[str, Any] = {"errors": []}
    for name, fn in {"seerr": _trending, "new_on_jellyfin": _jellyfin_new, "airing_this_week": _sonarr_week, "movies_this_week": _radarr_week}.items():
        try:
            out[name] = fn()
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{name}: {e}"[:160])
    return out
