import subprocess
import logging
import os

# Configure basic logging to track the stream status
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def stream_to_udp(file_path, multicast_ip, local_ip, port=4000):
    """
    Streams a video file to a UDP multicast address with proper scaling.
    """
    
    # 1. Validation: Check if file exists
    if not os.path.exists(file_path):
        logging.error(f"File not found: {file_path}")
        return

    # 2. Construct the Destination URL
    # Includes packet size (1316 is standard for MPEG-TS) and local interface binding
    
    destination = (
        f"udp://{multicast_ip}:{port}?"
        "pkt_size=1316"           # Csomagméret
        "&ttl=5"                  # Élettartam
        "&multicast_loop=1"       # Helyi vétel
        f"&localaddr={local_ip}"    # A te IP-d
        "&flush_packets=0"        # KÖTELEZŐ: Megszünteti a "kisebb" csomagokat
        # "&bitrate=3000000"        # KÖTELEZŐ: Szoftveres sebességkorlát a Burst ellen
        # "&burst_bits=10000"       # Mennyit engedünk egyszerre küldeni (minél kisebb, annál simább)
    )

    # destination = f"udp://{multicast_ip}:{port}?pkt_size=1316&flush_packets=0" # TODO: remove (loop test)

    command = [
        "ffmpeg",
        "-re",
        "-i", file_path,
        "-map", "0:v:0",
        "-map", "0:a:0",
        "-vf", "scale=720:576:force_original_aspect_ratio=decrease,pad=720:576:(ow-iw)/2:(oh-ih)/2,setdar=16/9,format=yuv420p",
        "-c:v", "mpeg2video",
        "-b:v", "2500k",                # Visszaállítva a kért 2.5 Mbps-ra
        "-minrate", "2500k",
        "-maxrate", "2500k",
        "-bufsize", "800k",             # Kisebb puffer = szigorúbb CBR
        "-bt", "50k",                   # Extra szigorú tolerancia az ugrálás ellen
        "-nal-hrd", "cbr",
        "-g", "12",
        "-bf", "2",
        "-c:a", "mp2",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-af", "aresample=async=1",
        "-f", "mpegts",
        "-metadata", "service_name=Nume_canal",
        "-metadata", "service_provider=DIGI",
        "-mpegts_transport_stream_id", "1",
        "-mpegts_original_network_id", "1",
        "-mpegts_service_id", "1",
        "-muxrate", "3000k",            # Ez a fix korlát, ezen belül kell elférnie a 2500k videónak
        "-pcr_period", "40",
        destination
    ]

    try:
        logging.info(f"Starting stream for: {file_path}")
        
        # We use .run() for a blocking call. 
        # If you need to stop it programmatically, use subprocess.Popen instead.
        subprocess.run(command, check=True, text=True)
        
    except subprocess.CalledProcessError as e:
        logging.error(f"FFmpeg failed with return code {e.returncode}")
    except FileNotFoundError:
        logging.error("FFmpeg is not installed or not in your PATH.")

if __name__ == "__main__":
    
    MULTICAST_IP = "239.0.0.1"
    LOCAL_IP = "127.0.0.1"
    PC_IP = "192.168.0.111"
    MY_FILE = r"C:\Data\Media\Films\A.Gyuruk.Ura.Trilogia.Bovitett.Valtozat.2001-2003.HUN.mHD.1080p.x264-mHD\A.Gyuruk.Ura.A.Gyuru.Szovetsege.2001.Extended.HUN.mHD.1080p.x264-mHD\A.Gyuruk.Ura.A.Gyuru.Szovetsege.2001.Extended.HUN.mHD.1080p.x264-mHD.mkv"
    
    stream_to_udp(
        MY_FILE, 
        LOCAL_IP, # MULTICAST_IP
        PC_IP
    )