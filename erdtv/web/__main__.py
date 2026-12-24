"""A weboldal indítása: python -m erdtv.web"""

import uvicorn

from erdtv import config, db


def main() -> None:
    cfg = config.load()
    if not cfg["web"].get("password"):
        raise SystemExit("Nincs webes jelszó: állítsd be a config.local.toml [web] password értékét "
                         "(minta: config.local.example.toml).")
    db.connect(cfg["paths"]["database"]).close()   # táblák / migráció egyszer, induláskor
    # 0.0.0.0: elérhető a LAN-ról és a Tailscale-ről is; a DIGI-portot a tűzfal (ufw) zárja le.
    uvicorn.run("erdtv.web.app:app", host="0.0.0.0", port=cfg["web"]["port"], log_level="info")


if __name__ == "__main__":
    main()
