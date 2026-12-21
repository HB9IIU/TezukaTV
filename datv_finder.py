"""One window: the QO-100 wideband spectrum with a label on each DATV signal.

python datv_finder.py          tunes the board, then shows the window
python datv_finder.py --test   no tuning, no window: just print what it sees now
"""
import json
import sys
import threading
import urllib.request
from collections import deque

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from websockets.sync.client import connect

HOST = "192.168.0.41"
TUNE = {"rx_lo_frequency": 745_000_000, "sampling_frequency": 12_000_000,
        "rx_rf_bandwidth": 14_000_000}
LNB_MHZ = 9750                   # downlink = frequency on the board + this
TRANSPONDER = (740.5, 749.5)     # where to look, MHz on the board
RATES = [33, 66, 125, 250, 333, 500, 1000, 1500, 2000]  # kS/s
ABOVE_DB = 2.5                   # a signal stands this far above the shelf

frames = deque(maxlen=5)         # the last few frames, averaged to calm the noise


def radio(changes=None):
    request = urllib.request.Request(
        f"http://{HOST}/api/ad9361",
        data=json.dumps(changes).encode() if changes else None,
        headers={"Content-Type": "application/json"},
        method="PATCH" if changes else "GET")
    with urllib.request.urlopen(request, timeout=8) as reply:
        return json.load(reply)


def receive():
    with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
        for data in ws:
            frames.append(np.frombuffer(data, dtype="<f4")[1:])


def spectrum(recent, settings):
    """Average the frames; return (MHz, dB), corrected if cal.npz fits."""
    db = 10 * np.log10(np.maximum(np.mean(recent, axis=0), 1e-9))
    try:
        cal = np.load("cal.npz")
        if (cal["span"] == settings["sampling_frequency"]
                and cal["filter"] == settings["rx_rf_bandwidth"]):
            db = db - cal["shape"]
    except FileNotFoundError:
        pass
    span = settings["sampling_frequency"] / 1e6
    mhz = settings["rx_lo_frequency"] / 1e6 + (np.arange(len(db)) - len(db) / 2) * span / len(db)
    return mhz, db


def find_signals(mhz, db):
    """Return (centre MHz, width kHz, symbol rate, top dB) for each signal."""
    inside = (mhz > TRANSPONDER[0]) & (mhz < TRANSPONDER[1])
    if not inside.any():
        return []
    # the shelf is the transponder's own noise: the lowest common level inside it
    shelf = np.percentile(db[inside], 15)
    busy = np.flatnonzero(inside & (db > shelf + ABOVE_DB))
    blocks = []
    for n in busy:
        if blocks and n - blocks[-1][1] <= 3:
            blocks[-1][1] = n
        else:
            blocks.append([n, n])

    power = 10 ** (db / 10) - 10 ** (shelf / 10)  # signal alone, noise removed
    step = mhz[1] - mhz[0]
    found = []
    for first, last in blocks:
        if (last - first) * step < 0.025:  # thinner than 25 kHz: a needle, not DATV
            continue
        top = np.percentile(power[first:last + 1], 75)
        # half power points: for DATV their distance is close to the symbol rate
        strong = first + np.flatnonzero(power[first:last + 1] > top / 2)
        low, high = mhz[strong[0]], mhz[strong[-1]]
        width = (high - low) * 1000
        rate = min(RATES, key=lambda r: abs(np.log(max(width, 1) / r)))
        found.append(((low + high) / 2, width, rate, db[first:last + 1].max()))
    return found


if "--test" in sys.argv:
    with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
        for _ in range(5):
            frames.append(np.frombuffer(ws.recv(), dtype="<f4")[1:])
    for centre, width, rate, _ in find_signals(*spectrum(list(frames), radio())):
        print(f"{centre + LNB_MHZ:.2f}  SR{rate:<5} (measured {width:.0f} kHz)")
    sys.exit()

settings = radio(TUNE)
threading.Thread(target=receive, daemon=True).start()

fig, ax = plt.subplots(figsize=(13, 5.5))
line, = ax.plot([], [], linewidth=0.7)
ax.set_xlim(TRANSPONDER[0] - 0.5 + LNB_MHZ, TRANSPONDER[1] + 0.5 + LNB_MHZ)
ax.set_title("QO-100 wideband: DATV signals")
ax.set_xlabel("downlink frequency (MHz)")
ax.set_ylabel("power (dB, relative)")
ax.ticklabel_format(axis="x", useOffset=False)
ax.grid(True)
labels = []


def update(_):
    if not frames:
        return
    mhz, db = spectrum(list(frames), settings)
    line.set_data(mhz + LNB_MHZ, db)
    ax.set_ylim(np.percentile(db, 2) - 3, db.max() + 6)
    while labels:
        labels.pop().remove()
    for centre, _, rate, top in find_signals(mhz, db):
        labels.append(ax.text(centre + LNB_MHZ, top + 0.5, f"{centre + LNB_MHZ:.2f}\nSR{rate}",
                              ha="center", va="bottom", fontsize=9))


animation = FuncAnimation(fig, update, interval=300, cache_frame_data=False)
plt.tight_layout()
plt.show()
