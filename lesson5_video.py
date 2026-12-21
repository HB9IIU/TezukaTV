"""Lesson 5: record 10 s of the beacon, then let SDR-Tiouner decode the FILE into video.

python lesson5_video.py          record, then start the decoder
python lesson5_video.py --play   use the recording you already have
"""
import json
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
DECODER = HERE.parent / "SDR-Tiouner" / "build-windows" / "SDR-Tiouner-windows-x64" / "SDR-Tiouner.exe"
RECORDING = HERE / "beacon_long.cf32"
CONFIG = HERE / "lesson5.ini"
SECONDS = 10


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
    time.sleep(SECONDS + 1)
    print("fetching the file (about 120 MB)...")
    archive_path = HERE / "beacon_long.sigmf"
    with ask("/recording") as reply, open(archive_path, "wb") as file:
        shutil.copyfileobj(reply, file)
    # the decoder wants the samples as floating point numbers ("cf32")
    with tarfile.open(archive_path) as archive:
        name = next(n for n in archive.getnames() if n.endswith(".sigmf-data"))
        raw = np.frombuffer(archive.extractfile(name).read(), dtype="<i2")
    (raw.astype("<f4") / 32768).tofile(RECORDING)


if "--play" not in sys.argv:
    record()

# the decoder's settings: our recording is 3 MHz wide, centred on 741.5 MHz
CONFIG.write_text("""max_channels=2
sample_rate=3000000
center_if_mhz=741.5
lnb_mhz=9750
udp_output=0
check_updates=0
channel=10491.5,1500,2
""")

print("Starting SDR-Tiouner. In its Radio window choose 'IQ file', then Start receiving.")
subprocess.run([str(DECODER), "--iq-file", str(RECORDING), "3", "--config", str(CONFIG)])
