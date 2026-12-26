# ERD TV – Szoftveres Playout és IP Streamer Projekt

## Cél
A jelenlegi, hangos külső hardveres enkóder (és hosszú távon a régi Windows PC + DeckLink Mini Monitor SDI kártya) teljes kiváltása egy csendes, szoftveres megoldással, amely közvetlenül a DIGI (RCS & RDS) által elvárt IP multicast MPEG-2 TS jelet állítja elő.

A projektet két egymásra épülő blokkra bontottuk:
- **1. Blokk (Kész – PoC igazolva):** Hardver, két hálózati kártyás bekötés és egyetlen tetszőleges videófájl megbízható, DIGI-kompatibilis streamelése (burst-mentes CBR) — éles DIGI kábeltévén sikeresen tesztelve!
- **2. Blokk (Következő fázis):** Műsorlista-kezelő, naptár/idősáv alapú ütemező (fix műsorok + üres részek automatikus kitöltése), 24/7 folyamatos playout + `systemd` real-time szolgáltatás, opcionális logó overlay, interaktív webes (HTML) kezelőfelület.

---

## 1. Blokk: Technikai paraméterek és megállapítások

### Referencia-stream (`encoder-packets.pcapng` (nincs a repóban))
A működő hardveres enkóder Wireshark-mentésének elemzése alapján ezek a **ténylegesen elfogadott** paraméterek (eltérésekkel a [szerződéses PDF-hez](docs/RCS%20-%20IP%20Contribution%20Specification%20v1.4-1.pdf) képest):

| Paraméter | Szerződéses PDF (v1.4) | Valós működő encoder (`pcapng`) |
| :--- | :--- | :--- |
| **Multicast cél** | `239.xy.0.1/24` (Kovászna ID: `67`) | **`239.67.0.10:4000`** |
| **Forrás IP / port** | – | **`192.168.0.75:4000`** |
| **UDP payload méret** | `7 × 188 B = 1316 byte` | **`1316 byte`** (100%-ban) |
| **Teljes TS bitráta** | `3 Mbps CBR` | **`4.000 Mbps CBR`** (`0x1fff` null-csomagokkal) |
| **Csomagütemezés (`dt`)** | Egyenletes CBR | **~2.63 ms** (`p50=2.629 ms`, `p95=3.520 ms`) |
| **IP fejléc** | `TTL=64`, `TOS=0`, nincs VLAN tag | `TTL=64`, `TOS=0`, nincs VLAN tag |
| **Videó** | MPEG-2, `2.5 Mbps` | MPEG-2 Main, **`720×576`**, `16:9`, `25 fps`, `tt` |
| **Audió** | MPEG-1 Layer 2 (MP2) | **MP2, `192 kbps`, `48 kHz`, stereo** |
| **PID-ek** | Video = PCR PID | PMT: `0x20`, Video/PCR: **`0x100`**, Audio: **`0x102`** |
| **PSI/SI táblák** | `Nume_canal` / `DIGI` | `service_name=ERD TV`, `service_provider=ERD TV` |

### Miért bukott el a korábbi Windows + FFmpeg próba (`stream.py`, `stream_v2.py`, már törölve)?
1. **Csomag-burstök (batch-elés):** Az FFmpeg alapértelmezett `udp://` kimenete nem egyenletes ~2.63 ms-onként küldi a 1316 byte-os csomagokat, hanem lökésszerűen. A broadcast központ kis puffere ezt nem tolerálja.
2. **Eltérő paraméterek:** `3000k` volt `4000k` helyett, illetve `Nume_canal`/`DIGI` metaadatok voltak az `ERD TV` helyett.

### Választott megoldás az 1. blokkra
- **Hardver (teszt és akár végleges):** Meglévő régi PC **Intel Core i7-4770 (3.4 GHz)** processzorral, **Linux Mint** operációs rendszerrel. *(A Raspberry Pi 4-ben nincs hardveres MPEG-2 enkóder, szoftveresen pedig szűkösebb lenne a tartaléka; kompakt végleges gépnek később egy Intel N100 mini PC ajánlott.)*
- **Szoftveres pipeline:** `FFmpeg` (MPEG-2 + MP2 kódolás és TS muxolás) $\rightarrow$ pipe (`|`) $\rightarrow$ **TSDuck (`tsp -P regulate`)**, amely mikroszekundumos pontossággal adagolja az `1316 byte`-os UDP csomagokat (`-O ip`).
- **Hálózati bekötés az ONT miatt:** A DIGI vonala egy **Huawei EchoLife HG8121H** optikai terminál **GE** portjára csatlakozik (Layer 2 bridge). A Linux PC-be **2 hálózati interfész** javasolt:
  1. *Admin / LAN interfész (Wi-Fi vagy 2. Ethernet):* internet, SSH, fájlátvitel.
  2. *Dedikált Gigabit Ethernet port:* **közvetlenül** az HG8121H GE portjába, statikus `192.168.0.75/24` IP-vel, **gateway nélkül**, kikapcsolt IPv6 / DHCP / Avahi (mDNS) forgalommal, hogy ne zavarja a szolgáltatói portot.

---

## Tesztelési terv (1. Blokk)

1. **Helyi teszt (otthoni hálózaton, DIGI nélkül):**
   - *VLC kép/hang próba:* A Wi-Fi routerek jellemzően szűrik vagy torzítják a multicastot, ezért a laptopon lévő VLC-hez ideiglenesen **unicast UDP-re** (`<laptop-IP>:4000`) streamelünk (`vlc` oldalon: `udp://@:4000`).
   - *Pacing és PID ellenőrzés:* Közvetlenül a Linux Mint PC kimenő interfészén `tcpdump`-pal rögzítünk ~10 másodpercet, és összevetjük az `encoder-packets.pcapng` statisztikáival (~2.63 ms `dt`, `1316 B`, `4.0 Mbps`, azonos PID-ek).
2. **Éles próba (DIGI ONT-n):**
   - Alacsony nézettségű időszakban az HG8121H GE portjának UTP kábelét átdúgjuk az enkóderből a PC dedikált NIC-jébe, és a TV-n ellenőrizzük az adást.

---

## Aktuális környezet (Linux Mint célgép)
- **Host / SSH alias:** `erd-tv-mint` (a gép Tailscale-nevén; a konkrét címek nincsenek a repóban)
- **OS:** Linux Mint 22.3 (`UBUNTU_CODENAME=noble`, Ubuntu 24.04 alap)
- **CPU:** Intel Core i7-4770 (3.4 GHz), alaplap: ASRock B85M-HDS
- **Hálózati interfészek:**
  - USB-Ethernet kártya: LAN / internet / SSH / Tailscale (DHCP, rendszerszintű autoconnect – bejelentkezés nélkül is elérhető)
  - `enp2s0` (alaplapi Realtek Gigabit, `digi-ont` profil): dedikált DIGI ONT port (`192.168.0.75/32`, gateway és DNS üres, IPv6 tiltva, `239.67.0.0/24` multicast útvonal)
  - `tailscale0`: VPN (Tailscale)
- **Projekt mappa a gépen:** `~/projects/erd-tv-stream` (SSH remote: `git@github.com:zsoca000/erd-tv-stream.git`)
- **Telepítve és ellenőrizve:** `ffmpeg`, `tcpdump`, `git`, `python3`, `python3-venv` (`.venv`), `openssh-server`, `tsduck` (`tsp 3.46-5001`)

### Teszteredmények (2026-12-23)
- **Helyi `tcpdump` + `analyze_pcap.py` (4000 csomag):**
  - **UDP payload:** `1316 byte` (`4000 / 4000` – 100%, `--enforce-burst`)
  - **Átlagos bitráta:** `4.0009 Mbps` CBR (TSDuck PCR becslés: `4,000,000 b/s`, `0` hiba)
  - **Csomagközi idő (`dt`):** `p50=2.633 ms`, `p95=4.608 ms`, `max=9.988 ms` *(referencia enkóder: `p50=2.629 ms`, `p95=3.520 ms`)*
  - **PID-ek:** `0x100` (MPEG-2 Video / PCR), `0x102` (MP2 Audio 192 kbps), `0x1fff` (Null stuffing), `0x20` (PMT), `0x0` (PAT), `0x11` (SDT: `ERD TV`)
- **Éles DIGI kábeltévés próba (Huawei HG8121H GE port):**
  - `192.168.0.75:4000 → 239.67.0.10:4000`, `1000 Mbps` link, `0` hiba / `0` dropped csomag.
  - Sikeresen megjelent a TV-n több valós adásanyaggal (Vargyas Karácsony, Szüreti felvonulás, Pertu 182, 521-es Tanácsülés).
  - Az egylépéses Lanczos skálázással (`1920×1080 → 720×576`) és `-b:v 3350k -maxrate 3550k` VBV beállítással jó kép- és hangminőséget adott.

---

## Folytatás innen (2026-12-26 esti állapot)

Az 1–4. fázis kész és pusholva; a felhasználó szerint minden funkció működik. Következik az **5. fázis**, ebben a sorrendben (a tervet a munka előtt egyeztetni):

1. `systemd`: `erdtv-playout` (magasabb prioritás, újraindítás hiba esetén), `erdtv-web`, `erdtv-library` (`--watch`); bootkor, bejelentkezés nélkül. Unit fájlok a repóba, titkok nélkül.
2. `ufw`: 8080 tiltva az `enp2s0`-n, LAN-ról és Tailscale-ről elérhető; az SSH ne záródjon ki. NTP-időszinkron ellenőrzése.
3. Indulási akadás javítása: hosszú videó közepén indulva kb. 1,5–2 mp-ig nincs új kép (`stall_frames` kb. 40–60; `playout/engine.py`, `sources.py`).
4. **Helyi** 24 órás teszt (nem a DIGI felé): `stall_frames`, `resyncs`, `pipeline_restarts`, `vbv_warnings`, memória, pcap-ellenőrzés, reboot utáni automatikus indulás.
5. Csak ezután felügyelt, 1–2 órás DIGI-próba alacsony nézettségű időben (az új lejátszó a DIGI-n még nem volt tesztelve), utána élesítés (lásd „Élesítés előtt”).

Javaslat, még nem jóváhagyott: napi adatbázis-mentés; a `stream/streamer.py` törlése (a lejátszó kiváltja). Nyitott kérdés: a DIGI-előírás PDF-je maradjon-e a nyilvános repóban. A `sudo` jelszót kér, azokat a parancsokat a felhasználó futtatja.

## Következő lépések (Checklist)
- [x] Linux Mint PC-re internet-hozzáférés, Tailscale, `openssh-server`, `ffmpeg`, `tcpdump`, `git`, `python3` telepítve.
- [x] Kód átvitele GitHubon keresztül (`https://github.com/zsoca000/erd-tv-stream.git`) + `~/projects/erd-tv-stream` klónozva.
- [x] `FFmpeg + TSDuck` teszt-streamelő szkript (`stream/streamer.py`) és `pcap` ellenőrző szkript (`stream/analyze_pcap.py`) elkészítve.
- [x] GitHub SSH kulcs felvétele, `tsduck` (`tsp 3.46-5001`) és `python3-venv` (`.venv`) telepítése.
- [x] Helyi VLC (unicast) + `tcpdump` pacing teszt sikeresen elvégezve az i7-4770-es gépen (`100% 1316 B`, `4.0009 Mbps`, `p50=2.633 ms`).
- [x] 2 hálózati kártyás bekötés (USB-Ethernet LAN + `enp2s0` `digi-ont` `192.168.0.75/32`) és **éles DIGI TV próba sikeres (PoC kész!)**.
- [ ] **2. Blokk** (részletes terv: webes ütemező + 24/7 playout, „futószalagos” képkocka-kapcsolóval):
  - [x] 1. fázis: takarítás (régi `programme/` és `stream/legacy/` törölve), SQLite adatbázis (`erdtv/db.py`), beolvasó (`erdtv/library.py`), tesztvideók a `media/` mappában
  - [x] 2. fázis: playout motor (kicsomagolók → Python rakodó → állandó enkóder → `tsp`), várakozó kép, visszaszámláló, parancssori vezérlő (`erdtv/ctl.py`)
    - Helyi mérés (2026-12-24, `127.0.0.1`): 100% 1316 B, `4.0001 Mbps`, `p50=2.633 ms`, a váltások alatt sincs 50 ms-nál hosszabb szünet; TSDuck: 0 CC-hiba, 0 PCR/PTS ugrás, PCR jitter < 1 ms
    - Laptopos VLC-próba (2026-12-24, unicast a laptop IP-jére, `4000`-es port, a LAN kártyán): kép, hang, visszaszámláló és váltások rendben
    - Stop/Start a falióra szerinti pozíción folytat; összeomlás és újraindítás után is a jó helyről folytat; hiányzó fájl helyett várakozó kép + adásnapló bejegyzés
    - Minőség-ellenőrzés (2026-12-24): az élő lánc képkockára ugyanazt adja, mint az 1. blokk DIGI-n igazolt kódolása (PSNR azonos). A reklámoknál látható csempésedés a gyors átúszásoknál a tartalomból fakad (MPEG-2, 3,35 Mbps), nem regresszió; az „rc buffer underflow” figyelmeztetés ugyanitt az 1. blokkban is előjön (`vbv_warnings` az állapotban)
  - [x] 3. fázis: weboldal (heti naptár, drag & drop, állapotsáv, Stop / Start / Adás kikapcsolása) – `erdtv/web/`, FastAPI + FullCalendar, HTTP Basic belépés
    - A naptár maga a **terv**, bárhol szerkeszthető (a múlt halványítva, a futó elem is): a lejátszó másodpercenként újraolvassa, és mindig azt adja, ami a terv szerint *most* van (a falióra szerinti pozícióból). Adás közben a „most”-ot érintő módosításra rákérdez; Stop alatt szabadon lehet pakolni. Az „Adásnapló” gomb a ténylegesen leadottat mutatja (csak olvasható)
    - Két elem soha nem fedhet át (húzás közben tiltva + szerver). A videók a tervben egész másodpercre lefelé kerekített hosszal, így az illesztés pontos (nincs átfedés, nincs rés). Illesztés csak átfedésnél: egy elemre ejtve annak végére, belelógó végnél a következő elejéig tolódik
    - Időtengely-nagyítás (`−`/`+`, Ctrl + görgő, 1 sor = 30 perc … 30 mp); a vékony elemek címkével, a szinte láthatatlanok „N rövid elem” csomagként (egyben húzható, kattintásra elemenként listáz). Saját, másodpercenként frissülő „most” vonal
    - Ha a futó videónak csak a hossza/felirata változik, a lejátszó nem nyitja újra a fájlt (nincs ugrás)
    - Tesztek (2026-12-24): API-hívások + valódi (headless) Firefox WebDriver BiDi egérhúzással; Stop → futó elem törlése → új elem a „most” alá → Start: a falióra szerinti pozíción indul
    - Külön „Videótár” fül: cím, kategória, Fill-engedély szerkesztése a központi adatbázisban; kategóriák (név + szín) szerkesztése
    - A naptárban a blokkok a kategória színével; a visszaszámláló blokkok külön (sraffozott, óra ikon) stílussal
    - Előkészítve: `categories` tábla (Műsor, Pertu, Brassai, Reklám), új videó kategóriája a mappája alapján
    - Előkészítve: `episode` (adásszám, pl. 497) – a beolvasó a „497 musor” mappanévből tölti, a Videótárban javítható
  - [x] 4. fázis: Fill + „tervezett eddig” vonalzó (`erdtv/fill.py`)
    - A Fill a „most” és a vonalzó közti üres részeket tölti; a betett elemekhez nem nyúl. A fix sávok nem számítanak, azok is feltöltődnek, ha nincs bennük elem
    - Csak Fill-re engedélyezett videók, reklám nem kerül be (`[fill] exclude_categories`). A legrégebben adott jön először; a `min_repeat_hours` cél, nem tiltás (kevés anyagnál ismétel, nem hagy lyukat)
    - A vonalzó szigorú határ (semmi nem lóg túl rajta), betett elembe sem lóg bele; a maradék résbe visszaszámláló
    - Vonalzó a naptárban (a címkéjénél fogva húzható, a naptár szélén tartva hetet lapoz, `state.planned_until`), „Fill” gomb, az ablakban a végpont pontosan is beírható
    - Teszt (2026-12-26): külön példányon, headless Firefox: húzás, Fill (nincs rés/átfedés, kézi elem változatlan), második Fill 0 elem
  - [ ] 5. fázis: `systemd` szolgáltatások (`erdtv-playout`, `erdtv-web`, `erdtv-library`; újraindítás hiba esetén, magasabb prioritás a playoutnak), tűzfal (`ufw`: a 8080-as port tiltása az `enp2s0`-n), NTP-időszinkron ellenőrzése, 24 órás tartós teszt (`vbv_warnings`, `stall_frames` figyelése)
- [ ] **Nyitott hibák, apróságok (következő körben):**
  - **A laptop VLC-je leáll, amikor Stopot nyomunk** (a műsorváltásokat jól kezeli). Gépen belül nem reprodukálható: a felvett adatfolyam a Stop körül hibátlan (CC/PCR/PTS rendben, DTS–PCR ráhagyás 190–720 ms), és a Stop ugyanazt a forrást adja, mint a „Technikai szünet”; egy helyi élő VLC-vétel Stop–Start alatt is futott. Gyanú: a Windowsos VLC hardveres dekódolása. Teendő: a VLC-ben kikapcsolni a hardveres dekódolást, ill. a VLC üzenetnaplóját (részletesség 2) megnézni a leálláskor. Tesztpéldány: `ERDTV_CONFIG=<másik config.toml>` (külön adatbázis + kimenet), `ERDTV_ENCODER_LOGLEVEL=warning`
  - A rövid elemek címkéje ráfedhet a közvetlenül utána jövő rövid műsor címére (rávitt egérrel előrejön) – szebb elhelyezés kell
  - Egyéb szépséghibák a felületen (az operátori használat alapján)
- [ ] **Hiányzó adatok (a felhasználótól):** a várakozó kép elérhetősége (telefon / e-mail), a hétfői Pertu + Brassai sáv pontos kezdése és hossza, saját háttérzene; a Kuka (`~/.local/share/Trash`, kb. 30 GB, benne 1999-es DV-kazetta digitalizálások) sorsa
- [ ] **Élesítés előtt:** a `config.toml`-ban `allow_history_delete = false`; a `config.local.toml`-ból törölni a teszt-célcímet (így a `config.toml` éles `239.67.0.10`-je él), `local_ip = "192.168.0.75"`, `enp2s0` bekötve
- [ ] **Későbbi fejlesztések (ötletek):**
  - Reklámok ütemezése (egyelőre kézzel): megrendelésenként fizetett darabszám, időszakos kampányok, ezek automatikus elosztása
  - Automatikus műsorajánló, amelyet a Fill tesz be a műsorok közé
  - Logó-overlay (állandó sarokembléma) a műsorokon
  - Automatikus műsorajánló kép: a következő műsorok listája (a Fill-es bejátszás alapja)
  - Közösségi média- és elérhetőség-bejátszások (reklámszerű képernyők) a műsorok között
  - Saját háttérzene a várakozó képhez (most egy generált dummy szól)
  - Nagy, külön HDD-s videótár (`/srv/erdtv/media`, ext4), címkék és mappánkénti Fill-szabályok
  - Adásnapló-riportok (as-run export)
  - Képminőség-kísérlet (DIGI-n tesztelendő): nyitott GOP + jelenetváltás-felismerés (`-sc_threshold` alap, `+cgop` nélkül). A gyors átúszású reklámoknál (pl. BRASSOISZINHAZREKLAM) a 3,35 Mbps-os MPEG-2 csempésedik; ez a beállítás a mérés szerint +0,8 dB átlagos PSNR-t ad, a legrosszabb kockákon alig javít. (A nemlineáris kvantálás rontott.)
