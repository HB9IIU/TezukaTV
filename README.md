![TezukaTV](assets/banner.png)

# TezukaTV

QO-100 wideband DATV receiver for Windows: live spectrum, one picture (MANUAL) or a picture for
every station on the air (AUTO). For an SDR running the Tezuka firmware, connected by Ethernet.
Tested only with a FISHBall / PlutoSky Z7020.

## Run

    py -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python tezukatv.py

The board is found on the network by itself (`find_pluto.py`); its address is kept in `board.json`.
The radio settings and the LNB frequency are at the top of `tezukatv.py`.

## Files needed that are not in this repository

| Folder | Contents | From |
|---|---|---|
| `otsdr/` | `ot_sdr.dll` and its libraries | release zip of https://github.com/DH1RK/OpenReceiver |
| `vendor/mpv/` | `libmpv-2.dll` | `mpv-dev-x86_64` of https://github.com/shinchiro/mpv-winbuild-cmake/releases |
| `tools/iio/` | `iio_attr.exe`, `libiio.dll` (0.26) and what they need | PothosSDR |

## Use

- Button top left, or key A: MANUAL / AUTO.
- Click a station in the spectrum (MANUAL) to watch it; click a picture (AUTO) to show it big.
- Sound plays only while the mouse is on the app (AUTO: on a picture). Mouse wheel: volume.
- Right-click a station or its picture to ignore it, right-click it again to bring it back.

## Thanks to

OnAir (Kristijonas Adomaitis), `ot_sdr` and OpenReceiver (DH1RK), Tezuka firmware, Maia SDR, mpv.

The other scripts (`test*.py`, `lesson*.py`, `decoder/`) are the experiments made while learning.
