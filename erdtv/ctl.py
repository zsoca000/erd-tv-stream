"""Parancssori vezérlő – teszteléshez és vészhelyzetre (a weboldal ugyanezt csinálja majd).

    python -m erdtv.ctl status                       # mi megy most, üzemmód, állapot
    python -m erdtv.ctl mode standby|on_air|off      # Stop / Start / Adás kikapcsolása
    python -m erdtv.ctl videos                       # a videótár listája (id, hossz, cím)
    python -m erdtv.ctl add 3                        # 3-as videó a menetrend végére (vagy most+5 mp-re)
    python -m erdtv.ctl add 3 --at 18:30             # adott (mai, helyi) időpontra
    python -m erdtv.ctl add countdown --duration 60 --label "Következik: Pertu"
    python -m erdtv.ctl list                         # a mai menetrend
    python -m erdtv.ctl history                      # az utolsó 20 adásnapló sor
    python -m erdtv.ctl clear                        # a jövőbeli menetrend törlése
"""

import argparse
import math
from datetime import datetime, timedelta, timezone

from erdtv import config, db


def local(iso: str | None) -> str:
    return db.from_iso(iso).astimezone().strftime("%m-%d %H:%M:%S") if iso else "…"


def schedule_end(conn) -> datetime | None:
    row = conn.execute(
        "SELECT start_at, duration_sec FROM schedule ORDER BY start_at DESC LIMIT 1").fetchone()
    if not row:
        return None
    # Egymás után tett elemek egész másodpercre kerülnek; a következő az előző vége LEFELÉ kerekítve
    # indul (legfeljebb 1 mp-et vágunk le az előző végéből, így nincs villanás a kettő között).
    return db.from_iso(row["start_at"]) + timedelta(seconds=math.floor(row["duration_sec"]))


def main() -> None:
    p = argparse.ArgumentParser(description="ERD TV playout vezérlő")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    m = sub.add_parser("mode")
    m.add_argument("mode", choices=["on_air", "standby", "off"])
    sub.add_parser("videos")
    a = sub.add_parser("add")
    a.add_argument("what", help="videó id vagy 'countdown'")
    a.add_argument("--at", help="kezdés helyi időben (HH:MM vagy HH:MM:SS); alap: a menetrend vége")
    a.add_argument("--duration", type=float, help="hossz mp-ben (visszaszámlálónál kötelező)")
    a.add_argument("--label", default="", help="visszaszámláló felirata")
    sub.add_parser("list")
    sub.add_parser("history")
    sub.add_parser("clear")
    args = p.parse_args()

    conn = db.connect(config.load()["paths"]["database"])
    now = datetime.now(timezone.utc)

    if args.cmd == "status":
        print("üzemmód:  ", db.get_state(conn, "mode", "on_air"))
        print("most megy:", db.get_state(conn, "now_playing", "{}"))
        print("motor:    ", db.get_state(conn, "engine", "{}"))

    elif args.cmd == "mode":
        with conn:
            db.set_state(conn, "mode", args.mode)
        print("üzemmód →", args.mode)

    elif args.cmd == "videos":
        rows = conn.execute(
            "SELECT v.*, c.name AS category FROM videos v LEFT JOIN categories c ON c.id = v.category_id "
            "ORDER BY v.folder, v.title")
        for r in rows:
            flag = " (HIÁNYZIK)" if r["missing"] else ""
            cat = r["category"] or "besorolatlan"
            print(f"{r['id']:>4}  {r['duration_sec'] / 60:6.1f} perc  {cat:<12} {r['title']}{flag}")

    elif args.cmd == "add":
        if args.at:
            hms = [int(x) for x in args.at.split(":")] + [0]
            start = datetime.now().astimezone().replace(
                hour=hms[0], minute=hms[1], second=hms[2], microsecond=0)
        else:
            end = schedule_end(conn)
            start = end if end and end > now else now.replace(microsecond=0) + timedelta(seconds=5)
        if args.what == "countdown":
            if not args.duration:
                p.error("visszaszámlálónál kötelező a --duration")
            video_id, duration, kind = None, round(args.duration), "countdown"
        else:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(args.what),)).fetchone()
            if not row:
                p.error(f"nincs {args.what} azonosítójú videó")
            video_id, kind = row["id"], "manual"
            duration = round(args.duration) if args.duration else max(1, math.floor(row["duration_sec"]))
        with conn:
            conn.execute(
                "INSERT INTO schedule(start_at, duration_sec, video_id, kind, label) VALUES (?, ?, ?, ?, ?)",
                (db.to_iso(start), duration, video_id, kind, args.label),
            )
        print(f"betéve: {local(db.to_iso(start))}  ({duration:.0f} mp)")

    elif args.cmd == "list":
        day_start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        rows = conn.execute(
            "SELECT s.*, v.title FROM schedule s LEFT JOIN videos v ON v.id = s.video_id "
            "WHERE s.start_at >= ? ORDER BY s.start_at", (db.to_iso(day_start),))
        for r in rows:
            title = r["title"] or f"[visszaszámláló] {r['label']}"
            print(f"{r['id']:>4}  {local(r['start_at'])}  {r['duration_sec']:7.0f} mp  {r['kind']:<9} {title}")

    elif args.cmd == "history":
        rows = conn.execute("SELECT * FROM history ORDER BY id DESC LIMIT 20").fetchall()
        for r in reversed(rows):
            note = f"  [{r['note']}]" if r["note"] else ""
            print(f"{local(r['started_at'])} → {local(r['ended_at'])}  {r['title']}{note}")

    elif args.cmd == "clear":
        with conn:
            n = conn.execute("DELETE FROM schedule WHERE start_at > ?", (db.to_iso(now),)).rowcount
        print(f"{n} jövőbeli elem törölve")


if __name__ == "__main__":
    main()

