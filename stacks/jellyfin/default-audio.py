#!/usr/bin/env python3
"""Default Jellyfin users to English audio (falls back to the file's default track if no English).

Jellyfin has no server-wide default for this, so it's a per-user setting.
  python3 -I stacks/jellyfin/default-audio.py         # only users with no audio preference yet (new users)
  python3 -I stacks/jellyfin/default-audio.py --all   # force on every user
Needs JELLYFIN_API_KEY in /srv/homelab/.env.
"""
import json, sys, urllib.request

LANG = "eng"
env = dict(l.strip().split("=", 1) for l in open("/srv/homelab/.env") if "=" in l and not l.startswith("#"))
B = "https://jellyfin.example.com"
H = {"Authorization": f'MediaBrowser Token="{env["JELLYFIN_API_KEY"]}"', "Content-Type": "application/json"}


def req(method, path, body=None):
    r = urllib.request.Request(B + path, method=method, headers=H,
                               data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(r) as f:
        t = f.read()
        return json.loads(t) if t else None


force = "--all" in sys.argv
for u in req("GET", "/Users"):
    c = u["Configuration"]
    if not force and c.get("AudioLanguagePreference"):
        print(f"{u['Name']}: keeps {c['AudioLanguagePreference']}")
        continue
    c["AudioLanguagePreference"] = LANG
    c["PlayDefaultAudioTrack"] = False
    req("POST", f"/Users/{u['Id']}/Configuration", c)
    print(f"{u['Name']}: set {LANG}")
