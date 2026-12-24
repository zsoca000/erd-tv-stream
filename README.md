# ERD TV – Szoftveres Playout & IP Streamer

A projekt célja a külső hardveres MPEG-2 enkóder (és hosszú távon a régi Windows/DeckLink playout) kiváltása Linux-alapú szoftveres streameléssel és műsorütemezővel.

Részletes projektterv és aktuális állapot: [PROJECT.md](PROJECT.md)

## Mappaszerkezet

- `erdtv/` – **2. Blokk (Aktív): ütemező és 24/7 playout**
  - `db.py` – az SQLite adatbázis 4 táblája (`videos`, `schedule`, `history`, `state`)
  - `library.py` – beolvasó: a `media/` mappa videóit felvezeti a `videos` táblába
  - `config.py` – a `config.toml` beolvasása
- `config.toml` – beállítások (kimenet, fix műsorsávok, Fill-szabály, jelszó)
- `stream/` – **1. Blokk: IP streamelés és hálózati elemzés**
  - `streamer.py` – önálló `FFmpeg + TSDuck` CBR streamer (diagnosztikához)
  - `analyze_pcap.py` – `.pcap` / `.pcapng` csomagütemezés- és PID-elemző
- `docs/` – **Dokumentáció és specifikációk**
  - `RCS - IP Contribution Specification v1.4-1.pdf` – DIGI műszaki előírás
  - `LINUX_SETUP.md` – Linux Mint PC telepítési és tesztelési útmutató
- *(Gitből kizárva: `media/` – a videók, `data/` – az adatbázis)*

## Új videók felvétele

Másold a videót a `media/` mappába (almappába is lehet, pl. `media/PERTU/`).
A beolvasó magától felveszi:

```bash
.venv/bin/python -m erdtv.library           # egyszeri átnézés
.venv/bin/python -m erdtv.library --watch   # folyamatos figyelés (percenként)
```
