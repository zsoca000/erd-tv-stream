"""Az adatbázis (SQLite): a táblák létrehozása és néhány közös segédfüggvény.

Ez az egyetlen hely, ahol a programok (beolvasó, web, playout) „találkoznak”:
mindegyik ide ír, és innen olvas, közvetlenül nem beszélnek egymással.

Időpontok: mindig UTC, ISO formában szövegként, pl. "2026-12-24T18:00:00Z".
(A téli/nyári időszámítás váltása így nem okoz kétértelműséget; a weboldal helyi időre váltja.)
"""

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
-- Milyen fajta anyagok vannak, és milyen színnel látszanak a naptárban? (a weboldalon szerkeszthető)
CREATE TABLE IF NOT EXISTS categories (
    id            INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL UNIQUE,      -- pl. "Pertu"
    color         TEXT    NOT NULL,             -- pl. "#1565c0"
    folder        TEXT    NOT NULL DEFAULT ''   -- az ebben az almappában lévő új videók alapból ide kerülnek
);

-- Milyen anyagaink vannak? (a beolvasó tölti a media/ mappából; cím/kategória/fill a weboldalon szerkeszthető)
CREATE TABLE IF NOT EXISTS videos (
    id            INTEGER PRIMARY KEY,
    path          TEXT    NOT NULL UNIQUE,      -- a media/ mappához képest, pl. "PERTU/pertu_12.mp4"
    title         TEXT    NOT NULL,             -- megjelenített cím (alapból a fájlnév)
    folder        TEXT    NOT NULL DEFAULT '',  -- első szintű almappa, pl. "PERTU"
    category_id   INTEGER REFERENCES categories(id) ON DELETE SET NULL,  -- NULL = besorolatlan
    episode       INTEGER,                      -- Erdővidék TV adásszám, pl. 497 (a "497 musor" mappából); NULL = nincs
    duration_sec  REAL    NOT NULL,
    fill_allowed  INTEGER NOT NULL DEFAULT 1,   -- 1 = a Fill használhatja
    burned_in     INTEGER NOT NULL DEFAULT 0,   -- 1 = a logó / ISMÉTLÉS már a képbe van égetve (nincs overlay)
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
    kind          TEXT    NOT NULL CHECK (kind IN ('manual', 'fill', 'countdown')),
    label         TEXT    NOT NULL DEFAULT ''   -- visszaszámlálónál a felirat, pl. "Következik: Pertu"
);
CREATE INDEX IF NOT EXISTS schedule_start ON schedule(start_at);

-- Mi ment ténylegesen adásba? (csak a playout írja; ez az adásnapló)
CREATE TABLE IF NOT EXISTS history (
    id            INTEGER PRIMARY KEY,
    video_id      INTEGER,                      -- NULL: várakozó kép / visszaszámláló
    title         TEXT    NOT NULL,             -- a cím rögzítve, akkor is, ha a videót később töröljük
    kind          TEXT    NOT NULL DEFAULT '',  -- video | countdown | standby (Stop) | gap (nincs műsor) | off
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


EPISODE_RE = re.compile(r"(\d+)[ _-]*m[uűü]sor", re.IGNORECASE)

# Az induló kategóriák (csak üres táblába kerülnek be; utána a weboldalon szerkeszthetők)
DEFAULT_CATEGORIES = [
    ("Műsor",   "#2e7d32", "MUSOROK"),
    ("Pertu",   "#1565c0", "PERTU"),
    ("Brassai", "#8e24aa", "BRASSAI"),
    ("Reklám",  "#ef6c00", "REKLAM"),
]


def utcnow() -> str:
    return to_iso(datetime.now(timezone.utc))


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def connect(path: Path, setup: bool = True) -> sqlite3.Connection:
    """Megnyitja (és ha kell, létrehozza) az adatbázist.

    setup=False: a táblák létrehozását/migrációt kihagyja (a weboldal kérésenként így nyit,
    induláskor egyszer setup=True-val).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # Írás mindig így: `with conn: conn.execute(...)` – a blokk végén egyben mentődik (vagy semmi).
    # check_same_thread=False: a weboldal egy kérésen belül más-más szálon nyithatja és zárhatja a
    # kapcsolatot (FastAPI szálkészlet). Egy kapcsolatot mindig csak egy kérés használ, egymás után.
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")    # egyszerre olvashat a web és írhat a playout
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    if setup:
        conn.executescript(SCHEMA)
        _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Régebbi adatbázisfájl kiegészítése az azóta bevezetett oszlopokkal / adatokkal."""
    with conn:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(schedule)")}
        if "label" not in cols:
            conn.execute("ALTER TABLE schedule ADD COLUMN label TEXT NOT NULL DEFAULT ''")
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(history)")}
        if "kind" not in cols:
            conn.execute("ALTER TABLE history ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
            conn.execute("UPDATE history SET kind = CASE "
                         "WHEN video_id IS NOT NULL THEN 'video' "
                         "WHEN title LIKE 'Visszaszámláló%' THEN 'countdown' "
                         "WHEN title LIKE 'Várakozó kép%' THEN 'standby' "
                         "WHEN title LIKE 'Adás kikapcsolva%' THEN 'off' ELSE 'gap' END")
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(videos)")}
        if "episode" not in cols:
            conn.execute("ALTER TABLE videos ADD COLUMN episode INTEGER")
            for row in conn.execute("SELECT id, path FROM videos").fetchall():
                conn.execute("UPDATE videos SET episode = ? WHERE id = ?", (episode_from_path(row["path"]), row["id"]))
        if "category_id" not in cols:
            conn.execute("ALTER TABLE videos ADD COLUMN category_id INTEGER "
                         "REFERENCES categories(id) ON DELETE SET NULL")
            conn.execute("UPDATE videos SET category_id = NULL")  # lent mappa szerint besoroljuk
            seed_needed = True
        else:
            seed_needed = False
        if conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            conn.executemany("INSERT INTO categories(name, color, folder) VALUES (?, ?, ?)", DEFAULT_CATEGORIES)
            seed_needed = True
        if seed_needed:
            for row in conn.execute("SELECT id, folder FROM videos WHERE category_id IS NULL").fetchall():
                conn.execute("UPDATE videos SET category_id = ? WHERE id = ?",
                             (default_category(conn, row["folder"]), row["id"]))
    with conn:
        conn.execute("BEGIN IMMEDIATE")   # egyszerre induló szolgáltatásoknál csak az egyik végzi el
        if "burned_in" not in {row["name"] for row in conn.execute("PRAGMA table_info(videos)")}:
            conn.execute("ALTER TABLE videos ADD COLUMN burned_in INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE videos SET burned_in = 1")   # a meglévő anyagokban benne van a felirat


def episode_from_path(path: str) -> int | None:
    """Adásszám a mappanévből: "MUSOROK/497 musor/x.mp4" → 497 (a "műsor" írásmód is jó)."""
    for part in path.split("/")[:-1]:
        m = EPISODE_RE.fullmatch(part.strip())
        if m:
            return int(m.group(1))
    return None


def default_category(conn: sqlite3.Connection, folder: str) -> int | None:
    """Új videó alapértelmezett kategóriája a mappája alapján (kis/nagybetű mindegy); nincs → None."""
    if not folder:
        return None
    row = conn.execute(
        "SELECT id FROM categories WHERE folder != '' AND lower(folder) = lower(?)", (folder,)).fetchone()
    return row["id"] if row else None


def get_state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO state(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, utcnow()),
    )
