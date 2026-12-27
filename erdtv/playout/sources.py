"""Kicsomagolók (források): képkockákat és hangot gyártanak a „rakodónak” (engine.py).

Minden forrás ugyanazt tudja: `next_frame()` → (kép, hang) egy képkockányi adat, vagy None,
ha épp nincs kész kocka. A rakodó nem tudja (és nem is kell tudnia), honnan jön a kép.

A házi formátum (amit minden forrás ad): format.py

A DIGI-s kép 16:9-re nyújtva jelenik meg (SAR 64:45), ezért a grafikákat (logó, feliratok)
1024×576-os „széles” vásznon rajzoljuk, és utána nyomjuk össze 720 szélesre.

Források:
    FileSource       – egy videófájl (adott pozíciótól), ffmpeg-gel kicsomagolva
    CountdownSource  – logó + felirat + fogyó mm:ss számláló (ffmpeg rajzolja), alatta zene
    StaticSource     – egyetlen kép végtelenítve (várakozó kép), alatta zene; azonnal kész
"""

import json
import logging
import os
import queue
import subprocess
import threading
from pathlib import Path

from erdtv.playout.format import (
    AUDIO_FRAME_BYTES, FPS, HEIGHT, SAMPLE_RATE, SILENCE, VIDEO_FRAME_BYTES, WIDTH, big_pipe,
)

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BACKGROUND = "0x0b1a2e"   # sötétkék háttér a grafikákhoz

# Széles (1024×576) vászonról a házi formátumra
SQUEEZE = f"scale={WIDTH}:{HEIGHT}:flags=lanczos,setsar=64/45,format=yuv420p"

# Videófájlok átalakítása a házi formátumra (az 1. blokkban élesben bevált lánc)
FILE_VIDEO_FILTER = (
    "bwdif=mode=0:parity=-1:deint=interlaced,"
    "fps=25,"
    "scale=w='if(gt(dar,16/9),720,trunc(576*dar*45/64/2)*2)':"
    "h='if(gt(dar,16/9),trunc(720/(dar*45/64)/2)*2,576)':flags=lanczos,"
    "pad=720:576:(ow-iw)/2:(oh-ih)/2,"
    "setsar=64/45,"
    "format=yuv420p"
)

log = logging.getLogger("sources")


def _escape_path(path: Path) -> str:
    """Fájlútvonal ffmpeg szűrőparaméterhez (a : és ' karakter különleges)."""
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


class MusicLoop:
    """A háttérzene a memóriában, körbe-körbe játszva. Üres útvonal → csend."""

    def __init__(self, path: Path | None):
        self.pcm = b""
        self.pos = 0
        if path and path.is_file():
            out = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                 "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "2", "pipe:1"],
                capture_output=True, check=False,
            ).stdout
            usable = len(out) - len(out) % AUDIO_FRAME_BYTES
            self.pcm = out[:usable]
            log.info("Háttérzene betöltve: %s (%.0f s)", path.name, usable / (AUDIO_FRAME_BYTES * FPS))

    def next(self) -> bytes:
        if not self.pcm:
            return SILENCE
        chunk = self.pcm[self.pos:self.pos + AUDIO_FRAME_BYTES]
        self.pos = (self.pos + AUDIO_FRAME_BYTES) % len(self.pcm)
        return chunk


class Source:
    """Közös alap. `ended` = a forrás elfogyott (videó vége), többet nem ad kockát."""

    title = ""
    ended = False

    def next_frame(self) -> tuple[bytes, bytes] | None:
        raise NotImplementedError

    def skip(self) -> bool:
        """Egy lekésett kocka eldobása (utolérés). False, ha most nem lehet."""
        return False

    def close(self) -> None:
        pass


class StaticSource(Source):
    """Egyetlen kép végtelenítve + zene. Nincs külön folyamat, mindig azonnal ad kockát."""

    def __init__(self, frame: bytes, music: MusicLoop, title: str):
        self.frame, self.music, self.title = frame, music, title

    def next_frame(self):
        return self.frame, self.music.next()


class _FfmpegSource(Source):
    """Egy ffmpeg folyamat, ami nyers képkockákat (és ha van, nyers hangot) ad két csövön.

    Két háttérszál olvassa a csöveket egy-egy sorba (queue), így a rakodó sosem vár az ffmpeg-re:
    ha épp nincs kész kocka, None-t kap, és helyette pótkockát tesz a szalagra.
    """

    VIDEO_QUEUE = 50   # kb. 2 mp előreolvasás (31 MB)

    def __init__(self, title: str):
        self.title = title
        self.video_q: queue.Queue = queue.Queue(self.VIDEO_QUEUE)
        self.audio_q: queue.Queue = queue.Queue()
        self.video_done = self.audio_done = False
        self.has_audio = False
        self.proc: subprocess.Popen | None = None
        self.closed = False
        self.ready = False   # az első kép+hang megérkezett
        threading.Thread(target=self._start, daemon=True, name=f"src:{title[:20]}").start()

    # --- leszármazottak adják meg ---
    def _build(self) -> tuple[list[str], bool]:
        """Visszaadja az ffmpeg parancsot és hogy ad-e hangot a pipe:3 csövön."""
        raise NotImplementedError

    def _extra_audio(self) -> bytes:
        """Ha az ffmpeg nem ad hangot: ez kerül alá (csend vagy zene)."""
        return SILENCE

    # --- működés ---
    def _start(self) -> None:
        try:
            cmd, self.has_audio = self._build()
        except Exception as exc:  # pl. ffprobe hiba
            log.error("Forrás indítása sikertelen (%s): %s", self.title, exc)
            self.video_done = self.audio_done = True
            return
        if self.closed:
            return
        a_read = a_write = None
        pass_fds: tuple = ()
        if self.has_audio:
            a_read, a_write = os.pipe()
            big_pipe(a_write)
            pass_fds = (a_write,)
            cmd = [c.replace("pipe:AUDIO", f"pipe:{a_write}") for c in cmd]
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            pass_fds=pass_fds,
        )
        big_pipe(self.proc.stdout.fileno())
        if a_write is not None:
            os.close(a_write)
            threading.Thread(target=self._read_audio, args=(a_read,), daemon=True).start()
        else:
            self.audio_done = True
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self._read_video()

    def _read_video(self) -> None:
        stream = self.proc.stdout
        while not self.closed:
            data = stream.read(VIDEO_FRAME_BYTES)
            if len(data) < VIDEO_FRAME_BYTES:
                break
            self.video_q.put(data)
        self.video_done = True

    def _read_audio(self, fd: int) -> None:
        with os.fdopen(fd, "rb", buffering=1 << 20) as stream:
            while not self.closed:
                data = stream.read(AUDIO_FRAME_BYTES)
                if not data:
                    break
                self.audio_q.put(data.ljust(AUDIO_FRAME_BYTES, b"\0"))
        self.audio_done = True

    def _read_stderr(self) -> None:
        for line in self.proc.stderr:
            text = line.decode(errors="replace").strip()
            if text:
                log.warning("ffmpeg (%s): %s", self.title, text)

    def next_frame(self):
        if self.ended:
            return None
        # Az elején megvárjuk, hogy kép ÉS hang is legyen, különben elcsúszna a hang.
        if not self.ready:
            have_v = not self.video_q.empty()
            have_a = not self.audio_q.empty() or self.audio_done
            if not (have_v and have_a):
                if self.video_done and self.video_q.empty():
                    self.ended = True
                return None
            self.ready = True
        try:
            video = self.video_q.get_nowait()
        except queue.Empty:
            if self.video_done:
                self.ended = True
            return None
        if self.has_audio:
            try:
                audio = self.audio_q.get_nowait()
            except queue.Empty:
                audio = SILENCE   # hang nélküli szakasz / a hangsáv rövidebb
        else:
            audio = self._extra_audio()
        return video, audio

    def skip(self) -> bool:
        # Csak ha a kocka után is marad kép, és a képhez a hang is megvan: így nem csúsznak szét.
        if not self.ready or self.video_q.qsize() < 2:
            return False
        if self.has_audio and self.audio_q.qsize() < 2 and not self.audio_done:
            return False
        self.video_q.get_nowait()
        if self.has_audio and not self.audio_q.empty():
            self.audio_q.get_nowait()
        return True

    def close(self) -> None:
        self.closed = True
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        # a sorok kiürítése, hogy az olvasó szálak ne ragadjanak be
        for q in (self.video_q, self.audio_q):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break


class FileSource(_FfmpegSource):
    """Egy videófájl a megadott pozíciótól (offset_sec), házi formátumra alakítva.

    overlays: sarokfeliratok, (kép, szélesség, magasság, x, y) – lásd overlay.py
    """

    def __init__(self, path: Path, offset_sec: float, title: str, overlays: list[tuple] = ()):
        self.path, self.offset, self.overlays = path, max(0.0, offset_sec), overlays
        super().__init__(title)

    def _build(self):
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(self.path)],
            capture_output=True, text=True, timeout=30, check=True,
        )
        kinds = [s.get("codec_type") for s in json.loads(probe.stdout).get("streams", [])]
        has_audio = "audio" in kinds
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
        if self.offset > 0:
            cmd += ["-ss", f"{self.offset:.3f}"]
        cmd += ["-i", str(self.path)]
        if self.overlays:
            graph, last = f"[0:v:0]{FILE_VIDEO_FILTER}[v0]", "v0"
            for i, (image, w, h, x, y) in enumerate(self.overlays, 1):
                graph += (f";movie='{_escape_path(image)}',scale={w}:{h}:flags=lanczos[o{i}];"
                          f"[{last}][o{i}]overlay={x}:{y},format=yuv420p[v{i}]")
                last = f"v{i}"
            cmd += ["-filter_complex", graph, "-map", f"[{last}]"]
        else:
            cmd += ["-map", "0:v:0", "-vf", FILE_VIDEO_FILTER]
        cmd += [
            "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1",
        ]
        if has_audio:
            cmd += [
                "-map", "0:a:0",
                "-af", f"aresample={SAMPLE_RATE}:async=1:first_pts=0",
                "-ac", "2", "-f", "s16le", "pipe:AUDIO",
            ]
        return cmd, has_audio


class CountdownSource(_FfmpegSource):
    """Logó + felirat (pl. „Következik: Pertu”) + fogyó mm:ss számláló, alatta a háttérzene."""

    def __init__(self, remaining_sec: float, label: str, logo: Path, music: MusicLoop, workdir: Path):
        self.remaining, self.label, self.logo, self.music = remaining_sec, label, logo, music
        self.label_file = workdir / "countdown_label.txt"
        super().__init__(f"Visszaszámláló – {label}")

    def _build(self):
        self.label_file.parent.mkdir(parents=True, exist_ok=True)
        self.label_file.write_text(self.label, encoding="utf-8")
        r = f"{self.remaining:.3f}"
        # hátralévő egész másodperc (felfelé kerekítve, így a végén 00:00 látszik)
        left = f"(trunc(max(0\\,{r}-t)+0.999))"
        clock = (
            f"%{{eif\\:trunc({left}/60)\\:d\\:2}}\\:%{{eif\\:mod({left}\\,60)\\:d\\:2}}"
        )
        graph = (
            f"color=c={BACKGROUND}:s=1024x576:r={FPS}:d={self.remaining + 1:.3f}[bg];"
            f"movie='{_escape_path(self.logo)}',scale=440:-1[logo];"
            f"[bg][logo]overlay=(W-w)/2:70,"
            f"drawtext=fontfile={FONT_BOLD}:textfile='{_escape_path(self.label_file)}':"
            f"fontcolor=white:fontsize=46:x=(w-tw)/2:y=330,"
            f"drawtext=fontfile={FONT_BOLD}:text='{clock}':"
            f"fontcolor=0xee1111:fontsize=96:x=(w-tw)/2:y=410,"
            f"{SQUEEZE}"
        )
        cmd = [
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", graph,
            "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1",
        ]
        return cmd, False

    def _extra_audio(self):
        return self.music.next()


def render_standby_frame(title: str, contact: str, logo: Path, workdir: Path) -> bytes:
    """Egyszer legyártja a várakozó képet (logó + „Technikai szünet” + elérhetőség) nyers kockaként."""
    workdir.mkdir(parents=True, exist_ok=True)
    title_file = workdir / "standby_title.txt"
    title_file.write_text(title, encoding="utf-8")
    contact_file = workdir / "standby_contact.txt"
    contact_file.write_text(contact or " ", encoding="utf-8")
    graph = (
        f"color=c={BACKGROUND}:s=1024x576:d=1[bg];"
        f"movie='{_escape_path(logo)}',scale=480:-1[logo];"
        f"[bg][logo]overlay=(W-w)/2:90,"
        f"drawtext=fontfile={FONT_BOLD}:textfile='{_escape_path(title_file)}':"
        f"fontcolor=white:fontsize=56:x=(w-tw)/2:y=350,"
        f"drawtext=fontfile={FONT}:textfile='{_escape_path(contact_file)}':"
        f"fontcolor=0xc8d2e0:fontsize=30:x=(w-tw)/2:y=450,"
        f"{SQUEEZE}"
    )
    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", graph,
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    if len(out) != VIDEO_FRAME_BYTES:
        raise RuntimeError(f"A várakozó kép mérete hibás: {len(out)} bájt")
    return out
