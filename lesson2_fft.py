"""Lesson 2: make your own spectrum from beacon.sigmf, the way Maia does."""
import sys
import tarfile

import matplotlib.pyplot as plt
import numpy as np

N = 4096        # samples per FFT
RATE = 3.0      # MHz, as recorded in lesson 1
CENTRE = 741.5  # MHz

with tarfile.open("beacon.sigmf") as archive:
    name = next(n for n in archive.getnames() if n.endswith(".sigmf-data"))
    raw = np.frombuffer(archive.extractfile(name).read(), dtype="<i2")
samples = raw[0::2] + 1j * raw[1::2]  # I and Q together: one complex number

blocks = samples[: len(samples) // N * N].reshape(-1, N)
window = np.blackman(N)                             # soften the edges of each block
spectra = np.fft.fftshift(np.fft.fft(blocks * window), axes=1)  # low frequency left
power = np.abs(spectra) ** 2

mhz = CENTRE + (np.arange(N) - N / 2) * RATE / N
one = 10 * np.log10(power[0])
average = 10 * np.log10(power.mean(axis=0))

plt.figure(figsize=(12, 5))
plt.plot(mhz, one, linewidth=0.5, alpha=0.5, label="one FFT")
plt.plot(mhz, average, linewidth=1, label=f"average of {len(blocks)} FFTs")
plt.title("Your own spectrum of the beacon")
plt.xlabel("frequency (MHz)")
plt.ylabel("power (dB)")
plt.legend()
plt.grid(True)
plt.tight_layout()
plt.savefig("lesson2.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
