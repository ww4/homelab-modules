"""SQLite store: lots, his thumbs, and one row per source per run."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import Lot

SCHEMA = """
CREATE TABLE IF NOT EXISTS lots (
  site TEXT NOT NULL, lot_id TEXT NOT NULL,
  auction_id TEXT, auction_name TEXT, seller TEXT, category TEXT,
  title TEXT NOT NULL, description TEXT, make TEXT, model TEXT, year INTEGER, hours INTEGER,
  city TEXT, state TEXT, zip TEXT, distance_miles REAL,
  closes_at TEXT, current_bid REAL, bid_count INTEGER,
  url TEXT NOT NULL, photo_url TEXT, thumb_url TEXT, picture_count INTEGER,
  thumb_file TEXT, photo_file TEXT,
  verdict TEXT, verdict_reason TEXT, verdict_source TEXT, equip_type TEXT,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  PRIMARY KEY (site, lot_id)
);
CREATE TABLE IF NOT EXISTS votes (
  site TEXT NOT NULL, lot_id TEXT NOT NULL,
  vote INTEGER NOT NULL,            -- +1 thumbs up, -1 thumbs down, 0 cleared
  title TEXT, verdict TEXT,         -- what the rules said when he voted
  at TEXT NOT NULL,
  PRIMARY KEY (site, lot_id)
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  site TEXT NOT NULL, started TEXT NOT NULL, finished TEXT,
  requests INTEGER DEFAULT 0, lots_seen INTEGER DEFAULT 0, lots_new INTEGER DEFAULT 0,
  photos_fetched INTEGER DEFAULT 0, photo_bytes INTEGER DEFAULT 0,
  blocked INTEGER DEFAULT 0, error TEXT
);
"""

LOT_FIELDS = list(Lot.model_fields)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


MIGRATIONS = [("lots", "equip_type", "TEXT")]


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    for table, col, typ in MIGRATIONS:
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        if col not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    return con


def upsert_lot(con: sqlite3.Connection, lot: Lot) -> bool:
    """Insert or refresh a lot. True when it is new."""
    d = lot.model_dump()
    t = now()
    exists = con.execute(
        "SELECT 1 FROM lots WHERE site=? AND lot_id=?", (lot.site, lot.lot_id)
    ).fetchone()
    if exists:
        sets = ", ".join(f"{k}=?" for k in LOT_FIELDS if k not in ("site", "lot_id"))
        vals = [d[k] for k in LOT_FIELDS if k not in ("site", "lot_id")]
        con.execute(
            f"UPDATE lots SET {sets}, last_seen=? WHERE site=? AND lot_id=?",
            (*vals, t, lot.site, lot.lot_id),
        )
        return False
    cols = ", ".join(LOT_FIELDS)
    qs = ", ".join("?" for _ in LOT_FIELDS)
    con.execute(
        f"INSERT INTO lots ({cols}, first_seen, last_seen) VALUES ({qs}, ?, ?)",
        (*[d[k] for k in LOT_FIELDS], t, t),
    )
    return True


def set_verdict(con: sqlite3.Connection, site: str, lot_id: str, label: str, reason: str, source: str,
                equip_type: str | None = None) -> None:
    con.execute(
        "UPDATE lots SET verdict=?, verdict_reason=?, verdict_source=?, equip_type=? WHERE site=? AND lot_id=?",
        (label, reason, source, equip_type, site, lot_id),
    )


def record_vote(con: sqlite3.Connection, site: str, lot_id: str, vote: int) -> bool:
    row = con.execute("SELECT title, verdict FROM lots WHERE site=? AND lot_id=?", (site, lot_id)).fetchone()
    if row is None:
        return False
    con.execute(
        "INSERT INTO votes (site, lot_id, vote, title, verdict, at) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(site, lot_id) DO UPDATE SET vote=excluded.vote, at=excluded.at",
        (site, lot_id, vote, row["title"], row["verdict"], now()),
    )
    con.commit()
    return True
