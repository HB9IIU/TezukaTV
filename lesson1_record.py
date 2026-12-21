"""Lesson 1: record 0.1 s of raw samples of the QO-100 beacon into beacon.sigmf."""
import json
import tarfile
import time
import urllib.request

import matplotlib.pyplot as plt
import numpy as np

HOST = "192.168.0.41"


def ask(path, changes=None):
    request = urllib.request.Request(
        f"http://{HOST}{path}",
        data=json.dumps(changes).encode() if changes else None,
        headers={"Content-Type": "application/json"},
        method="PATCH" if changes else "GET")
    with urllib.request.urlopen(request, timeout=20) as reply:
        return reply.read()


# 1. tune to the beacon: 3 million samples per second
ask("/api/ad9361", {"rx_lo_frequency": 741_500_000, "sampling_frequency": 3_000_000,
                    "rx_rf_bandwidth": 2_500_000})
time.sleep(2)

# 2. let the board record into its own memory, then fetch the file
ask("/api/recorder", {"maximum_duration": 0.1})
ask("/api/recorder", {"state_change": "Start"})
time.sleep(1)
with open("beacon.sigmf", "wb") as file:
    file.write(ask("/recording"))

# 3. open the file and look
with tarfile.open("beacon.sigmf") as archive:
    name = next(n for n in archive.getnames() if n.endswith(".sigmf-data"))
    raw = np.frombuffer(archive.extractfile(name).read(), dtype="<i2")
i, q = raw[0::2], raw[1::2]
print(f"{len(i)} samples = {len(i) / 3_000_000:.3f} seconds, saved in beacon.sigmf")

plt.figure(figsize=(12, 4))
plt.plot(i[:200], label="I")
plt.plot(q[:200], label="Q")
plt.title("The first 200 samples (67 millionths of a second)")
plt.xlabel("sample number")
plt.legend()
plt.grid(True)
plt.tight_layout()
plt.show()
