"""Tune the board.  python set.py CENTRE_MHZ SPAN_MHZ [FILTER_MHZ]   e.g.  python set.py 745 15 18"""
import json
import sys
import urllib.request

HOST = "192.168.0.41"

if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)
center, span = float(sys.argv[1]), float(sys.argv[2])
width = float(sys.argv[3]) if len(sys.argv) == 4 else min(span * 0.9, 56)
settings = {
    "rx_lo_frequency": round(center * 1e6),
    "sampling_frequency": round(span * 1e6),
    "rx_rf_bandwidth": round(width * 1e6),  # input filter width
}
request = urllib.request.Request(
    f"http://{HOST}/api/ad9361", data=json.dumps(settings).encode(),
    headers={"Content-Type": "application/json"}, method="PATCH")
try:
    with urllib.request.urlopen(request, timeout=8) as reply:
        now = json.load(reply)
except urllib.error.HTTPError as error:
    sys.exit(f"the board refused: {error.read().decode()}")
print(f"centre {now['rx_lo_frequency'] / 1e6:.3f} MHz, "
      f"span {now['sampling_frequency'] / 1e6:.3f} MHz, "
      f"filter {now['rx_rf_bandwidth'] / 1e6:.3f} MHz")
