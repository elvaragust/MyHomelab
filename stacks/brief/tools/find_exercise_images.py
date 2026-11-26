"""Collect candidate photos per exercise (free-exercise-db frames + Wikimedia Commons + Openverse), filtered by
title tokens. Writes a candidates JSON for manual review; the reviewed list goes into exercise_media.json "images".
Run: python3 -I find_exercise_images.py <exercises.json from free-exercise-db> <out.json>
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "homelab-brief/1 (personal training log; image curation)"}
EXDB = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises"
BLOCK = {"phicen", "doll", "figure", "toy", "tbleague", "lego", "vase", "jar", "glass", "museum", "advent", "cartoon", "drawing"}

# key -> (search query, tokens that must all appear in the title)
QUERIES = {
    "trap_bar_dl": ("trap bar deadlift", ["trap", "deadlift"]),
    "hip_thrust": ("barbell hip thrust", ["hip", "thrust"]),
    "bss": ("bulgarian split squat", ["split", "squat"]),
    "ham_curl": ("seated leg curl machine", ["leg", "curl"]),
    "pallof": ("pallof press", ["pallof"]),
    "suitcase_hold": ("suitcase carry dumbbell", ["suitcase"]),
    "db_bench": ("dumbbell bench press", ["dumbbell", "press"]),
    "cs_row": ("chest supported row", ["row"]),
    "landmine": ("landmine press", ["landmine"]),
    "lat_pd": ("lat pulldown", ["pulldown"]),
    "face_pull": ("face pull exercise", ["face", "pull"]),
    "dead_bug": ("dead bug exercise", ["dead", "bug"]),
    "goblet": ("goblet squat", ["goblet", "squat"]),
    "step_up": ("dumbbell step up exercise", ["step"]),
    "sl_rdl": ("single leg romanian deadlift", ["single", "deadlift"]),
    "calf": ("standing calf raise", ["calf", "raise"]),
    "farmer_hold": ("farmer's walk dumbbells", ["farmer"]),
    "side_plank_load": ("side plank", ["side", "plank"]),
    "pullup": ("pull-up exercise", ["pull"]),
    "seated_press": ("seated dumbbell shoulder press", ["shoulder", "press"]),
    "cable_row": ("cable row", ["cable", "row"]),
    "pushup": ("push-up exercise", ["push"]),
    "stir_pot": ("plank exercise", ["plank"]),
    "curl_up": ("mcgill curl up", ["curl"]),
    "side_plank": ("side plank", ["side", "plank"]),
    "bird_dog": ("bird dog exercise", ["bird", "dog"]),
}


def get(url: str, params: dict) -> dict:
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=UA)
    for attempt in range(4):
        time.sleep(2)
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            time.sleep(15 * (attempt + 1))
    raise RuntimeError("unreachable")


def ok_title(title: str, must: list[str]) -> bool:
    t = title.lower().replace("-", " ").replace("_", " ")
    return all(m in t for m in must) and not any(b in t for b in BLOCK)


def commons(q: str, must: list[str]) -> list[dict]:
    try:
        d = get("https://commons.wikimedia.org/w/api.php", {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                "gsrsearch": f"{q} filetype:bitmap", "gsrlimit": 15, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 800})
    except Exception as e:  # noqa: BLE001
        print("commons", q, e, file=sys.stderr)
        return []
    out = []
    for p in sorted((d.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
        ii = (p.get("imageinfo") or [{}])[0]
        if ok_title(p.get("title", ""), must) and ii.get("thumburl"):
            lic = ((ii.get("extmetadata") or {}).get("LicenseShortName") or {}).get("value", "")
            out.append({"url": ii["thumburl"], "title": p["title"], "credit": f"Wikimedia Commons · {lic}", "page": ii.get("descriptionurl")})
    return out


def openverse(q: str, must: list[str]) -> list[dict]:
    try:
        d = get("https://api.openverse.org/v1/images/", {"q": q, "page_size": 20, "mature": "false"})
    except Exception as e:  # noqa: BLE001
        print("openverse", q, e, file=sys.stderr)
        return []
    return [{"url": r["url"], "title": r.get("title", ""), "credit": f"{r.get('creator') or r.get('source')} · {(r.get('license') or '').upper()}", "page": r.get("foreign_landing_url")}
            for r in d.get("results", []) if r.get("url") and ok_title(r.get("title", ""), must) and (r.get("width") or 0) >= 500]


def main() -> None:
    db = {e["id"]: e for e in json.load(open(sys.argv[1]))}
    media = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else {"exercises": {}}
    out = {}
    for key, (q, must) in QUERIES.items():
        cands = []
        m = media["exercises"].get(key) or {}
        if m.get("id") in db:
            cands += [{"url": f"{EXDB}/{m['id']}/{i}.jpg", "title": f"{m['id']} frame {i}", "credit": "free-exercise-db · public domain", "page": None}
                      for i in range(len(db[m["id"]]["images"]))]
        seen = {c["url"] for c in cands}
        for c in commons(q, must) + openverse(q, must):
            if c["url"] not in seen:
                cands.append(c)
                seen.add(c["url"])
        out[key] = cands[:10]
        print(f"{key}: {len(cands)} candidates")
    json.dump(out, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
