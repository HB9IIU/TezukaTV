"""Makes dist/TezukaTV (and a zip of it): a folder that runs on a Windows PC with nothing installed.

    .venv\\Scripts\\python build_portable.py

It holds the official Python from python.org, the packages taken from .venv, the app and its libraries.
No program of our own is built, so antivirus software has little to complain about.
"""
import importlib.metadata
import re
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
OUT = DIST / "TezukaTV"
PACKAGES = ["PyQt6", "PyQt6-Qt6", "PyQt6-sip", "pyqtgraph", "colorama", "numpy", "mpv", "websockets", "paho-mqtt"]
APP = ["tezukatv.py", "live.py", "find_pluto.py", "cal.npz", "README.md"]
FOLDERS = ["assets", "otsdr", "vendor/mpv", "tools/iio"]
version = re.search(r'^VERSION = "(.+)"', (HERE / "tezukatv.py").read_text(encoding="utf-8"), re.M)[1]

# the official Python, as small as python.org makes it, the same version as the one we develop with
release = "{}.{}.{}".format(*sys.version_info)
embedded = DIST / f"python-{release}-embed-amd64.zip"
if not embedded.exists():
    DIST.mkdir(exist_ok=True)
    urllib.request.urlretrieve(f"https://www.python.org/ftp/python/{release}/{embedded.name}", embedded)

shutil.rmtree(OUT, ignore_errors=True)
python = OUT / "python"
zipfile.ZipFile(embedded).extractall(python)
# where this Python looks for modules
pth = next(python.glob("python*._pth"))
pth.write_text(f"{pth.stem}.zip\n.\nLib\\site-packages\n..\\app\n", encoding="utf-8")

site = python / "Lib" / "site-packages"
for name in PACKAGES:
    for file in importlib.metadata.files(name):
        source = Path(file.locate())
        if source.is_file() and ".." not in file.parts and "__pycache__" not in file.parts:
            (site / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, site / file)

app = OUT / "app"
app.mkdir()
for name in APP:
    shutil.copy2(HERE / name, app / name)
for name in FOLDERS:
    shutil.copytree(HERE / name, app / name, ignore=shutil.ignore_patterns("include", "*.a", "iio_readdev.exe"))
if (HERE / "OpenReceiver" / "licenses").is_dir():
    shutil.copytree(HERE / "OpenReceiver" / "licenses", OUT / "licenses")

(OUT / "TezukaTV.bat").write_text('@echo off\nstart "" "%~dp0python\\pythonw.exe" "%~dp0app\\tezukatv.py"\n',
                                  encoding="ascii", newline="\r\n")
(OUT / "READ ME.txt").write_text(f"""TezukaTV {version} - by HB9IIU

Double-click TezukaTV.bat. Nothing needs to be installed.
You need an SDR with the Tezuka firmware on your network (Ethernet), receiving QO-100.

If Windows asks whether to run it: "More info", then "Run anyway".

Based on OnAir by Kristijonas Adomaitis - https://on-air.dev
OnAir contributors: https://github.com/adswill/OnAir-SDR/blob/main/CONTRIBUTORS.md

Uses software of others: OnAir and ot_sdr (DH1RK), GPL-3.0, sources at
https://github.com/DH1RK/ot-sdr-core ; mpv (GPL), https://github.com/mpv-player/mpv ,
build from https://github.com/shinchiro/mpv-winbuild-cmake ; libiio (LGPL); Python; Qt / PyQt6 (GPL).
""", encoding="utf-8", newline="\r\n")

archive = shutil.make_archive(str(DIST / f"TezukaTV-{version}"), "zip", DIST, "TezukaTV")
size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
print(f"RESULT folder {size / 1e6:.0f} MB, zip {Path(archive).stat().st_size / 1e6:.0f} MB: {archive}")
