# ERD TV – Szoftveres Playout & IP Streamer

A projekt célja a külső hardveres MPEG-2 enkóder (és hosszú távon a régi Windows/DeckLink playout) kiváltása Linux-alapú szoftveres streameléssel és műsorütemezővel.

Részletes projektterv és aktuális állapot: [PROJECT.md](PROJECT.md)

## Mappaszerkezet

- `erdtv/` – **2. Blokk (Aktív): ütemező és 24/7 playout**
  - `db.py` – az SQLite adatbázis táblái (`categories`, `videos`, `schedule`, `history`, `state`)
  - `library.py` – beolvasó: a `media/` mappa videóit felvezeti a `videos` táblába
  - `config.py` – a `config.toml` beolvasása
  - `schedule.py` – a menetrend szabályai (átfedés, hossz, visszaszámláló felirata, üzemmód); web, ctl és Fill közös kódja
  - `fill.py` – az üres műsoridő automatikus kitöltése a vonalzóig
  - `ctl.py` – parancssori vezérlő (Stop/Start/Off, menetrend, adásnapló) – teszteléshez, vészhelyzetre
  - `playout/` – a lejátszó („futószalag”):
    - `format.py` – a házi kép- és hangformátum
    - `sources.py` – kicsomagolók: videófájl, visszaszámláló, várakozó kép (+ háttérzene)
    - `engine.py` – a „rakodó”: menetrend követése, képkocka-pontos váltás, adásnapló
    - `encoder.py` – állandóan futó MPEG-2 enkóder + TSDuck csomagütemező
  - `web/` – a webes kezelőfelület: `app.py` (FastAPI szerver + API), `static/` (oldal, FullCalendar naptár)
- `tests/` – automatikus tesztek: `.venv/bin/python -m unittest`
- `assets/` – logó (`logo.png`) és a várakozó kép háttérzenéje (most egy generált dummy)
- `config.toml` – beállítások (kimenet, fix műsorsávok, Fill-szabály)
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

## Playout indítása és vezérlése (a weboldal elkészültéig)

```bash
.venv/bin/python -m erdtv.playout.engine         # a lejátszó (Ctrl+C: leállítás)
```

Másik terminálban:

```bash
.venv/bin/python -m erdtv.ctl videos             # videótár (id, hossz, cím)
.venv/bin/python -m erdtv.ctl add 3              # 3-as videó a menetrend végére
.venv/bin/python -m erdtv.ctl add countdown --duration 120 --label "Következik: Pertu"
.venv/bin/python -m erdtv.ctl list               # mai menetrend
.venv/bin/python -m erdtv.ctl mode standby       # Stop (várakozó kép); on_air = Start; off = adás ki
.venv/bin/python -m erdtv.ctl status             # mi megy most, motor állapota
.venv/bin/python -m erdtv.ctl history            # adásnapló
```

A kimenet címe a `config.toml` `[output]` részében van (éles: `239.67.0.10` + `local_ip = "192.168.0.75"`); teszteléshez a
`config.local.toml`-ban írható felül (pl. a laptop IP-je).

## Helyi beállítások (`config.local.toml`)

A gépenként eltérő értékek a `config.local.toml`-ba kerülnek, amely felülírja a `config.toml` azonos értékeit. Első telepítéskor:

```bash
cp config.local.example.toml config.local.toml   # majd töltsd ki
```

## Webes kezelőfelület

```bash
.venv/bin/python -m erdtv.web                    # http://<gép>:8080
```

- LAN-ról: `http://<a gép LAN IP-je>:8080`, Tailscale-ről: `http://<a gép Tailscale-neve>:8080`
- **Műsorrend** fül: heti naptár „most” vonallal. A naptár a **terv**: bárhol szerkeszthető, a múlt is (halványítva).
  A lejátszó mindig csak azt nézi, mi van a terv szerint *most*: a múlt átírása az adást nem érinti, a „most” alatti
  elem cseréje pedig azonnal érvényesül (adás közben a felület rákérdez; Stop alatt nyugodtan lehet). Tipikus csere:
  Stop → a futó elem törlése → új elem behúzása a „most” vonal alá → Start: az új elem a falióra szerinti pozíciótól megy.
  Két elem soha nem fedhet át: húzás közben a naptár oda nem engedi letenni, a szerver is elutasítja. A videók a
  tervben egész másodpercre lefelé kerekített hosszal szerepelnek, így az előző végére illesztett elem pontosan ott kezdődik.
  **Nagyítás** az idő tengelyén: `−` / `+` gomb vagy `Ctrl` + görgő (az egér alatti időpont a helyén marad); legnagyobb
  nagyításon 1 sor = 30 mp, sima görgővel lehet közlekedni.
  Az **Adásnapló** gomb átvált arra, ami ténylegesen adásba ment (korábbi hetekre is). A sorai kattintásra törölhetők
  (a most futó kivételével), ha a `config.toml`-ban `[web] allow_history_delete = true` – ez tesztelésre való.
  Videó behúzása a bal oldali listából (oda kerül, ahová ejted; ha egy másik elemre ejted, annak a végére illeszkedik, ha a vége lógna bele a következőbe, annak az elejéig tolódik), visszaszámláló
  behúzása (a következő műsorig lévő rést pontosan kitölti, felirata a következő műsor kategóriájából),
  kattintásra részletek / törlés / felirat. A 8 percnél rövidebb elemek pontos helyükön vékony vonalként,
  olvasható címkével látszanak; az egymás után jövő rövid elemek (pl. reklámblokk) egy „N rövid elem”
  csomaggá vonódnak össze, amely egyben húzható, kattintásra pedig elemenként listázza (és törölhetővé teszi) őket. Felül: állapot, mi megy most, Stop / Start / Adás ki.
- **Fill**: a mostantól a sárga szaggatott **vonalzóig** („eddig …”) tartó üres részeket tölti ki videókkal, a maradékot
  visszaszámlálóval. A vonalzó a címkéjénél fogva húzható (a naptár bal vagy
  jobb szélén tartva lapoz a hetek között), a Fill ablakában pontos időpont is beírható (legfeljebb 14 nap).
  Semmi nem lóg túl a vonalzón. A betett elemekhez nem nyúl, a reklámokat kihagyja (`[fill]` a `config.toml`-ban).
- **Csoportos törlés**: `Ctrl` + kattintás egyesével jelöl, `Shift` + kattintás a két elem közti összeset (hetek között is),
  majd „Törlés” vagy `Delete`; `Esc` megszünteti. A tervben és az adásnaplóban is működik.
- **Videótár** fül: cím, kategória, adásszám, Fill-engedély szerkesztése; kategóriák (név, szín, mappa) szerkesztése.
  Minden módosítás a központi adatbázisba kerül; a többi nyitott böngésző 2 mp-en belül frissül.
