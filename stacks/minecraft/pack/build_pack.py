#!/usr/bin/env python3
"""Build the homelab modpack: Better MC [NEOFORGE] BMC5 + Create Aeronautics.

BMC5 ships NeoForge 21.1.176 and ScalableLux; Create Aeronautics needs NeoForge >= 21.1.228 and is
incompatible with ScalableLux. So: take the BMC5 .mrpack, bump NeoForge, drop ScalableLux, add the extra
mods (+ their required dependencies) from Modrinth, and write a new .mrpack.

The SAME file is used by the server (mounted at /packs) and imported by players into the Modrinth App
(Modrinth App → + → Import → the .mrpack). Bump PACK_VERSION whenever anything here changes.

Usage: python3 build_pack.py [output_dir]   (default /srv/games/packs)
"""
import hashlib
import io
import json
import re
import struct
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BASE_PACK = "better-mc-neoforge-bmc5"
BASE_VERSION = "v31"
MC_VERSION = "1.21.1"
NEOFORGE = "21.1.228"            # minimum required by Create Aeronautics / Sable
EXTRA_MODS = ["create", "sable", "create-aeronautics"]
REMOVE = [r"scalablelux",        # incompatible with Sable (Create Aeronautics' physics)
          r"packanalytics",      # pack telemetry — phones home, not needed
          # Sodium 0.6-era add-ons with no release for Sodium 0.8 (needed by Sable) — cosmetic/options only
          r"sodiumoptionsapi", r"sodiumoptionsmodcompat", r"sodiumextras",
          r"sodiumdynamiclights", r"sodiumleafculling", r"immersivelanterns",
          # Title-screen layout shown when FTB Library (CurseForge-only) is missing: "download these mods
          # manually" + ~15 CurseForge links. Not needed — the server doesn't have them either.
          r"fancymenu/customization/noftbquests\.txt"]
SERVER_NAME, SERVER_ADDRESS = "Homelab", "mc.example.com"   # pre-filled in players' Multiplayer list
# Pack mods too old for the newer NeoForge → replaced with their latest NeoForge 1.21.1 release.
# Every pack mod that depends on one of these is updated too (Moonlight 3.x breaks its 2.x addons).
UPDATE = ["moonlight",
          "sodium",                         # Sable needs >= 0.8.12 (client-side)
          "xaeros-world-map", "xaeros-minimap",  # Create needs World Map >= 1.40.2
          "open-parties-and-claims"]          # new Xaero maps need OPAC >= 0.32.4
PACK_NAME = "Homelab BMC5 + Aeronautics"
PACK_VERSION = "v31-aero7"

API = "https://api.modrinth.com/v2"
UA = {"User-Agent": "homelab-pack-builder/1.0 (github.com/elvaragust/MyHomelab)"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def api(path: str, **params):
    q = "?" + urllib.parse.urlencode({k: json.dumps(v) for k, v in params.items()}) if params else ""
    return json.loads(get(f"{API}{path}{q}"))


def project_id_of(file_entry: dict) -> str | None:
    m = re.search(r"/data/([A-Za-z0-9]+)/versions/", file_entry["downloads"][0])
    return m.group(1) if m else None


def servers_dat(name: str, address: str) -> bytes:
    """Minimal uncompressed NBT for .minecraft/servers.dat with one server entry."""
    def tag_str(key, val):
        k, v = key.encode(), val.encode()
        return b"\x08" + struct.pack(">H", len(k)) + k + struct.pack(">H", len(v)) + v
    entry = tag_str("name", name) + tag_str("ip", address) + b"\x00"
    servers = b"\x09" + struct.pack(">H", 7) + b"servers" + b"\x0a" + struct.pack(">i", 1) + entry
    return b"\x0a" + struct.pack(">H", 0) + servers + b"\x00"


def best_version(project: str) -> dict:
    versions = api(f"/project/{project}/version", loaders=["neoforge"], game_versions=[MC_VERSION])
    releases = [v for v in versions if v["version_type"] == "release"] or versions
    if not releases:
        sys.exit(f"no NeoForge {MC_VERSION} version of {project}")
    return releases[0]


def main():
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/srv/games/packs")
    out_dir.mkdir(parents=True, exist_ok=True)

    base = next(v for v in api(f"/project/{BASE_PACK}/version") if v["version_number"] == BASE_VERSION)
    mrpack = get(next(f for f in base["files"] if f["primary"])["url"])
    src = zipfile.ZipFile(io.BytesIO(mrpack))
    index = json.loads(src.read("modrinth.index.json"))

    assert index["dependencies"]["minecraft"] == MC_VERSION
    index["dependencies"]["neoforge"] = NEOFORGE
    before = len(index["files"])
    index["files"] = [f for f in index["files"]
                      if not any(re.search(p, f["path"], re.I) for p in REMOVE)]
    removed = before - len(index["files"])

    # Which pack mods depend on what (Modrinth lookup by file hash)
    by_hash = {f["hashes"]["sha1"]: f for f in index["files"]}
    req = urllib.request.Request(f"{API}/version_files", method="POST", headers={**UA, "Content-Type": "application/json"},
                                 data=json.dumps({"hashes": list(by_hash), "algorithm": "sha1"}).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        versions = json.loads(r.read())
    deps_of = {v["project_id"]: {d["project_id"] for d in v["dependencies"] if d.get("project_id")}
               for v in versions.values()}
    update_ids = {api(f"/project/{p}")["id"] for p in UPDATE}
    changed = True
    while changed:  # transitive: anything depending on an updated mod gets updated as well
        extra = {pid for pid, deps in deps_of.items() if deps & update_ids} - update_ids
        changed = bool(extra)
        update_ids |= extra

    updated = []
    for pid in update_ids:
        old = [f for f in index["files"] if project_id_of(f) == pid]
        if not old:
            continue
        index["files"] = [f for f in index["files"] if f not in old]
        EXTRA_MODS.insert(0, pid)
        updated.append(old[0]["path"].split("/")[-1])

    have = {project_id_of(f) for f in index["files"]}
    queue, added = list(EXTRA_MODS), []
    while queue:
        project = queue.pop(0)
        info = api(f"/project/{project}")
        if info["id"] in have:
            continue
        v = best_version(info["id"])
        f = next((x for x in v["files"] if x["primary"]), v["files"][0])
        index["files"].append({
            "path": f"mods/{f['filename']}",
            "hashes": {"sha1": f["hashes"]["sha1"], "sha512": f["hashes"]["sha512"]},
            "env": {"client": "required", "server": "required"},
            "downloads": [f["url"]],
            "fileSize": f["size"],
        })
        have.add(info["id"])
        added.append(f"{info['slug']} {v['version_number']}")
        queue += [d["project_id"] for d in v["dependencies"]
                  if d["dependency_type"] == "required" and d.get("project_id")]

    index["name"] = PACK_NAME
    index["versionId"] = PACK_VERSION
    index["summary"] = f"Better MC 5 ({BASE_VERSION}) + Create Aeronautics — my homelab server"

    out = out_dir / "homelab-bmc5-aero.mrpack"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if item.filename == "modrinth.index.json":
                continue
            if any(re.search(p, item.filename, re.I) for p in REMOVE):
                continue
            dst.writestr(item, src.read(item))
        dst.writestr("modrinth.index.json", json.dumps(index, indent=1))
        # client-overrides/ is applied by launchers only (not the server)
        dst.writestr("client-overrides/servers.dat", servers_dat(SERVER_NAME, SERVER_ADDRESS))

    sha = hashlib.sha256(out.read_bytes()).hexdigest()[:12]
    print(f"{out}  ({len(index['files'])} mods, -{removed} removed, NeoForge {NEOFORGE}, sha256 {sha})")
    for u in sorted(updated):
        print("  ~ updated (was)", u)
    for a in added:
        print("  +", a)


if __name__ == "__main__":
    main()
