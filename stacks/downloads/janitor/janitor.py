"""Homelab janitor — asks in Discord whether to delete media that has been on disk for a year.

Once a day it lists every movie (Radarr) and show (Sonarr) whose newest file is older than AGE_DAYS,
watched or not, and posts it to the #homelab-alerts channel with three buttons:
  🗑️ Delete           → confirm → Radarr/Sonarr delete incl. files, Seerr request cleared (can be re-requested)
  ⏳ Keep 1 more year → asked again in a year
  📌 Keep forever     → never asked again
Answers live in /state/state.json. Buttons keep working across restarts (persistent custom_ids).

Manual: `docker exec janitor python /app/janitor.py --list`       → show ages, nothing posted
        `docker exec janitor sh -c 'echo movie:12 > /state/ask-now'` → ask about one item right away
"""
import asyncio
import datetime as dt
import json
import logging
import os
import sys

import aiohttp
import discord

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("janitor")

AGE_DAYS = int(os.environ.get("AGE_DAYS", "365"))
CHECK_EVERY_HOURS = int(os.environ.get("CHECK_EVERY_HOURS", "24"))
MAX_POSTS_PER_RUN = int(os.environ.get("MAX_POSTS_PER_RUN", "10"))
STATE_FILE = "/state/state.json"
ASK_NOW_FILE = "/state/ask-now"
RADARR = ("http://radarr:7878", os.environ["RADARR_API_KEY"])
SONARR = ("http://sonarr:8989", os.environ["SONARR_API_KEY"])
SEERR = ("http://seerr:5055", os.environ.get("SEERR_API_KEY", ""))
WEBHOOK = os.environ["DISCORD_ALERT_WEBHOOK"]  # only used to find the alert channel's id

session: aiohttp.ClientSession | None = None


# ---------- state ----------
def load_state() -> dict:
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_state(state: dict) -> None:
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, STATE_FILE)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


# ---------- *arr APIs ----------
async def api(target, method, path, **kw):
    base, key = target
    async with session.request(method, base + path, headers={"X-Api-Key": key},
                               timeout=aiohttp.ClientTimeout(total=120), **kw) as r:
        if r.status >= 400:
            raise RuntimeError(f"{method} {path} → HTTP {r.status}: {(await r.text())[:200]}")
        return await r.json() if r.content_type == "application/json" else None


def poster(images) -> str | None:
    for img in images or []:
        if img.get("coverType") == "poster" and img.get("remoteUrl"):
            return img["remoteUrl"]
    return None


async def library() -> list[dict]:
    """All movies/shows that have files, with the date of their newest file."""
    items = []
    for m in await api(RADARR, "GET", "/api/v3/movie"):
        f = m.get("movieFile")
        if not m.get("hasFile") or not f:
            continue
        items.append({"key": f"movie:{m['id']}", "kind": "movie", "id": m["id"],
                      "title": f"{m['title']} ({m.get('year', '?')})", "added": parse_ts(f["dateAdded"]),
                      "size": f.get("size", 0), "poster": poster(m.get("images"))})
    for s in await api(SONARR, "GET", "/api/v3/series"):
        if not (s.get("statistics") or {}).get("episodeFileCount"):
            continue
        files = await api(SONARR, "GET", f"/api/v3/episodefile?seriesId={s['id']}")
        if not files:
            continue
        items.append({"key": f"series:{s['id']}", "kind": "series", "id": s["id"],
                      "title": f"{s['title']} ({s.get('year', '?')})",
                      "added": max(parse_ts(f["dateAdded"]) for f in files),
                      "size": s["statistics"].get("sizeOnDisk", 0), "poster": poster(s.get("images"))})
    return items


def due_at(item: dict, entry: dict) -> dt.datetime | None:
    """When to ask about this item (None = never)."""
    if entry.get("forever"):
        return None
    when = item["added"] + dt.timedelta(days=AGE_DAYS)
    if entry.get("keep_until"):
        when = max(when, parse_ts(entry["keep_until"]))
    return when


async def seerr_clear(kind: str, tmdb_id) -> None:
    """Forget the request in Seerr so the title can be requested again later."""
    if not tmdb_id or not SEERR[1]:
        return
    try:
        info = await api(SEERR, "GET", f"/api/v1/{'movie' if kind == 'movie' else 'tv'}/{tmdb_id}")
        media = (info or {}).get("mediaInfo")
        if media:
            await api(SEERR, "DELETE", f"/api/v1/media/{media['id']}")
    except Exception as e:  # not fatal — Seerr's nightly availability sync catches up anyway
        log.warning("Seerr cleanup failed for %s %s: %s", kind, tmdb_id, e)


async def delete_item(kind: str, item_id: int) -> None:
    if kind == "movie":
        m = await api(RADARR, "GET", f"/api/v3/movie/{item_id}")
        await api(RADARR, "DELETE", f"/api/v3/movie/{item_id}",
                  params={"deleteFiles": "true", "addImportExclusion": "false"})
        await seerr_clear("movie", m.get("tmdbId"))
    else:
        s = await api(SONARR, "GET", f"/api/v3/series/{item_id}")
        await api(SONARR, "DELETE", f"/api/v3/series/{item_id}",
                  params={"deleteFiles": "true", "addImportListExclusion": "false"})
        await seerr_clear("tv", s.get("tmdbId"))


# ---------- Discord ----------
ACTIONS = {
    "del": ("Delete", discord.ButtonStyle.danger, "🗑️"),
    "keep": ("Keep 1 more year", discord.ButtonStyle.secondary, "⏳"),
    "forever": ("Keep forever", discord.ButtonStyle.success, "📌"),
}


def finish_embed(message: discord.Message, text: str, color: int) -> discord.Embed:
    embed = message.embeds[0] if message.embeds else discord.Embed(title="(item)")
    embed.color = color
    embed.add_field(name="Decision", value=text, inline=False)
    return embed


class ActionButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"janitor:(?P<action>del|keep|forever):(?P<kind>movie|series):(?P<id>\d+)"):
    def __init__(self, action: str, kind: str, item_id: int):
        label, style, emoji = ACTIONS[action]
        super().__init__(discord.ui.Button(label=label, style=style, emoji=emoji,
                                           custom_id=f"janitor:{action}:{kind}:{item_id}"))
        self.action, self.kind, self.item_id = action, kind, int(item_id)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], match["kind"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        key = f"{self.kind}:{self.item_id}"
        if self.action == "del":
            title = interaction.message.embeds[0].title if interaction.message.embeds else key
            await interaction.response.send_message(
                f"Really delete **{title}** and all its files?", ephemeral=True,
                view=ConfirmDelete(self.kind, self.item_id, interaction.message))
            return
        state = load_state()
        if self.action == "keep":
            until = now() + dt.timedelta(days=365)
            state[key] = {"keep_until": until.isoformat()}
            text = f"⏳ Kept by {interaction.user.mention} — asking again <t:{int(until.timestamp())}:D>"
            color = 0x95A5A6
        else:
            state[key] = {"forever": True}
            text = f"📌 Kept forever by {interaction.user.mention}"
            color = 0x2ECC71
        save_state(state)
        await interaction.response.edit_message(embed=finish_embed(interaction.message, text, color), view=None)
        log.info("%s → %s by %s", key, self.action, interaction.user)


class ConfirmDelete(discord.ui.View):
    def __init__(self, kind: str, item_id: int, message: discord.Message):
        super().__init__(timeout=120)
        self.kind, self.item_id, self.message = kind, item_id, message

    @discord.ui.button(label="Yes, delete", style=discord.ButtonStyle.danger, emoji="🗑️")
    async def yes(self, interaction: discord.Interaction, button):
        await interaction.response.edit_message(content="Deleting…", view=None)
        key = f"{self.kind}:{self.item_id}"
        try:
            await delete_item(self.kind, self.item_id)
        except Exception as e:
            log.exception("delete %s failed", key)
            await interaction.edit_original_response(content=f"❌ Delete failed: {e}")
            return
        state = load_state()
        state.pop(key, None)
        save_state(state)
        text = f"🗑️ Deleted by {interaction.user.mention} <t:{int(now().timestamp())}:D>"
        await self.message.edit(embed=finish_embed(self.message, text, 0xE74C3C), view=None)
        await interaction.edit_original_response(content="Deleted ✅")
        log.info("%s deleted by %s", key, interaction.user)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, button):
        await interaction.response.edit_message(content="Cancelled — nothing deleted.", view=None)


async def ask(channel, item: dict, state: dict) -> None:
    days = (now() - item["added"]).days
    embed = discord.Embed(
        title=f"{'🎬' if item['kind'] == 'movie' else '📺'} {item['title']}",
        description=(f"On the server since <t:{int(item['added'].timestamp())}:D> ({days} days)\n"
                     f"Size: **{item['size'] / 1e9:.1f} GB**\n\nDelete it or keep it?"),
        color=0xE67E22)
    if item["poster"]:
        embed.set_thumbnail(url=item["poster"])
    view = discord.ui.View(timeout=None)
    for action in ACTIONS:
        view.add_item(ActionButton(action, item["kind"], item["id"]))
    msg = await channel.send(embed=embed, view=view)
    state[item["key"]] = {**state.get(item["key"], {}), "pending": True, "message_id": msg.id,
                          "asked": now().isoformat()}
    save_state(state)
    log.info("asked about %s (%s)", item["key"], item["title"])


async def run_check(channel, only: set[str] | None = None) -> None:
    state = load_state()
    items = await library()
    posted = 0
    for item in sorted(items, key=lambda i: i["added"]):
        entry = state.get(item["key"], {})
        if only is not None:
            if item["key"] in only:
                await ask(channel, item, state)
            continue
        when = due_at(item, entry)
        if entry.get("pending") or when is None or now() < when:
            continue
        if posted >= MAX_POSTS_PER_RUN:
            log.info("post limit reached — the rest are asked next run")
            break
        await ask(channel, item, state)
        posted += 1
    # forget answers for items that no longer exist
    keys = {i["key"] for i in items}
    for k in [k for k in state if k not in keys]:
        state.pop(k)
    save_state(state)


class Janitor(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())

    async def setup_hook(self):
        global session
        session = aiohttp.ClientSession()
        self.add_dynamic_items(ActionButton)
        asyncio.create_task(self.scheduler())

    async def scheduler(self):
        await self.wait_until_ready()
        async with session.get(WEBHOOK) as r:
            channel_id = int((await r.json())["channel_id"])
        channel = await self.fetch_channel(channel_id)
        log.info("ready as %s, posting to #%s (age limit %d days)", self.user, channel.name, AGE_DAYS)
        next_full = now()
        while True:
            try:
                if os.path.exists(ASK_NOW_FILE):
                    with open(ASK_NOW_FILE) as f:
                        only = {line.strip() for line in f if line.strip()}
                    os.remove(ASK_NOW_FILE)
                    await run_check(channel, only)
                if now() >= next_full:
                    await run_check(channel)
                    next_full = now() + dt.timedelta(hours=CHECK_EVERY_HOURS)
            except Exception:
                log.exception("check failed")
            await asyncio.sleep(60)


async def list_only():
    global session
    async with aiohttp.ClientSession() as s:
        session = s
        state = load_state()
        for item in sorted(await library(), key=lambda i: i["added"]):
            entry = state.get(item["key"], {})
            when = due_at(item, entry)
            status = ("pending answer" if entry.get("pending") else "keep forever" if when is None
                      else f"ask on {when:%Y-%m-%d}")
            print(f"{item['key']:<12} {item['added']:%Y-%m-%d}  {item['size'] / 1e9:7.1f} GB  "
                  f"{status:<22} {item['title']}")


if __name__ == "__main__":
    if "--list" in sys.argv:
        asyncio.run(list_only())
    else:
        Janitor().run(os.environ["JANITOR_DISCORD_TOKEN"], log_handler=None)
