"""Test 5: simple activity detector. Prints when a signal appears or disappears.

Stop with Ctrl+C. Optional: python test5_detector.py 10   (run for 10 seconds)
"""
import json
import sys
import time
import urllib.request

import numpy as np
from websockets.sync.client import connect

HOST = "192.168.0.41"
OPEN_DB = 12    # a signal starts when this far above the local noise
CLOSE_DB = 6    # and ends when it drops below this
NOISE_BINS = 401  # width of the neighbourhood used to estimate the noise

with urllib.request.urlopen(f"http://{HOST}/api", timeout=5) as reply:
    api = json.load(reply)
center = api["ad9361"]["rx_lo_frequency"] / 1e6
span = api["spectrometer"]["input_sampling_frequency"] / 1e6
print(f"listening {center - span / 2:.3f} to {center + span / 2:.3f} MHz\n")


def above_noise(frame):
    """How many dB each bin stands above the middle value of its neighbours."""
    db = 10 * np.log10(np.maximum(frame, 1e-9))
    padded = np.pad(db, NOISE_BINS // 2, mode="reflect")
    noise = np.median(np.lib.stride_tricks.sliding_window_view(padded, NOISE_BINS), axis=1)
    return db - noise


def groups(active):
    """Turn neighbouring active bins into (first, last) pairs, one per signal."""
    found = []
    for n in np.flatnonzero(active):
        if found and n - found[-1][1] <= 4:  # small gaps belong to the same signal
            found[-1][1] = n
        else:
            found.append([n, n])
    return found


seconds = float(sys.argv[1]) if len(sys.argv) > 1 else None
start = time.monotonic()
active = None
signals = []  # signals that are on: (first, last, MHz)

with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
    for data in ws:
        excess = above_noise(np.frombuffer(data, dtype="<f4")[1:])
        count = len(excess)
        if active is None:
            active = np.zeros(count, dtype=bool)
        active = (excess > OPEN_DB) | (active & (excess > CLOSE_DB))
        active[count // 2 - 3:count // 2 + 4] = False  # ignore the receiver's own centre spike

        now = []
        for first, last in groups(active):
            strongest = first + int(np.argmax(excess[first:last + 1]))
            mhz = center + (strongest - count / 2) * span / count
            old = next((s for s in signals if first <= s[1] and last >= s[0]), None)
            if old is None:
                print(f"{time.strftime('%H:%M:%S')}  ON   {mhz:9.3f} MHz  "
                      f"+{excess[strongest]:.0f} dB", flush=True)
            now.append((first, last, old[2] if old else mhz))
        for s in signals:
            if not any(n[0] <= s[1] and n[1] >= s[0] for n in now):
                print(f"{time.strftime('%H:%M:%S')}  off  {s[2]:9.3f} MHz", flush=True)
        signals = now

        if seconds and time.monotonic() - start > seconds:
            break
