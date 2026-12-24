"""Az adatbázis (SQLite): a 4 tábla létrehozása és néhány közös segédfüggvény.

Ez az egyetlen hely, ahol a programok (beolvasó, web, playout) „találkoznak”:
mindegyik ide ír, és innen olvas, közvetlenül nem beszélnek egymással.

Időpontok: mindig UTC, ISO formában szövegként, pl. "2026-12-24T18:00:00Z".
(A téli/nyári időszámítás váltása így nem okoz kétértelműséget; a weboldal helyi időre váltja.)
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
-- Milyen anyagaink vannak? (a beolvasó tölti a media/ mappából)
CREATE TABLE IF NOT EXISTS videos (
    id            INTEGER PRIMARY KEY,
    path          TEXT    NOT NULL UNIQUE,      -- a media/ mappához képest, pl. "PERTU/pertu_12.mp4"
    title         TEXT    NOT NULL,             -- megjelenített cím (alapból a fájlnév)
    folder        TEXT    NOT NULL DEFAULT '',  -- első szintű almappa, pl. "PERTU"
    duration_sec  REAL    NOT NULL,
    fill_allowed  INTEGER NOT NULL DEFAULT 1,   -- 1 = a Fill használhatja
    missing       INTEGER NOT NULL DEFAULT 0,   -- 1 = a fájl eltűnt a mappából
    size_bytes    INTEGER NOT NULL,             -- méret + módosítási idő: ebből látjuk,
    mtime         REAL    NOT NULL,             --   ha a fájlt kicserélték (újra kell mérni)
    added_at      TEXT    NOT NULL
);

-- Mit tervezünk leadni, és mikor? (a weboldal és a Fill írja, a playout olvassa)
CREATE TABLE IF NOT EXISTS schedule (
    id            INTEGER PRIMARY KEY,
    start_at      TEXT    NOT NULL,
    duration_sec  REAL    NOT NULL,
    video_id      INTEGER REFERENCES videos(id) ON DELETE SET NULL,  -- NULL visszaszámlálónál
    kind          TEXT    NOT NULL CHECK (kind IN ('manual', 'fill', 'countdown'))
);
CREATE INDEX IF NOT EXISTS schedule_start ON schedule(start_at);

-- Mi ment ténylegesen adásba? (csak a playout írja; ez az adásnapló)
CREATE TABLE IF NOT EXISTS history (
    id            INTEGER PRIMARY KEY,
    video_id      INTEGER,                      -- NULL: várakozó kép / visszaszámláló
    title         TEXT    NOT NULL,             -- a cím rögzítve, akkor is, ha a videót később töröljük
    started_at    TEXT    NOT NULL,
    ended_at      TEXT,                         -- NULL, amíg megy
    note          TEXT    NOT NULL DEFAULT ''   -- pl. "Stop miatt megszakadt", "hibás fájl"
);
CREATE INDEX IF NOT EXISTS history_start ON history(started_at);

-- Mi az állapot most? (kulcs–érték: mode, planned_until, now_playing, heartbeat ...)
CREATE TABLE IF NOT EXISTS state (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
"""


def utcnow() -> str:
    return to_iso(datetime.now(timezone.utc))


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def connect(path: Path) -> sqlite3.Connection:
    """Megnyitja (és ha kell, létrehozza) az adatbázist."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Írás mindig így: `with conn: conn.execute(...)` – a blokk végén egyben mentődik (vagy semmi).
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")    # egyszerre olvashat a web és írhat a playout
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.executescript(SCHEMA)
    return conn


def get_state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO state(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, utcnow()),
    )
