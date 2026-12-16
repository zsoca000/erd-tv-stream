# ERD TV – Szoftveres Playout & IP Streamer

A projekt célja a külső hardveres MPEG-2 enkóder (és hosszú távon a régi Windows/DeckLink playout) kiváltása Linux-alapú szoftveres streameléssel és műsorütemezővel.

Részletes projektterv és aktuális állapot: [PROJECT.md](PROJECT.md)

## Mappaszerkezet

- `stream/` – **1. Blokk (Aktív): IP streamelés és hálózati elemzés**
  - `streamer.py` – Linuxos `FFmpeg + TSDuck` burst-mentes CBR streamer
  - `analyze_pcap.py` – `.pcap` / `.pcapng` csomagütemezés- és PID-elemző
  - `legacy/` – Korábbi Windows-os FFmpeg próbálkozások (`stream.py`, `stream_v2.py`)
  - *(Gitből kizárva: `samples/` videók és `encoder-packets.pcapng`)*
- `docs/` – **Dokumentáció és specifikációk**
  - `RCS - IP Contribution Specification v1.4-1.pdf` – DIGI műszaki előírás
  - `LINUX_SETUP.md` – Linux Mint PC telepítési és tesztelési útmutató
- `programme/` – **2. Blokk (Későbbi): Műsorszerkesztés és lejátszási listák**
  - Meglévő Blackmagic Media Express XML generáló szkriptek és listák
