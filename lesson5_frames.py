"""Lesson 5: find where each frame starts, by looking for the DVB-S2 start pattern."""
import sys

import matplotlib.pyplot as plt
import numpy as np

SPS = 8  # samples per symbol, after making 4x more samples

# --- as in lesson 4: matched filter, on the whole recording this time ---
x = np.load("beacon_filtered.npy")
f = np.abs(np.fft.fftfreq(len(x) * 4, 1 / 12_000_000))
low, high = 0.65 * 750_000, 1.35 * 750_000
shape = np.cos(np.pi / 2 * np.clip((f - low) / (high - low), 0, 1))
spectrum, half = np.fft.fft(x), len(x) // 2
wide = np.zeros(len(x) * 4, dtype=complex)
wide[:half], wide[-half:] = spectrum[:half], spectrum[-half:]
y = np.fft.ifft(wide * shape)

# --- timing, checked every 1000 symbols because the two clocks drift a little ---
n = np.arange(len(y))
pulse = np.abs(y) ** 2 * np.exp(-2j * np.pi * n / SPS)
size = 1000 * SPS
middles = [k + size / 2 for k in range(0, len(y) - size, size)]
angles = np.unwrap([np.angle(pulse[k:k + size].sum()) for k in range(0, len(y) - size, size)])
clock = 2 * np.pi * n / SPS + np.interp(n, middles, angles)  # one turn per symbol
ticks = np.arange(np.ceil(clock[0] / (2 * np.pi)), clock[-1] // (2 * np.pi))
when = np.interp(2 * np.pi * ticks, clock, n)
symbols = np.interp(when, n, y.real) + 1j * np.interp(when, n, y.imag)

# --- the start pattern: 26 known bits, sent in a special way ---
bits = np.array([int(b) for b in format(0x18D2E82, "026b")])
turn = np.where(np.arange(26) % 2 == 0, 1 + 1j, -1 + 1j) / np.sqrt(2)
pattern = (1 - 2 * bits) * turn

# compare the CHANGE from one symbol to the next: then the turning does not matter
change = symbols[1:] * np.conj(symbols[:-1])
wanted = pattern[1:] * np.conj(pattern[:-1])
match = np.abs(np.correlate(change, wanted, mode="valid"))
match /= match.max()

found = []
for k in np.argsort(match)[::-1]:
    if match[k] < 0.7:
        break
    if all(abs(k - other) > 3000 for other in found):
        found.append(int(k))
found.sort()
np.save("symbols.npy", symbols)
print(f"{len(symbols)} symbols")
print("frame starts at symbol:", found)
print("distance between them: ", np.diff(found).tolist())

plt.figure(figsize=(12, 4))
plt.plot(match, linewidth=0.6)
plt.title("How well each position matches the start pattern")
plt.xlabel("symbol number")
plt.tight_layout()
plt.savefig("lesson5.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
