# ERD TV playout – részletes dokumentáció

Rövid összefoglaló angolul: [README](../README.md). Fejlesztési napló, mérések, teendők: [PROJECT.md](../PROJECT.md).

1. [Mit csinál](#1-mit-csinál)
2. [Előfeltételek](#2-előfeltételek)
3. [Telepítés](#3-telepítés)
4. [Hálózat](#4-hálózat)
5. [Indítás](#5-indítás)
6. [Beállítások](#6-beállítások)
7. [A webes felület](#7-a-webes-felület)
8. [Videótár](#8-videótár)
9. [Parancssor](#9-parancssor)
10. [Működés belülről](#10-működés-belülről)
11. [A kimenő jel](#11-a-kimenő-jel)
12. [Tesztelés és mérés](#12-tesztelés-és-mérés)
13. [Hibakeresés](#13-hibakeresés)
14. [Ami még nincs kész](#14-ami-még-nincs-kész)

## 1. Mit csinál

A gép a `media/` mappa videóiból egy naptár szerinti műsort ad le: folyamatos MPEG-2 transport streamet küld UDP multicaston a DIGI felé. Kiváltja a külső hardveres enkódert és a régi Windows + DeckLink gépet.

Három program fut egymás mellett. Nem beszélnek egymással közvetlenül, csak egy közös SQLite adatbázison keresztül:

```
  media/ ──► beolvasó ──►┌──────────────┐◄──► weboldal ◄──► böngésző
                         │  adatbázis   │
                         └──────┬───────┘
                                ▼
                            lejátszó ──► ffmpeg (MPEG-2) ──► tsp ──► UDP
```

| Program | Parancs | Feladat |
| :--- | :--- | :--- |
| Lejátszó | `python -m erdtv.playout.engine` | adás és adásnapló |
| Weboldal | `python -m erdtv.web` | kezelőfelület |
| Beolvasó | `python -m erdtv.library --watch` | új videók felvétele |

Ha a weboldal vagy a beolvasó leáll, az adás megy tovább.

## 2. Előfeltételek

**Hardver** (a jelenlegi gép): Intel Core i7-4770, két vezetékes hálózati interfész (egy LAN/internet, egy csak a DIGI ONT felé).

**Szoftver** (amivel ki van próbálva):

| Mi | Verzió | Mire kell |
| :--- | :--- | :--- |
| Linux Mint | 22.3 (Ubuntu 24.04 alap) | operációs rendszer |
| Python | 3.12 (legalább 3.11 kell) | minden saját program |
| FFmpeg / ffprobe | 6.1.1 | dekódolás, átalakítás, MPEG-2 kódolás, videók mérése |
| TSDuck (`tsp`) | 3.46 | egyenletes csomagütemezés |
| DejaVu betűtípus (`fonts-dejavu-core`) | – | feliratok a várakozó képen és a visszaszámlálón |

**Python csomagok:** FastAPI (szerver), Uvicorn (futtató). Az SQLite a Python része.

**Böngészőben:** FullCalendar 6.1.15, a repóban tárolva (`erdtv/web/static/vendor/`), ezért a felülethez nem kell internet. Nincs build lépés, nem kell Node.

**DIGI oldalról:** a multicast cím, a port és a forrás IP (lásd [11. fejezet](#11-a-kimenő-jel)).

## 3. Telepítés

```bash
sudo apt update
sudo apt install -y ffmpeg fonts-dejavu-core git python3 python3-venv openssh-server tcpdump
```

TSDuck: a rendszerhez illő `.deb` csomag a <https://tsduck.io/download/tsduck/> oldalról, majd:

```bash
sudo apt install -y ./tsduck_*.deb
```

A projekt:

```bash
git clone https://github.com/zsoca000/erd-tv-stream.git
cd erd-tv-stream
python3 -m venv .venv
.venv/bin/pip install -e .
cp config.local.example.toml config.local.toml
chmod 600 config.local.toml
```

Ezután a `config.local.toml`-ban add meg a felhasználónevet, a jelszót és (teszthez) a célcímet. Felhasználónév és jelszó nélkül a weboldal nem indul el.

Minden további parancs a projekt mappájából futtatandó.

## 4. Hálózat

Két külön interfész:

| Interfész | Mire | Beállítás |
| :--- | :--- | :--- |
| LAN | internet, SSH, Tailscale, weboldal | DHCP |
| DIGI | csak az adás, közvetlenül az ONT (Huawei HG8121H) **GE** portjába | statikus `192.168.0.75/32`, **nincs gateway, nincs DNS**, IPv6 tiltva, útvonal: `239.67.0.0/24` |

A DIGI interfészen a gateway azért marad üres, hogy az internetforgalom ne arra menjen. A `/32` maszk azért kell, mert a LAN is használhat `192.168.0.x` címeket.

Példa a profil létrehozására (az interfész nevét az `ip -br link` mutatja):

```bash
sudo nmcli con add type ethernet ifname <INTERFÉSZ> con-name digi-ont ipv4.method manual ipv4.addresses 192.168.0.75/32 ipv4.routes 239.67.0.0/24 ipv4.never-default yes ipv6.method disabled
```

## 5. Indítás

Három terminálban:

```bash
.venv/bin/python -m erdtv.playout.engine
```

```bash
.venv/bin/python -m erdtv.web
```

```bash
.venv/bin/python -m erdtv.library --watch
```

Leállítás: `Ctrl+C`. A weboldal: `http://<a gép címe>:8080` (LAN IP-n vagy Tailscale néven).

A lejátszó újraindítás után a falióra szerinti helyről folytatja a műsort. 
### Automatikus indulás (systemd)

A `deploy/systemd/` mappában három unit fájl van (`erdtv-playout`, `erdtv-web`, `erdtv-library`): a gép indulásakor, bejelentkezés nélkül futnak. A felhasználónév és a projekt útvonala beléjük van írva; másik gépen ezeket át kell írni.

Telepítés (a projekt mappájából):

```bash
sudo cp deploy/systemd/erdtv-*.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now erdtv-playout erdtv-web erdtv-library
```

A szolgáltatások mellett ne indítsd el kézzel is ugyanezeket (két lejátszó egyszerre adna).

- Állapot: `systemctl status 'erdtv-*'`
- Napló: `journalctl -u erdtv-playout -f`
- Kód vagy beállítás módosítása után: `sudo systemctl restart 'erdtv-*'`
- Unit fájl módosítása után a telepítő parancs újra, majd a fenti újraindítás.

### Bekapcsolás áramkimaradás után

A gép BIOS-ában (ASRock B85M-HDS) a *Restore on AC/Power Loss* beállítás gondoskodik róla, hogy az áram visszatérésekor magától bekapcsoljon.

### Tűzfal, alvó mód, óra

```bash
sudo bash deploy/ufw-setup.sh
```

A szkript bekapcsolja az `ufw`-t: Tailscale-ről minden elérhető, LAN-ról csak az SSH (22) és a web (8080), a DIGI-porton (`enp2s0`) nincs engedő szabály (csak az `ufw` alapkivételei jutnak át, pl. ping és mDNS). A kimenő forgalmat nem korlátozza. Letiltja az alvó módot is. A LAN-kártya neve a szkriptben van (másik kártyánál: `sudo LAN_IF=<név> bash deploy/ufw-setup.sh`).

Az óraszinkront a `systemd-timesyncd` végzi; ellenőrzés: `timedatectl` (`System clock synchronized: yes`).

## 6. Beállítások

Két fájl:

- `config.toml` – a közös, éles értékek (a repóban).
- `config.local.toml` – gépenkénti felülírás és a jelszó (**nincs a repóban**). Kulcsonként írja felül az előzőt.

Módosítás után az érintett programot újra kell indítani. A relatív útvonalak a projekt mappájához képest értendők.

| Kulcs | Alapérték | Jelentés |
| :--- | :--- | :--- |
| `[paths] media_dir` | `media` | a videók mappája; az adatbázis ehhez képest tárolja őket, áthelyezéskor elég ezt átírni |
| `[paths] database` | `data/erdtv.db` | adatbázis |
| `[paths] logo` | `assets/logo.png` | logó a várakozó képen és a visszaszámlálón |
| `[library] scan_interval_sec` | `60` | ennyi időnként nézi át a mappát |
| `[library] settle_sec` | `60` | ennyi ideje nem változhatott a fájl (félig másolt fájl ellen) |
| `[library] extensions` | mp4, mov, mkv, mxf, ts, avi | felvett fájltípusok |
| `[output] dest_ip` | `239.67.0.10` | célcím |
| `[output] port` | `4000` | célport |
| `[output] local_ip` | üres | a kimenő interfész címe; élesben `192.168.0.75` |
| `[output] bitrate` | `4000000` | a teljes stream bitrátája (CBR) |
| `[output] service_name`, `service_provider` | `ERD TV` | a stream SDT tábláiban |
| `[standby] title` | `Technikai szünet` | a várakozó kép felirata |
| `[standby] contact` | üres | elérhetőség a felirat alatt |
| `[standby] music` | `assets/standby_music.mp3` | háttérzene (üres = csend) |
| `[countdown] default_label` | `Következik: Erdővidék TV` | felirat, ha a blokknak nincs sajátja |
| `[fill] exclude_categories` | `["Reklám"]` | amit a Fill nem tesz be |
| `[fill] min_repeat_hours` | `48` | ennyi órán belül lehetőleg ne ismételjen |
| `[web] port` | `8080` | a weboldal portja |
| `[web] username`, `password` | – | belépés; a `config.local.toml`-ba |
| `[web] allow_history_delete` | `true` | az adásnapló törölhetősége; **élesben `false`** |
| `[[fixed_slot]]` | hétfő, csütörtök | fix műsorsávok: `weekday` (1 = hétfő), `start`, `duration_min`, `label`. Csak jelölés a naptárban |

Környezeti változók: `ERDTV_CONFIG` (másik beállítófájl, lásd [12. fejezet](#12-tesztelés-és-mérés)), `ERDTV_ENCODER_LOGLEVEL` (az enkóder ffmpeg naplórészletessége, alap: `error`).

**Teszt → éles átállás:** `config.local.toml`-ból törölni a `dest_ip` sort, `local_ip = "192.168.0.75"`; `allow_history_delete = false`; lejátszó és weboldal újraindítása.

### A kódba égetett értékek

| Mit | Hol |
| :--- | :--- |
| Kódolási paraméterek (bitráta, GOP, PID-ek) | `erdtv/playout/encoder.py` |
| Képformátum | `erdtv/playout/format.py` |
| Videók átalakítása, grafikák elrendezése, háttérszín | `erdtv/playout/sources.py` |
| Pufferek, előtöltés (3 mp), hibatűrés (5 mp) | `erdtv/playout/engine.py` eleje |
| Visszaszámláló alap hossza, feliratszabály | `erdtv/schedule.py` |
| Fill legfeljebb 14 napra előre | `erdtv/fill.py` |
| Nagyítási fokozatok | `erdtv/web/static/core.js` |
| Induló kategóriák | `erdtv/db.py` |

### Sarokfeliratok (`[overlay]`)

Az ERD TV logó (`assets/logo.png`) és az „ISMÉTLÉS” felirat (`assets/ismetles.png`) a videókra kerül, a `config.toml` `[overlay]` részében megadott sarokba (üres érték = kikapcsolva). Az „ISMÉTLÉS” nem látszik azon az elemen, amely `[[fixed_slot]]` sávban (vagy legfeljebb 10 perccel előtte) kezdődik. A `exclude_categories` kategóriáira (reklám) egyik sem kerül. Ha a két felirat ugyanabba a sarokba kerül, fedik egymást. Ha egy videóba a logó és az „ISMÉTLÉS” már bele van égetve, a Videótárban a **Logo** pipával egyik sem kerül rá még egyszer (a következő indításától érvényes). Az új videók pipa nélkül kerülnek be; a funkció bevezetésekor meglévők pipát kaptak.

## 7. A webes felület

**Fejléc:** üzemmód, mi megy most, mi jön, és három gomb:

| Gomb | Hatás |
| :--- | :--- |
| Stop | a műsor helyett várakozó kép; a jel megmarad |
| Start | a műsor a falióra szerinti helyről folytatódik (nem onnan, ahol megállt) |
| Adás ki | a stream teljesen megszűnik |

**Műsorrend fül.** A naptár a *terv*. A lejátszó mindig azt adja, ami a terv szerint *most* van.

| Művelet | Hogyan |
| :--- | :--- |
| Videó betétele | behúzás a bal oldali listából |
| Visszaszámláló | behúzás; a következő műsorig tartó rést (legfeljebb 30 perc) pontosan kitölti, különben 5 perc |
| Áthelyezés | húzás |
| Hossz módosítása | csak visszaszámlálónál, az alsó szélénél |
| Részletek, felirat, törlés | kattintás |
| Több elem kijelölése | `Ctrl` + kattintás egyesével, `Shift` + kattintás tartományra; `Delete` töröl, `Esc` elvet |
| Nagyítás | `−` / `+` vagy `Ctrl` + görgő (1 sor = 30 perc … 30 mp) |
| Fill | a vonalzót a kívánt időpontra húzni (vagy beírni az ablakban), majd „Fill” |
| Adásnapló | a ténylegesen leadott adás |

Szabályok:

- Két elem soha nem fedhet át. Foglalt elemre ejtve az új elem annak a végére illeszkedik.
- A videó egész másodpercre lefelé kerekített hosszt foglal.
- A „most” alatti elem módosítása azonnal látszik az adásban; a felület előtte rákérdez.
- A múltbeli terv módosítása nem érinti az adásnaplót.
- A rövid elemek vékony vonalként, címkével látszanak; az egymást követők egy „N rövid elem” csomagba kerülnek.

**Fill.** A „most” és a vonalzó közti üres részeket tölti ki. A meglévő elemekhez nem nyúl, a vonalzón semmi nem lóg túl. Mindig a legrégebben adott videót választja; kevés anyagnál ismétel, nem hagy lyukat. Ahova nem fér videó, oda visszaszámláló kerül.

**Videótár fül.** Cím, kategória, adásszám, Fill-engedély, „Logo” (ráégetett felirat) szerkesztése. A két oszlop fejlécében lévő pipa a szűrt lista összes videóját egyszerre állítja (megerősítés után). Jobbra a kategóriák: név, szín, mappa.

## 8. Videótár

Ha egy fájl eltűnik a mappából (pl. archiválás), a videó „hiányzó” lesz: a Videótár fülön és az adásnaplóban megmarad, de a bal oldali listában nem látszik, nem tervezhető be, és a Fill sem használja. Ha a fájl visszakerül, újra elérhető.

Videót a `media/` mappába kell másolni, a beolvasó felveszi.

| Adat | Honnan jön |
| :--- | :--- |
| Cím | a fájlnév (a felületen átírható) |
| Kategória | az első szintű mappa: `MUSOROK`, `PERTU`, `BRASSAI`, `REKLAM` (a felületen módosítható) |
| Adásszám | „497 musor” alakú mappanév |
| Hossz | `ffprobe` mérés |

- A kézzel átírt mezőket a beolvasó nem írja felül.
- Törölt vagy átnevezett fájl „HIÁNYZIK” jelölést kap; a helyén várakozó kép megy. Az átnevezett fájl új videóként kerül be.
- Videó nélküli, vagy 1 mp-nél rövidebb fájl kimarad. Hang nélküli videó csenddel megy.
- Bármilyen méretű és képarányú videó jó: a rendszer 720×576-ra alakítja, fekete sávval, ha kell. A váltottsoros forrást deinterlace-eli.

## 9. Parancssor

`.venv/bin/python -m erdtv.ctl <parancs>`

| Parancs | Hatás |
| :--- | :--- |
| `status` | üzemmód, mi megy, a lejátszó állapota |
| `mode standby` / `on_air` / `off` | Stop / Start / Adás ki |
| `videos` | videótár azonosítókkal |
| `add 3` | a 3-as videó a menetrend végére |
| `add 3 --at 18:30` | mai, helyi időpontra |
| `add countdown --duration 60 --label "Következik: Pertu"` | visszaszámláló |
| `list` | a menetrend mától |
| `history` | az utolsó 20 naplósor |
| `clear` | a jövőbeli menetrend törlése (**nem kérdez rá**) |

## 10. Működés belülről

### Futószalag

A lejátszó másodpercenként 25-ször eldönti, melyik forrásból jön a következő képkocka, és egy állandóan futó enkóderbe adja. Az enkóder sosem indul újra műsorváltáskor, ezért a stream folytonos.

- **Források:** videófájl (külön ffmpeg dekóder), visszaszámláló (ffmpeg rajzolja), várakozó kép (egy kép + zene).
- **Előtöltés:** a következő műsor dekódere 3 mp-cel előbb indul.
- **Hibatűrés:** ha a forrás nem ad kockát, az utolsó kép ismétlődik; 5 mp után várakozó kép jön. Hiányzó fájlnál azonnal. Ha az ffmpeg vagy a tsp leáll, a lejátszó újraindítja.
- **Óra:** a gyártás 1 mp-cel a falióra előtt jár; 2 mp-nél nagyobb csúszásnál újraigazít.

### Házi formátum

720×576, yuv420p, 25 fps (622 080 bájt / kocka); hang 48 kHz sztereó 16 bit (7680 bájt / kocka).

### Adatbázis

| Tábla | Tartalom | Ki írja |
| :--- | :--- | :--- |
| `videos` | videótár | beolvasó, weboldal |
| `categories` | kategóriák | weboldal |
| `schedule` | terv | weboldal, `ctl`, Fill |
| `history` | adásnapló | lejátszó (törlés: weboldal) |
| `state` | üzemmód, mi megy, életjel, vonalzó, verzió | mindenki |

Az időpontok UTC-ben vannak; a felület helyi időt mutat. Átmeneti fájlok: `data/run/`.

Mentés futás közben is:

```bash
python3 -c "import sqlite3; sqlite3.connect('data/erdtv.db').backup(sqlite3.connect('data/mentes.db'))"
```

### Forrásfájlok

| Fájl (`erdtv/`) | Feladat |
| :--- | :--- |
| `config.py`, `db.py` | beállítások, adatbázis |
| `schedule.py` | a menetrend szabályai (web, `ctl` és Fill közös kódja) |
| `fill.py`, `library.py`, `ctl.py` | Fill, beolvasó, parancssor |
| `playout/engine.py` | menetrend követése, váltás, adásnapló |
| `playout/sources.py` | források |
| `playout/encoder.py` | enkóder + tsp |
| `playout/format.py` | házi formátum |
| `web/app.py` | szerver és API (a végpontok listája a fájl elején) |
| `web/static/` | `core` (közös), `library`, `selection`, `ruler`, `calendar`, `zoom`, `status` (`.js`) |

A `stream/` mappa az első fázis eszközeit tartalmazza: `streamer.py` (egy fájl streamelése a lejátszó nélkül) és `analyze_pcap.py` (felvétel elemzése).

### Belépés

HTTP Basic, egy felhasználó. A forgalom **nem titkosított** (HTTP): csak megbízható LAN-ról vagy Tailscale-en át használd, az internet felé ne nyisd ki a portot. A szerver minden interfészen figyel, a DIGI felőli portot tűzfalnak kell lezárnia.

## 11. A kimenő jel

A DIGI írásos előírása és a ténylegesen elfogadott (a régi enkóderről felvett) jel eltér; a rendszer az utóbbit követi.

| Paraméter | Előírás (v1.4) | Amit küldünk |
| :--- | :--- | :--- |
| Cél | `239.<megye>.0.1/24` (Kovászna: 67) | `239.67.0.10:4000` |
| UDP adat | 7 × 188 = 1316 bájt | 1316 bájt |
| Teljes bitráta | 3 Mbps CBR | 4 Mbps CBR |
| TTL | 64 | 64 |
| Videó | MPEG-2, 2,5 Mbps | MPEG-2, 3,35 Mbps (max. 3,55), 720×576, 16:9, 25 fps, GOP 12, zárt |
| Hang | MPEG-1 Layer 2 | MP2 192 kbps, 48 kHz, sztereó |
| PID | – | PMT `0x20`, videó/PCR `0x100`, hang `0x102` |

Az előírás: [RCS - IP Contribution Specification v1.4-1.pdf](RCS%20-%20IP%20Contribution%20Specification%20v1.4-1.pdf).

A csomagokat a TSDuck `regulate` adagolja egyenletesen (kb. 2,6 ms-onként). Az FFmpeg saját UDP kimenete lökésekben küld, azt a DIGI fogadó oldala nem tűrte.

## 12. Tesztelés és mérés

**Automatikus tesztek** (nem nyúlnak az éles adatbázishoz):

```bash
.venv/bin/python -m unittest
```

**Külön tesztpéldány.** Másold a `config.toml`-t például `teszt.toml`-ra, írj bele másik `database`, `dest_ip`/`port` és web `port` értéket, mellé `teszt.local.toml`-t a belépéshez, és:

```bash
ERDTV_CONFIG=teszt.toml .venv/bin/python -m erdtv.web
```

**Vétel laptopon.** `config.local.toml`: `[output] dest_ip = "<laptop IP>"`. VLC: *Média → Hálózati műsorfolyam megnyitása* → `udp://@:4000`. Teszthez unicastot használj, mert a Wi-Fi routerek a multicastot gyakran szűrik.

**Ütemezés ellenőrzése:**

```bash
sudo tcpdump -i <INTERFÉSZ> -w /tmp/teszt.pcap udp port 4000 -c 5000
```

```bash
python3 stream/analyze_pcap.py /tmp/teszt.pcap --port 4000
```

Elvárt: 1316 bájtos csomagok, kb. 4,000 Mbps, medián csomagköz kb. 2,63 ms.

**Éles próba:** alacsony nézettségű időben az ONT GE portjának kábelét az enkóderből a gép DIGI portjába átdugni, és a TV-n ellenőrizni.

## 13. Hibakeresés

| Jelenség | Ok / teendő |
| :--- | :--- |
| „A LEJÁTSZÓ NEM FUT” | 5 mp-nél régebbi az életjel: indítsd el a lejátszót |
| „Technikai szünet” megy | nincs elem a „most” időpontra |
| Várakozó kép a műsor helyett | hiányzó vagy hibás fájl; lásd az adásnapló megjegyzését |
| Nem jelenik meg az új videó | fut a beolvasó? 60 mp-ig vár a másolás után; lásd a naplóját |
| Laptopon nincs kép | `dest_ip`, a laptop tűzfala, VLC cím `udp://@:4000` |
| A VLC leáll Stopnál | ismert, csak a VLC-ben látszik; próbáld kikapcsolni a hardveres dekódolást |
| Kockásodás gyors átúszásoknál | az MPEG-2 bitráta korlátja; lassabb átmenettel készített anyag segít |
| A weboldal 503-at ad | hiányzik a felhasználónév vagy a jelszó |

Állapotszámlálók (`erdtv.ctl status`): `stall_frames` (késve érkezett kockák), `resyncs` (óra-újraigazítás), `pipeline_restarts` (enkóder újraindítás), `vbv_warnings` (az enkóder bitráta-szorultsága), `lag_ms` (negatív = időben van).

## 14. Ami még nincs kész

- 24 órás tartós teszt.
- Videó közepén indulva a lejátszó kb. 0,5–1,5 mp-ig nem ad új képet (utána utoléri a tervet).
- A forrás BT.709 színterű, a kimenet SD: színátalakítás nincs.
- Ötletek: reklámok ütemezése, automatikus műsorajánló, logó-overlay, adásnapló-export (részletek: [PROJECT.md](../PROJECT.md)).
