# Daily brief — *Morgunpósturinn*

A personal morning newspaper, one edition per day: weather, calendar + what's coming up, Garmin recovery numbers, phone
screen time, what's new to watch, Iceland + world news with black-and-white photos, major vulnerabilities, tech.
Read it on the tailnet at **https://homelab.your-tailnet.ts.net:8770/** (today) · `/editions/<date>/` · `/archive`.
Discord `#daily-brief` gets a short teaser with the lead headlines and the link at 07:00.
Code: `stacks/brief/`. State: `/srv/appdata/brief/` (sqlite, tokens, one folder per edition under `runs/<date>/`).

```
07:00  brief.timer → brief.service → stacks/brief/run.sh
         1. docker compose exec brief python -m brief collect   → runs/<date>/input.json   (facts)
         2. claude -p --model sonnet … < input.json             → claude.json   (prose + story picks; subscription, no API key)
         3. docker compose exec brief python -m brief deliver   → runs/<date>/index.html + img/*.jpg (edition), Discord teaser
Always-on container `brief` (:8770): serves the editions, POST /ingest for the phone (screen time + Health Connect), GET /healthz.
```

The edition (`app/brief/templates/paper.html.j2`, rendered by `paper.py`): masthead with weather/daylight "ears", the
model's "morning line", lead story, *Innlent* / *Erlent* columns, a personal ledger column (*Dagatal*, *Framundan*,
*Líkaminn*, *Síminn*), then *Öryggi* (security bulletin), *Tækni* (tech wire), *Dagskrá* (listings with posters) and an
Errata box listing any source that failed. Every news story gets a photo: feed thumbnail or the article's `og:image`; if neither exists, an illustration of the
story's subject (model-supplied `image_query` → Wikipedia lead image, else Openverse CC photo, captioned "illus."). All
converted to grayscale newsprint by `images.py` and stored with the edition, so old editions keep working. Name/tagline:
`BRIEF_PAPER_NAME`, `BRIEF_TAGLINE`. `BRIEF_DISCORD_MODE=full` posts every section as Discord embeds instead of the teaser.

Facts (numbers, dates, lists) are rendered from the collected data; the model only writes the interpretation and picks
stories, and must copy URLs verbatim (`prompt.md`, output constrained by `schema.json`). A collector that fails is listed in
the footer — the brief is never skipped because one source is down. `run.sh` fails loudly → `notify-failure@` → `#homelab-alerts`.

## Sources

| Section | Source | Needs |
|---|---|---|
| Today | Open-Meteo (Reykjavík, `BRIEF_LAT/LON`) | — |
| Coming up / Today | Google Calendar + Tasks API (all selected calendars incl. Birthdays, Holidays in Iceland) | one-time OAuth (below) |
| Body | Garmin **official Personal API** (`GARMIN_PERSONAL_API_KEY`) — sleep, Body Battery, stress, steps, RHR, VO₂max, activities | key from Garmin Connect → Settings → Personal API Token |
| Screen time | Life Dashboard Companion (Android, F-Droid) → `POST /ingest`, HMAC `BRIEF_INGEST_SECRET` | app setup (below) |
| Watch | Seerr trending/popular + pending requests, Jellyfin "added in last 25 h", Sonarr/Radarr calendars | existing API keys |
| Iceland | RÚV (is + en), Vísir, mbl.is, Iceland Monitor, Grapevine | — |
| World | BBC, Al Jazeera, DW, France 24, Google News (gl=IS); Guardian API if `GUARDIAN_API_KEY` | — |
| Security news | BleepingComputer, The Hacker News, The Record, Krebs, Dark Reading, SANS ISC, NCSC UK (news first); CVEs from CISA KEV / NVD / EPSS / GitHub only when they hit the software watchlist | — |
| Tech | Hacker News (Algolia, >80 pts), Techmeme, Lobste.rs, Ars Technica, LWN, GitHub trending | — |

"Major" vulnerability = added to KEV, or CVSS ≥ 9 with EPSS ≥ 0.5 or ≥ 2 outlets, or ≥ 2 outlets, or anything matching the
software watchlist (`BRIEF_SOFTWARE`, default list in `config.py`). Already-reported CVEs are remembered (`seen_items`).

## Owner setup (one-time)

### 1. systemd timer
```bash
sudo -v
sudo ln -sf /srv/homelab/stacks/brief/brief.service /srv/homelab/stacks/brief/brief.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now brief.timer
systemctl list-timers brief.timer
```

### 2. Phone webhook on the tailnet (HTTPS so the app doesn't need "allow plain HTTP")
```bash
sudo tailscale serve --bg --https=8770 http://127.0.0.1:8770
```
URL: `https://homelab.your-tailnet.ts.net:8770/ingest` (needs HTTPS certificates enabled in the tailnet DNS settings; if that
is off, use `--http=8770` and enable "Allow plain HTTP webhooks" in the app).

### 3. Life Dashboard Companion (phone)
Install from F-Droid (`com.owen282000.lifedashboard`). Permissions: Usage access (screen time) + Health Connect read
(steps, distance, sleep, heart rate — Garmin Connect syncs these into Health Connect). Destination: **Webhook** →
URL above, **signing secret** = `BRIEF_INGEST_SECRET` from `.env`. Data: Screen Time + Health Connect. Schedule: every
60 min or a fixed time such as 06:30 (the brief reads at 07:00). "Send history" 30 days once, to fill the 7-day averages.
Check: `docker compose logs brief | grep ingest`.

### 4. Google Calendar + Tasks (read-only)
1. [console.cloud.google.com](https://console.cloud.google.com) → the existing `<gcp-project>` project is fine (or a new one)
   → **APIs & Services → Library** → enable *Google Calendar API* and *Google Tasks API*.
2. **Google Auth Platform → Audience**: user type External, then **Publish app** (status "In production"). An app left in
   "Testing" gets refresh tokens that die after 7 days. The "unverified app" warning on the consent screen is expected.
3. **Clients → Create client → Desktop app** → copy Client ID + secret into `.env` as `GOOGLE_CLIENT_ID` /
   `GOOGLE_CLIENT_SECRET`, then `cd /srv/homelab && docker compose up -d brief`.
4. From the laptop (so Google's `localhost` redirect reaches the container): `ssh -L 8089:127.0.0.1:8089 homelab`, and in
   that shell `cd /srv/homelab && docker compose exec brief python -m brief google-auth` → open the printed URL in the
   laptop browser → approve. Token lands in `/srv/appdata/brief/google-token.json` (owner-only; backed up with appdata).
5. In Google Calendar, make sure **Birthdays** is shown and add **Holidays in Iceland** (Other calendars → Browse calendars
   of interest). Both then appear in "Coming up" automatically.
Test: `docker compose exec brief python -m brief collect --only calendar --stdout --pretty`.

### 5. Garmin
`GARMIN_PERSONAL_API_KEY` in `.env` (Garmin Connect web → Settings → Personal API Token). The bearer token is cached in
`/srv/appdata/brief/garmin-bearer-token.json` and refreshed automatically. Walks and gym sessions only count if they are
recorded as activities on the watch (start Walk / Strength); steps and Body Battery work regardless. No sleep/HRV for a
night = watch charging or off the wrist — the brief shows the previous night and says so, it is not an error.

## Operating
```bash
cd /srv/homelab
./stacks/brief/run.sh --dry-run                 # full run, prints embeds instead of posting
./stacks/brief/run.sh --skip-collect --skip-model --dry-run   # re-render today's run after a render change
docker compose exec brief python -m brief collect --only weather,news --stdout --pretty
docker compose exec brief python -m brief garmin-test       # raw Garmin shapes
journalctl -u brief.service -n 50
BRIEF_MODEL=opus ./stacks/brief/run.sh          # other model for one run (default sonnet)
```
Run artifacts: `/srv/appdata/brief/runs/<date>/{input,claude,embeds}.json`. Model usage shows in the footer embed.
The model is called from the empty dir `/srv/appdata/brief/claude-cwd` with `--tools ""` so no CLAUDE.md/memory/tools are
loaded — each run is ~25–70 k input tokens of the plan's quota. Switching to API billing = set `ANTHROPIC_API_KEY` and
swap the `claude -p` step for an SDK call; nothing else changes.

## Training (*Æfing*)
`app/brief/training.py`: 4-day upper/lower split (Lower A hinge · Upper A · Lower B squat · Upper B + 4×4 intervals) plus the
McGill big 3 every day. Back-safety rules: no loaded spinal flexion, hinge from high handles, anti-movement core, RPE ≤ 8,
never exercises that walk with weights. Machines welcome; every cable move has a non-cable alternative.
- **Library** (`LIB`, ~55 exercises): each session slot has 2–4 options. The default option rotates per 4-week block,
  weighted by the owner's **ratings** (asked once, the first time an exercise appears: 5★ = 4 turns, unrated/3★ = 2,
  2★ = 1, 1★ = dropped). **Swap** on the log page overrides it for the current block (stored in `slot_choice`).
- **Periodisation**: block = 4 weeks — W1 Base (10/12 reps, RPE 7) · W2 Build (8/10, RPE 7.5) · W3 Peak (6/8, RPE 8) ·
  W4 Deload (one set fewer, RPE 6). Block/week counted from `program_start` (default 2026-11-23) in
  `/srv/appdata/brief/profile.json`.
- **Weights**: e1RM (Epley, logged sets counted with 2.5 reps in reserve) from the best set of the last 3 sessions →
  load for this week's reps + RPE, rounded to real increments, max +10 % per session. No history → estimate from
  bodyweight (`bodyweight_kg` in `profile.json` — update it when it changes). Bodyweight moves progress reps/seconds;
  assisted pull-ups progress by reducing assistance.
- **Readiness**: Body Battery < 25 or sleep < 5.5 h → light; back feel ≤ 2/5 → recovery day (core + walk).
- **Log**: https://homelab.your-tailnet.ts.net:8770/log — GIF + photos per exercise (ExerciseDB v1 GIFs, curated photos;
  `exercise_media.json`, candidates via `tools/find_exercise_images.py`), ±0.5 kg steppers, ✓ per set, rest timer.
  History is keyed by exercise `key`.

## Next
- Sunday weekly review (trends, adherence, next week's plan).
