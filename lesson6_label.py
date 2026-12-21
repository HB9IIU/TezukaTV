"""Lesson 6: read the label (header) at the start of each frame. Run lesson 5 first."""
import numpy as np

symbols = np.load("symbols.npy")

SOF = [int(b) for b in format(0x18D2E82, "026b")]               # the 26-bit start pattern
SCRAMBLE = [int(b) for b in format(0x719D83C953422DFA, "064b")]  # fixed mask on the label
ROWS = [0x55555555, 0x33333333, 0x0F0F0F0F, 0x00FF00FF, 0x0000FFFF, 0xFFFFFFFF]
RATES = {1: "1/4", 2: "1/3", 3: "2/5", 4: "1/2", 5: "3/5", 6: "2/3",
         7: "3/4", 8: "4/5", 9: "5/6", 10: "8/9", 11: "9/10"}


def header(label):
    """The 90 symbols the sender would transmit for one of the 128 possible labels."""
    word = 0
    for bit, row in enumerate(ROWS):
        if label & (0x40 >> bit):
            word ^= row
    bits = []
    for k in range(31, -1, -1):
        b = (word >> k) & 1
        bits += [b, b ^ (label & 1)]
    bits = np.array(SOF + [b ^ s for b, s in zip(bits, SCRAMBLE)])
    turn = np.where(np.arange(90) % 2 == 0, 1 + 1j, -1 + 1j) / np.sqrt(2)
    return (1 - 2 * bits) * turn


def change(s):
    """The step from each symbol to the next, so that the turning does not matter."""
    return s[1:] * np.conj(s[:-1])


candidates = np.array([change(header(label)) for label in range(128)])

# find the frame starts again (as in lesson 5)
steps = change(symbols)
match = np.abs(np.correlate(steps, change(header(0))[:25], mode="valid"))
starts = []
for k in np.argsort(match)[::-1]:
    if match[k] < 0.7 * match.max():
        break
    if all(abs(k - other) > 3000 for other in starts):
        starts.append(int(k))

for start in sorted(starts):
    if start + 90 > len(symbols):
        continue
    received = change(symbols[start:start + 90])
    score = np.abs(candidates.conj() @ received)  # which label fits best?
    label = int(score.argmax())
    second = np.sort(score)[-2]
    modcod, short, pilots = label >> 2, (label >> 1) & 1, label & 1
    kind = ("QPSK " + RATES[modcod]) if modcod in RATES else f"MODCOD {modcod}"
    print(f"frame at {start:6d}: {kind}, {'short' if short else 'long'} frame, "
          f"pilots {'on' if pilots else 'off'}   (confidence {score.max() / second:.2f})")
