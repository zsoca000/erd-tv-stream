"""Fill: a „most” és a vonalzó (tervezett eddig) közti üres részek kitöltése.

Bemenet:  `schedule` (ami már be van téve), `videos`, `history`, config [fill]
Kimenet:  új `schedule` sorok: videók (kind='fill') és a maradék résekbe visszaszámláló (kind='countdown')

Szabályok:
  - A meglévő elemekhez nem nyúl, csak a köztük lévő lyukakat tölti. A fix sávok (config) itt nem számítanak.
  - Videót csak a Fill-re engedélyezettek közül vesz, a kizárt kategóriák (reklám) kimaradnak.
  - Mindig azt választja, amelyik a legrégebben volt / legkésőbb lesz adásban (a még sosem adott az első).
    A min_repeat_hours így cél, nem tiltás: ha elfogyott a friss anyag, ismétel, nem hagy lyukat.
  - A vonalzó szigorú határ: semmi nem lóg túl rajta, és a betett elemekbe sem.
  - Ahova már nem fér videó (egy elem vagy a vonalzó előtt), oda visszaszámláló kerül.
"""

import math
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from erdtv import db

MAX_DAYS = 14


def next_label(category: str | None) -> str:
    """Visszaszámláló felirata a következő műsor kategóriájából (ugyanaz a szabály, mint az app.js-ben)."""
    return "Következik: " + (category if category in ("Pertu", "Brassai") else "Erdővidék TV")


def fill(conn: sqlite3.Connection, cfg: dict, until: datetime, now: datetime | None = None) -> dict:
    """Kitölti a lyukakat `until`-ig. A hívó zárja a tranzakciót (with conn: ...)."""
    now = now or datetime.now(timezone.utc)
    if not now < until <= now + timedelta(days=MAX_DAYS):
        raise ValueError(f"A vonalzó a jelen és {MAX_DAYS} nap között legyen")
    settings = cfg.get("fill", {})
    excluded = set(settings.get("exclude_categories", []))
    min_repeat = settings.get("min_repeat_hours", 48) * 3600
    conn.execute("BEGIN IMMEDIATE")   # amíg számolunk, más ne írjon a menetrendbe

    videos = [r for r in conn.execute(
        "SELECT v.id, v.duration_sec, c.name AS category FROM videos v "
        "LEFT JOIN categories c ON c.id = v.category_id "
        "WHERE v.fill_allowed = 1 AND v.missing = 0 AND v.duration_sec >= 1").fetchall()
        if r["category"] not in excluded]
    if not videos:
        raise ValueError("Nincs a Fill által használható videó (Videótár: Fill pipa)")

    items = []   # (kezdet, vég, kategória) epoch másodpercben
    uses: dict[int, list[float]] = {}
    for r in conn.execute(
            "SELECT s.start_at, s.duration_sec, s.video_id, c.name AS category FROM schedule s "
            "LEFT JOIN videos v ON v.id = s.video_id LEFT JOIN categories c ON c.id = v.category_id").fetchall():
        start = db.from_iso(r["start_at"]).timestamp()
        items.append((start, start + r["duration_sec"], r["category"]))
        uses.setdefault(r["video_id"], []).append(start)
    for r in conn.execute("SELECT video_id, started_at FROM history WHERE video_id IS NOT NULL").fetchall():
        uses.setdefault(r["video_id"], []).append(db.from_iso(r["started_at"]).timestamp())

    def distance(video_id: int, t: float) -> float:
        return min((abs(t - u) for u in uses.get(video_id, [])), default=math.inf)

    def insert(start: float, duration: int, video_id: int | None, kind: str, label: str) -> None:
        conn.execute("INSERT INTO schedule(start_at, duration_sec, video_id, kind, label) VALUES (?, ?, ?, ?, ?)",
                     (db.to_iso(datetime.fromtimestamp(start, timezone.utc)), duration, video_id, kind, label))

    result = {"videos": 0, "countdowns": 0, "repeats": 0}
    t, end = math.ceil(now.timestamp()) + 1, until.timestamp()
    while t < end:
        covering = [e for s, e, _ in items if s <= t < e]
        if covering:
            t = math.ceil(max(covering))
            continue
        nxt = min((i for i in items if i[0] > t), default=None, key=lambda i: i[0])
        stop = min(end, nxt[0]) if nxt else end   # a következő elem vagy a vonalzó, amelyik előbb jön
        room = math.floor(stop - t)
        fits = [v for v in videos if math.floor(v["duration_sec"]) <= room]
        if fits:
            best = max(fits, key=lambda v: (distance(v["id"], t), random.random()))
            duration = math.floor(best["duration_sec"])
            result["repeats"] += distance(best["id"], t) < min_repeat
            insert(t, duration, best["id"], "fill", "")
            uses.setdefault(best["id"], []).append(t)
            result["videos"] += 1
            t += duration
        else:
            if room >= 1:
                insert(t, room, None, "countdown", next_label(nxt[2] if nxt else None))
                result["countdowns"] += 1
            t = math.ceil(stop)
    return result
