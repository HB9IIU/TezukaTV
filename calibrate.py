"""Measure the shape of the noise floor and save it to cal.npz.

python calibrate.py [QUIET_MHZ]     (default 770: no QO-100 signals there)
Uses the span and filter set now, then tunes back to where you were.
"""
import json
import sys
import time
import urllib.request

import numpy as np
from websockets.sync.client import connect

HOST = "192.168.0.41"
FRAMES = 30


def radio(changes=None):
    """Read the radio settings, or change some of them."""
    request = urllib.request.Request(
        f"http://{HOST}/api/ad9361",
        data=json.dumps(changes).encode() if changes else None,
        headers={"Content-Type": "application/json"},
        method="PATCH" if changes else "GET")
    with urllib.request.urlopen(request, timeout=8) as reply:
        return json.load(reply)


quiet = float(sys.argv[1]) if len(sys.argv) > 1 else 770.0
before = radio()
try:
    radio({"rx_lo_frequency": round(quiet * 1e6)})
    time.sleep(2)  # let the gain settle
    with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
        frames = [np.frombuffer(ws.recv(), dtype="<f4")[1:] for _ in range(FRAMES)]
finally:
    radio({"rx_lo_frequency": before["rx_lo_frequency"]})

db = 10 * np.log10(np.maximum(np.mean(frames, axis=0), 1e-9))
# running median: keeps the slow shape, throws away needles and the centre spike
padded = np.pad(db, 50, mode="edge")
shape = np.median(np.lib.stride_tricks.sliding_window_view(padded, 101), axis=1)
shape -= np.median(shape[len(shape) // 4: 3 * len(shape) // 4])  # middle = 0 dB

np.savez("cal.npz", shape=shape, span=before["sampling_frequency"],
         filter=before["rx_rf_bandwidth"])
print(f"saved cal.npz, correction from {shape.min():.1f} to {shape.max():.1f} dB")
