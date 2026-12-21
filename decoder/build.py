"""Build decoder.exe from the OnAir sources in ../vendor. Needs the g++ compiler of MSYS2.

python decoder/build.py        (only changed files are compiled again)
"""
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parent / "vendor" / "OnAir-SDR" / "core"
OBJECTS = HERE / "obj"
TOOLS = Path(os.environ.get("MINGW_BIN", r"C:\msys64\ucrt64\bin"))
ENV = dict(os.environ, PATH=str(TOOLS) + os.pathsep + os.environ["PATH"])
FLAGS = ["-std=c++20", "-O3", "-ffast-math", "-D_USE_MATH_DEFINES", "-DNOMINMAX", "-I", str(CORE / "include"), "-I", str(CORE / "src")]

# only the parts of OnAir that a satellite TV receiver needs
SKIP = set()
SOURCES = [HERE / "decoder.cpp"] + [p for p in sorted((CORE / "src" / "dvbs").glob("*.cpp")) if p.name not in SKIP]
EXTRA = sys.argv[1:]  # more source files, relative to core/src
SOURCES += [CORE / "src" / name for name in (HERE / "sources.txt").read_text().split()]


def compile_one(source):
    target = OBJECTS / (source.stem + ".o")
    if target.exists() and target.stat().st_mtime > source.stat().st_mtime:
        return target, ""
    done = subprocess.run([str(TOOLS / "g++.exe"), *FLAGS, "-c", str(source), "-o", str(target)],
                          env=ENV, capture_output=True, text=True)
    errors = "\n".join(line for line in done.stderr.splitlines() if "error" in line)
    return (target if done.returncode == 0 else None), errors


# OnAir's parts written in Rust (no downloads: the workspace has no outside crates)
RUST_OUT = HERE / "rust-target"
subprocess.run(["cargo", "build", "--release", "--offline", "--target", "x86_64-pc-windows-gnu",
                "--manifest-path", str(CORE.parent / "rust" / "Cargo.toml"), "-p", "onair", "--features", "bare"],
               env=dict(ENV, CARGO_TARGET_DIR=str(RUST_OUT)), check=True, capture_output=True)
RUST_LIB = RUST_OUT / "x86_64-pc-windows-gnu" / "release" / "libonair_rs.a"

OBJECTS.mkdir(exist_ok=True)
with ThreadPoolExecutor(os.cpu_count()) as pool:
    results = list(pool.map(compile_one, SOURCES))
failed = [errors for target, errors in results if target is None]
if failed:
    sys.exit("\n".join(failed)[:4000])
done = subprocess.run([str(TOOLS / "g++.exe"), *(str(t) for t, _ in results), str(RUST_LIB),
                       "-lws2_32", "-luserenv", "-lbcrypt", "-lntdll", "-o", str(HERE / "decoder.exe")],
                      env=ENV, capture_output=True, text=True)
if done.returncode:
    missing = sorted({line.split("undefined reference to")[1].strip() for line in done.stderr.splitlines()
                      if "undefined reference to" in line})
    sys.exit("link failed, missing:\n" + "\n".join(missing[:60]) if missing else done.stderr[-3000:])

# the compiler's own libraries, so that the program runs without MSYS2
for dll in ("libstdc++-6.dll", "libgcc_s_seh-1.dll", "libwinpthread-1.dll"):
    shutil.copy2(TOOLS / dll, HERE / dll)
print("built", HERE / "decoder.exe")
