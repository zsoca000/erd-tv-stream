#!/usr/bin/env python3
"""
DIGI-kompatibilis MPEG-2 TS streamer (FFmpeg + TSDuck tsp regulate).
A hardveres encoder Wireshark-mentése (encoder-packets.pcapng) alapján
konfigurált paraméterekkel, burst-mentes CBR csomagütemezéssel.
"""

import argparse
import logging
import os
import shutil
import signal
import subprocess
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)


def check_dependencies() -> None:
    """Ellenőrzi, hogy az ffmpeg és a tsp (TSDuck) elérhető-e."""
    missing = [cmd for cmd in ("ffmpeg", "tsp") if shutil.which(cmd) is None]
    if missing:
        logging.error(
            "Hiányzó program(ok): %s. Telepítsd őket a docs/LINUX_SETUP.md alapján!",
            ", ".join(missing),
        )
        sys.exit(1)


def build_ffmpeg_cmd(args: argparse.Namespace) -> list[str]:
    """Összeállítja az FFmpeg kódoló és MPEG-TS muxoló parancsot."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning", "-stats"]
    if args.loop:
        cmd.extend(["-stream_loop", "-1"])

    cmd.extend([
        "-i", args.file,
        "-map", "0:v:0",
        "-map", "0:a:0",
        "-vf", (
            "bwdif=mode=0:parity=-1:deint=interlaced,"
            "fps=25,"
            "scale=iw*sar:ih,"
            "scale=1024:576:force_original_aspect_ratio=decrease,"
            "pad=1024:576:(ow-iw)/2:(oh-ih)/2,"
            "scale=720:576:flags=lanczos,"
            "setsar=64/45,"
            "setdar=16/9,"
            "format=yuv420p"
        ),
        "-c:v", "mpeg2video",
        "-b:v", args.video_bitrate,
        "-minrate", args.video_bitrate,
        "-maxrate", args.video_bitrate,
        "-bufsize", "1835k",
        "-mbd", "rd",
        "-trellis", "2",
        "-cmp", "2",
        "-subcmp", "2",
        "-dc", "10",
        "-flags", "+cgop",
        "-sc_threshold", "1000000000",
        "-g", "12",
        "-bf", "2",
        "-c:a", "mp2",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-af", "aresample=async=1",
        "-f", "mpegts",
        "-mpegts_transport_stream_id", "1",
        "-mpegts_original_network_id", "1",
        "-mpegts_service_id", "1",
        "-mpegts_pmt_start_pid", "0x0020",
        "-streamid", "0:0x0100",
        "-streamid", "1:0x0102",
        "-metadata", f"service_name={args.service_name}",
        "-metadata", f"service_provider={args.service_provider}",
        "-muxrate", str(args.bitrate),
        "-pcr_period", "30",
        "pipe:1",
    ])
    return cmd


def build_tsp_cmd(args: argparse.Namespace) -> list[str]:
    """Összeállítja a TSDuck csomagütemező (CBR pacer) és UDP küldő parancsot."""
    cmd = [
        "tsp",
        "--realtime",
        "--buffer-size-mb", "2",
        "--max-input-packets", "7",
        "--max-flushed-packets", "7",
        "--bitrate", str(args.bitrate),
        "-P", "regulate",
        "--bitrate", str(args.bitrate),
        "--packet-burst", "7",
        "-O", "ip", f"{args.dest_ip}:{args.port}",
        "--packet-burst", "7",
        "--enforce-burst",
        "--ttl", "64",
    ]
    if args.local_ip:
        cmd.extend(["--local-address", args.local_ip])
    if args.src_port:
        cmd.extend(["--local-port", str(args.src_port)])
    return cmd


def run_stream(args: argparse.Namespace) -> int:
    """Elindítja az FFmpeg -> tsp pipeline-t és kezeli a leállítást."""
    if not os.path.isfile(args.file):
        logging.error("A videófájl nem található: %s", args.file)
        return 1

    ffmpeg_cmd = build_ffmpeg_cmd(args)
    tsp_cmd = build_tsp_cmd(args)

    logging.info("Stream indítása: %s -> %s:%d (%d bps CBR)", args.file, args.dest_ip, args.port, args.bitrate)
    logging.info("FFmpeg: %s", " ".join(ffmpeg_cmd))
    logging.info("TSDuck: %s", " ".join(tsp_cmd))

    ffmpeg_proc = subprocess.Popen(ffmpeg_cmd, stdout=subprocess.PIPE)
    tsp_proc = subprocess.Popen(tsp_cmd, stdin=ffmpeg_proc.stdout)
    # Engedjük, hogy az ffmpeg SIGPIPE-ot kapjon, ha a tsp leáll
    if ffmpeg_proc.stdout:
        ffmpeg_proc.stdout.close()

    def handle_sigint(signum, frame):
        logging.info("Leállítás kérése (signal %s)...", signum)
        tsp_proc.terminate()
        ffmpeg_proc.terminate()

    signal.signal(signal.SIGINT, handle_sigint)
    signal.signal(signal.SIGTERM, handle_sigint)

    tsp_rc = tsp_proc.wait()
    ffmpeg_rc = ffmpeg_proc.wait()
    logging.info("Stream leállt (ffmpeg=%d, tsp=%d)", ffmpeg_rc, tsp_rc)
    return tsp_rc or ffmpeg_rc


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="DIGI-kompatibilis CBR MPEG-2 TS streamer (FFmpeg + TSDuck)"
    )
    parser.add_argument("--file", "-f", required=True, help="Bemeneti videófájl elérési útja")
    parser.add_argument("--dest-ip", "-d", default="239.67.0.10", help="Cél IP (alapértelmezett: 239.67.0.10)")
    parser.add_argument("--port", "-p", type=int, default=4000, help="Cél UDP port (alapértelmezett: 4000)")
    parser.add_argument("--local-ip", "-l", default="", help="Kimenő hálózati kártya IP-je (pl. 192.168.0.75)")
    parser.add_argument("--src-port", type=int, default=0, help="Forrás UDP port (opcionális, pl. 4000)")
    parser.add_argument("--bitrate", "-b", type=int, default=4_000_000, help="Teljes TS bitráta bps-ben (alap: 4000000)")
    parser.add_argument("--video-bitrate", default="3300k", help="Videó bitráta (alap: 3300k)")
    parser.add_argument("--service-name", default="ERD TV", help="SDT service_name (alap: ERD TV)")
    parser.add_argument("--service-provider", default="ERD TV", help="SDT service_provider (alap: ERD TV)")
    parser.add_argument("--loop", action="store_true", help="Videó végtelenített ismétlése")
    return parser.parse_args()


if __name__ == "__main__":
    check_dependencies()
    sys.exit(run_stream(parse_args()))
