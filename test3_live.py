"""Test 3: live plot of the /waterfall frames. Close the window to stop."""
import json
import threading
import time
import urllib.request

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from websockets.sync.client import connect

HOST = "192.168.0.41"
latest = None  # newest frame, filled by the receiving thread
held = None    # strongest values since the last redraw


def receive():
    global latest, held
    with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
        for data in ws:
            latest = np.frombuffer(data, dtype="<f4")[1:]  # skip the first value
            held = latest if held is None else np.maximum(held, latest)


def settings():
    with urllib.request.urlopen(f"http://{HOST}/api", timeout=5) as reply:
        api = json.load(reply)
    return (api["ad9361"]["rx_lo_frequency"] / 1e6,
            api["spectrometer"]["input_sampling_frequency"] / 1e6)


def correction():
    """The saved noise-floor shape, if it was measured with these settings."""
    try:
        cal = np.load("cal.npz")
    except FileNotFoundError:
        return 0.0
    with urllib.request.urlopen(f"http://{HOST}/api", timeout=5) as reply:
        ad = json.load(reply)["ad9361"]
    same = (cal["span"] == ad["sampling_frequency"]
            and cal["filter"] == ad["rx_rf_bandwidth"])
    return cal["shape"] if same else 0.0


def follow_settings():
    global center, span, shape
    while True:
        time.sleep(1)
        center, span = settings()
        shape = correction()


center, span = settings()
shape = correction()
threading.Thread(target=follow_settings, daemon=True).start()
threading.Thread(target=receive, daemon=True).start()

fig, ax = plt.subplots(figsize=(12, 5))
line, = ax.plot([], [], linewidth=0.7, label="now")
peak_line, = ax.plot([], [], linewidth=0.7, color="red", alpha=0.6, label="max hold")
ax.legend(loc="upper right")
peak = None        # highest value seen in each bin
peak_setting = None
ax.set_ylim(40, 100)
ax.set_xlabel("frequency (MHz)")
ax.set_ylabel("power (dB, relative)")
ax.grid(True)


def update(_):
    global peak, peak_setting, held
    if latest is not None:
        mhz = center + (np.arange(len(latest)) - len(latest) / 2) * span / len(latest)
        ax.set_xlim(center - span / 2, center + span / 2)
        ax.set_title(f"Live: centre {center:.3f} MHz, span {span:.3f} MHz, "
                     f"{span * 1000 / 4096:.1f} kHz per bin"
                     + (", corrected" if np.ndim(shape) else ""))
        now = 10 * np.log10(np.maximum(latest, 1e-9))
        if peak_setting != (center, span):  # retuned: start the max hold again
            peak, peak_setting = now, (center, span)
        if held is not None:
            peak = np.maximum(peak, 10 * np.log10(np.maximum(held, 1e-9)))
            held = None
        line.set_data(mhz, now - shape)
        peak_line.set_data(mhz, peak - shape)
    return (line, peak_line)


animation = FuncAnimation(fig, update, interval=200, cache_frame_data=False)
plt.tight_layout()
plt.show()
