"""Sarokfeliratok a műsorokon: állandó logó és „ISMÉTLÉS” (config.toml [overlay]).

Csak videófájlokra kerül (a várakozó képen és a visszaszámlálón a logó eleve rajta van).
A méretek a nézők által látott 1024×576-os (16:9) képre értendők.
"""

import logging
import struct
from pathlib import Path

from erdtv import schedule
from erdtv.playout.format import WIDTH

log = logging.getLogger("overlay")

SQUEEZE_X = WIDTH / 1024   # vízszintes összenyomás a 720 széles kockára
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")


def png_size(path: Path) -> tuple[int, int]:
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Nem PNG: {path}")
    return struct.unpack(">II", head[16:24])


def place(path: Path, corner: str, width: int, margin_x: int, margin_y: int) -> tuple[Path, int, int, str, str]:
    """(kép, szélesség, magasság, x, y) a 720×576-os kockán; x/y ffmpeg overlay kifejezés."""
    src_w, src_h = png_size(path)
    w, h = round(width * SQUEEZE_X), round(width * src_h / src_w)
    mx = round(margin_x * SQUEEZE_X)
    x = str(mx) if corner.endswith("left") else f"W-w-{mx}"
    y = str(margin_y) if corner.startswith("top") else f"H-h-{margin_y}"
    return path, w, h, x, y


def for_item(cfg: dict, category: str | None, start_ts: float) -> list[tuple]:
    """A start_ts-kor kezdődő műsorelem feliratai. Fix műsorsávban nincs „ISMÉTLÉS”."""
    opt = cfg.get("overlay", {})
    if category in opt.get("exclude_categories", []):
        return []
    wanted = [("logo", "logo", 90)]
    if not schedule.in_fixed_slot(cfg.get("fixed_slot", []), start_ts):
        wanted.append(("repeat", "repeat_logo", 140))
    result = []
    for name, path_key, default_width in wanted:
        corner = opt.get(f"{name}_corner", "")
        if not corner:
            continue
        try:
            if corner not in CORNERS:
                raise ValueError(f"ismeretlen sarok: {corner}")
            result.append(place(cfg["paths"][path_key], corner, opt.get(f"{name}_width", default_width),
                                opt.get("margin_x", 48), opt.get("margin_y", 28)))
        except (OSError, ValueError, KeyError) as exc:
            log.error("A(z) %s felirat kimarad: %s", name, exc)   # az adás nem állhat le miatta
    return result
