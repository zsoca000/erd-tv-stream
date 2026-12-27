"""A menetrend szabályai – egy helyen. A weboldal, a parancssori vezérlő és a Fill mind ezt használja.

A függvények nem zárnak tranzakciót: a hívó teszi `with conn:` blokkba őket.
Hibák: Overlap (átfedés), LookupError (nincs ilyen videó), ValueError (hibás adat).
"""

import math
import sqlite3
from datetime import datetime, timedelta

from erdtv import db

MODES = ("on_air", "standby", "off")   # üzemmódok: adás / várakozó kép (Stop) / kikapcsolva
COUNTDOWN_SEC = 300                    # visszaszámláló alap hossza
OVERLAP_TOLERANCE = 0.001              # mp; gyakorlatilag nulla: két elem soha nem fut egyszerre


class Overlap(ValueError):
    pass


def video_seconds(duration_sec: float) -> int:
    """Ennyit foglal egy videó a tervben. Egész másodpercre lefelé: a következő elem így pontosan a végén
    kezdődik (nincs átfedés, nincs rés); a videó utolsó tört másodperce (jellemzően fekete) elmarad."""
    return max(1, math.floor(duration_sec))


def countdown_label(next_category: str | None) -> str:
    """Visszaszámláló felirata a következő műsor kategóriájából."""
    return "Következik: " + (next_category if next_category in ("Pertu", "Brassai") else "Erdővidék TV")


def in_fixed_slot(slots: list[dict], start_ts: float, early_sec: int = 600) -> bool:
    """A start_ts-kor kezdődő elem fix műsorsávba esik-e (helyi idő; a sáv előtt max. 10 perccel is számít)."""
    start = datetime.fromtimestamp(start_ts).astimezone()
    for slot in slots:
        hour, minute = map(int, slot["start"].split(":"))
        for back in (-1, 0, 1):   # éjfélen átnyúló sáv / éjfél előtti korai kezdés
            day = start.date() - timedelta(days=back)
            if day.isoweekday() != slot["weekday"]:
                continue
            begin = datetime(day.year, day.month, day.day, hour, minute).astimezone()
            if -early_sec <= (start - begin).total_seconds() < slot["duration_min"] * 60:
                return True
    return False


def bump_rev(conn: sqlite3.Connection) -> None:
    """A menetrend „verziója”: minden módosításnál nő, így a nyitott böngészők tudják, hogy frissítsenek."""
    db.set_state(conn, "schedule_rev", str(int(db.get_state(conn, "schedule_rev", "0") or 0) + 1))


def set_mode(conn: sqlite3.Connection, mode: str) -> None:
    if mode not in MODES:
        raise ValueError("Ismeretlen üzemmód")
    db.set_state(conn, "mode", mode)


def check_free(conn: sqlite3.Connection, start: datetime, duration: float, ignore_ids: set[int] = frozenset()) -> None:
    """Az elem nem fedhet át mással. A terv bárhol szerkeszthető (múlt is): a lejátszó mindig csak azt
    nézi, mi van a terv szerint *most*, így a múlt átírása az adást nem érinti, a futó elem cseréje
    pedig azonnal (a falióra szerinti pozícióból) érvényesül. Ami ténylegesen lement, az adásnaplóban marad."""
    if duration < 1:
        raise ValueError("Túl rövid elem")
    end = start + timedelta(seconds=duration)
    rows = conn.execute(
        "SELECT s.id, s.start_at, s.duration_sec, COALESCE(v.title, s.label) AS title "
        "FROM schedule s LEFT JOIN videos v ON v.id = s.video_id "
        "WHERE s.start_at < ? AND s.start_at > ?",
        (db.to_iso(end), db.to_iso(start - timedelta(days=2))),
    ).fetchall()
    for r in rows:
        if r["id"] in ignore_ids:
            continue
        other = db.from_iso(r["start_at"])
        overlap = (min(end, other + timedelta(seconds=r["duration_sec"])) - max(start, other)).total_seconds()
        if overlap > OVERLAP_TOLERANCE:
            local = other.astimezone().strftime("%H:%M")
            raise Overlap(f"Átfedés: „{r['title'] or 'visszaszámláló'}” ({local})")


def insert(conn: sqlite3.Connection, start: datetime, duration: float, video_id: int | None,
           kind: str, label: str = "") -> int:
    """Nyers beszúrás, ellenőrzés nélkül (a hívó már tudja, hogy a hely szabad)."""
    return conn.execute(
        "INSERT INTO schedule(start_at, duration_sec, video_id, kind, label) VALUES (?, ?, ?, ?, ?)",
        (db.to_iso(start), duration, video_id, kind, label),
    ).lastrowid


def add(conn: sqlite3.Connection, start: datetime, video_id: int | None = None,
        duration: float | None = None, label: str = "") -> int:
    """Kézzel betett elem: videó, vagy (video_id nélkül) visszaszámláló. Visszaadja az azonosítóját."""
    if video_id is None:
        kind, duration = "countdown", round(duration or COUNTDOWN_SEC)
        if not label:
            nxt = conn.execute(
                "SELECT c.name FROM schedule s LEFT JOIN videos v ON v.id = s.video_id "
                "LEFT JOIN categories c ON c.id = v.category_id WHERE s.start_at >= ? ORDER BY s.start_at LIMIT 1",
                (db.to_iso(start - timedelta(seconds=1)),),
            ).fetchone()
            label = countdown_label(nxt[0] if nxt else None)
    else:
        video = conn.execute("SELECT duration_sec, missing FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not video:
            raise LookupError("Nincs ilyen videó")
        if video["missing"]:
            raise ValueError("A videó fájlja hiányzik, nem tervezhető be")
        kind, duration = "manual", duration or video_seconds(video["duration_sec"])
    check_free(conn, start, duration)
    item_id = insert(conn, start, duration, video_id, kind, label.strip())
    bump_rev(conn)
    return item_id


def delete(conn: sqlite3.Connection, ids: list[int]) -> int:
    n = conn.executemany("DELETE FROM schedule WHERE id = ?", [(i,) for i in ids]).rowcount
    bump_rev(conn)
    return n
