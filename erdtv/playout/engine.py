"""A „rakodó”: képkockánként eldönti, melyik forrásból jön a kép, és felteszi a szalagra.

Bemenet:  `schedule` tábla (mi menjen mikor), `state.mode` (on_air / standby / off)
Kimenet:  kockák a Pipeline felé (→ UDP stream), sorok a `history` táblában (adásnapló),
          élő állapot a `state` táblában (`now_playing`, `engine`)

Működés röviden (másodpercenként 25-ször):
    1. Mennyi az idő a műsor órája szerint? (t)
    2. Mi menjen most? (mode + a `schedule` t-re eső eleme) → egy „kulcs”
    3. Ha a kulcs más, mint eddig: forrásváltás (+ adásnapló sor)
    4. A forrásból egy kocka a szalagra. Ha épp nincs kész kocka: pótkocka
       (az utolsó kép ismétlése, vagy a várakozó kép), így a szalag sosem áll meg.
       A késve érkező forrás a lekésett kockákat átugorja, így nem marad a terv mögött.
A következő műsor kicsomagolóját 3 mp-cel előre elindítjuk („előtöltés”), így a váltás pontos.
"""

import json
import logging
import signal
import time
from datetime import datetime, timezone
from pathlib import Path

from erdtv import config, db, schedule
from erdtv.playout import overlay
from erdtv.playout.encoder import Pipeline
from erdtv.playout.format import FPS, SILENCE
from erdtv.playout.sources import (
    CountdownSource, FileSource, MusicLoop, Source, StaticSource, render_standby_frame,
)

log = logging.getLogger("engine")

LEAD_SEC = 1.0        # ennyivel a falióra előtt jár a gyártás (puffer a kimenetben)
PREROLL_SEC = 3.0     # a következő műsor kicsomagolója ennyivel előbb indul
STALL_LIMIT = 5 * FPS # 5 mp kocka nélkül → a forrás hibás, átváltunk várakozó képre
START_LIMIT = 60 * FPS  # az első kockára tovább várunk (pl. bootkor lassú a lemez)
RESYNC_SEC = 2.0      # ekkora csúszásnál újraigazítjuk a műsor óráját


def epoch(iso: str) -> float:
    return db.from_iso(iso).timestamp()


def iso(ts: float) -> str:
    return db.to_iso(datetime.fromtimestamp(ts, timezone.utc))


class Slot:
    """Ami épp megy: a kulcs, a forrás, a hozzá tartozó adásnapló sor és a tervezett vége."""

    def __init__(self, key: tuple, source: Source, title: str, ends_at: float | None, history_id: int):
        self.key, self.source, self.title = key, source, title
        self.ends_at, self.history_id = ends_at, history_id
        self.stall = 0       # egymás utáni kocka nélküli ütemek (hibás forrás felismerése)
        self.behind = 0      # ennyi kockával jár a forrás a terv mögött
        self.started = False  # adott-e már kockát
        self.failed = False


class Engine:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.conn = db.connect(cfg["paths"]["database"])
        self.media_dir: Path = cfg["paths"]["media_dir"]
        self.workdir: Path = cfg["paths"]["database"].parent / "run"
        self.logo: Path = cfg["paths"]["logo"]

        music_path = cfg["standby"].get("music") or ""
        self.music = MusicLoop(config.ROOT / music_path if music_path else None)
        standby_frame = render_standby_frame(
            cfg["standby"]["title"], cfg["standby"].get("contact", ""), self.logo, self.workdir,
        )
        self.standby = StaticSource(standby_frame, self.music, cfg["standby"]["title"])

        self.pipeline: Pipeline | None = None
        self.slot: Slot | None = None
        self.prerolled: dict[tuple, Source] = {}
        self.preroll_failed: set[tuple] = set()   # ezeket nem próbáljuk újra előtölteni
        self.items: list = []
        self.mode = "on_air"
        self.last_video = standby_frame
        self.running = True
        self.stats = {"stall_frames": 0, "resyncs": 0, "pipeline_restarts": 0}

    # ------------------------------------------------------------------ menetrend
    def refresh_items(self, t: float) -> None:
        """A t körüli menetrend betöltése (−24 órától +1 óráig)."""
        rows = self.conn.execute(
            "SELECT s.*, v.title AS video_title, v.path AS video_path, v.missing AS video_missing, v.burned_in, c.name AS category "
            "FROM schedule s LEFT JOIN videos v ON v.id = s.video_id "
            "LEFT JOIN categories c ON c.id = v.category_id "
            "WHERE s.start_at >= ? AND s.start_at <= ? ORDER BY s.start_at",
            (iso(t - 86400), iso(t + 3600)),
        ).fetchall()
        self.items = [dict(r, start=epoch(r["start_at"])) for r in rows]

    def item_at(self, t: float) -> dict | None:
        current = None
        for item in self.items:
            if item["start"] <= t < item["start"] + item["duration_sec"]:
                current = item  # átfedésnél a később kezdődő nyer
        return current

    @staticmethod
    def item_key(item: dict) -> tuple:
        return ("item", item["id"], item["start_at"], item["duration_sec"], item["video_id"], item["label"])

    @staticmethod
    def same_file(a: tuple, b: tuple) -> bool:
        """Ugyanaz a videófájl-elem (azonosító, kezdés, videó), csak más hosszal/felirattal?"""
        return (a[0] == b[0] == "item" and a[1] == b[1] and a[2] == b[2]
                and a[4] == b[4] and a[4] is not None)   # visszaszámlálónál (video_id nincs) újra kell rajzolni

    def desired_key(self, t: float) -> tuple:
        if self.mode == "off":
            return ("off",)
        if self.mode == "standby":
            return ("standby",)
        item = self.item_at(t)
        return self.item_key(item) if item else ("gap",)

    # ------------------------------------------------------------------ források
    def open_source(self, item: dict, t: float) -> tuple[Source | None, str]:
        """Forrás egy menetrend-elemhez, a t időpontnak megfelelő pozíciótól."""
        offset = t - item["start"]
        end = item["start"] + item["duration_sec"]
        if item["kind"] == "countdown":
            label = item["label"] or self.cfg["countdown"]["default_label"]
            src = CountdownSource(end - t, label, self.logo, self.music, self.workdir)
            return src, src.title
        title = item["video_title"] or "(törölt videó)"
        path = self.media_dir / item["video_path"] if item["video_path"] else None
        if path is None or item["video_missing"] or not path.is_file():
            log.error("Hiányzó fájl: %s", title)
            return None, title
        log.info("Kicsomagoló indul: %s (%.1f mp-től)", title, max(0.0, offset))
        overlays = [] if item["burned_in"] else overlay.for_item(self.cfg, item["category"], item["start"])
        return FileSource(path, offset, title, overlays), title

    def preroll(self, t: float) -> None:
        """A következő 3 mp-ben induló műsor kicsomagolójának előre indítása."""
        wanted = set()
        for item in self.items if self.mode == "on_air" else []:
            if t < item["start"] <= t + PREROLL_SEC:
                key = self.item_key(item)
                wanted.add(key)
                if (key not in self.prerolled and key not in self.preroll_failed
                        and (self.slot is None or self.slot.key != key)):
                    src, _ = self.open_source(item, item["start"])
                    if src:
                        self.prerolled[key] = src
                        log.info("Előtöltés: %s", src.title)
                    else:
                        self.preroll_failed.add(key)
        for key in list(self.prerolled):
            if key not in wanted:
                self.prerolled.pop(key).close()
        self.preroll_failed &= wanted

    # ------------------------------------------------------------------ váltás
    def switch(self, key: tuple, t: float) -> None:
        note = ""
        if self.slot:
            if self.slot.source is not self.standby:
                self.slot.source.close()
            end_note = ""
            if self.slot.ends_at and t < self.slot.ends_at - 1:
                end_note = {"standby": "Stop miatt megszakadt", "off": "adás kikapcsolva"}.get(key[0], "megszakadt")
            self.close_history(self.slot.history_id, t, end_note)

        ends_at = None
        if key[0] == "item":
            item = next(i for i in self.items if self.item_key(i) == key)
            ends_at = item["start"] + item["duration_sec"]
            source = self.prerolled.pop(key, None)
            title = source.title if source else ""
            if source is None:
                source, title = self.open_source(item, t)
            if source is None:
                source, note = self.standby, "hiányzó fájl – várakozó kép ment helyette"
            video_id = item["video_id"]
            kind = "countdown" if item["kind"] == "countdown" else "video"
        else:
            source, video_id, kind = self.standby, None, key[0]
            title = {
                "standby": "Várakozó kép (Stop)",
                "gap": "Technikai szünet (nincs betervezett műsor)",
                "off": "Adás kikapcsolva",
            }[key[0]]

        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO history(video_id, title, kind, started_at, note) VALUES (?, ?, ?, ?, ?)",
                (video_id, title, kind, iso(t), note),
            )
        self.slot = Slot(key, source, title, ends_at, cur.lastrowid)
        log.info("▶ %s%s", title, f" ({note})" if note else "")

    def close_history(self, history_id: int, t: float, note: str = "") -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE history SET ended_at = ?, note = CASE WHEN ? = '' THEN note "
                "WHEN note = '' THEN ? ELSE note || '; ' || ? END WHERE id = ?",
                (iso(t), note, note, note, history_id),
            )

    def reopen_source(self, t: float) -> None:
        """Ha a műsor órája ugrott: a futó elem forrását a t-nek megfelelő pozíción nyitja újra."""
        slot = self.slot
        item = self.item_at(t)
        if slot.key[0] != "item" or slot.source is self.standby or item is None:
            return
        source, _ = self.open_source(item, t)
        if source:
            slot.source.close()
            slot.source = source
            slot.stall = slot.behind = 0
            slot.started = slot.failed = False

    # ------------------------------------------------------------------ egy kocka
    def next_frame(self) -> tuple[bytes, bytes]:
        slot = self.slot
        src = slot.source
        if slot.failed or src.ended:
            return self.standby.next_frame()
        # ha késve indult vagy elakadt, a lekésett kockákat átugorjuk, hogy utolérje a tervet
        while slot.behind and src.skip():
            slot.behind -= 1
        frame = src.next_frame()
        if frame:
            slot.stall = 0
            slot.started = True
            self.last_video = frame[0]
            return frame
        if src.ended:
            return self.standby.next_frame()
        slot.stall += 1
        slot.behind += 1
        self.stats["stall_frames"] += 1
        limit = STALL_LIMIT if slot.started else START_LIMIT
        if slot.stall >= limit:
            log.error("A forrás nem ad képet %d mp óta, várakozó képre váltok: %s", limit // FPS, slot.title)
            slot.failed = True
            with self.conn:
                self.conn.execute(
                    "UPDATE history SET note = 'hibás fájl / elakadt' WHERE id = ?", (slot.history_id,))
        return self.last_video, SILENCE   # rövid kimaradás: az utolsó kép kimerevítve

    # ------------------------------------------------------------------ állapot
    def publish_state(self, t: float, lag: float) -> None:
        slot = self.slot
        now_playing = {
            "title": slot.title if slot else "",
            "kind": slot.key[0] if slot else "",
            "item_id": slot.key[1] if slot and slot.key[0] == "item" else None,
            "ends_at": iso(slot.ends_at) if slot and slot.ends_at else None,
        }
        vbv = self.pipeline.vbv_warnings if self.pipeline else 0
        engine = {"mode": self.mode, "heartbeat": iso(time.time()), "lag_ms": round(lag * 1000),
                  "vbv_warnings": vbv, **self.stats}
        with self.conn:
            db.set_state(self.conn, "now_playing", json.dumps(now_playing, ensure_ascii=False))
            db.set_state(self.conn, "engine", json.dumps(engine))

    def read_mode(self) -> None:
        mode = db.get_state(self.conn, "mode")
        if mode not in schedule.MODES:
            mode = "on_air"
            with self.conn:
                db.set_state(self.conn, "mode", mode)
        if mode != self.mode:
            log.info("Üzemmód: %s → %s", self.mode, mode)
            self.mode = mode

    def recover_history(self) -> None:
        """Előző (összeomlott) futás lezáratlan adásnapló sorainak lezárása."""
        hb = json.loads(db.get_state(self.conn, "engine", "{}") or "{}").get("heartbeat") or db.utcnow()
        with self.conn:
            self.conn.execute(
                "UPDATE history SET ended_at = ?, note = CASE WHEN note = '' THEN 'playout leállt' "
                "ELSE note || '; playout leállt' END WHERE ended_at IS NULL",
                (hb,),
            )

    # ------------------------------------------------------------------ fő ciklus
    def run(self) -> None:
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "running", False))
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "running", False))
        self.recover_history()
        self.read_mode()

        t0_wall = time.time()
        t0_mono = time.monotonic()
        n = 0
        lag = 0.0
        reopen = False  # a műsor órája ugrott → a futó forrást újra kell pozicionálni
        while self.running:
            t = t0_wall + n / FPS  # a műsor órája: ennek a kockának az ideje

            if n % FPS == 0:                    # másodpercenként
                self.refresh_items(t)
                self.publish_state(t, lag)
            if n % (FPS // 2) == 0:             # fél másodpercenként
                self.read_mode()

            key = self.desired_key(t)
            if self.slot is not None and key != self.slot.key and self.same_file(self.slot.key, key):
                # ugyanaz a videó ugyanonnan: csak a hossza/felirata változott → nem nyitjuk újra (nincs ugrás)
                item = self.item_at(t)
                self.slot.key, self.slot.ends_at = key, item["start"] + item["duration_sec"]
            if self.slot is None or key != self.slot.key:
                self.preroll_failed.discard(key)
                self.switch(key, t)
            elif reopen:
                self.reopen_source(t)
            reopen = False

            # --- kikapcsolt adás: nincs kimenet, csak figyeljük az üzemmódot
            if self.mode == "off":
                if self.pipeline:
                    self.pipeline.stop()
                    self.pipeline = None
                for src in self.prerolled.values():
                    src.close()
                self.prerolled.clear()
                time.sleep(0.5)
                self.publish_state(time.time(), 0)
                t0_wall, t0_mono, n = time.time(), time.monotonic(), 0
                continue

            # --- kimenet indítása / újraindítása hiba esetén
            if self.pipeline is None or not self.pipeline.alive():
                if self.pipeline:
                    log.error("A kimenet (ffmpeg/tsp) leállt, újraindítom")
                    self.pipeline.stop()
                    self.stats["pipeline_restarts"] += 1
                    time.sleep(1)
                    reopen = True
                self.pipeline = Pipeline(self.cfg["output"])
                self.pipeline.start()
                t0_wall, t0_mono, n = time.time(), time.monotonic(), 0
                continue

            if n % 5 == 0:
                self.preroll(t)

            video, audio = self.next_frame()
            self.pipeline.write_frame(video, audio)
            n += 1

            # --- ütemezés: kocka n ideje t0 + n/25 (LEAD mp-cel előre)
            target = t0_mono + n / FPS - LEAD_SEC
            now = time.monotonic()
            if target > now:
                time.sleep(target - now)
            lag = now - target
            # lemaradtunk (pl. a gép elakadt), vagy a falióra ugrott (NTP) → újraigazítás
            drift = time.time() - (t0_wall + n / FPS - LEAD_SEC)
            if lag > RESYNC_SEC or abs(drift) > RESYNC_SEC:
                log.warning("Újraigazítás (lemaradás: %.1f s, óraeltérés: %.1f s)", lag, drift)
                self.stats["resyncs"] += 1
                t0_wall, t0_mono, n = time.time() + LEAD_SEC, time.monotonic() + LEAD_SEC, 0
                reopen = True

        # --- leállítás
        log.info("Playout leáll (statisztika: %s)", self.stats)
        if self.slot:
            if self.slot.source is not self.standby:
                self.slot.source.close()
            self.close_history(self.slot.history_id, time.time(), "playout leállítva")
        for src in self.prerolled.values():
            src.close()
        if self.pipeline:
            self.pipeline.stop()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    Engine(config.load()).run()


if __name__ == "__main__":
    main()
