"""Finds the board (a Pluto compatible SDR running Tezuka) on the local network.

First the address that worked last time, then the usual names, then every address of the PC's own networks.

python find_pluto.py     prints what it finds
"""
import json
import socket
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SAVED = Path(__file__).resolve().parent / "board.json"
USB = "192.168.2.1"      # a Pluto connected by USB
NAME = "pluto.local"     # slow to look up when nobody has that name, so it is tried last


def has_tezuka(host, patience=0.6):
    """Does `host` answer like a board with Tezuka: the sample server (port 30431) and Maia's radio settings?"""
    try:
        socket.create_connection((host, 30431), timeout=patience).close()
        with urllib.request.urlopen(f"http://{host}/api/ad9361", timeout=3) as reply:
            return "sampling_frequency" in json.load(reply)
    except (OSError, ValueError):
        return False


def saved():
    try:
        return json.loads(SAVED.read_text(encoding="utf-8"))["host"]
    except (FileNotFoundError, ValueError, KeyError):
        return None


def neighbours():
    """Every other address in the /24 networks this PC is on."""
    own = socket.gethostbyname_ex(socket.gethostname())[2]
    nets = {ip.rsplit(".", 1)[0] for ip in own if not ip.startswith(("127.", "169.254."))}
    return [f"{net}.{n}" for net in sorted(nets) for n in range(1, 255) if f"{net}.{n}" not in own]


def find(report=print):
    """The board's address, or None."""
    for host in [saved(), USB]:
        if host and has_tezuka(host, 1.5):
            return remember(host)
    report("looking for the board on the network...")
    with ThreadPoolExecutor(64) as pool:
        hosts = neighbours()
        for host, found in zip(hosts, pool.map(has_tezuka, hosts)):
            if found:
                return remember(host)
    return remember(NAME) if has_tezuka(NAME, 1.5) else None


def remember(host):
    SAVED.write_text(json.dumps({"host": host}), encoding="utf-8")
    return host


if __name__ == "__main__":
    print(find() or "no board found")
