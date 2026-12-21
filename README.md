![TezukaTV](assets/banner.png)

# TezukaTV

**Minimalistic but fast** QO-100 wideband DATV receiver for Windows: live spectrum, one picture (MANUAL) or a picture for
every station on the air (AUTO). For an **SDR running the [Tezuka firmware](https://github.com/F5OEO/tezuka_fw)**, connected by Ethernet.
Tested only with a FISHBall / PlutoSky Z7020.

**No internet needed:** the spectrum is its own, measured live by your SDR, not taken from a website.

## Download

**[Download TezukaTV for Windows](https://github.com/HB9IIU/TezukaTV/releases/latest)** (the `.zip` file):
unzip it anywhere and double-click `TezukaTV.bat`. Nothing needs to be installed.

The board is found on the network by itself (`find_pluto.py`); its address is kept in `board.json`.

The LNB frequency is set in the app: **?** > **Settings (LNB)**, typed or measured with the beacon
(kept in `settings.json`).

## Portable version

`.venv\Scripts\python build_portable.py` makes `dist/TezukaTV-<version>.zip`: unzip it anywhere and
double-click `TezukaTV.bat`. Nothing needs to be installed.

## Files needed that are not in this repository

| Folder | Contents | From |
|---|---|---|
| `otsdr/` | `ot_sdr.dll` (the OnAir decoder is built into it, https://github.com/adswill/OnAir-SDR; wrapper source https://github.com/DH1RK/ot-sdr-core) and its libraries | release zip of https://github.com/DH1RK/OpenReceiver |
| `vendor/mpv/` | `libmpv-2.dll` | `mpv-dev-x86_64` of https://github.com/shinchiro/mpv-winbuild-cmake/releases |
| `tools/iio/` | `iio_attr.exe`, `libiio.dll` (0.26) and what they need | PothosSDR |

## Use

- Button top left, or key A: MANUAL / AUTO.
- Click a station in the spectrum (MANUAL, which starts on the beacon) to watch it.
- Click a picture (AUTO) to show it big in a window.
- Sound plays only while the mouse is on the app (AUTO: on a picture). Mouse wheel: volume.
- Right-click a station or its picture to ignore it, right-click it again to bring it back.

## Thanks to

Based on OnAir by Kristijonas Adomaitis - https://on-air.dev\
OnAir contributors: https://github.com/adswill/OnAir-SDR/blob/main/CONTRIBUTORS.md

Also: `ot_sdr` and OpenReceiver (DH1RK), Tezuka firmware by Évariste Courjaud (F5OEO), Maia SDR by Daniel Estévez (EA4GPZ), mpv.
