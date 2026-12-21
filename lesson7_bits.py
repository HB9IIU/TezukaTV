"""Lesson 7: turn the data dots of each frame into bits. Run lesson 5 first."""
import sys

import matplotlib.pyplot as plt
import numpy as np

FRAME = 32490  # symbols: 90 for the header + 32400 of data
symbols = np.load("symbols.npy")

# the header we expect (lesson 6 told us: QPSK 4/5, long, pilots off)
SOF = [int(b) for b in format(0x18D2E82, "026b")]
SCRAMBLE = [int(b) for b in format(0x719D83C953422DFA, "064b")]
ROWS = [0x55555555, 0x33333333, 0x0F0F0F0F, 0x00FF00FF, 0x0000FFFF, 0xFFFFFFFF]
LABEL = 8 << 2  # MODCOD 8 = QPSK 4/5
word = 0
for bit, row in enumerate(ROWS):
    if LABEL & (0x40 >> bit):
        word ^= row
label_bits = [(word >> k) & 1 for k in range(31, -1, -1) for _ in range(2)]
bits = np.array(SOF + [b ^ s for b, s in zip(label_bits, SCRAMBLE)])
turn = np.where(np.arange(90) % 2 == 0, 1 + 1j, -1 + 1j) / np.sqrt(2)
header = (1 - 2 * bits) * turn


def scrambling_turns(count):
    """The sender turns each data dot by 0, 1, 2 or 3 quarter turns, in a fixed order."""
    period = 2 ** 18 - 1
    x, y = np.zeros(period, np.int8), np.zeros(period, np.int8)
    x[0], y[:18] = 1, 1
    for i in range(period - 18):
        x[i + 18] = x[i + 7] ^ x[i]
        y[i + 18] = y[i + 10] ^ y[i + 7] ^ y[i + 5] ^ y[i]
    z = x ^ y
    return 2 * z[(np.arange(count) + 131072) % period] + z[:count]


turns = scrambling_turns(FRAME - 90)

# where do the frames start? compare the steps between symbols with the header's steps
steps = symbols[1:] * np.conj(symbols[:-1])
match = np.abs(np.correlate(steps, (header[1:] * np.conj(header[:-1]))[:25], mode="valid"))
starts = []
for k in np.argsort(match)[::-1]:
    if match[k] < 0.7 * match.max():
        break
    if all(abs(k - other) > 3000 for other in starts):
        starts.append(int(k))

frames = []
for start in sorted(starts):
    s = symbols[start:start + FRAME]
    if len(s) < FRAME:
        continue  # the recording ended in the middle of this frame
    # stop the turning (as in lesson 4)
    fourth = np.fft.fft(s ** 4, 1 << 18)
    spin = np.fft.fftfreq(1 << 18)[np.argmax(np.abs(fourth))] / 4
    s = s * np.exp(-2j * np.pi * spin * np.arange(FRAME))
    blocks = [s[k:k + 200] for k in range(0, FRAME, 200)]
    phase = np.unwrap([np.angle(-np.sum(b ** 4)) for b in blocks]) / 4
    s = np.concatenate([b * np.exp(-1j * p) for b, p in zip(blocks, phase)])
    # the header is known, so it tells which of the 4 corners is really which
    quarter = np.round(np.angle(np.vdot(header, s[:90])) / (np.pi / 2))
    s *= np.exp(-1j * quarter * np.pi / 2)
    errors = np.sum(np.abs(np.angle(s[:90] * np.conj(header))) > np.pi / 4)
    # undo the sender's scrambling, then read two bits per dot
    data = s[90:] * np.exp(-1j * np.pi / 2 * turns)
    soft = np.empty(2 * len(data))
    soft[0::2], soft[1::2] = data.real, data.imag  # positive means 0, negative means 1
    frames.append(soft)
    print(f"frame at {start:6d}: {len(soft)} bits, header dots wrong: {errors} of 90")

np.save("frames.npy", np.array(frames))
print("first 32 bits:", "".join("1" if v < 0 else "0" for v in frames[0][:32]))

plt.figure(figsize=(5, 5))
plt.plot(data.real, data.imag, ".", markersize=0.5)
plt.title("All 32400 data dots of the last frame")
plt.axhline(0, color="black")
plt.axvline(0, color="black")
plt.axis("equal")
plt.tight_layout()
plt.savefig("lesson7.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
