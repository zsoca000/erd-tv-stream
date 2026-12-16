#!/usr/bin/env python3
"""
Egyszerű, külső függőség nélküli PCAP / PCAPNG elemző MPEG-TS UDP streamhez.
Ellenőrzi a csomagméreteket (1316 B), a bitrátát, a csomagközi időközöket (pacing)
és a leggyakoribb MPEG-TS PID-eket.
"""

import argparse
from collections import Counter
import socket
import struct
import sys


def iter_packets_pcap(f, magic: bytes):
    """Klasszikus libpcap (.pcap) fájl olvasása."""
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        endian = "<"
        nano = magic == b"\x4d\x3c\xb2\xa1"
    else:
        endian = ">"
        nano = magic == b"\xa1\xb2\x3c\x4d"

    f.seek(24)  # globális fejléc átugrása
    ts_div = 1e9 if nano else 1e6
    while True:
        hdr = f.read(16)
        if len(hdr) < 16:
            break
        ts_sec, ts_sub, incl_len, _orig_len = struct.unpack(endian + "IIII", hdr)
        pkt = f.read(incl_len)
        if len(pkt) < incl_len:
            break
        yield ts_sec + ts_sub / ts_div, pkt


def iter_packets_pcapng(f):
    """PCAPNG (.pcapng) fájl olvasása (alapértelmezett 1 us időfelbontással)."""
    f.seek(0)
    while True:
        bhdr = f.read(8)
        if len(bhdr) < 8:
            break
        btype, blen = struct.unpack("<II", bhdr)
        if blen < 12:
            break
        body = f.read(blen - 8)
        if len(body) < blen - 8:
            break
        if btype == 6 and len(body) >= 20:  # Enhanced Packet Block
            _iface, ts_hi, ts_lo, caplen, _origlen = struct.unpack_from("<IIIII", body, 0)
            ts = ((ts_hi << 32) | ts_lo) * 1e-6
            pkt = body[20 : 20 + caplen]
            yield ts, pkt


def extract_udp(pkt: bytes):
    """IPv4 UDP csomag kibontása Ethernet vagy Linux SLL keretből."""
    # Ethernet (14 B): ethertype 0x0800 a 12..14 byte-on
    if len(pkt) >= 42 and pkt[12:14] == b"\x08\x00":
        ip_off = 14
    # Linux cooked capture v1 (16 B): proto 0x0800 a 14..16 byte-on
    elif len(pkt) >= 44 and pkt[14:16] == b"\x08\x00":
        ip_off = 16
    else:
        return None

    ihl = (pkt[ip_off] & 0x0F) * 4
    if pkt[ip_off + 9] != 17 or len(pkt) < ip_off + ihl + 8:
        return None

    src_ip = socket.inet_ntoa(pkt[ip_off + 12 : ip_off + 16])
    dst_ip = socket.inet_ntoa(pkt[ip_off + 16 : ip_off + 20])
    udp_off = ip_off + ihl
    sport, dport, ulen, _ = struct.unpack_from(">HHHH", pkt, udp_off)
    payload = pkt[udp_off + 8 : udp_off + ulen]
    return src_ip, sport, dst_ip, dport, payload


def analyze(path: str, target_port: int, target_ip: str, limit: int) -> int:
    with open(path, "rb") as f:
        magic = f.read(4)
        if magic == b"\x0a\x0d\x0d\x0a":
            packets = iter_packets_pcapng(f)
        elif magic in (
            b"\xd4\xc3\xb2\xa1",
            b"\xa1\xb2\xc3\xd4",
            b"\x4d\x3c\xb2\xa1",
            b"\xa1\xb2\x3c\x4d",
        ):
            packets = iter_packets_pcap(f, magic)
        else:
            print(f"Ismeretlen fájlformátum (magic={magic.hex()})", file=sys.stderr)
            return 1

        dts = []
        last_ts = None
        payload_sizes = Counter()
        pids = Counter()
        total_bytes = 0
        count = 0

        for ts, pkt in packets:
            parsed = extract_udp(pkt)
            if not parsed:
                continue
            _src, _sport, dst, dport, payload = parsed
            if target_port and dport != target_port:
                continue
            if target_ip and dst != target_ip:
                continue

            count += 1
            total_bytes += len(payload)
            payload_sizes[len(payload)] += 1
            if last_ts is not None:
                dts.append((ts - last_ts) * 1000.0)
            last_ts = ts

            for off in range(0, len(payload), 188):
                if off + 3 < len(payload) and payload[off] == 0x47:
                    pid = ((payload[off + 1] & 0x1F) << 8) | payload[off + 2]
                    pids[pid] += 1

            if limit and count >= limit:
                break

    if count == 0:
        print("Nem található egyező UDP csomag.")
        return 1

    dts_sorted = sorted(dts)
    total_time = sum(dts) / 1000.0
    avg_mbps = (total_bytes * 8 / total_time / 1e6) if total_time > 0 else 0.0

    print(f"Fájl: {path}")
    print(f"Elemzett UDP csomagok: {count}")
    print(f"Payload méretek (byte): {dict(payload_sizes)}")
    print(f"Átlagos bitráta: {avg_mbps:.4f} Mbps")
    if dts_sorted:
        n = len(dts_sorted)
        print(
            "Csomagközi idő (dt ms): "
            f"min={dts_sorted[0]:.3f}, "
            f"p50={dts_sorted[n // 2]:.3f}, "
            f"p95={dts_sorted[int(n * 0.95)]:.3f}, "
            f"p99={dts_sorted[int(n * 0.99)]:.3f}, "
            f"max={dts_sorted[-1]:.3f}"
        )
    print("Top PID-ek:", [(hex(p), c) for p, c in pids.most_common(12)])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MPEG-TS UDP PCAP/PCAPNG pacing elemző")
    parser.add_argument("file", help="A .pcap vagy .pcapng fájl útvonala")
    parser.add_argument("--port", "-p", type=int, default=4000, help="Cél UDP port szűrés (0 = összes)")
    parser.add_argument("--ip", default="", help="Cél IP szűrés (opcionális)")
    parser.add_argument("--limit", "-n", type=int, default=20000, help="Max elemzett csomagok száma")
    args = parser.parse_args()
    return analyze(args.file, args.port, args.ip, args.limit)


if __name__ == "__main__":
    sys.exit(main())
