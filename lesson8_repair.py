"""Lesson 8: repair the bits and get video packets. Run lesson 7 first."""
import os
import subprocess
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
LIBRARY = HERE.parent / "SDR-Tiouner"
TOOLS = r"C:\msys64\ucrt64\bin"
EXE = HERE / "repair.exe"
env = dict(os.environ, PATH=TOOLS + os.pathsep + os.environ["PATH"])

if not EXE.exists():  # build the small borrowed tool once
    print("building repair.exe ...")
    subprocess.run([TOOLS + r"\g++.exe", "-std=c++20", "-O2", "-D_USE_MATH_DEFINES",
                    str(HERE / "repair.cpp"), "-I", str(LIBRARY / "core" / "include"),
                    *[str(LIBRARY / "core" / "src" / f"{name}.cpp") for name in (
                        "ldpc", "dvbs_s2", "dvbs_s2x", "dvbs_s2x_tables", "dvbs_ldpc_tables",
                        "t2fec", "t2fec_tables")], "-o", str(EXE)],
                   check=True, env=env)

np.load(HERE / "frames.npy").astype("<f4").tofile(HERE / "soft.bin")
subprocess.run([str(EXE), str(HERE / "soft.bin"), str(HERE / "beacon.ts")], check=True, env=env)
