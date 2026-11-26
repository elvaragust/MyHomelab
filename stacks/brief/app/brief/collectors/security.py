"""Major vulnerabilities only: CISA KEV additions, NVD critical (last 24 h) with EPSS, GitHub critical
advisories, and CVE IDs that several security outlets are talking about. Anything touching the software
watchlist is flagged regardless of score."""
from __future__ import annotations

import logging
import re
import time
from datetime import timedelta
from typing import Any

import feedparser

from .. import db
from ..config import SOFTWARE_WATCHLIST, env, now, today, yesterday
from ..util import get_json, get_text, strip_html, struct_to_dt

log = logging.getLogger("brief.security")

CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.I)
NEWS_FEEDS = {
    "BleepingComputer": "https://www.bleepingcomputer.com/feed/",
    "The Hacker News": "https://feeds.feedburner.com/TheHackersNews",
    "The Record": "https://therecord.media/feed/",
    "Krebs on Security": "https://krebsonsecurity.com/feed/",
    "Dark Reading": "https://www.darkreading.com/rss.xml",
    "SANS ISC": "https://isc.sans.edu/rssfeed_full.xml",
    "NCSC UK": "https://www.ncsc.gov.uk/api/1/services/v1/news-rss-feed.xml",
}


def _watch_hits(text: str) -> list[str]:
    t = (text or "").lower()
    return [s for s in SOFTWARE_WATCHLIST if re.search(rf"(?<![a-z0-9]){re.escape(s)}(?![a-z0-9])", t)]


def _kev() -> list[dict[str, Any]]:
    data = get_json("https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json")
    cutoff = yesterday().isoformat()  # brief runs at 07:00 → "new" = added yesterday or overnight
    out = []
    for v in data.get("vulnerabilities", []):
        if v.get("dateAdded", "") >= cutoff:
            out.append(
                {
                    "id": v["cveID"],
                    "title": f"{v.get('vendorProject')} {v.get('product')}: {v.get('vulnerabilityName')}",
                    "summary": strip_html(v.get("shortDescription"), 260),
                    "url": f"https://www.cisa.gov/known-exploited-vulnerabilities-catalog?search_api_fulltext={v['cveID']}",
                    "kev_added": v.get("dateAdded"),
                    "ransomware": v.get("knownRansomwareCampaignUse"),
                    "sources": ["CISA KEV"],
                }
            )
    return out


def _nvd() -> list[dict[str, Any]]:
    start = f"{yesterday().isoformat()}T00:00:00.000"
    end = now().strftime("%Y-%m-%dT%H:%M:%S.000")
    headers = {"apiKey": env("NVD_API_KEY")} if env("NVD_API_KEY") else {}
    out: dict[str, dict[str, Any]] = {}
    for sev_param in ("cvssV3Severity", "cvssV4Severity"):
        try:
            data = get_json(
                "https://services.nvd.nist.gov/rest/json/cves/2.0",
                params={"pubStartDate": start, "pubEndDate": end, sev_param: "CRITICAL", "resultsPerPage": 200},
                headers=headers,
            )
        except Exception as e:  # noqa: BLE001
            log.warning("nvd %s: %s", sev_param, e)
            continue
        for item in data.get("vulnerabilities", []):
            c = item.get("cve", {})
            cid = c.get("id")
            if not cid or cid in out:
                continue
            desc = next((d["value"] for d in c.get("descriptions", []) if d.get("lang") == "en"), "")
            metrics = c.get("metrics", {})
            score = None
            for key in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30"):
                if metrics.get(key):
                    score = metrics[key][0].get("cvssData", {}).get("baseScore")
                    break
            out[cid] = {
                "id": cid,
                "title": desc[:110],
                "summary": strip_html(desc, 260),
                "url": f"https://nvd.nist.gov/vuln/detail/{cid}",
                "cvss": score,
                "published": c.get("published"),
                "sources": ["NVD"],
            }
        if not headers:
            time.sleep(7)  # 5 requests / 30 s without a key
    return list(out.values())


def _github() -> list[dict[str, Any]]:
    data = get_json(
        "https://api.github.com/advisories",
        params={"severity": "critical", "published": f">={yesterday().isoformat()}", "per_page": 50},
        headers={"Accept": "application/vnd.github+json"},
    )
    out = []
    for a in data:
        pkgs = sorted({f"{v['package']['ecosystem']}/{v['package']['name']}" for v in a.get("vulnerabilities", []) if v.get("package")})
        out.append(
            {
                "id": a.get("cve_id") or a.get("ghsa_id"),
                "title": a.get("summary"),
                "summary": strip_html(a.get("description"), 240),
                "url": a.get("html_url"),
                "cvss": (a.get("cvss") or {}).get("score"),
                "packages": pkgs[:6],
                "sources": ["GitHub Advisory"],
            }
        )
    return out


def _news() -> tuple[list[dict[str, Any]], dict[str, set[str]]]:
    since = now() - timedelta(hours=36)
    headlines, mentions = [], {}
    for outlet, url in NEWS_FEEDS.items():
        try:
            feed = feedparser.parse(get_text(url))
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", outlet, e)
            continue
        for e in feed.entries[:15]:
            dt = struct_to_dt(e.get("published_parsed") or e.get("updated_parsed"))
            if dt and dt < since:
                continue
            text = f"{e.get('title', '')} {e.get('summary', '')}"
            ids = {m.upper() for m in CVE_RE.findall(text)}
            for cid in ids:
                mentions.setdefault(cid, set()).add(outlet)
            headlines.append(
                {"outlet": outlet, "title": e.get("title"), "url": e.get("link"), "summary": strip_html(e.get("summary"), 200), "cves": sorted(ids), "watch": _watch_hits(text)}
            )
    return headlines, mentions


def _epss(ids: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    ids = [i for i in ids if i.upper().startswith("CVE-")]
    for i in range(0, len(ids), 100):
        try:
            data = get_json("https://api.first.org/data/v1/epss", params={"cve": ",".join(ids[i : i + 100])})
            for row in data.get("data", []):
                out[row["cve"]] = float(row.get("epss") or 0)
        except Exception as e:  # noqa: BLE001
            log.warning("epss: %s", e)
    return out


def collect() -> dict[str, Any]:
    errors: list[str] = []
    cand: dict[str, dict[str, Any]] = {}

    def merge(items: list[dict[str, Any]]) -> None:
        for it in items:
            cur = cand.get(it["id"])
            if cur:
                cur["sources"] = sorted(set(cur["sources"]) | set(it["sources"]))
                for k, v in it.items():
                    cur.setdefault(k, v)
            else:
                cand[it["id"]] = dict(it)

    for name, fn in {"kev": _kev, "nvd": _nvd, "github": _github}.items():
        try:
            merge(fn())
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}"[:160])
    headlines, mentions = _news()

    epss = _epss(list(cand) + list(mentions))
    for cid, outlets in mentions.items():
        if cid not in cand:
            cand[cid] = {"id": cid, "title": cid, "summary": "", "url": f"https://nvd.nist.gov/vuln/detail/{cid}", "sources": []}
        cand[cid]["mentioned_by"] = sorted(outlets)

    ranked = []
    for cid, c in cand.items():
        c["epss"] = epss.get(cid)
        c["watchlist"] = _watch_hits(f"{c.get('title')} {c.get('summary')} {' '.join(c.get('packages', []))}")
        n_mentions = len(c.get("mentioned_by", []))
        major = (
            "CISA KEV" in c["sources"]
            or bool(c["watchlist"])
            or ((c.get("cvss") or 0) >= 9 and ((c["epss"] or 0) >= 0.5 or n_mentions >= 2))
            or n_mentions >= 2
        )
        if not major:
            continue
        c["score"] = (
            (100 if "CISA KEV" in c["sources"] else 0)
            + (40 if c["watchlist"] else 0)
            + round((c["epss"] or 0) * 50)
            + 10 * n_mentions
            + (c.get("cvss") or 0)
        )
        ranked.append(c)
    ranked.sort(key=lambda c: -c["score"])
    ranked = ranked[:15]

    already = db.mark_seen([f"cve:{c['id']}" for c in ranked], today().isoformat())
    for c in ranked:
        c["reported_before"] = f"cve:{c['id']}" in already

    return {
        "major": ranked,
        "n_candidates": len(cand),
        "headlines": headlines[:45],  # security news (main content of the section)
        "watchlist": SOFTWARE_WATCHLIST,
        "errors": errors,
    }
