"""Lesson 4: find the four dots (QPSK) hidden in the filtered beacon."""
import sys

import matplotlib.pyplot as plt
import numpy as np

RATE = 3_000_000     # samples per second
SYMBOLS = 1_500_000  # symbols per second (the beacon)
ROLLOFF = 0.35
COUNT = 4000         # symbols to look at
UP = 4               # make 4x more samples, to choose the sampling instant finely

x = np.load("beacon_filtered.npy")[1000:1000 + COUNT * 2]

# step 1: the "matched filter", with the same pulse shape idea as the transmitter
f = np.abs(np.fft.fftfreq(len(x) * UP, 1 / (RATE * UP)))
low, high = (1 - ROLLOFF) * SYMBOLS / 2, (1 + ROLLOFF) * SYMBOLS / 2
shape = np.cos(np.pi / 2 * np.clip((f - low) / (high - low), 0, 1))
spectrum = np.fft.fft(x)
half = len(x) // 2
wide = np.zeros(len(x) * UP, dtype=complex)
wide[:half], wide[-half:] = spectrum[:half], spectrum[-half:]
y = np.fft.ifft(wide * shape)
y /= np.sqrt(np.mean(np.abs(y) ** 2))
sps = UP * RATE // SYMBOLS  # samples per symbol now: 8

# step 2: TIMING. The strength of the signal pulses once per symbol: find where
n = np.arange(len(y))
pulse = np.sum(np.abs(y) ** 2 * np.exp(-2j * np.pi * n / sps))
start = (-np.angle(pulse) / (2 * np.pi) * sps) % sps
picked_at = np.arange(start, len(y) - 1, sps)
symbols = np.interp(picked_at, n, y.real) + 1j * np.interp(picked_at, n, y.imag)

# step 3: CARRIER. The dots spin: measure how fast, and stop them
fourth = np.fft.fft(symbols ** 4, 1 << 18)  # ^4 removes the four QPSK positions
spin = np.fft.fftfreq(1 << 18)[np.argmax(np.abs(fourth))] / 4
steady = symbols * np.exp(-2j * np.pi * spin * np.arange(len(symbols)))
# then follow the small remaining wobble, 200 symbols at a time
blocks = [steady[k:k + 200] for k in range(0, len(steady), 200)]
phase = np.unwrap([np.angle(np.sum(b ** 4)) for b in blocks]) / 4
dots = np.concatenate([b * np.exp(-1j * (p - np.pi / 4)) for b, p in zip(blocks, phase)])

print(f"carrier offset: {spin * SYMBOLS:.0f} Hz")
fig, axes = plt.subplots(1, 3, figsize=(13, 4.5))
for ax, data, title in zip(axes, (y[::sps], symbols, dots),
                           ("1. no timing", "2. timing found", "3. spinning stopped")):
    ax.plot(data.real, data.imag, ".", markersize=1.5)
    ax.set_title(title)
    ax.set_xlim(-2, 2)
    ax.set_ylim(-2, 2)
    ax.set_aspect("equal")
    ax.grid(True)
plt.tight_layout()
plt.savefig("lesson4.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
