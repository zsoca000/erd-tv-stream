"""A házi formátum, amit minden forrás ad és az enkóder vár, és a csövek közös beállítása.

    kép:  720×576, yuv420p, 25 fps  → 622 080 bájt / kocka
    hang: 48 kHz, sztereó, 16 bit   → 1920 minta = 7680 bájt / kocka
"""

import fcntl

WIDTH, HEIGHT, FPS = 720, 576, 25
SAMPLE_RATE = 48000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS                 # 1920
VIDEO_FRAME_BYTES = WIDTH * HEIGHT * 3 // 2             # 622 080
AUDIO_FRAME_BYTES = SAMPLES_PER_FRAME * 2 * 2           # 7680 (2 csatorna × 2 bájt)
SILENCE = bytes(AUDIO_FRAME_BYTES)


def big_pipe(fd: int) -> None:
    """1 MB-os csőpuffer (alap: 64 kB), hogy a kép és a hang ne akassza meg egymást."""
    try:
        fcntl.fcntl(fd, fcntl.F_SETPIPE_SZ, 1 << 20)
    except OSError:
        pass
