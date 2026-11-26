"""Training engine — 4-day upper/lower split, spine-sparing, with an exercise library, weekly periodisation and
load suggestions for every exercise.

Goals: low-back/core strength, VO2max, athleticism.
4 gym evenings a week on flexible days + 2-4 lunch walks. The gym has lots of machines (welcome); cables are sometimes
busy (every cable move has a non-cable alternative); never exercises that walk with weights (no space).
Back-safety rules: no loaded spinal flexion (no sit-ups/crunches, no rounded-back pulls, no good mornings, no rowing machine,
no ski-erg), hinge from a high start, anti-movement core every day (McGill big 3), RPE capped at 8-8.5,
back feel ≤ 2/5 → recovery day.

Programming (references: classic upper/lower splits; RPE/RIR-based loading as in Helms/Zourdos; 4-week
accumulation blocks with a deload as in most intermediate templates):
  Block = 4 weeks.  W1 base (reps hi, RPE 7) · W2 build (RPE 7.5) · W3 peak (reps lo, RPE 8) · W4 deload.
  Load = e1RM / (1 + (reps + RIR) / 30)   (Epley), e1RM from the best set of the last 3 sessions of that exercise,
  else from a conservative bodyweight-based starting estimate. Rep targets fall and RPE rises across the block, so the
  weight goes up every week; e1RM goes up as you log, so every block starts heavier. Jumps are capped at +10 %.
  Bodyweight moves progress reps / seconds; assisted pull-ups progress by reducing assistance.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from . import db
from .config import STATE, now, today

SCHEMA = """
CREATE TABLE IF NOT EXISTS workouts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, session TEXT, back_score INTEGER, energy INTEGER,
  notes TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS workout_sets (
  workout_id INTEGER, exercise TEXT, set_no INTEGER, weight REAL, reps REAL, done INTEGER);
CREATE INDEX IF NOT EXISTS ix_sets_ex ON workout_sets(exercise);
CREATE TABLE IF NOT EXISTS exercise_rating (
  key TEXT PRIMARY KEY, rating INTEGER, updated TEXT);
CREATE TABLE IF NOT EXISTS slot_choice (
  session TEXT, slot TEXT, block INTEGER, key TEXT, PRIMARY KEY (session, slot, block));
"""

PROGRAM_START = date(2026, 11, 23)  # Monday of week 1, block 1 (override in /state/profile.json "program_start")


@dataclass
class Ex:
    key: str
    name: str
    kind: str            # db (kg per dumbbell) | bar (total incl. bar) | machine (stack) | cable | bw | hold | assist | band
    start: float = 0.0   # starting load as a fraction of bodyweight (per dumbbell for db; seconds for bw holds)
    equip: str = ""
    per_side: bool = False
    cue: str = ""
    unit: str = "reps"   # reps | s


def E(key, name, kind, start=0.0, equip="", per_side=False, cue="", unit="reps") -> Ex:  # noqa: N802
    return Ex(key, name, kind, start, equip, per_side, cue, unit)


LIB: dict[str, Ex] = {e.key: e for e in [
    # hinge
    E("trap_bar_dl", "Trap-bar deadlift (high handles)", "bar", 0.60, "trap bar", cue="brace first, push the floor away, neutral spine"),
    E("db_rdl", "Dumbbell Romanian deadlift", "db", 0.16, "dumbbells", cue="soft knees, hips back, stop when the hamstrings stretch — back stays flat"),
    E("cable_pull_through", "Cable pull-through", "cable", 0.20, "cable · rope", cue="hinge, don't squat; squeeze glutes to stand"),
    # glutes
    E("hip_thrust", "Barbell hip thrust", "bar", 0.60, "barbell + bench", cue="ribs down, chin tucked, 1 s pause at the top"),
    E("glute_bridge_march", "Glute bridge march", "bw", 0, "bodyweight", cue="hips stay level as you lift each foot"),
    E("hip_abd", "Hip abduction machine", "machine", 0.35, "machine", cue="sit tall, slow on the way back"),
    E("hip_add", "Hip adduction machine", "machine", 0.30, "machine"),
    # single leg
    E("bss", "Bulgarian split squat (DB)", "db", 0.08, "dumbbells + bench", per_side=True, cue="tall torso, front knee tracks toes"),
    E("split_squat", "Split squat (DB)", "db", 0.10, "dumbbells", per_side=True, cue="straight down and up, back knee to just above the floor"),
    E("rev_lunge", "Reverse lunge (DB, in place)", "db", 0.10, "dumbbells", per_side=True, cue="step back and return — no walking"),
    E("step_up", "Dumbbell step-up (knee-height box)", "db", 0.08, "dumbbells + box", per_side=True, cue="drive through the top foot"),
    E("sl_rdl", "Single-leg RDL (DB)", "db", 0.10, "dumbbell", per_side=True, cue="hips square, small range first"),
    # knee dominant
    E("leg_press", "45° leg press", "machine", 1.00, "leg press", cue="stop before the low back peels off the pad — depth is earned"),
    E("goblet", "Goblet squat (to a box)", "db", 0.16, "dumbbell + box", cue="depth only as far as the spine stays neutral"),
    E("leg_ext", "Leg extension", "machine", 0.30, "machine"),
    E("ham_curl", "Seated leg curl", "machine", 0.35, "machine"),
    E("lying_leg_curl", "Lying leg curl", "machine", 0.25, "machine"),
    E("calf", "Standing calf raise (DB)", "db", 0.15, "dumbbells + step"),
    E("seated_calf", "Seated calf raise machine", "machine", 0.30, "machine"),
    # horizontal push
    E("db_bench", "Dumbbell bench press", "db", 0.16, "dumbbells + bench"),
    E("incline_db", "Incline dumbbell press", "db", 0.14, "dumbbells + incline bench"),
    E("chest_press", "Machine chest press", "machine", 0.35, "machine"),
    E("pushup", "Push-up", "bw", 0, "bodyweight", cue="plank-straight body"),
    # horizontal pull
    E("cs_row", "Chest-supported dumbbell row", "db", 0.14, "dumbbells + incline bench", cue="chest stays on the pad — zero low-back load"),
    E("machine_row", "Seated machine row (chest pad)", "machine", 0.40, "machine"),
    E("db_row", "One-arm dumbbell row (bench-supported)", "db", 0.20, "dumbbell + bench", per_side=True, cue="hand and knee on the bench, flat back, no twisting"),
    E("cable_row", "Seated cable row", "cable", 0.40, "cable", cue="sit tall, no rocking"),
    # vertical push
    E("seated_press", "Seated DB shoulder press (back supported)", "db", 0.12, "dumbbells + bench"),
    E("machine_press", "Machine shoulder press", "machine", 0.30, "machine"),
    E("hk_press", "Half-kneeling one-arm DB press", "db", 0.12, "dumbbell", per_side=True, cue="squeeze the down-knee glute; no arching"),
    E("landmine", "Half-kneeling landmine press", "bar", 0.15, "landmine", per_side=True, cue="load = plates only"),
    # vertical pull
    E("lat_pd", "Lat pulldown", "cable", 0.45, "pulldown station"),
    E("machine_pd", "Machine pulldown (plate/stack)", "machine", 0.45, "machine"),
    E("assisted_pu", "Assisted pull-up machine", "assist", 0.45, "assist machine", cue="weight shown = assistance; less is harder"),
    E("pullup", "Pull-up", "bw", 0, "bar"),
    # shoulders / rear delts
    E("face_pull", "Face pull (rope)", "cable", 0.15, "cable · rope"),
    E("rev_fly_machine", "Reverse fly machine", "machine", 0.25, "machine"),
    E("db_rear_delt", "Chest-supported DB reverse fly", "db", 0.05, "dumbbells + incline bench"),
    E("lat_raise", "Dumbbell lateral raise", "db", 0.06, "dumbbells"),
    E("machine_lat_raise", "Machine lateral raise", "machine", 0.15, "machine"),
    # arms
    E("db_curl", "Dumbbell biceps curl", "db", 0.10, "dumbbells"),
    E("hammer_curl", "Hammer curl", "db", 0.10, "dumbbells"),
    E("pushdown", "Triceps pushdown (rope)", "cable", 0.20, "cable · rope"),
    E("machine_dip", "Seated dip machine", "machine", 0.35, "machine"),
    # core (anti-movement) + holds
    E("pallof", "Pallof press (cable or band)", "cable", 0.10, "cable or band", per_side=True, cue="arms out, nothing moves"),
    E("dead_bug", "Dead bug", "bw", 0, "floor", per_side=True, cue="low back pressed down, slow exhale"),
    E("side_plank_load", "Side plank, reach-through", "bw", 0, "floor", per_side=True),
    E("stir_pot", "Plank (or stir-the-pot on a ball)", "hold", 30, "floor / ball", unit="s"),
    E("suitcase_hold", "Suitcase hold (static, one DB)", "db", 0.20, "dumbbell", per_side=True, unit="s", cue="stand still, shoulders level — don't lean"),
    E("farmer_hold", "Farmer hold (static, two DBs)", "db", 0.24, "dumbbells", unit="s", cue="stand tall, brace, breathe behind the brace"),
    # daily core (McGill big 3)
    E("curl_up", "McGill curl-up", "bw", 0, "floor", cue="hands under low back, lift head + shoulders a few cm, hold 10 s"),
    E("side_plank", "Side plank", "hold", 20, "floor", per_side=True, unit="s", cue="straight line ear-hip-knee"),
    E("bird_dog", "Bird dog", "bw", 0, "floor", per_side=True, cue="10 s hold, hips level"),
]}


@dataclass
class Slot:
    slot: str
    label: str
    options: list[str]
    main: bool = False       # main lift: lower reps, longer rest
    sets: int = 3


@dataclass
class Session:
    code: str
    name: str
    focus: str
    slots: list[Slot]
    conditioning: list[str] = field(default_factory=list)   # rotates per block
    minutes: int = 65


SESSIONS: dict[str, Session] = {
    "LA": Session("LA", "Lower A", "hinge + glutes", [
        Slot("hinge", "Hinge", ["trap_bar_dl", "db_rdl", "cable_pull_through"], main=True),
        Slot("glute", "Glutes", ["hip_thrust", "glute_bridge_march", "hip_abd"]),
        Slot("single_leg", "Single leg", ["bss", "split_squat", "rev_lunge"]),
        Slot("ham", "Hamstrings", ["ham_curl", "lying_leg_curl"]),
        Slot("anti_rot", "Anti-rotation", ["pallof", "dead_bug"]),
        Slot("hold", "Loaded hold", ["suitcase_hold"], sets=2),
    ], ["10 min bike, zone 2", "10 min incline treadmill walk, zone 2", "10 min elliptical, zone 2"], 65),
    "UA": Session("UA", "Upper A", "horizontal push / pull", [
        Slot("h_push", "Horizontal push", ["db_bench", "chest_press", "incline_db"], main=True),
        Slot("h_pull", "Horizontal pull", ["cs_row", "machine_row", "db_row", "cable_row"], main=True),
        Slot("v_press", "Overhead press", ["hk_press", "landmine", "machine_press"]),
        Slot("v_pull", "Vertical pull", ["lat_pd", "machine_pd", "assisted_pu"]),
        Slot("rear_delt", "Rear delts", ["rev_fly_machine", "face_pull", "db_rear_delt"]),
        Slot("biceps", "Biceps", ["db_curl", "hammer_curl"], sets=2),
        Slot("core", "Core", ["dead_bug"]),
    ], ["Bike intervals: 6 × 30 s hard / 90 s easy", "Elliptical intervals: 6 × 40 s hard / 80 s easy", "Stair climber 8 × 30 s hard / 60 s easy"], 65),
    "LB": Session("LB", "Lower B", "squat + single leg", [
        Slot("squat", "Squat pattern", ["leg_press", "goblet"], main=True),
        Slot("single_leg", "Single leg", ["step_up", "rev_lunge", "split_squat"]),
        Slot("sl_hinge", "Single-leg hinge", ["sl_rdl", "db_rdl"]),
        Slot("quad", "Quads", ["leg_ext"], sets=2),
        Slot("calf", "Calves", ["calf", "seated_calf"]),
        Slot("hip", "Hips", ["hip_abd", "hip_add"], sets=2),
        Slot("hold", "Loaded hold", ["farmer_hold"], sets=2),
        Slot("lateral_core", "Lateral core", ["side_plank_load"], sets=2),
    ], ["10 min incline treadmill walk, zone 2", "10 min bike, zone 2", "10 min stair climber, easy"], 65),
    "UB": Session("UB", "Upper B + engine", "vertical push / pull + VO₂max", [
        Slot("v_pull", "Vertical pull", ["assisted_pu", "lat_pd", "pullup", "machine_pd"], main=True),
        Slot("v_press", "Overhead press", ["seated_press", "machine_press"], main=True),
        Slot("row", "Row", ["db_row", "cable_row", "machine_row"]),
        Slot("push", "Push", ["incline_db", "pushup", "chest_press"]),
        Slot("lateral", "Side delts", ["lat_raise", "machine_lat_raise"], sets=2),
        Slot("triceps", "Triceps", ["pushdown", "machine_dip"], sets=2),
        Slot("core", "Core", ["stir_pot"], sets=2),
    ], ["4 × 4 min hard on the bike (RPE 8) / 3 min easy — the main VO₂max builder",
        "4 × 4 min hard on the incline treadmill / 3 min easy walk",
        "4 × 4 min hard on the elliptical / 3 min easy"], 75),
}
ROTATION = ["LA", "UA", "LB", "UB"]
CORE_DAILY = ["curl_up", "side_plank", "bird_dog"]
GYM_TARGET = 4
WALK_TARGET = (2, 4)

# week-in-block scheme: (reps main, reps accessory, RPE, label, set delta)
WEEKS = {
    1: (10, 12, 7.0, "Base", 0),
    2: (8, 10, 7.5, "Build", 0),
    3: (6, 8, 8.0, "Peak", 0),
    4: (10, 12, 6.0, "Deload", -1),
}
BW_WEEKS = {1: 0, 2: 1, 3: 2, 4: 0}  # extra reps/seconds step for bodyweight moves


# ---------------------------------------------------------------- profile / calendar
def profile() -> dict[str, Any]:
    try:
        return json.loads((STATE / "profile.json").read_text())
    except (OSError, ValueError):
        return {}


def bodyweight() -> float:
    return float(profile().get("bodyweight_kg") or 90)


def block_week(d: date | None = None) -> tuple[int, int]:
    d = d or today()
    start = date.fromisoformat(profile().get("program_start", PROGRAM_START.isoformat()))
    weeks = max(0, (d - start).days // 7)
    return weeks // 4 + 1, weeks % 4 + 1


# ---------------------------------------------------------------- db helpers
def _init() -> None:
    with db.db() as con:
        con.executescript(SCHEMA)


def last_workouts(n: int = 20) -> list[dict[str, Any]]:
    _init()
    with db.db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM workouts ORDER BY date DESC, id DESC LIMIT ?", (n,))]


def history(key: str, sessions: int = 3) -> list[tuple[str, list[dict[str, Any]]]]:
    _init()
    with db.db() as con:
        ws = con.execute(
            "SELECT DISTINCT w.id, w.date FROM workouts w JOIN workout_sets s ON s.workout_id = w.id "
            "WHERE s.exercise = ? AND s.done = 1 ORDER BY w.date DESC, w.id DESC LIMIT ?", (key, sessions)).fetchall()
        return [(w["date"], [dict(r) for r in con.execute(
            "SELECT set_no, weight, reps FROM workout_sets WHERE workout_id = ? AND exercise = ? AND done = 1 ORDER BY set_no",
            (w["id"], key))]) for w in ws]


RATING_WEIGHT = {None: 2, 5: 4, 4: 3, 3: 2, 2: 1, 1: 0}  # how many "turns" an option gets in the block rotation


def ratings() -> dict[str, int]:
    _init()
    with db.db() as con:
        return {r["key"]: r["rating"] for r in con.execute("SELECT key, rating FROM exercise_rating")}


def set_rating(key: str, rating: int) -> None:
    if key not in LIB or not 1 <= rating <= 5:
        raise ValueError("bad rating")
    _init()
    with db.db() as con:
        con.execute("INSERT INTO exercise_rating (key, rating, updated) VALUES (?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET rating = excluded.rating, updated = excluded.updated", (key, rating, now().isoformat()))


def chosen(session: str, slot: Slot, block: int) -> str:
    """Manual swap for this block wins; otherwise a rotation where liked exercises get more blocks (5★ = 4 turns,
    unrated/3★ = 2, 2★ = 1, 1★ = never unless every option is 1★)."""
    _init()
    with db.db() as con:
        r = con.execute("SELECT key FROM slot_choice WHERE session = ? AND slot = ? AND block = ?", (session, slot.slot, block)).fetchone()
    if r and r["key"] in slot.options:
        return r["key"]
    rt = ratings()
    cycle: list[str] = []
    for k in slot.options:  # interleave so a liked option doesn't run for many blocks in a row
        cycle += [k] * RATING_WEIGHT.get(rt.get(k), 2)
    if not cycle:
        cycle = list(slot.options)
    order = sorted(range(len(cycle)), key=lambda i: (cycle[:i + 1].count(cycle[i]), slot.options.index(cycle[i])))
    cycle = [cycle[i] for i in order]
    return cycle[(block - 1) % len(cycle)]


def set_choice(session: str, slot_name: str, key: str) -> None:
    s = SESSIONS[session]
    slot = next(x for x in s.slots if x.slot == slot_name)
    if key not in slot.options:
        raise ValueError("not an option for this slot")
    block, _ = block_week()
    _init()
    with db.db() as con:
        con.execute("INSERT INTO slot_choice (session, slot, block, key) VALUES (?,?,?,?) "
                    "ON CONFLICT(session, slot, block) DO UPDATE SET key = excluded.key", (session, slot_name, block, key))


# ---------------------------------------------------------------- load maths
LOGGED_RIR = 2.5


def epley(w: float, reps: float) -> float:
    return w * (1 + reps / 30)


def load_for(e1rm: float, reps: int, rpe: float) -> float:
    return e1rm / (1 + (reps + (10 - rpe)) / 30)


def round_load(kind: str, w: float) -> float:
    if kind == "db":
        step = 1 if w < 10 else 2 if w < 30 else 2.5
    elif kind == "bar":
        step = 2.5
    else:  # machine, cable, assist
        step = 2.5 if w < 30 else 5
    return max(step, round(w / step) * step)


def prescribe(ex: Ex, main: bool, base_sets: int, week: int, light: bool) -> dict[str, Any]:
    reps_main, reps_acc, rpe, label, dset = WEEKS[week]
    reps = reps_main if main else reps_acc
    sets = max(1, base_sets + dset - (1 if light else 0))
    if light:
        rpe = min(rpe, 6.5)
    hist = history(ex.key)
    last_date, last = (hist[0] if hist else (None, []))
    out: dict[str, Any] = {"sets": sets, "rpe": rpe, "week_label": label, "last_date": last_date, "last": last,
                           "rating": ratings().get(ex.key),
                           "rest": "2–3 min" if main else "60–90 s"}
    bw = bodyweight()

    if ex.kind in ("bw",):  # progress reps
        best = max((s["reps"] or 0 for _, ss in hist for s in ss), default=0)
        base = int(best) if best else (8 if ex.key in ("pushup", "pullup") else 6)
        target = max(3, base + BW_WEEKS[week] - (2 if week == 4 or light else 0))
        out.update(weight=None, target=str(target), reps=target, note=f"{label} week · RPE {rpe:g}")
        return out
    if ex.kind == "hold" or ex.unit == "s":  # progress seconds (and load for weighted holds)
        best = max((s["reps"] or 0 for _, ss in hist for s in ss), default=0)
        base = int(best) if best else int(ex.start if ex.kind == "hold" else 30)
        secs = max(15, base + 5 * BW_WEEKS[week] - (10 if week == 4 or light else 0))
        w = None
        if ex.kind != "hold":
            prev = max((s["weight"] or 0 for _, ss in hist for s in ss), default=0)
            w = round_load(ex.kind, prev * (1.05 if week in (2, 3) and not light else 1.0) if prev else ex.start * bw)
        out.update(weight=w, target=str(secs), reps=secs, note=f"{label} week · hold {secs} s")
        return out
    if ex.kind == "assist":  # less assistance = progress
        best_w = max((s["weight"] for _, ss in hist for s in ss if s["weight"] is not None), default=None)  # stored negative → max = least assistance
        hit = bool(last) and all((s["reps"] or 0) >= reps for s in last)
        w = abs(best_w) if best_w is not None else ex.start * bw
        if hit and not light and week != 4:
            w -= 5
        if week == 4 or light:
            w += 5
        w = round_load("machine", max(0, w))
        out.update(weight=w, target=str(reps), reps=reps, note=f"{label} week · {w:g} kg assistance · RPE {rpe:g}")
        return out

    # loaded exercises: e1RM-based
    # logged sets are stopped ~2-3 reps short of failure (prescribed RPE), so count those reps in reserve
    e1 = max((epley(s["weight"], s["reps"] + LOGGED_RIR) for _, ss in hist for s in ss if s["weight"] and s["reps"]), default=0)
    est = not e1
    if est:
        start_w = ex.start * bw
        e1 = epley(start_w, 10 + 3.5)  # starting guess ≈ 10 reps with ~3-4 in reserve
    w = load_for(e1, reps, rpe)
    if last and not est:
        prev = max(s["weight"] or 0 for s in last)
        if prev:
            w = min(w, prev * 1.10)  # no jumps over +10 % session to session
    w = round_load(ex.kind, w)
    note = f"{label} week · RPE {rpe:g}" + (" · starting estimate — adjust after set 1" if est else "")
    out.update(weight=w, target=str(reps), reps=reps, note=note)
    return out


# ---------------------------------------------------------------- readiness + plan
def readiness(garmin: dict[str, Any] | None, last_back: int | None) -> dict[str, Any]:
    m = (garmin or {}).get("metrics") or {}
    stale = (garmin or {}).get("sleep_is_stale")
    bb, sleep = m.get("body_battery_now"), (None if stale else m.get("sleep_h"))
    if last_back is not None and last_back <= 2:
        return {"level": "recovery", "reasons": [f"back felt {last_back}/5 last session"],
                "advice": "Recovery day: core routine + 30–45 min easy walk only. If it's not better in 2–3 days, see the physio."}
    level, reasons = "normal", []
    if bb is not None and bb < 25:
        level, reasons = "light", reasons + [f"Body Battery {bb:.0f}"]
    if sleep is not None and sleep < 5.5:
        level, reasons = "light", reasons + [f"{sleep:.1f} h sleep"]
    if level == "normal" and bb is not None and bb >= 60 and (sleep or 0) >= 7:
        level, reasons = "good", [f"Body Battery {bb:.0f}", f"{sleep:.1f} h sleep"]
    advice = {
        "light": "Go, but easy: one set fewer, RPE ≤ 6.5, zone 2 instead of intervals.",
        "normal": "Normal session: hit the prescribed weights, stop each set at the target RPE.",
        "good": "Well recovered — if the last set flies, add a rep or two (log it, the next targets follow).",
    }[level]
    return {"level": level, "reasons": reasons, "advice": advice}


def session_plan(code: str, readiness_level: str = "normal") -> dict[str, Any]:
    s = SESSIONS[code]
    block, week = block_week()
    light = readiness_level in ("light", "recovery")
    exercises = []
    for slot in s.slots:
        key = chosen(code, slot, block)
        ex = LIB[key]
        p = prescribe(ex, slot.main, slot.sets, week, light)
        exercises.append({**asdict(ex), **p, "slot": slot.slot, "slot_label": slot.label, "main": slot.main,
                          "alts": [{"key": k, "name": LIB[k].name, "equip": LIB[k].equip, "rating": ratings().get(k)} for k in slot.options if k != key]})
    cond = s.conditioning[(block - 1) % len(s.conditioning)] if s.conditioning else ""
    if light:
        cond = "20 min zone 2 (bike or incline walk)"
    return {"code": s.code, "name": s.name, "focus": s.focus, "minutes": s.minutes, "conditioning": cond,
            "exercises": exercises, "block": block, "week": week, "week_label": WEEKS[week][3]}


def core_plan() -> list[dict[str, Any]]:
    _, week = block_week()
    return [{**asdict(LIB[k]), **prescribe(LIB[k], False, 3 if k != "side_plank" else 2, week, False)} for k in CORE_DAILY]


def plan_today(garmin: dict[str, Any] | None) -> dict[str, Any]:
    t = today()
    hist = last_workouts(30)
    gym = [w for w in hist if w["session"] in SESSIONS]
    last = hist[0] if hist else None
    last_gym = gym[0] if gym else None
    nxt = ROTATION[0] if not last_gym else ROTATION[(ROTATION.index(last_gym["session"]) + 1) % len(ROTATION)]
    if last_gym and last_gym["date"] == t.isoformat():
        nxt = last_gym["session"]
    monday = t - timedelta(days=t.weekday())
    gym_week = sum(1 for w in gym if w["date"] >= monday.isoformat())
    acts = (garmin or {}).get("activities_7d") or []
    walks_week = sum(1 for a in acts if a.get("type") and "walk" in a["type"].lower() and (a.get("start") or "")[:10] >= monday.isoformat())
    rd = readiness(garmin, last["back_score"] if last else None)
    sp = session_plan(nxt, rd["level"])
    left_days = 7 - t.weekday()
    hint = None
    if last_gym and last_gym["date"] == t.isoformat():
        hint = "Logged today already."
    elif gym_week >= GYM_TARGET:
        hint = f"{gym_week} gym sessions this week — target met; today is optional."
    elif GYM_TARGET - gym_week > left_days:
        hint = f"{GYM_TARGET - gym_week} sessions left and {left_days} days — don't cram; 3 is fine this week."
    if sp["week"] == 4:
        hint = ((hint + " ") if hint else "") + "Deload week: lighter on purpose — it's where the next block's progress comes from."
    return {
        "date": t.isoformat(),
        "session": {k: sp[k] for k in ("code", "name", "focus", "conditioning", "minutes")},
        "block": sp["block"], "week": sp["week"], "week_label": sp["week_label"],
        "exercises": sp["exercises"] if rd["level"] != "recovery" else [],
        "core": core_plan(),
        "readiness": rd,
        "week_stats": {"gym": gym_week, "gym_target": GYM_TARGET, "walks": walks_week, "walk_target": list(WALK_TARGET)},
        "last": {"date": last_gym["date"], "session": SESSIONS[last_gym["session"]].name, "back": last_gym["back_score"]} if last_gym else None,
        "hint": hint,
        "log_url_path": f"/log?session={sp['code']}",
        "bodyweight": bodyweight(),
    }


def save_workout(day: str, session: str, back: int | None, energy: int | None, notes: str, sets: list[dict[str, Any]]) -> int:
    _init()
    with db.db() as con:
        cur = con.execute("INSERT INTO workouts (date, session, back_score, energy, notes, created_at) VALUES (?,?,?,?,?,?)",
                          (day, session, back, energy, notes[:1000], now().isoformat()))
        wid = cur.lastrowid
        con.executemany("INSERT INTO workout_sets (workout_id, exercise, set_no, weight, reps, done) VALUES (?,?,?,?,?,?)",
                        [(wid, s["exercise"], s["set_no"], s.get("weight"), s.get("reps"), 1 if s.get("done") else 0) for s in sets])
        return wid


def collect(garmin: dict[str, Any] | None) -> dict[str, Any]:
    return plan_today(garmin)
