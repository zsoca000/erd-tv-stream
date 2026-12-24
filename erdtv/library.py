"""Beolvasó: a media/ mappa videóit felvezeti a `videos` táblába.

Bemenet:  a media/ mappa (és almappái) videófájljai
Kimenet:  sorok a `videos` táblában (cím, hossz, útvonal, alapértelmezett kategória a mappa szerint,
          adásszám a "497 musor" jellegű mappanévből); eltűnt fájl → missing = 1.
          A kézzel szerkesztett mezőket (cím, kategória, adásszám, fill) soha nem írja felül.

Futtatás:
    python -m erdtv.library           # egyszeri átnézés
    python -m erdtv.library --watch   # percenként újra (ez fut majd szolgáltatásként)
"""

import argparse
import json
import logging
import subprocess
import time
from pathlib import Path

from erdtv import config, db

log = logging.getLogger("library")


def probe(path: Path) -> float | None:
    """ffprobe-bal megméri a fájlt. Visszaadja a hosszt másodpercben, vagy None-t, ha használhatatlan."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type",
        "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        log.warning("ffprobe időtúllépés: %s", path)
        return None
    if result.returncode != 0:
        log.warning("ffprobe hiba (%s): %s", path.name, result.stderr.strip()[:200])
        return None

    data = json.loads(result.stdout)
    kinds = {s.get("codec_type") for s in data.get("streams", [])}
    duration = float(data.get("format", {}).get("duration") or 0)
    if "video" not in kinds:
        log.warning("Nincs benne videó, kihagyom: %s", path.name)
        return None
    if "audio" not in kinds:
        log.warning("Nincs benne hang (csenddel megy majd adásba): %s", path.name)
    if duration < 1:
        log.warning("Érvénytelen hossz (%.1f s), kihagyom: %s", duration, path.name)
        return None
    return duration


def scan(conn, cfg: dict, skip: dict[str, float]) -> None:
    """Egyszer átnézi a media/ mappát és frissíti a `videos` táblát.

    `skip`: a már hibásnak talált fájlok (útvonal → mtime), hogy ne mérjük őket újra percenként,
    amíg nem változnak.
    """
    media_dir: Path = cfg["paths"]["media_dir"]
    media_dir.mkdir(parents=True, exist_ok=True)
    exts = {e.lower() for e in cfg["library"]["extensions"]}
    settle = cfg["library"]["settle_sec"]
    now = time.time()

    known = {row["path"]: row for row in conn.execute("SELECT * FROM videos")}
    seen: set[str] = set()
    added = updated = 0

    for file in sorted(media_dir.rglob("*")):
        if not file.is_file() or file.suffix.lower() not in exts or file.name.startswith("."):
            continue
        rel = file.relative_to(media_dir).as_posix()
        seen.add(rel)
        st = file.stat()
        row = known.get(rel)

        if row and row["size_bytes"] == st.st_size and row["mtime"] == st.st_mtime:
            if row["missing"]:  # visszakerült
                with conn:
                    conn.execute("UPDATE videos SET missing = 0 WHERE id = ?", (row["id"],))
                log.info("Visszakerült: %s", rel)
            continue
        if now - st.st_mtime < settle:
            log.info("Még másolás alatt lehet, később nézem: %s", rel)
            continue
        if skip.get(rel) == st.st_mtime:
            continue

        duration = probe(file)
        if duration is None:
            skip[rel] = st.st_mtime
            continue

        folder = rel.split("/")[0] if "/" in rel else ""
        with conn:
            if row:
                conn.execute(
                    "UPDATE videos SET duration_sec = ?, size_bytes = ?, mtime = ?, missing = 0 WHERE id = ?",
                    (duration, st.st_size, st.st_mtime, row["id"]),
                )
                updated += 1
                log.info("Frissítve: %s (%.0f s)", rel, duration)
            else:
                conn.execute(
                    "INSERT INTO videos(path, title, folder, category_id, episode, duration_sec, size_bytes, "
                    "mtime, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (rel, file.stem, folder, db.default_category(conn, folder), db.episode_from_path(rel),
                     duration, st.st_size, st.st_mtime, db.utcnow()),
                )
                added += 1
                log.info("Új videó: %s (%.0f s)", rel, duration)

    gone = [row["id"] for path, row in known.items() if path not in seen and not row["missing"]]
    if gone:
        with conn:
            conn.executemany("UPDATE videos SET missing = 1 WHERE id = ?", [(i,) for i in gone])
        log.warning("%d videó eltűnt a mappából (missing = 1)", len(gone))
    if added or updated or gone:
        log.info("Átnézés kész: %d új, %d frissített, %d eltűnt", added, updated, len(gone))


def main() -> None:
    parser = argparse.ArgumentParser(description="A media/ mappa beolvasása a videos táblába")
    parser.add_argument("--watch", action="store_true", help="folyamatos figyelés")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")

    cfg = config.load()
    conn = db.connect(cfg["paths"]["database"])
    skip: dict[str, float] = {}
    while True:
        scan(conn, cfg, skip)
        if not args.watch:
            break
        time.sleep(cfg["library"]["scan_interval_sec"])


if __name__ == "__main__":
    main()
