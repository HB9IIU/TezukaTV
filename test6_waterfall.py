"""Test 6: scrolling waterfall. Bright = above the local noise. Close window to stop."""
import json
import threading
import urllib.request

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from websockets.sync.client import connect

HOST = "192.168.0.41"
ROWS = 400        # frames kept on screen (about a minute at 25 MHz)
NOISE_BINS = 401  # width of the neighbourhood used to estimate the noise

with urllib.request.urlopen(f"http://{HOST}/api", timeout=5) as reply:
    api = json.load(reply)
center = api["ad9361"]["rx_lo_frequency"] / 1e6
span = api["spectrometer"]["input_sampling_frequency"] / 1e6
rate = api["spectrometer"]["output_sampling_frequency"]  # frames per second

picture = np.zeros((ROWS, 1024))  # newest row on top


def above_noise(frame):
    db = 10 * np.log10(np.maximum(frame, 1e-9))
    padded = np.pad(db, NOISE_BINS // 2, mode="reflect")
    noise = np.median(np.lib.stride_tricks.sliding_window_view(padded, NOISE_BINS), axis=1)
    return db - noise


def receive():
    with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
        for data in ws:
            excess = above_noise(np.frombuffer(data, dtype="<f4"))
            # 4 bins per column, keeping the strongest, so thin signals survive
            picture[1:] = picture[:-1]
            picture[0] = excess.reshape(1024, 4).max(axis=1)


threading.Thread(target=receive, daemon=True).start()

fig, ax = plt.subplots(figsize=(12, 7))
image = ax.imshow(picture, aspect="auto", cmap="inferno", vmin=3, vmax=22,
                  interpolation="nearest",
                  extent=[center - span / 2, center + span / 2, ROWS / rate, 0])
ax.set_title(f"Waterfall: centre {center:.3f} MHz, span {span:.3f} MHz")
ax.set_xlabel("frequency (MHz)")
ax.set_ylabel("seconds ago")
fig.colorbar(image, label="dB above noise")


def update(_):
    image.set_data(picture)
    return (image,)


animation = FuncAnimation(fig, update, interval=200, cache_frame_data=False)
plt.tight_layout()
plt.show()
