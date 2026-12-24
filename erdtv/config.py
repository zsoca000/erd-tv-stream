"""A config.toml beolvasása. Minden relatív útvonal a projekt gyökeréhez képest értendő."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.toml"


def load() -> dict:
    with open(CONFIG_FILE, "rb") as f:
        cfg = tomllib.load(f)
    for key, value in cfg["paths"].items():
        cfg["paths"][key] = (ROOT / value).resolve()
    return cfg
