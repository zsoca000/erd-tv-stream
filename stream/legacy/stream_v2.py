import subprocess
import logging
import os

# Alapvető naplózás beállítása
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def stream_to_udp(file_path, multicast_ip, local_ip, port=4000):
    """
    Videófájl streamelése UDP multicast címre, szigorú broadcast szabványok szerint.
    """
    
    # 1. Validáció: Fájl létezésének ellenőrzése
    if not os.path.exists(file_path):
        logging.error(f"Fájl nem található: {file_path}")
        return

    # 2. Cél URL összeállítása a dokumentáció alapján
    # TTL=64, TOS=0, 7 TS csomag (1316 byte)
    destination = (
        f"udp://{multicast_ip}:{port}?"
        "pkt_size=1316"           # 7 TS csomag / IP csomag (188*7)
        "&ttl=64"                 # Dokumentáció szerinti élettartam
        "&tos=0"                  # Dokumentáció szerinti Type of Service
        f"&localaddr={local_ip}"  # Hálózati kártya kényszerítése
        "&fifo_size=1000000"      # Puffer a hálózati jitter ellen
        "&overrun_nonfatal=1"     # Ne álljon le kisebb hálózati hiba esetén
    )

    # 3. FFmpeg parancs összeállítása
    command = [
        "ffmpeg",
        "-re",                          # Valós idejű olvasás (fájlnál kötelező)
        "-i", file_path,
        "-map", "0:v:0",
        "-map", "0:a:0",
        
        # Képformátum: PAL SD, 16:9, YUV420p
        "-vf", "scale=720:576:force_original_aspect_ratio=decrease,pad=720:576:(ow-iw)/2:(oh-ih)/2,setdar=16/9,format=yuv420p",
        
        # Videó kodek: MPEG-2 (Szigorú CBR beállításokkal)
        "-c:v", "mpeg2video",
        "-b:v", "2500k",
        "-minrate", "2500k",
        "-maxrate", "2500k",
        "-bufsize", "1200k",            # Puffer a CBR simításához
        "-flags", "+cgop",              # Closed GOP a jobb kompatibilitásért
        "-sc_threshold", "1000000000",  # Jelenetváltás-érzékelés kikapcsolása (fix GOP távolság)
        "-g", "12",                     # GOP méret (kb. fél másodpercenként kulcskocka)
        "-bf", "2",                     # B-frame-ek száma
        
        # Audió kodek: MP2 (MPEG-1 Layer 2)
        "-c:a", "mp2",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-af", "aresample=async=1",
        
        # Konténer (MPEG-TS) és Metaadatok (PSI/SI táblák)
        "-f", "mpegts",
        "-mpegts_transport_stream_id", "1",
        "-mpegts_original_network_id", "1",
        "-mpegts_service_id", "1",
        "-mpegts_pmt_start_pid", "0x100",  # Fix PMT PID
        "-mpegts_start_pid", "0x101",      # Fix Video/Audio PID-ek indulója
        "-metadata", "service_name=Nume_canal", # Írd ide a pontos nevet
        "-metadata", "service_provider=DIGI",
        
        # A legfontosabb: 3Mbps kőkemény kimeneti bitráta (Null packets)
        "-muxrate", "3000k",
        "-pcr_period", "40",            # PCR (órajel) gyakorisága ms-ban
        
        destination
    ]

    try:
        logging.info(f"Stream indítása: {file_path} -> {multicast_ip}:{port}")
        # Futattás és logolás
        subprocess.run(command, check=True, text=True)
        
    except subprocess.CalledProcessError as e:
        logging.error(f"FFmpeg hiba, hibakód: {e.returncode}")
    except FileNotFoundError:
        logging.error("Az FFmpeg nem található a rendszer elérési útjában.")

if __name__ == "__main__":
    
    # --- BEÁLLÍTÁSOK ---
    MULTICAST_TARGET = "239.1.1.1"   # A dokumentáció 3. szekciója szerinti cím
    PC_INTERFACE_IP = "192.168.0.111" # A gép saját statikus IP-je az adott kártyán
    PORT = 4000
    
    # Fájl elérési út
    MY_FILE = r"C:\Data\Media\Films\A.Gyuruk.Ura.mkv"
    
    stream_to_udp(
        file_path=MY_FILE, 
        multicast_ip=MULTICAST_TARGET, 
        local_ip=PC_INTERFACE_IP,
        port=PORT
    )