# Linux Mint PC – Telepítési és Tesztelési Útmutató (1. Blokk)

## 1. Alapcsomagok telepítése (Linux Mint / Ubuntu)
Nyiss egy terminált a Linux Mint PC-n (internetkapcsolattal):

```bash
sudo apt update
sudo apt install -y ffmpeg tcpdump git python3 python3-venv openssh-server
```

*(Az `openssh-server` lehetővé teszi, hogy a laptopodról SSH-n keresztül elérd a PC-t.)*

## 2. TSDuck (`tsp`) telepítése
A TSDuck hivatalos Ubuntu/Debian csomagját érdemes használni (Linux Mint 21/22 = Ubuntu 22.04/24.04 alapú).
Ellenőrizd az Ubuntu kódnevet (`/etc/os-release`-ben `UBUNTU_CODENAME`):
```bash
cat /etc/os-release | grep UBUNTU_CODENAME
```
A legfrissebb `.deb` csomag letöltése és telepítése a TSDuck GitHub Releases oldaláról (példa Ubuntu 24.04 / `noble` vagy 22.04 / `jammy` esetére):
- Látogass el a `https://tsduck.io/download/tsduck/` oldalra vagy töltsd le `curl`-lal a rendszeredhez illő `tsduck_*.ubuntuXX_amd64.deb` fájlt, majd:
```bash
sudo apt install -y ./tsduck_*.deb
tsp --version
```

## 3. Projekt letöltése és Python virtuális környezet (`.venv`)
```bash
git clone https://github.com/zsoca000/erd-tv-stream.git
cd erd-tv-stream

# Virtuális környezet létrehozása és aktiválása
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```
*(Megjegyzés: Az 1. blokk szkriptjei csak Python standard library-t használnak, de a `.venv` biztosítja, hogy a későbbi csomagok izoláltan, verziókövetve legyenek telepítve.)*

## 4. Helyi teszt (otthoni hálózaton, VLC + tcpdump)

### A) Kép és hang ellenőrzése VLC-vel (Wi-Fi-n is működik!)
Küldd a streamet **unicastban** a laptopod IP-jére (pl. `192.168.1.50`), a `4000`-es portra:
```bash
python3 stream/streamer.py \
  --file /utvonal/a/tesztvideodhoz.mp4 \
  --dest-ip 192.168.1.50 \
  --port 4000 \
  --loop
```
A laptopodon a VLC-ben: **Média $\rightarrow$ Hálózati műsorfolyam megnyitása $\rightarrow$ `udp://@:4000`**.

### B) Csomagütemezés (pacing) és PID ellenőrzés a Linux PC-n
Egy másik terminálban a Linux Mint PC-n rögzíts ~10 másodpercet `tcpdump`-pal a kimenő hálózati kártyáról (pl. `eth0` vagy `enp3s0`, nézd meg `ip -br link`-kel):
```bash
sudo tcpdump -i <INTERFESZ_NEVE> -w /tmp/test_stream.pcap udp port 4000 -c 5000
python3 stream/analyze_pcap.py /tmp/test_stream.pcap --port 4000
```
**Elvárt eredmény (referencia: `encoder-packets.pcapng`):**
- Payload méret: `1316` byte (100%-ban)
- Átlagos bitráta: `~4.000 Mbps`
- Csomagközi idő (`dt`): `p50 ~ 2.63 ms`, nincs nagy burst/ugrás
- PID-ek: `0x100` (videó/PCR), `0x102` (audió), `0x1fff` (null-csomagok), `0x20` (PMT)

---

## 5. Éles próba (DIGI EchoLife HG8121H ONT – GE port)
> **Fontos:** A DIGI ONT GE portjára **dedikált hálózati kártya** menjen (ne ugyanaz, amin az otthoni LAN/internet van).

1. A dedikált hálózati kártya beállítása a NetworkManagerben (vagy `nmcli`-vel):
   - IPv4: **Manuális**, IP: `192.168.0.75`, Netmask: `255.255.255.0` (`/24`), **Gateway: ÜRES!**
   - IPv6: **Letiltva (Disabled)**
2. Multicast stream indítása:
```bash
python3 stream/streamer.py \
  --file /utvonal/a/tesztvideodhoz.mp4 \
  --dest-ip 239.67.0.10 \
  --port 4000 \
  --local-ip 192.168.0.75 \
  --src-port 4000 \
  --loop
```
3. Kábel átdugása az enkóderből a PC dedikált portjába, majd ellenőrzés a TV-n.
