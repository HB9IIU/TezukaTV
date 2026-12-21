"""TezukaTV: the QO-100 spectrum in a window, with two modes (button top left, or the A key).

MANUAL     starts with the beacon; click a station in the spectrum to watch it
AUTO       every station on the air gets a picture; sound only while pointing at one, a click opens one big in a window
Right-click a picture or a station in the spectrum to ignore it, right-click it again to bring it back.

python tezukatv.py             finds and tunes the board, then shows the window
python tezukatv.py --no-tune   leaves the radio as it is
"""
import ctypes
from ctypes import wintypes
import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
# the video player (mpv) comes from this project's own folder
os.environ["PATH"] = str(HERE / "vendor" / "mpv") + os.pathsep + os.environ["PATH"]

import numpy as np
import mpv
import pyqtgraph as pg
from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCursor, QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget
from websockets.sync.client import connect

import find_pluto
import live

VERSION = "1.0.0"
HOST = None                    # the board's address: found at the start (find_pluto.py)
SETTINGS = HERE / "settings.json"
LNB_DEFAULT = 9750.0           # MHz, the nominal oscillator of the usual QO-100 LNB
BAND = (10490.5, 10499.5)      # the wideband transponder, downlink MHz


def saved_lnb():
    """The LNB's oscillator frequency as measured or typed (settings.json), else the nominal one."""
    try:
        return float(json.loads(SETTINGS.read_text(encoding="utf-8"))["lnb_mhz"])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return LNB_DEFAULT


LNB_MHZ = saved_lnb()          # downlink = frequency on the board + this
TRANSPONDER = (BAND[0] - LNB_MHZ, BAND[1] - LNB_MHZ)   # where to look, MHz on the board
# 12 million samples per second: wide enough that the beacon stays clear of the filter edge
TUNE = {"rx_lo_frequency": round((sum(BAND) / 2 - LNB_MHZ) * 1000) * 1000, "sampling_frequency": 12_000_000,
        "rx_rf_bandwidth": 14_000_000}
PLAYER_OPTIONS = {}            # extra settings for mpv (used by tests)
TEXT = 17                      # size of the writing under the pictures: TEXT + 2 pixels
LABEL = 14                     # size of the labels above the stations, pixels
BEACON = (10491.5, 1500)       # downlink MHz, kS/s: what MANUAL shows first
RATES = [33, 66, 125, 250, 333, 500, 1000, 1500, 2000]  # kS/s


def radio(changes=None):
    request = urllib.request.Request(
        f"http://{HOST}/api/ad9361",
        data=json.dumps(changes).encode() if changes else None,
        headers={"Content-Type": "application/json"},
        method="PATCH" if changes else "GET")
    with urllib.request.urlopen(request, timeout=8) as reply:
        return json.load(reply)


class Board:
    """Collects spectrum frames and radio settings in the background."""

    def __init__(self):
        self.frames = deque(maxlen=5)
        self.settings = None
        self.error = ""
        for job in (self.read_frames, self.read_settings):
            threading.Thread(target=job, daemon=True).start()

    def read_frames(self):
        while True:
            try:
                with connect(f"ws://{HOST}/waterfall", max_size=None) as ws:
                    for data in ws:
                        self.frames.append(np.frombuffer(data, dtype="<f4")[1:])
                        self.error = ""
            except Exception as problem:  # board off or network gone: try again
                self.error = str(problem)
                time.sleep(2)

    def read_settings(self):
        while True:
            try:
                self.settings = radio()
            except Exception as problem:
                self.error = str(problem)
            time.sleep(1)

    def spectrum(self):
        """(MHz, dB) of the last frames, corrected if cal.npz fits, or None."""
        if not self.frames or self.settings is None:
            return None
        s = self.settings
        db = 10 * np.log10(np.maximum(np.mean(list(self.frames), axis=0), 1e-9))
        try:
            cal = np.load(HERE / "cal.npz")
            if cal["span"] == s["sampling_frequency"] and cal["filter"] == s["rx_rf_bandwidth"]:
                db = db - cal["shape"]
        except FileNotFoundError:
            pass
        span = s["sampling_frequency"] / 1e6
        mhz = s["rx_lo_frequency"] / 1e6 + (np.arange(len(db)) - len(db) / 2) * span / len(db)
        return mhz, db


def noise_floor(mhz, db):
    """A straight line through the transponder's noise, as a value for every bin.

    Fit, throw away what sticks out above the line (stations, needles), fit again.
    """
    inside = (mhz > TRANSPONDER[0] + 0.3) & (mhz < TRANSPONDER[1] - 0.2)
    if not inside.any():
        return np.full(len(db), np.median(db))
    x, y = mhz[inside], db[inside]
    keep = y <= np.percentile(y, 40)  # first guess: the lower part
    for _ in range(6):
        slope, offset = np.polyfit(x[keep], y[keep], 1)
        keep = np.abs(y - (slope * x + offset)) < 0.8
        if keep.sum() < 50:
            break
    return slope * mhz + offset


def find_signals(mhz, db):
    """(centre MHz, low MHz, high MHz, symbol rate, top dB) for each station."""
    inside = (mhz > TRANSPONDER[0]) & (mhz < TRANSPONDER[1])
    if not inside.any():
        return []
    shelf = noise_floor(mhz, db)  # the transponder's own noise, may slope
    blocks = []
    for n in np.flatnonzero(inside & (db > shelf + 2.5)):
        if blocks and n - blocks[-1][1] <= 3:
            blocks[-1][1] = n
        else:
            blocks.append([n, n])
    power = 10 ** (db / 10) - 10 ** (shelf / 10)
    found = []
    for first, last in blocks:
        if (last - first) * (mhz[1] - mhz[0]) < 0.025:  # a needle, not DATV
            continue
        top = np.percentile(power[first:last + 1], 75)
        strong = first + np.flatnonzero(power[first:last + 1] > top / 2)
        low, high = mhz[strong[0]], mhz[strong[-1]]
        rate = min(RATES, key=lambda r: abs(np.log(max((high - low) * 1000, 1) / r)))
        found.append(((low + high) / 2, low, high, rate, db[first:last + 1].max()))
    return found


def open_receiver(tune):
    """Point the radio at the transponder and keep receiving it, all of it."""
    s = radio()
    if tune:
        live.prepare_board(HOST)
        s = dict(s, **TUNE)
    receiver = live.Receiver(HOST, s["sampling_frequency"], s["rx_lo_frequency"] + LNB_MHZ * 1e6, LNB_MHZ * 1e6)
    if tune:
        radio({"rx_rf_bandwidth": TUNE["rx_rf_bandwidth"]})  # a little wider than the receiver sets it
        live.filter_off(HOST)
    return receiver


class Names:
    """Finds out who is on the air: hidden channels of the receiver visit the stations that have no name yet.

    They need no video player: the receiver reads the station's name (the callsign) from the stream itself.
    """
    CHANNELS = (13, 14, 15)  # the hidden ones: up to 3 at once, far from those with a picture
    PATIENCE = 12    # seconds to wait for a name
    AGAIN = 60       # try a station without a name again after this long ...
    TRIES = 3        # ... and after this many failures only every CHECK seconds
    CHECK = 300      # look at a named station again: somebody else may be there now

    def __init__(self, receiver):
        self.receiver = receiver
        self.known = []    # one dict for each station: mhz, rate, name, seen, next visit
        self.visits = {}   # hidden channel -> (station being visited, since when)

    def find(self, mhz, rate):
        return next((e for e in self.known if abs(e["mhz"] - mhz) < 0.15 and e["rate"] == rate), None)

    def entry(self, mhz, rate):
        """Like find(), but adds the station if it is new."""
        found = self.find(mhz, rate)
        if found:
            return found
        e = {"mhz": mhz, "rate": rate, "name": "", "fails": 0, "first": time.monotonic(), "seen": 0.0, "next": 0.0}
        self.known.append(e)
        return e

    def update(self, stations, screens):
        """stations: (downlink MHz, kS/s) now in the spectrum. Call often."""
        now = time.monotonic()
        here = [self.entry(mhz, rate) for mhz, rate in stations]
        for e in here:
            e["seen"] = now
        self.known = [e for e in self.known if now - e["seen"] < 10]  # off the air: forget
        for screen in screens:  # a station with a picture already tells its name
            if screen.station:
                name = self.receiver.channel(screen.number).service.decode(errors="replace").strip()
                e = self.find(*screen.station)
                if name and e:
                    e.update(name=name, fails=0, next=now + self.CHECK)
        for channel, (station, since) in list(self.visits.items()):
            name = self.receiver.channel(channel).service.decode(errors="replace").strip()
            if name:
                station.update(name=name, fails=0, next=now + self.CHECK)
            elif now - since < self.PATIENCE and station in self.known:
                continue  # still waiting
            else:
                self.failed(station, now)
            self.receiver.stop_watching(channel)  # done: costs nothing until needed again
            del self.visits[channel]
        visited = [station for station, _ in self.visits.values()]
        visited += [self.find(*screen.station) for screen in screens if screen.station]
        due = sorted((e for e in here if e["next"] <= now and e not in visited), key=lambda e: e["next"])
        for channel in self.CHANNELS:
            if channel in self.visits or not due:
                continue
            station = due.pop(0)
            try:
                self.receiver.watch(channel, station["mhz"] * 1e6, station["rate"] * 1000)
                self.visits[channel] = (station, now)
            except RuntimeError:
                self.failed(station, now)

    def failed(self, station, now):
        station["fails"] += 1
        station["next"] = now + (self.AGAIN if station["fails"] < self.TRIES else self.CHECK)

    def searching(self, station):
        return any(station is visited for visited, _ in self.visits.values())


class Ignored:
    """The stations not wanted, remembered in ignored.json: by callsign, or by frequency while there is none."""
    FILE = HERE / "ignored.json"

    def __init__(self):
        try:
            saved = json.loads(self.FILE.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            saved = {}
        self.names = set(saved.get("callsigns", []))
        self.spots = list(saved.get("frequencies", []))  # downlink MHz

    def has(self, name, mhz):
        return name in self.names or any(abs(mhz - spot) < 0.15 for spot in self.spots)

    def toggle(self, name, mhz):
        if self.has(name, mhz):
            self.names.discard(name)
            self.spots = [spot for spot in self.spots if abs(mhz - spot) >= 0.15]
        elif name:
            self.names.add(name)
        else:
            self.spots.append(round(mhz, 2))
        self.FILE.write_text(json.dumps({"callsigns": sorted(self.names), "frequencies": self.spots}, indent=1),
                             encoding="utf-8")


class Screen(QFrame):
    """One video picture with its caption underneath. It shows channel `number` of the receiver."""
    clicked = pyqtSignal(object)  # the picture or its caption was clicked
    unwanted = pyqtSignal(object)  # ... with the right button
    wheel = pyqtSignal(int)       # the mouse wheel was turned over it: +1 or -1
    CAPTION = 32                  # height of the caption
    volume = 80                   # per cent, the same for all pictures

    def __init__(self, number, receiver, parent):
        super().__init__(parent)
        self.number, self.receiver = number, receiver
        self.serial = 0  # goes up with every start and stop, so an old video stream knows it is over
        self.station = None  # (downlink MHz, kS/s) of what it shows
        self.since = 0.0
        self.player = None
        self.message = ""  # what mpv is writing over the picture
        self.packets, self.data_at = 0, -10.0  # video data received, and when the last of it came
        self.volume_until = 0.0    # the volume is written on the picture until then
        self.wheel.connect(self.turn)
        self.muted = True
        self.picture = QWidget(self)
        self.picture.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.picture.setStyleSheet("background: black;")
        self.text = QLabel(self)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setStyleSheet(f"font-size: {TEXT + 2}px; color: #dddddd; border: none;")
        self.border("")

    def border(self, colour):
        style = f"Screen {{ background: #171513; border: 2px solid {colour or '#171513'}; }}"
        if style != self.styleSheet():
            self.setStyleSheet(style)

    def resizeEvent(self, event):
        width, height = self.width() - 4, self.height() - 4
        self.picture.setGeometry(2, 2, width, max(height - self.CAPTION, 1))
        self.text.setGeometry(2, 2 + height - self.CAPTION, width, self.CAPTION)

    def mousePressEvent(self, event):
        (self.unwanted if event.button() == Qt.MouseButton.RightButton else self.clicked).emit(self)

    def start_player(self):
        """mpv draws into the black area of this screen. Made when first needed, the window exists by then."""
        options = dict(wid=str(int(self.picture.winId())), osc=False, input_default_bindings=False,
                       input_cursor=False, idle=True, force_window="immediate",
                       osd_align_x="center", osd_align_y="center", osd_font_size=50, hwdec="auto-safe", mute=self.muted,
                       demuxer_lavf_format="mpegts", demuxer_lavf_analyzeduration=2, cache=True)
        options.update(PLAYER_OPTIONS)
        player = mpv.MPV(**options)
        # mpv's window would keep the mouse to itself. Switched off for input, Windows hands clicks and the
        # wheel to our own widgets underneath; the picture is not affected.
        ctypes.windll.user32.EnableWindow(int(self.picture.winId()), False)

        # mpv asks for the video itself, straight from the receiver: nothing can get lost on the way
        @player.python_stream("receiver")
        def stream():
            serial = self.serial
            buffer = ctypes.create_string_buffer(188 * 2000)
            while serial == self.serial:
                data = self.receiver.read(self.number, buffer)
                if data:
                    yield data

        return player

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.turn(1 if event.angleDelta().y() > 0 else -1)

    def turn(self, step):
        if self.station:
            Screen.volume = min(100, max(0, Screen.volume + 5 * step))
            self.player.volume = Screen.volume
            self.volume_until = time.monotonic() + 1.5
            self.show_status()

    def play(self, downlink, rate):
        self.stop()
        if self.player is None:
            self.player = self.start_player()
        self.receiver.watch(self.number, downlink * 1e6, rate * 1000)
        self.packets, self.data_at = 0, -10.0
        self.station, self.since = (downlink, rate), time.monotonic()
        self.serial += 1
        self.player.volume = Screen.volume
        self.player.play("python://receiver")

    def sound(self, on):
        if self.muted == (not on):
            return
        self.muted = not on
        if self.player:
            self.player.volume = Screen.volume
            self.player.mute = self.muted

    def stop(self):
        if self.station:
            self.serial += 1  # first: mpv may be waiting for data
            self.player.command("stop")
            self.receiver.stop_watching(self.number)
            self.station = None
        self.write("")
        self.text.clear()

    def close_player(self):
        self.stop()
        if self.player:
            self.player.terminate()
            self.player = None
            self.message = ""

    def worth_showing(self):
        """For the mosaic: is there a picture, and did data for it arrive in the last 10 seconds?"""
        return bool(self.decoding(10) and self.player and self.player.video_params)

    def decoding(self, within=2):
        """Did video data arrive in the last seconds? (the receiver's own "locked" flickers)"""
        packets = self.receiver.channel(self.number).ts_packets
        if packets != self.packets:
            self.packets, self.data_at = packets, time.monotonic()
        return time.monotonic() - self.data_at < within

    def show_status(self, known=""):
        """`known`: the name found earlier, used while this stream has not told it (yet)."""
        if self.station:
            channel = self.receiver.channel(self.number)
            name = channel.service.decode(errors="replace").strip() or known
            wait = "" if channel.state == 2 or self.decoding() else "   searching..."
            self.text.setText(f"{name}   SR{self.station[1]}{wait}".strip())
            message = ""
            if not self.player.video_params:  # nothing to see yet: say why
                message = "decoding, waiting for the picture" if channel.state == 2 else "looking for the signal"
                lit = 1 + int(time.monotonic() / 0.4) % 3
                message += " " + "." * lit + "\u00a0" * (3 - lit)
            if time.monotonic() < self.volume_until:
                message = f"volume {Screen.volume} %"
            self.write(message)

    def write(self, message):
        """Text in the middle of the picture, "" to take it away."""
        if self.player and message != self.message:
            self.message = message
            self.player.osd_msg1 = message


def grid(count, width, height):
    """(columns, rows) that give the biggest 16:9 pictures for `count` of them."""
    def size(columns):
        rows = math.ceil(count / columns)
        return min(width / columns / 16, (height / rows - Screen.CAPTION) / 9)
    columns = max(range(1, count + 1), key=size)
    return columns, math.ceil(count / columns)


class Stage(QWidget):
    """The area under the spectrum. It places its screens itself (they are never taken out and put back)."""

    def __init__(self):
        super().__init__()
        self.screens = []

    def arrange(self, screens):
        self.screens = screens
        if not screens:
            return
        columns, rows = grid(len(screens), self.width(), self.height())
        width, height = self.width() // columns, self.height() // rows
        for index, screen in enumerate(screens):
            row, column = divmod(index, columns)
            in_row = min(columns, len(screens) - row * columns)
            left = (self.width() - in_row * width) // 2  # a last row that is not full sits in the middle
            if screen.parent() is self:  # not the one that is in the popup: its place stays free
                screen.setGeometry(left + column * width, row * height, width, height)
                screen.show()

    def resizeEvent(self, event):
        self.arrange(self.screens)


def link(address, words):
    return f'<a href="{address}" style="color: #6eb4ff">{words}</a>'


CREDITS = f"""
<h3 align="center" style="color:#f5a623">Thanks</h3>
<p align="center">TezukaTV stands on the work of these people.</p>
<table align="center" cellpadding="4">
<tr><td><b>Tezuka</b> firmware</td><td>&Eacute;variste Courjaud, F5OEO</td><td>{link("https://github.com/F5OEO/tezuka_fw", "github")}</td></tr>
<tr><td><b>Maia SDR</b>, the spectrum</td><td>Daniel Est&eacute;vez, EA4GPZ</td><td>{link("https://github.com/maia-sdr/maia-sdr", "github")}</td></tr>
<tr><td><b>OnAir</b>, the DATV receiver</td><td>Kristijonas Adomaitis<br>and the OnAir contributors</td><td>{link("https://github.com/adswill/OnAir-SDR", "github")}</td></tr>
<tr><td><b>ot_sdr</b>, several stations at once</td><td>DH1RK</td><td>{link("https://github.com/DH1RK/ot-sdr-core", "github")}</td></tr>
<tr><td><b>mpv</b>, the video player</td><td>the mpv developers<br>(Windows build: shinchiro)</td><td>{link("https://mpv.io", "mpv.io")}</td></tr>
<tr><td><b>Also</b></td><td colspan="2">FFmpeg, libiio (Analog Devices), Python, Qt and PyQt,<br>pyqtgraph, NumPy, python-mpv</td></tr>
</table>
<p align="center">Based on OnAir by Kristijonas Adomaitis - {link("https://on-air.dev", "https://on-air.dev")}<br>
OnAir contributors: {link("https://github.com/adswill/OnAir-SDR/blob/main/CONTRIBUTORS.md", "https://github.com/adswill/OnAir-SDR/blob/main/CONTRIBUTORS.md")}</p>
<p align="center">And thanks to BATC, AMSAT-DL and Es'hailSat for QO-100<br>and to everyone who transmits on it.</p>
<p align="center">TezukaTV by HB9IIU, written with Claude
<img src="{(HERE / "assets" / "claude.png").as_posix()}" width="22" height="22" style="vertical-align: middle"></p>
<p align="center">{link("help", "&larr; back to the help")}</p>
"""

HELP = """
<table cellpadding="4">
<tr><td><b>AUTO / MANUAL</b></td><td>button top left, or key <b>A</b></td></tr>
<tr><td><b>AUTO</b></td><td>a picture for every station on the air</td></tr>
<tr><td><b>MANUAL</b></td><td>one big picture</td></tr>
<tr><td>Click a station in the spectrum</td><td>MANUAL: watch it (starts with the beacon)</td></tr>
<tr><td>Click a picture</td><td>AUTO: show it big in a window; click it again (or Esc) to close</td></tr>
<tr><td>Point at a picture</td><td>hear it (the spectrum is silent)</td></tr>
<tr><td>Mouse wheel on a picture</td><td>volume</td></tr>
<tr><td>Right-click a picture or station</td><td>ignore it; right-click again to bring it back</td></tr>
</table>
<p><b>Line under a station:</b> <span style="color:#3ecf5a">green</span> being decoded,
<span style="color:#f5a623">orange</span> not.<br>
<b>Label:</b> ... searching the name, ??? no answer.</p>
"""


class Load:
    """How busy the PC's processor is, all programs together, as Task Manager shows it."""

    def __init__(self):
        self.last = self.times()

    def times(self):
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        ticks = [t.dwHighDateTime * 2 ** 32 + t.dwLowDateTime for t in (idle, kernel, user)]
        return ticks[0], ticks[1] + ticks[2]  # Windows counts the idle time as part of the kernel time

    def percent(self):
        """Since the last call."""
        idle, total = self.times()
        idle_before, total_before = self.last
        self.last = idle, total
        return round(100 * (1 - (idle - idle_before) / max(total - total_before, 1)))


class Popup(QDialog):
    """One picture of the mosaic, big. The running picture itself is moved in here and back, so it never stops."""

    def __init__(self, main, tile):
        super().__init__(main)
        self.main, self.tile = main, tile
        self.setWindowTitle("TezukaTV")
        self.setStyleSheet("QDialog { background: #171513; }")
        self.finished.connect(self.give_back)  # however it is closed
        area = main.screen().availableGeometry()
        width = min(round(area.width() * 0.75), round((area.height() * 0.8 - Screen.CAPTION) * 16 / 9))
        self.resize(width, round((width - 4) * 9 / 16) + 4 + Screen.CAPTION)
        self.move(area.center().x() - width // 2, area.center().y() - self.height() // 2)
        self.show()
        tile.setParent(self)
        tile.setGeometry(self.rect())
        tile.show()

    def resizeEvent(self, event):
        if self.tile:
            self.tile.setGeometry(self.rect())

    def give_back(self):
        if self.tile:
            self.tile.setParent(self.main.stage)
            self.tile.show()
            self.tile = None
            self.main.stage.arrange(self.main.stage.screens)
        if self.main.popup is self:
            self.main.popup = None
        self.deleteLater()


class Waiting(QWidget):
    """Fills the empty mosaic: the logo, and what is being waited for."""

    def __init__(self, parent):
        super().__init__(parent)
        self.text = QLabel()
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setStyleSheet("font-size: 20px; color: #9d958c; padding: 16px;")
        layout = QVBoxLayout(self)
        layout.addStretch()
        layout.addWidget(banner())
        layout.addWidget(self.text)
        layout.addStretch()

    def say(self, message):
        lit = 1 + int(time.monotonic() / 0.4) % 3  # all three dots keep their place
        self.text.setText(f'{message} {"." * lit}<span style="color: #171513">{"." * (3 - lit)}</span>')


class Window(QWidget):
    MOST = 12        # pictures in the mosaic at most (channels 0..11; 13..15 look for names)
    APPEAR = 3       # a station must be there this long to get a picture ...
    START = 10       # ... but in the first seconds after the start, 1 second is enough
    NEW = 6          # an orange frame for this long

    def __init__(self, board, receiver):
        super().__init__()
        self.board = board
        self.receiver = receiver
        self.names = Names(receiver)
        self.signals = []
        self.automatic = False
        self.ignored = Ignored()
        self.greys = []        # what greys out the ignored stations
        self.tiles = []        # the screens of the mosaic, ordered by frequency
        self.hovered = None
        self.popup = None      # the station shown big, if any
        self.started = time.monotonic()
        self.card = None       # the help window
        self.wanted_width = 1200   # as wide as the user made the window
        self.fitted = None         # the size fit() gave the window
        self.settle = QTimer(self)  # fits the window once the user has stopped dragging it
        self.settle.setSingleShot(True)
        self.settle.timeout.connect(self.fit)
        self.setWindowTitle(f"TezukaTV - ver. {VERSION} - by HB9IIU")
        self.resize(1200, 860)
        self.setStyleSheet("Window { background: #171513; }")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.plot = pg.PlotWidget(background="#171513")
        self.plot.hideAxis("left")
        self.plot.hideButtons()  # the small "A" in the corner
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot.getAxis("bottom").setTickSpacing(major=1, minor=1)
        self.plot.showGrid(x=True, y=False, alpha=0.25)
        self.plot.getAxis("bottom").setStyle(showValues=False)  # grid lines only, no numbers
        self.plot.getAxis("bottom").setHeight(0)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)  # the right button is for ignoring
        self.plot.setXRange(TRANSPONDER[0] - 0.3 + LNB_MHZ, TRANSPONDER[1] + 0.3 + LNB_MHZ, padding=0)
        self.fill = self.plot.plot(pen=None, fillLevel=0, brush=(80, 160, 255, 65))
        self.curve = self.plot.plot(pen=pg.mkPen("#6eb4ff", width=1.3), connect="finite")
        # a line under each station: orange, green while its video is being decoded
        self.bars = self.plot.plot(pen=pg.mkPen("#f5a623", width=6), connect="pairs")
        self.green = self.plot.plot(pen=pg.mkPen("#3ecf5a", width=6), connect="pairs")
        self.noise_line = self.plot.plot(pen=pg.mkPen("#888888", style=Qt.PenStyle.DashLine))
        self.floor, self.top = None, None  # height of the picture, changed only gently
        # the station being watched (or pointed at) is painted orange
        self.marker = self.plot.plot(pen=pg.mkPen("#f5a623", width=1.5), fillLevel=0, brush=(245, 166, 35, 150))
        self.marker.hide()
        self.labels = []
        self.plot.scene().sigMouseClicked.connect(self.clicked)

        self.info = QLabel()  # only shown when something is wrong
        self.info.setStyleSheet("font-size: 18px; padding: 6px; color: #f5a623;")
        self.info.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.plot)
        layout.addWidget(self.info)
        self.info.hide()
        self.stage = Stage()
        layout.addWidget(self.stage, 1)
        self.waiting = Waiting(self.stage)
        self.waiting.say("Tuning in")
        self.single = Screen(0, receiver, self.stage)  # manual mode
        self.single.sound(True)
        self.single.clicked.connect(self.picture_clicked)
        self.single.unwanted.connect(self.picture_unwanted)

        # the only button: what the app is doing now; click it (or press A) to change
        self.button = QPushButton("MANUAL", self.plot)
        self.button.setStyleSheet("QPushButton { color: #f5a623; background: #2a2724; border: 1px solid #f5a623;"
                                  " border-radius: 4px; padding: 3px 10px; font-weight: bold; font-size: 14px; }")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.move(8, 8)
        self.button.clicked.connect(self.switch_mode)
        self.help = QPushButton("?", self.plot)
        self.help.setStyleSheet("QPushButton { color: #f5a623; background: #2a2724; border: 1px solid #f5a623;"
                                " border-radius: 13px; font-weight: bold; font-size: 15px; }")
        self.help.setFixedSize(26, 26)
        self.help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.help.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.help.clicked.connect(self.show_help)
        self.load, self.cpu = Load(), QLabel(self.plot)
        self.cpu.setStyleSheet("color: #9d958c; background: transparent; font-size: 12px;")
        self.cpu.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.cpu_timer = QTimer(self)
        self.cpu_timer.timeout.connect(self.show_load)
        self.cpu_timer.start(1500)
        self.plot.installEventFilter(self)
        QShortcut(QKeySequence("A"), self).activated.connect(self.switch_mode)
        self.set_mode(True)  # start with the mosaic
        self.place_help()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.redraw)
        self.timer.start(300)
        self.ears = QTimer(self)  # which picture may be heard: asked often, so it feels immediate
        self.ears.timeout.connect(self.follow_mouse)
        self.ears.start(150)

    def show_load(self):
        self.cpu.setText(f"CPU {self.load.percent()}%")
        self.place_cpu()

    def place_cpu(self):
        """Top right corner of the spectrum."""
        self.cpu.adjustSize()
        self.cpu.move(self.plot.width() - self.cpu.width() - 10, 8)

    def eventFilter(self, widget, event):
        if widget is self.plot and event.type() == QEvent.Type.Resize:
            self.place_cpu()
        return super().eventFilter(widget, event)

    def switch_mode(self):
        """The button or the A key. MANUAL starts with the beacon, ignored or not."""
        self.set_mode(not self.automatic)
        if not self.automatic:
            mhz, rate = BEACON
            found = [float(x[0]) + LNB_MHZ for x in self.signals if abs(float(x[0]) + LNB_MHZ - mhz) < 0.3]
            self.watch(found[0] if found else mhz, rate)

    def place_help(self):
        self.help.move(self.button.x() + self.button.width() + 8,
                       self.button.y() + (self.button.height() - self.help.height()) // 2)

    def about_the_board(self):
        radio_now = self.receiver.radio_status()
        settings = self.board.settings or {}
        board = live.board_info(HOST)
        rows = [("Address", HOST),
                ("Model", board.get("hw_model", "")),
                ("Firmware", board.get("fw_version", "")),
                ("Centre", f"{settings.get('rx_lo_frequency', 0) / 1e6 + LNB_MHZ:.3f} MHz (LNB {LNB_MHZ:.4f} MHz)"),
                ("Sample rate", f"{radio_now.sample_rate / 1e6:.1f} MS/s, {radio_now.sample_bits} bit"),
                ("Gain", f"{settings.get('rx_gain', 0):.0f} dB ({settings.get('rx_gain_mode', '?')})"),
                ("Samples lost", f"{radio_now.lost_samples}")]
        lines = "".join(f"<tr><td><b>{name}</b></td><td>{value}</td></tr>" for name, value in rows if value)
        return f'<h3 style="color:#f5a623">Board</h3><table cellpadding="4">{lines}</table>'

    def show_settings(self):
        self.settings_card = Settings(self)
        self.settings_card.show()

    def restart(self):
        """Start afresh, so that the board is tuned with the new settings."""
        self.close()
        if getattr(only_copy, "lock", None):   # let the new copy run
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(only_copy.lock))
        subprocess.Popen([sys.executable, *sys.argv])
        QApplication.quit()

    def show_help(self):
        if self.card and self.card.isVisible():  # already open: just bring it to the front
            self.card.raise_()
            self.card.activateWindow()
            return
        card = QDialog(self)
        card.setWindowTitle("TezukaTV - help")
        card.setStyleSheet("QDialog { background: #171513; } QLabel { color: #dddddd; font-size: 19px; }")
        links = f'{link("settings", "Settings (LNB)")} &nbsp; &middot; &nbsp; {link("credits", "Credits and thanks")}'
        front = HELP + self.about_the_board() + f'<p align="center">{links}</p>'
        text = QLabel(front)
        text.setTextFormat(Qt.TextFormat.RichText)

        def follow(address):
            if address == "settings":
                card.close()
                self.show_settings()
            elif address.startswith("http"):
                QDesktopServices.openUrl(QUrl(address))
            else:  # turn the card over
                text.setText(CREDITS if address == "credits" else front)
                card.adjustSize()

        text.linkActivated.connect(follow)
        layout = QVBoxLayout(card)
        layout.addWidget(banner())
        layout.addWidget(text)
        self.card = card
        card.show()

    # ------------------------------------------------------------------ the two modes

    def set_mode(self, automatic):
        if self.popup:
            self.popup.close()
        self.automatic = automatic
        self.button.setText("AUTO" if automatic else "MANUAL")
        self.button.adjustSize()
        if hasattr(self, "help"):
            self.place_help()
        self.marker.hide()
        self.hovered = None
        if automatic:
            self.single.stop()
            self.single.hide()
            self.stage.arrange([])
            self.waiting.setGeometry(self.stage.rect())
            self.waiting.show()
        else:
            for tile in self.tiles:
                self.remove(tile)
            self.tiles = []
            self.waiting.hide()
            self.stage.arrange([self.single])
        self.fit()

    # ------------------------------------------------------------------ the window fits the pictures

    def room(self):
        """The height a window may have on this screen."""
        border = self.frameGeometry().height() - self.height()
        return self.screen().availableGeometry().height() - max(border, 32)

    def fit(self):
        """Give the window the shape that leaves no empty bands around the pictures."""
        if QApplication.mouseButtons() or (self.isVisible() and ctypes.windll.user32.GetAsyncKeyState(1) & 0x8000):
            self.settle.start(300)  # still being dragged
            return
        spectrum = 200 if self.automatic else 330
        count = len(self.stage.screens) if self.automatic else 1
        self.plot.setFixedHeight(spectrum)
        if not count:
            return
        columns = math.ceil(math.sqrt(count))
        rows = math.ceil(count / columns)
        edge = 2 * 6                        # margin around everything
        above = spectrum + edge + 6         # ... and the gap under the spectrum

        def stage_height(width):
            return rows * (round((width // columns - 4) * 9 / 16) + 4 + Screen.CAPTION)

        def stage_width(height):
            return columns * (round((height // rows - 4 - Screen.CAPTION) * 16 / 9) + 4)

        if self.isMaximized() or self.isFullScreen():  # the size is given: the spectrum takes what is left over
            spare = self.height() - above - stage_height(self.width() - edge)
            self.plot.setFixedHeight(spectrum + max(0, spare))
            return
        width = self.wanted_width - edge
        if above + stage_height(width) > self.room():  # too tall for the screen: narrower instead
            width = stage_width(self.room() - above)
        self.fitted = QSize(width + edge, above + stage_height(width))
        self.resize(self.fitted)
        if self.isVisible():  # it grew past the bottom of the screen: move it up
            area = self.screen().availableGeometry()
            over = self.frameGeometry().top() + self.fitted.height() + 32 - area.bottom()
            if over > 0:
                self.move(self.x(), max(area.top(), self.y() - over))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "stage") or event.size() == self.fitted:
            return
        old = self.fitted
        if old and event.size().width() == old.width() and not self.isMaximized():
            # only the height was dragged: take the width that goes with it
            count = len(self.stage.screens) if self.automatic else 1
            rows = math.ceil(count / math.ceil(math.sqrt(count))) if count else 1
            stage = event.size().height() - (200 if self.automatic else 330) - 18
            self.wanted_width = max(600, round((stage / rows - 4 - Screen.CAPTION) * 16 / 9 + 4)
                                    * math.ceil(math.sqrt(max(count, 1))) + 12)
        elif not self.isMaximized():
            self.wanted_width = event.size().width()
        self.settle.start(300)

    def popped(self):
        """The picture that is in the popup, or None."""
        return self.popup.tile if self.popup else None

    def remove(self, tile):
        if tile is self.popped():
            self.popup.close()
        tile.close_player()
        tile.hide()
        tile.deleteLater()

    def update_mosaic(self):
        """One picture for every station on the air."""
        now = time.monotonic()
        stations = self.names.known  # includes those only gone for a few seconds: no flicker
        for tile in list(self.tiles):
            if not any(abs(e["mhz"] - tile.station[0]) < 0.15 and e["rate"] == tile.station[1]
                       and not self.ignored.has(e["name"], e["mhz"]) for e in stations):
                self.remove(tile)
                self.tiles.remove(tile)
        for e in stations:
            if self.ignored.has(e["name"], e["mhz"]):
                continue
            if now - e["first"] < (1 if now - self.started < self.START else self.APPEAR) or any(abs(t.station[0] - e["mhz"]) < 0.15 for t in self.tiles):
                continue
            used = {t.number for t in self.tiles}
            free = [n for n in range(self.MOST) if n not in used]
            if not free:
                break
            tile = Screen(free[0], self.receiver, self.stage)
            tile.hide()
            try:
                tile.play(e["mhz"], e["rate"])
            except RuntimeError as problem:
                self.remove(tile)
                self.complain(str(problem))
                continue
            tile.clicked.connect(self.picture_clicked)
            tile.unwanted.connect(self.picture_unwanted)
            self.tiles.append(tile)
        self.tiles.sort(key=lambda t: t.station[0])
        shown = [t for t in self.tiles if t.worth_showing()]
        if shown != [t for t in self.stage.screens if t is not self.single]:
            for tile in self.tiles:
                if tile is self.popped():
                    continue
                if tile not in shown:
                    tile.hide()
                elif tile.isHidden():
                    tile.since = now  # for the orange "new" frame
            self.stage.arrange(shown)
            self.fit()

        self.waiting.setVisible(not shown)
        if not shown:
            self.waiting.setGeometry(self.stage.rect())
            count = len(self.tiles)
            self.waiting.say(f"Tuning in {count} station{'s' if count > 1 else ''}" if count
                             else "Waiting for a station")

    def mouse_is_here(self, window=None):
        """Is the mouse on this window, with nothing else in front of it at that spot?"""
        user32 = ctypes.windll.user32
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        under = user32.WindowFromPoint(point)
        return bool(under) and user32.GetAncestor(under, 2) == int((window or self).winId())  # 2: the top window of it

    def follow_mouse(self):
        """Sound only while the mouse is here: in MANUAL anywhere on the window, in AUTO on a picture."""
        big = self.popped()
        if big:  # only the big one may be heard
            self.hovered = big
            heard = self.mouse_is_here(self.popup)
            for tile in self.tiles:
                tile.sound(heard and tile is big)
            return
        here = self.mouse_is_here()
        if not self.automatic:
            self.single.sound(here)
            return
        over = [t for t in self.tiles if here and t.isVisible() and t.rect().contains(t.mapFromGlobal(QCursor.pos()))]
        self.hovered = over[0] if over else None
        for tile in self.tiles:
            tile.sound(tile is self.hovered)
        now = time.monotonic()
        for tile in self.tiles:
            tile.border("#f5a623" if now - tile.since < self.NEW else "#ffffff" if tile is self.hovered else "")

    def picture_clicked(self, screen):
        """A click on a picture of the mosaic: show it big. A click on the big one: back to its place."""
        if not (self.automatic and screen.station):
            return
        previous = self.popped()
        if self.popup:
            self.popup.close()
        if screen is not previous:
            self.popup = Popup(self, screen)

    def ignore(self, downlink, rate):
        station = self.names.find(downlink, rate)
        name = station["name"] if station else ""
        self.ignored.toggle(name, downlink)

    def picture_unwanted(self, screen):
        if screen.station:
            self.ignore(*screen.station)

    def watch(self, downlink, rate):
        try:
            self.single.play(downlink, rate)
        except RuntimeError as problem:
            self.complain(str(problem))

    # ------------------------------------------------------------------ the spectrum

    def redraw(self):
        data = self.board.spectrum()
        if data is None:
            if self.board.error:
                self.complain(f"No data from the board: {self.board.error}")
            return
        self.info.hide()
        mhz, db = data
        # flatten: remove the slope of the noise, keep its height at mid-transponder
        line = noise_floor(mhz, db)
        db = db - (line - np.interp(sum(TRANSPONDER) / 2, mhz, line))
        inside = (mhz > TRANSPONDER[0] - 0.3) & (mhz < TRANSPONDER[1] + 0.3)
        if not inside.any():
            return
        # bottom of the picture: just under the noise (make 1.3 bigger to lift the noise)
        floor = float(np.interp(sum(TRANSPONDER) / 2, mhz, noise_floor(mhz, db))) - 1.3
        top = max(float(db[inside].max()) + (6 if self.automatic else 4), floor + 16)
        if self.floor is None:
            self.floor, self.top = floor, top
        self.floor += 0.2 * (floor - self.floor)  # glide, do not jump
        self.top += 0.2 * (top - self.top)
        # everything below the strip is cut off: a plain band, no ragged edges
        strip = self.floor + 0.8
        self.fill.setFillLevel(self.floor)
        self.fill.setData(mhz[inside] + LNB_MHZ, np.maximum(db[inside], strip))
        self.curve.setData(mhz[inside] + LNB_MHZ, np.where(db[inside] > strip, db[inside], np.nan))
        self.plot.setYRange(self.floor, self.top, padding=0)
        span = (mhz > TRANSPONDER[0]) & (mhz < TRANSPONDER[1])
        self.noise_line.setData(mhz[span] + LNB_MHZ, noise_floor(mhz, db)[span])
        self.signals = find_signals(mhz, db)
        while self.labels:
            self.plot.removeItem(self.labels.pop())
        while self.greys:
            self.plot.removeItem(self.greys.pop())
        self.names.update([(float(x[0]) + LNB_MHZ, x[3]) for x in self.signals],
                          self.tiles if self.automatic else [self.single])
        for centre, low, high, rate, top in self.signals:
            station = self.names.entry(float(centre) + LNB_MHZ, rate)
            name = station["name"]
            if not name and self.names.searching(station):
                lit = 1 + int(time.monotonic() / 0.4) % 3  # a hidden channel is looking
                name = "." * lit + f'<span style="color: #171513">{"." * (3 - lit)}</span>'
            elif not name and station["fails"]:
                name = "???"  # looked, no answer
            lines = f"{name}<br>SR{rate}" if name else f"SR{rate}"
            colour = "white"
            if self.ignored.has(station["name"], float(centre) + LNB_MHZ):
                colour = "#777777"
                part = (mhz > low - 0.1) & (mhz < high + 0.1)
                grey = self.plot.plot(mhz[part] + LNB_MHZ, np.maximum(db[part], strip), fillLevel=self.floor,
                                      pen=pg.mkPen("#777777", width=1.5), brush=(60, 58, 56, 255))
                self.greys.append(grey)
            label = pg.TextItem(anchor=(0.5, 1), color="w")
            label.setHtml(f'<div style="text-align: center; color: {colour}; font-size: {LABEL}px;">{lines}</div>')
            label.setTextWidth(LABEL * 11)  # a fixed width, so the lines can be centred in it
            label.setPos(float(centre) + LNB_MHZ, float(top))
            self.plot.addItem(label)
            self.labels.append(label)

        playing = [t.station[0] for t in (self.tiles if self.automatic else [self.single]) if t.station and t.decoding()]
        lines = {False: [], True: []}
        for centre, low, high, _, _ in self.signals:
            on = any(abs(float(centre) + LNB_MHZ - mhz_) < 0.15 for mhz_ in playing)
            lines[on] += [float(low) + LNB_MHZ, float(high) + LNB_MHZ]
        for bar, ends in ((self.bars, lines[False]), (self.green, lines[True])):
            bar.setData(ends, [self.floor + 0.35] * len(ends))

        if self.automatic:
            self.update_mosaic()
        shown = self.hovered if self.automatic else self.single
        hit = self.station_at(shown.station[0]) if shown and shown.station else None
        if hit:
            part = (mhz > hit[1] - 0.1) & (mhz < hit[2] + 0.1)
            self.marker.setFillLevel(self.floor)
            self.marker.setData(mhz[part] + LNB_MHZ, np.maximum(db[part], strip))
        self.marker.setVisible(bool(hit))
        for screen in (self.tiles if self.automatic else [self.single]):
            station = self.names.find(*screen.station) if screen.station else None
            screen.show_status(station["name"] if station else "")

    def complain(self, text):
        self.info.setText(text)
        self.info.show()

    def station_at(self, downlink):
        for centre, low, high, rate, _ in self.signals:
            if low + LNB_MHZ - 0.05 <= downlink <= high + LNB_MHZ + 0.05:
                return centre, low, high, rate
        return None

    def clicked(self, event):
        """Right button: ignore the station, or take it back. Left button (manual mode): watch it."""
        downlink = self.plot.plotItem.vb.mapSceneToView(event.scenePos()).x()
        hit = self.station_at(downlink)
        if not hit:
            return
        centre, low, high, rate = hit
        if event.button() == Qt.MouseButton.RightButton:
            self.ignore(float(centre) + LNB_MHZ, rate)
            return
        if self.automatic:
            return
        playing = self.single.station
        if not (playing and low + LNB_MHZ - 0.05 <= playing[0] <= high + LNB_MHZ + 0.05):
            self.watch(float(centre) + LNB_MHZ, rate)

    def closeEvent(self, event):
        self.timer.stop()
        self.cpu_timer.stop()
        self.ears.stop()
        self.set_mode(False)
        self.single.close_player()
        self.receiver.close()
        super().closeEvent(event)


def banner(width=460):
    """The logo with the name, for the start window and the help."""
    label = QLabel()
    label.setPixmap(QPixmap(str(HERE / "assets" / "banner.png")).scaledToWidth(
        width, Qt.TransformationMode.SmoothTransformation))
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setStyleSheet("padding: 0px;")
    return label


class StartCard(QDialog):
    """The one small window of the start: the logo, and below it what is going on."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"TezukaTV - ver. {VERSION} - by HB9IIU")
        self.setStyleSheet("QDialog { background: #171513; } QLabel { color: #dddddd; font-size: 20px; padding: 24px; }")
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addWidget(banner())
        layout.addWidget(self.label)
        self.setMinimumWidth(480)


def while_showing(text, job):
    """Run job() in the background while the start window says what is going on. Closing the window quits.

    The window stays up afterwards, for the next step: close_start_card() takes it away.
    """
    if while_showing.card is None:
        while_showing.card = StartCard()
    card, label = while_showing.card, while_showing.card.label
    label.setText(text)
    card.show()
    outcome = {}

    def work():
        try:
            outcome["result"] = job()
        except Exception as error:
            outcome["error"] = error

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    start = time.monotonic()
    while worker.is_alive():
        if not card.isVisible():
            sys.exit()
        lit = 1 + int((time.monotonic() - start) / 0.4) % 3
        label.setText(f'{text} {"." * lit}<span style="color: #171513">{"." * (3 - lit)}</span>')
        QApplication.processEvents()
        time.sleep(0.05)
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


class Settings(QDialog):
    """The LNB's frequency: typed in, or measured with the beacon, whose true frequency is known."""
    CHANNEL = 12       # a channel of its own for the measurement
    PATIENCE = 12      # seconds to wait for the beacon

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("TezukaTV - settings")
        self.setStyleSheet("QDialog { background: #171513; } QLabel { color: #dddddd; font-size: 19px; }"
                           "QLineEdit { font-size: 19px; padding: 4px; }"
                           "QPushButton { font-size: 18px; padding: 6px 18px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(QLabel("LNB oscillator frequency (MHz):"))
        self.value = QLineEdit(f"{LNB_MHZ:.4f}")
        layout.addWidget(self.value)
        self.measure_button = QPushButton("Measure with the beacon")
        self.measure_button.clicked.connect(self.measure)
        layout.addWidget(self.measure_button)
        self.result = QLabel("Usual value: 9750. Each LNB is a little off.")
        self.result.setWordWrap(True)
        layout.addWidget(self.result)
        row = QHBoxLayout()
        row.addStretch()
        for words, action in (("Save and restart", self.save), ("Cancel", self.reject)):
            button = QPushButton(words)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            row.addWidget(button)
        layout.addLayout(row)
        self.setMinimumWidth(460)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.listen)
        self.finished.connect(self.stop)

    def measure(self):
        near = [float(x[0]) + LNB_MHZ for x in self.main.signals
                if x[3] >= 1000 and abs(float(x[0]) + LNB_MHZ - BEACON[0]) < 1.0]
        if not near:
            self.result.setText("The beacon is not in the spectrum. If the LNB is far off, "
                                "type a rough value first, save, and measure again.")
            return
        self.guess = min(near, key=lambda mhz: abs(mhz - BEACON[0]))
        self.offsets, self.start = [], time.monotonic()
        self.main.receiver.watch(self.CHANNEL, self.guess * 1e6, BEACON[1] * 1000)
        self.measure_button.setEnabled(False)
        self.result.setText("Listening to the beacon...")
        self.timer.start(300)

    def listen(self):
        status = self.main.receiver.channel(self.CHANNEL)
        if status.state == 2:
            self.offsets.append(status.carrier_offset_hz)
        late = time.monotonic() - self.start > self.PATIENCE
        if len(self.offsets) < 8 and not late:
            return
        self.stop()
        if not self.offsets:
            self.result.setText("The beacon did not lock. Try again in a moment.")
            return
        where = self.guess + float(np.median(self.offsets)) / 1e6   # where the beacon appears to be
        new = LNB_MHZ - (where - BEACON[0])
        self.value.setText(f"{new:.4f}")
        self.result.setText(f"The beacon appears {(where - BEACON[0]) * 1000:+.1f} kHz off. "
                            "Press \"Save and restart\" to use the new value.")

    def stop(self):
        self.timer.stop()
        self.measure_button.setEnabled(True)
        self.main.receiver.stop_watching(self.CHANNEL)

    def save(self):
        try:
            value = float(self.value.text().replace(",", "."))
        except ValueError:
            value = 0
        if not 8000 <= value <= 10400:
            self.result.setText("Please give a frequency between 8000 and 10400 MHz.")
            return
        SETTINGS.write_text(json.dumps({"lnb_mhz": round(value, 4)}), encoding="utf-8")
        self.stop()
        self.main.restart()


def only_copy():
    """False if TezukaTV is running already: two copies would fight over the board's data.

    Windows keeps the named lock until the program that made it ends, however it ends.
    """
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    only_copy.lock = kernel.CreateMutexW(None, False, "HB9IIU.TezukaTV.running")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


while_showing.card = None


def close_start_card():
    if while_showing.card:
        while_showing.card.hide()


class NoBoard(QDialog):
    """Shown when there is no board to talk to: search again, type its address, or give up."""

    def __init__(self, problem):
        super().__init__()
        self.host = None
        self.setWindowTitle(f"TezukaTV - ver. {VERSION} - by HB9IIU")
        self.setStyleSheet("QDialog { background: #171513; }"
                           "QLabel { color: #dddddd; font-size: 19px; }"
                           "QLineEdit { font-size: 19px; padding: 4px; }"
                           "QPushButton { font-size: 18px; padding: 6px 18px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(banner())
        self.message = QLabel(problem)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addWidget(QLabel("Check that the board is switched on and connected to the network.\n\n"
                                "Its address, if you know it:"))
        self.address = QLineEdit(find_pluto.saved() or "")
        self.address.setPlaceholderText("leave empty to search the network")
        layout.addWidget(self.address)
        row = QHBoxLayout()
        row.addStretch()
        again = QPushButton("Try again")
        again.setDefault(True)
        again.clicked.connect(self.try_again)
        quit_ = QPushButton("Quit")
        quit_.clicked.connect(self.reject)
        row.addWidget(again)
        row.addWidget(quit_)
        layout.addLayout(row)
        self.setMinimumWidth(480)

    def try_again(self):
        typed = self.address.text().strip()

        def look():
            if typed and find_pluto.has_tezuka(typed, 2):
                return find_pluto.remember(typed)
            return find_pluto.find()

        self.hide()
        host = while_showing("Looking for a board with Tezuka firmware", look)
        close_start_card()
        if host:
            self.host = host
            self.accept()
        else:
            self.message.setText("Still no board with Tezuka found.")
            self.show()


if __name__ == "__main__":
    # without this Windows shows Python's icon on the taskbar
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HB9IIU.TezukaTV")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(HERE / "assets" / "tezukatv.ico")))
    app.setQuitOnLastWindowClosed(False)  # the small windows come and go before the main one is there
    if not only_copy():
        QMessageBox.information(None, "TezukaTV", "TezukaTV is already running.\n\nLook for it on the taskbar.")
        sys.exit()
    HOST = while_showing("Looking for a board with Tezuka firmware", find_pluto.find)
    problem = "No board with Tezuka found on the network."
    receiver = None
    while receiver is None:
        if HOST:
            try:
                receiver = while_showing(f"Connecting to {HOST}", lambda: open_receiver("--no-tune" not in sys.argv))
                break
            except Exception as error:
                problem = f"The board at {HOST} could not be opened: {error}"
        close_start_card()
        box = NoBoard(problem)
        if not box.exec():
            sys.exit()
        HOST = box.host
    app.setQuitOnLastWindowClosed(True)
    window = Window(Board(), receiver)
    window.show()
    close_start_card()  # only now: no moment without a window
    sys.exit(app.exec())
