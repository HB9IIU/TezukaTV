"""Lesson 9: all the lessons in one go: record, decode, and watch in VLC.

python lesson9_video.py            record 8 seconds of the beacon, decode, play
python lesson9_video.py --again    decode the last recording again
python lesson9_video.py --file beacon.sigmf     decode another recording
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

import numpy as np

HOST = "192.168.0.41"
HERE = Path(__file__).resolve().parent
RECORDING = HERE / "video.sigmf"
SECONDS = 8
FRAME = 32490  # symbols: 90 header + 32400 data


# ---------- lesson 1: record ----------
def ask(path, changes=None):
    request = urllib.request.Request(
        f"http://{HOST}{path}",
        data=json.dumps(changes).encode() if changes else None,
        headers={"Content-Type": "application/json"},
        method="PATCH" if changes else "GET")
    return urllib.request.urlopen(request, timeout=60)


def record():
    ask("/api/ad9361", {"rx_lo_frequency": 741_500_000, "sampling_frequency": 3_000_000,
                        "rx_rf_bandwidth": 2_500_000}).close()
    time.sleep(2)
    ask("/api/recorder", {"maximum_duration": SECONDS}).close()
    print(f"recording {SECONDS} seconds...")
    ask("/api/recorder", {"state_change": "Start"}).close()
    time.sleep(SECONDS)
    for _ in range(60):  # wait until the board has really finished
        with ask("/api/recorder") as reply:
            if json.load(reply)["state"] == "Stopped":
                break
        time.sleep(0.5)
    print("fetching the file (about 100 MB)...")
    with ask("/recording") as reply, open(RECORDING, "wb") as file:
        shutil.copyfileobj(reply, file)


def load(path):
    with tarfile.open(path) as archive:
        name = next(n for n in archive.getnames() if n.endswith(".sigmf-data"))
        raw = np.frombuffer(archive.extractfile(name).read(), dtype="<i2")
    return raw.astype(np.float32).view(np.complex64)


# ---------- lessons 3 and 4: filter and timing ----------
def matched_filter(x):
    """Keep the beacon, shape it, and give 4 samples per symbol. Piece by piece."""
    size, edge = 1 << 16, 1024
    f = np.abs(np.fft.fftfreq(2 * size, 1 / 6_000_000))
    low, high = 0.65 * 750_000, 1.35 * 750_000
    shape = np.cos(np.pi / 2 * np.clip((f - low) / (high - low), 0, 1))
    step = size - 2 * edge
    padded = np.concatenate([np.zeros(edge, np.complex64), x, np.zeros(size, np.complex64)])
    y = np.empty(2 * len(x), np.complex64)
    for start in range(0, len(x), step):
        spectrum = np.fft.fft(padded[start:start + size])
        wide = np.zeros(2 * size, complex)
        wide[:size // 2], wide[-size // 2:] = spectrum[:size // 2], spectrum[size // 2:]
        piece = np.fft.ifft(wide * shape)[2 * edge:2 * (edge + step)]
        y[2 * start:2 * start + len(piece)] = piece[:len(y) - 2 * start]
    return y


def pick_symbols(y):
    block = 4000  # 1000 symbols
    count = len(y) // block
    wave = np.exp(-2j * np.pi * np.arange(block) / 4)
    pulse = (np.abs(y[:count * block].reshape(count, block)) ** 2) @ wave
    angle = np.unwrap(np.angle(pulse))
    middles = (np.arange(count) + 0.5) * block
    k = np.arange(8, len(y) // 4 - 8)
    when = 4 * k - 4 * np.interp(4 * k, middles, angle) / (2 * np.pi)
    when = when[(when > 2) & (when < len(y) - 3)]
    i = when.astype(np.int64)
    t = (when - i).astype(np.float32)
    a, b, c, d = y[i - 1], y[i], y[i + 1], y[i + 2]  # smooth curve between samples
    return b + 0.5 * t * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a)))


# ---------- lessons 5 and 6: the header ----------
def expected_header():
    sof = [int(v) for v in format(0x18D2E82, "026b")]
    mask = [int(v) for v in format(0x719D83C953422DFA, "064b")]
    rows = [0x55555555, 0x33333333, 0x0F0F0F0F, 0x00FF00FF, 0x0000FFFF, 0xFFFFFFFF]
    word = 0
    for bit, row in enumerate(rows):
        if (8 << 2) & (0x40 >> bit):  # QPSK 4/5, long frame, no pilots
            word ^= row
    label = [(word >> n) & 1 for n in range(31, -1, -1) for _ in range(2)]
    bits = np.array(sof + [v ^ m for v, m in zip(label, mask)])
    turn = np.where(np.arange(90) % 2 == 0, 1 + 1j, -1 + 1j) / np.sqrt(2)
    return (1 - 2 * bits) * turn


def best_start(symbols, first, last, header):
    """Where between first and last does the start pattern fit best?"""
    piece = symbols[first:last + 26]
    steps = piece[1:] * np.conj(piece[:-1])
    wanted = header[1:26] * np.conj(header[:25])
    match = np.abs(np.correlate(steps, wanted, mode="valid"))
    return first + int(match.argmax())


# ---------- lesson 7: bits ----------
def scrambling_turns(count):
    period = 2 ** 18 - 1
    x, y = [1] + [0] * 17, [1] * 18
    for i in range(period - 18):
        x.append(x[i + 7] ^ x[i])
        y.append(y[i + 10] ^ y[i + 7] ^ y[i + 5] ^ y[i])
    z = np.array(x, np.int8) ^ np.array(y, np.int8)
    return 2 * z[(np.arange(count) + 131072) % period] + z[:count]


def frame_bits(s, header, unscramble):
    fourth = np.fft.fft(s ** 4, 1 << 18)
    spin = np.fft.fftfreq(1 << 18)[np.argmax(np.abs(fourth))] / 4
    s = s * np.exp(-2j * np.pi * spin * np.arange(FRAME))
    blocks = [s[n:n + 200] for n in range(0, FRAME, 200)]
    phase = np.unwrap([np.angle(-np.sum(b ** 4)) for b in blocks]) / 4
    s = np.concatenate([b * np.exp(-1j * p) for b, p in zip(blocks, phase)])
    s *= np.exp(-1j * np.round(np.angle(np.vdot(header, s[:90])) / (np.pi / 2)) * np.pi / 2)
    data = s[90:] * unscramble
    soft = np.empty(2 * len(data), np.float32)
    soft[0::2], soft[1::2] = data.real, data.imag
    return soft / np.mean(np.abs(soft))


if "--file" in sys.argv:
    source = Path(sys.argv[sys.argv.index("--file") + 1])
else:
    source = RECORDING
    if "--again" not in sys.argv:
        record()

print("filtering and timing...")
symbols = pick_symbols(matched_filter(load(source)))
header = expected_header()
unscramble = np.exp(-1j * np.pi / 2 * scrambling_turns(FRAME - 90))

print("reading frames...")
start = best_start(symbols, 0, FRAME + 100, header)
frames = 0
with open(HERE / "soft.bin", "wb") as file:
    while start + FRAME <= len(symbols):
        frame_bits(symbols[start:start + FRAME], header, unscramble).tofile(file)
        frames += 1
        following = start + FRAME
        if following + 30 > len(symbols):
            break
        start = best_start(symbols, following - 3, following + 3, header)  # allow a small slip
print(f"{frames} frames found")

# ---------- lesson 8: repair ----------
print("repairing...")
env = dict(os.environ, PATH=r"C:\msys64\ucrt64\bin" + os.pathsep + os.environ["PATH"])
video = HERE / "video.ts"
subprocess.run([str(HERE / "repair.exe"), str(HERE / "soft.bin"), str(video)], check=True, env=env)

# ---------- and watch ----------
if "--no-play" not in sys.argv:
    vlc = shutil.which("vlc") or r"C:\Program Files\VideoLAN\VLC\vlc.exe"
    if Path(vlc).exists():
        subprocess.Popen([vlc, str(video)])
    else:
        print(f"VLC not found: open {video} yourself")
