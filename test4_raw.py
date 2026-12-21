"""Test 4: compare raw samples (raw.sigmf) with one Maia frame (the same radio)."""
import sys
import tarfile

import matplotlib.pyplot as plt
import numpy as np

with tarfile.open("raw.sigmf") as archive:
    name = next(n for n in archive.getnames() if n.endswith(".sigmf-data"))
    raw = np.frombuffer(archive.extractfile(name).read(), dtype="<i2")
i, q = raw[0::2], raw[1::2]  # the file holds I, Q, I, Q, ...

print(len(i), "I/Q pairs. The first five:")
for n in range(5):
    print(f"  I = {i[n]:6d}   Q = {q[n]:6d}")

plt.figure(figsize=(12, 4))
plt.plot(i[:500], linewidth=0.8, label="I")
plt.plot(q[:500], linewidth=0.8, label="Q")
plt.title(f"Raw samples: first 500 of {len(i)} (this is TIME, not frequency)")
plt.xlabel("sample number")
plt.ylabel("value")
plt.legend(loc="upper right")
plt.grid(True)
plt.tight_layout()
plt.savefig("raw.png", dpi=110)
if "--no-window" not in sys.argv:
    plt.show()
