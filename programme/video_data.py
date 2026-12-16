import json
import subprocess
from pathlib import Path
import pandas as pd
import datetime


def get_video_info(file_path):
    """Uses ffprobe to extract technical metadata."""
    cmd = [
        "ffprobe", 
        "-v", "error", 
        "-show_entries", "format=duration,size,bit_rate:stream=codec_name,width,height,avg_frame_rate,pix_fmt",
        "-of", "json", 
        str(file_path)
    ]
    
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        return None
    
    return json.loads(result.stdout)


def videos_df(root_path, folders):
    rows = []
    root = Path(root_path)
    valid_exts = {'.mp4', '.mxf', '.mov', '.mkv', '.ts'}

    for folder in folders:
        target_dir = root / folder
        if not target_dir.is_dir():
            print(f"Skipping {target_dir}: Not a directory.")
            continue

        # Use rglob('*') to find all files in all subfolders
        for file in target_dir.rglob('*'):
            # Only process if it's a file and has a valid extension
            if file.is_file() and file.suffix.lower() in valid_exts:
                data = get_video_info(file)
                if not data:
                    continue

                fmt = data.get('format', {})
                streams = data.get('streams', [{}])[0]
                duration = float(fmt.get('duration', 0))
                
                rows.append({
                    "name": file.stem,
                    # relative_to(root) shows the path from D:/ down to the file
                    "sub_path": str(file.relative_to(root).parent),
                    "duration_sec": round(duration, 3),
                    "timecode_est": str(datetime.timedelta(seconds=int(duration))),
                    "codec": streams.get('codec_name'),
                    "resolution": f"{streams.get('width')}x{streams.get('height')}",
                    "fps": streams.get('avg_frame_rate'),
                    "pix_fmt": streams.get('pix_fmt'), 
                    "bitrate_kbps": int(fmt.get('bit_rate', 0)) // 1000 if fmt.get('bit_rate') else 0,
                    "size_gb": round(int(fmt.get('size', 0)) / (1024**3), 3),
                    "absolute_path": str(file.resolve())
                })

    return pd.DataFrame(rows)




# --- Configuration ---
ROOT = Path("D:/")
# Ensure these names match your folders on D:/ exactly
FOLDERS = ["MUSOROK", "BRASSAI", "PERTU", "PERTUHEALTH"]

df = videos_df(ROOT, FOLDERS)

# Save to CSV
df.to_csv('videos.csv', index=False)
print(f"Indexed {len(df)} videos to videos.csv")