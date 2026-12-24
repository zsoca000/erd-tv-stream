"""A config.toml beolvasása. Minden relatív útvonal a projekt gyökeréhez képest értendő."""

import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# ERDTV_CONFIG: másik konfigurációs fájl (pl. tesztpéldányhoz, külön adatbázissal és kimenettel)
CONFIG_FILE = Path(os.environ.get("ERDTV_CONFIG") or ROOT / "config.toml")
# Mellette a gitből kizárt helyi fájl: jelszó és a gépre/hálózatra jellemző értékek (minta: config.local.example.toml)
LOCAL_FILE = CONFIG_FILE.with_name(CONFIG_FILE.stem + ".local.toml")


def _merge(base: dict, extra: dict) -> None:
    """A helyi fájl értékei felülírják az alapokat (táblánként, kulcsonként)."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def load() -> dict:
    with open(CONFIG_FILE, "rb") as f:
        cfg = tomllib.load(f)
    if LOCAL_FILE.is_file():
        with open(LOCAL_FILE, "rb") as f:
            _merge(cfg, tomllib.load(f))
    for key, value in cfg["paths"].items():
        cfg["paths"][key] = (ROOT / value).resolve()
    return cfg
