"""Közös tesztkellékek: memóriában élő adatbázis néhány videóval."""

import sqlite3
from datetime import datetime, timedelta, timezone

from erdtv import db

NOW = datetime(2030, 1, 7, 12, 0, tzinfo=timezone.utc)   # egy hétfő dél


def at(seconds: float) -> str:
    return db.to_iso(NOW + timedelta(seconds=seconds))


def make_db(*videos: tuple[str, float, str]) -> sqlite3.Connection:
    """videos: (cím, hossz mp-ben, kategória)"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    db._migrate(conn)   # az alap kategóriák
    for title, duration, category in videos:
        cat = conn.execute("SELECT id FROM categories WHERE name = ?", (category,)).fetchone()
        conn.execute(
            "INSERT INTO videos(path, title, category_id, duration_sec, size_bytes, mtime, added_at) "
            "VALUES (?, ?, ?, ?, 1, 0, ?)", (title + ".mp4", title, cat["id"], duration, at(0)))
    conn.commit()
    return conn


def rows(conn: sqlite3.Connection, table: str = "schedule") -> list[sqlite3.Row]:
    order = "start_at" if table == "schedule" else "started_at"
    return conn.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
