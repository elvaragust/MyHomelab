from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date
from typing import Any, Iterator

from .config import STATE

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS screen_time (
  date TEXT PRIMARY KEY, total_minutes INTEGER, apps_json TEXT, sequence INTEGER, received_at TEXT);
CREATE TABLE IF NOT EXISTS health_connect_daily (
  date TEXT PRIMARY KEY, steps INTEGER, distance_m REAL, calories REAL, received_at TEXT);
CREATE TABLE IF NOT EXISTS health_connect_sleep (
  date TEXT PRIMARY KEY, duration_s INTEGER, stages_json TEXT, received_at TEXT);
CREATE TABLE IF NOT EXISTS garmin_daily (
  date TEXT PRIMARY KEY, metrics_json TEXT, raw_json TEXT, fetched_at TEXT);
CREATE TABLE IF NOT EXISTS briefs (
  date TEXT PRIMARY KEY, sent_at TEXT, usage_json TEXT, errors_json TEXT);
CREATE TABLE IF NOT EXISTS seen_items (
  key TEXT PRIMARY KEY, first_seen TEXT);
CREATE TABLE IF NOT EXISTS ingest_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT, source TEXT, sequence INTEGER, bytes INTEGER);
"""


def _connect() -> sqlite3.Connection:
    STATE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(STATE / "brief.sqlite", timeout=15, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=15000")
    con.executescript(SCHEMA)
    return con


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    with _lock:
        con = _connect()
        try:
            yield con
            con.commit()
        finally:
            con.close()


def upsert(table: str, row: dict[str, Any]) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    updates = ", ".join(f"{c}=excluded.{c}" for c in row if c != "date")
    with db() as con:
        con.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks}) ON CONFLICT(date) DO UPDATE SET {updates}", list(row.values()))


def rows_between(table: str, start: date, end: date) -> list[dict[str, Any]]:
    with db() as con:
        cur = con.execute(f"SELECT * FROM {table} WHERE date >= ? AND date <= ? ORDER BY date", (start.isoformat(), end.isoformat()))
        return [dict(r) for r in cur.fetchall()]


def row_for(table: str, day: date) -> dict[str, Any] | None:
    with db() as con:
        r = con.execute(f"SELECT * FROM {table} WHERE date = ?", (day.isoformat(),)).fetchone()
        return dict(r) if r else None


def mark_seen(keys: list[str], when: str) -> set[str]:
    """Insert keys; return the subset that was already present (seen on an earlier day)."""
    if not keys:
        return set()
    with db() as con:
        marks = ", ".join("?" for _ in keys)
        already = {r["key"] for r in con.execute(f"SELECT key FROM seen_items WHERE key IN ({marks})", keys)}
        con.executemany("INSERT OR IGNORE INTO seen_items (key, first_seen) VALUES (?, ?)", [(k, when) for k in keys])
        return already


def loads(s: str | None) -> Any:
    return json.loads(s) if s else None
