"""A szalag vége: az állandóan futó enkóder (ffmpeg) + csomagütemező (TSDuck tsp).

Bemenet:  nyers képkockák és hang a rakodótól (write_frame)
Kimenet:  DIGI-kompatibilis 4 Mbps CBR MPEG-2 TS UDP-n (a config [output] része szerint)

    rakodó ──kép──►┐
                   ├─► ffmpeg (MPEG-2 + MP2 + TS mux) ──► tsp regulate ──► UDP
    rakodó ──hang─►┘

A kódolási és csomagolási paraméterek az 1. blokkban élesben igazoltak (stream/streamer.py).
"""

import logging
import os
import queue
import subprocess
import threading

from erdtv.playout.sources import FPS, HEIGHT, SAMPLE_RATE, WIDTH, _big_pipe

log = logging.getLogger("encoder")


def build_encoder_cmd(out: dict, audio_fd: int) -> list[str]:
    return [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", os.environ.get("ERDTV_ENCODER_LOGLEVEL", "error"),
        # 1. bemenet: nyers kép a stdin-en
        "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
        "-thread_queue_size", "64", "-i", "pipe:0",
        # 2. bemenet: nyers hang külön csövön
        "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "2",
        "-thread_queue_size", "64", "-i", f"pipe:{audio_fd}",
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "setsar=64/45",
        # videó: MPEG-2 (1. blokk beállításai)
        "-c:v", "mpeg2video", "-b:v", "3350k", "-maxrate", "3550k", "-bufsize", "1835k",
        "-mbd", "rd", "-trellis", "2", "-cmp", "2", "-subcmp", "2", "-dc", "10",
        "-flags", "+cgop", "-sc_threshold", "1000000000", "-g", "12", "-bf", "2",
        # hang: MP2 192 kbps
        "-c:a", "mp2", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        # TS mux: PID-ek, SDT, CBR
        "-f", "mpegts",
        "-mpegts_transport_stream_id", "1", "-mpegts_original_network_id", "1",
        "-mpegts_service_id", "1", "-mpegts_pmt_start_pid", "0x0020",
        "-streamid", "0:0x0100", "-streamid", "1:0x0102",
        "-metadata", f"service_name={out['service_name']}",
        "-metadata", f"service_provider={out['service_provider']}",
        "-muxrate", str(out["bitrate"]), "-pcr_period", "30",
        "pipe:1",
    ]


def build_tsp_cmd(out: dict) -> list[str]:
    cmd = [
        "tsp", "--realtime", "--buffer-size-mb", "2",
        "--max-input-packets", "7", "--max-flushed-packets", "7",
        "--bitrate", str(out["bitrate"]),
        "-P", "regulate", "--bitrate", str(out["bitrate"]), "--packet-burst", "7",
        "-O", "ip", f"{out['dest_ip']}:{out['port']}",
        "--packet-burst", "7", "--enforce-burst", "--ttl", "64",
    ]
    if out.get("local_ip"):
        cmd += ["--local-address", out["local_ip"]]
    return cmd


class Pipeline:
    """Elindítja és leállítja az enkóder + tsp párost; fogadja a kockákat.

    A kép és a hang külön csövön megy az ffmpeg-be; mindkettőt egy-egy író szál táplálja
    kis sorból, így a két cső nem akaszthatja meg egymást.
    """

    QUEUE = 25  # kb. 1 mp puffer

    def __init__(self, out: dict):
        self.out = out
        self.encoder: subprocess.Popen | None = None
        self.tsp: subprocess.Popen | None = None
        self.video_q: queue.Queue = queue.Queue(self.QUEUE)
        self.audio_q: queue.Queue = queue.Queue(self.QUEUE)
        self.failed = False
        self.stopping = False
        self.vbv_warnings = 0   # az enkóder „rc buffer underflow” jelzései (számoljuk, nem naplózzuk)

    def start(self) -> None:
        a_read, a_write = os.pipe()
        _big_pipe(a_write)
        self.encoder = subprocess.Popen(
            build_encoder_cmd(self.out, a_read),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            pass_fds=(a_read,),
        )
        os.close(a_read)
        _big_pipe(self.encoder.stdin.fileno())
        self.tsp = subprocess.Popen(
            build_tsp_cmd(self.out), stdin=self.encoder.stdout, stderr=subprocess.PIPE,
        )
        self.encoder.stdout.close()  # a tsp-é; ha a tsp leáll, az ffmpeg is észreveszi
        audio_stream = os.fdopen(a_write, "wb", buffering=0)
        threading.Thread(target=self._writer, args=(self.video_q, self.encoder.stdin), daemon=True).start()
        threading.Thread(target=self._writer, args=(self.audio_q, audio_stream), daemon=True).start()
        threading.Thread(target=self._log_stderr, args=(self.encoder, "ffmpeg"), daemon=True).start()
        threading.Thread(target=self._log_stderr, args=(self.tsp, "tsp"), daemon=True).start()
        log.info("Kimenet elindítva → %s:%s (%d bps)", self.out["dest_ip"], self.out["port"], self.out["bitrate"])

    def _writer(self, q: queue.Queue, stream) -> None:
        try:
            while True:
                data = q.get()
                if data is None:
                    break
                stream.write(data)
        except (BrokenPipeError, ValueError, OSError):
            self.failed = True
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def _log_stderr(self, proc: subprocess.Popen, name: str) -> None:
        for line in proc.stderr:
            text = line.decode(errors="replace").strip()
            if "rc buffer underflow" in text:
                self.vbv_warnings += 1
            elif "max bitrate possibly too small" in text:
                pass
            elif text and not self.stopping:   # szándékos leállításkor a „Broken pipe” üzenet érdektelen
                log.warning("%s: %s", name, text)

    def write_frame(self, video: bytes, audio: bytes, timeout: float = 2.0) -> None:
        """Egy kocka a szalagra. Ha a kimenet 2 mp-ig nem fogad, hibásnak jelöljük."""
        try:
            self.video_q.put(video, timeout=timeout)
            self.audio_q.put(audio, timeout=timeout)
        except queue.Full:
            self.failed = True

    def alive(self) -> bool:
        return (
            not self.failed
            and self.encoder is not None and self.encoder.poll() is None
            and self.tsp is not None and self.tsp.poll() is None
        )

    def stop(self) -> None:
        self.stopping = True
        for q in (self.video_q, self.audio_q):
            try:
                q.put_nowait(None)
            except queue.Full:
                pass
        for proc in (self.encoder, self.tsp):
            if proc and proc.poll() is None:
                proc.terminate()
        for proc in (self.encoder, self.tsp):
            if proc:
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
        log.info("Kimenet leállítva")
