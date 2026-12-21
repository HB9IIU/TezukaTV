"""Test 1: read a few frames from the Maia /waterfall WebSocket. Read-only."""
import asyncio
import struct
import sys
import time

import websockets

HOST = sys.argv[1] if len(sys.argv) > 1 else "192.168.0.41"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 80
FRAMES = 20


async def main():
    url = f"ws://{HOST}:{PORT}/waterfall"
    async with websockets.connect(url, open_timeout=5, max_size=None) as ws:
        data = await asyncio.wait_for(ws.recv(), 5)
        values = struct.unpack(f"<{len(data) // 4}f", data)
        print("connected to", url)
        print("values per frame:", len(values))
        print("first 4 values:  ", [f"{v:.4g}" for v in values[:4]])
        print("min / max / avg: ",
              f"{min(values[1:]):.4g} / {max(values[1:]):.4g} / {sum(values[1:]) / (len(values) - 1):.4g}")
        start = time.monotonic()
        for _ in range(FRAMES):
            await asyncio.wait_for(ws.recv(), 5)
        print(f"frames per second: {FRAMES / (time.monotonic() - start):.1f}")


asyncio.run(main())
