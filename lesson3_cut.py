"""Lesson 3: cut one signal out of the recording (this is what a DDC does)."""
import sys
import tarfile

import matplotlib.pyplot as plt
import numpy as np

RATE = 3_000_000   # samples per second, as recorded
CENTRE = 741.5     # MHz
OFFSET = 0         # Hz: where the wanted signal is, seen from the centre
KEEP = 1_050_000   # Hz: keep this much on each side of the signal

with tarfile.open("beacon.sigmf") as archive:
    name = next(n for n in archive.getnames() if n.endswith(".sigmf-data"))
    raw = np.frombuffer(archive.extractfile(name).read(), dtype="<i2")
samples = raw[0::2] + 1j * raw[1::2]

# step 1: SHIFT, so that the wanted signal lands in the middle
t = np.arange(len(samples)) / RATE
shifted = samples * np.exp(-2j * np.pi * OFFSET * t)

# step 2: FILTER, keep the middle and throw away the rest
n = np.arange(-100, 101)
taps = np.sinc(2 * KEEP / RATE * n) * np.blackman(len(n))
taps /= taps.sum()
wanted = np.convolve(shifted, taps, mode="same")
np.save("beacon_filtered.npy", wanted)


def spectrum(x, size=4096):
    blocks = x[: len(x) // size * size].reshape(-1, size) * np.blackman(size)
    power = np.abs(np.fft.fftshift(np.fft.fft(blocks), axes=1)) ** 2
    return 10 * np.log10(power.mean(axis=0))


mhz = CENTRE + np.fft.fftshift(np.fft.fftfreq(4096, 1 / RATE)) / 1e6
plt.figure(figsize=(12, 5))
plt.plot(mhz, spectrum(samples), linewidth=0.8, label="before")
plt.plot(mhz, spectrum(wanted), linewidth=0.8, label="after")
plt.title("Cutting out the beacon")
plt.xlabel("frequency (MHz)")
plt.ylabel("power (dB)")
plt.legend()
plt.grid(True)
plt.tight_layout()
plt.savefig("lesson3.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
