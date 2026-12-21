"""Test 2: grab ONE frame from /waterfall and plot it."""
import asyncio
import json
import struct
import sys
import urllib.request

import matplotlib.pyplot as plt
import numpy as np
import websockets

HOST = "192.168.0.41"


async def grab():
    async with websockets.connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
        data = await asyncio.wait_for(ws.recv(), 5)
    return struct.unpack(f"<{len(data) // 4}f", data)


values = asyncio.run(grab())
power_db = 10 * np.log10(np.maximum(values[1:], 1e-9))  # skip the first value

# ask the board where it is tuned and how wide it listens
with urllib.request.urlopen(f"http://{HOST}/api", timeout=5) as reply:
    api = json.load(reply)
center = api["ad9361"]["rx_lo_frequency"] / 1e6
span = api["spectrometer"]["input_sampling_frequency"] / 1e6
bins = len(values) - 1
mhz = center + (np.arange(bins) - bins / 2) * span / bins

plt.figure(figsize=(12, 5))
plt.plot(mhz, power_db, linewidth=0.7)
plt.title(f"One Maia frame: centre {center:.3f} MHz, span {span:.3f} MHz")
plt.xlabel("frequency (MHz)")
plt.ylabel("power (dB, relative)")
plt.ticklabel_format(axis="x", useOffset=False)
plt.grid(True)
plt.tight_layout()
plt.savefig("frame.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
