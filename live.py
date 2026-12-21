"""The receiver, all with files from this folder:

    board --raw samples--> otsdr/ot_sdr.dll --video stream (TS)--> mpv

ot_sdr.dll is DH1RK's wrapper around the OnAir core. Its functions are described in
vendor/ot-sdr-core/ot/ot_sdr.h; the structures below are copied from that file.
"""
import ctypes as c
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
IIO_ATTR = HERE / "tools" / "iio" / "iio_attr.exe"
QUIET = subprocess.CREATE_NO_WINDOW
API_VERSION = 9


class Config(c.Structure):
    _fields_ = [("sample_rate", c.c_double), ("center_freq", c.c_double), ("lnb_lo", c.c_double),
                ("gain_db", c.c_double), ("sample_bits", c.c_int32), ("use_gpu", c.c_int32),
                ("uri", c.c_char * 128), ("radio", c.c_char * 16)]


class ChannelStatus(c.Structure):
    _fields_ = (
        [(n, c.c_double) for n in "freq symbol_rate carrier_offset_hz measured_symbol_rate bitrate".split()]
        + [(n, c.c_uint64) for n in "ts_packets ts_cc_errors lost_samples ts_dropped_bytes".split()]
        + [("active", c.c_int32), ("state", c.c_int32), ("standard", c.c_int32),
           ("mer_db", c.c_float), ("carrier_snr_db", c.c_float),
           ("modulation", c.c_char * 16), ("code_rate", c.c_char * 16),
           ("service", c.c_char * 64), ("provider", c.c_char * 64)]
        + [(n, c.c_float) for n in "pre_fec_ber level_dbfs ldpc_iter_avg lock_seconds".split()]
        + [(n, c.c_uint64) for n in
           "blocks_ok blocks_bad bch_ok bch_bad rs_corrected rs_failed ts_packets_bad".split()]
        + [("signal_note", c.c_char * 200), ("frame_size", c.c_int32), ("pilots", c.c_int32),
           ("roll_off", c.c_float)]
        + [(n, c.c_int32) for n in "roll_off_source inverted vcm isi on_gpu".split()])


class RadioStatus(c.Structure):
    _fields_ = [("sample_rate", c.c_double), ("samples", c.c_uint64), ("lost_samples", c.c_uint64),
                ("sample_bits", c.c_int32), ("receiving", c.c_int32), ("note", c.c_char * 256),
                ("peak_dbfs", c.c_float), ("gain_db", c.c_float), ("gain_min_db", c.c_float),
                ("gain_max_db", c.c_float), ("clipped_samples", c.c_uint64), ("device", c.c_char * 160),
                ("detail", c.c_char * 64)]


def load():
    folder = HERE / "otsdr"
    # without this OnAir would take libiio from another program (PothosSDR) if one is installed
    os.environ["ONAIR_CODEC_DIR"] = str(folder)
    os.add_dll_directory(str(folder))
    dll = c.CDLL(str(folder / "ot_sdr.dll"))
    if dll.ots_api_version() != API_VERSION:
        raise RuntimeError(f"ot_sdr.dll has version {dll.ots_api_version()}, expected {API_VERSION}")
    handle, number = c.c_void_p, c.c_int
    dll.ots_create.restype = handle
    dll.ots_create.argtypes = [c.POINTER(Config), c.c_char_p, number]
    dll.ots_destroy.argtypes = [handle]
    dll.ots_destroy.restype = None
    dll.ots_set_channel.argtypes = [handle, number, c.c_double, c.c_double]
    dll.ots_read_ts.argtypes = [handle, number, c.c_char_p, number, number]
    dll.ots_get_channel_status.argtypes = [handle, number, c.POINTER(ChannelStatus)]
    dll.ots_get_radio_status.argtypes = [handle, c.POINTER(RadioStatus)]
    return dll


def prepare_board(host):
    """Stop the receiver on the board: it would fight for the radio."""
    import paho.mqtt.client as mqtt
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.connect(host, 1883, 10)
        client.loop_start()
        client.publish("cmd/zynqrx/process", "stop", qos=1).wait_for_publish(5)
        client.loop_stop()
        client.disconnect()
    except Exception as problem:
        print("could not stop the receiver on the board:", problem)


def filter_off(host):
    """The board's narrow filter would give the spectrum sloped edges."""
    subprocess.run([str(IIO_ATTR), "-u", f"ip:{host}", "-c", "ad9361-phy", "voltage0", "filter_fir_en", "0"],
                   capture_output=True, timeout=15, creationflags=QUIET)


def board_info(host):
    """What the board says about itself: model, firmware, ..."""
    try:
        text = subprocess.run([str(IIO_ATTR), "-u", f"ip:{host}", "-C"], capture_output=True, text=True,
                              timeout=8, creationflags=QUIET).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    pairs = (line.split(":", 1) for line in text.splitlines() if ":" in line)
    return {name.strip(): value.strip() for name, value in pairs}


class Receiver:
    """One wide capture of the board. Each channel (0, 1, ...) shows one station of it."""

    def __init__(self, host, sample_rate, centre_hz, lnb_hz):
        """centre_hz is the satellite (downlink) frequency in the middle of the capture."""
        self.dll = load()
        config = Config(sample_rate=sample_rate, center_freq=centre_hz, lnb_lo=lnb_hz,
                        gain_db=-1, sample_bits=16, use_gpu=0,  # gain below 0: automatic
                        uri=f"ip:{host}".encode(), radio=b"pluto")
        error = c.create_string_buffer(400)
        self.handle = self.dll.ots_create(c.byref(config), error, len(error))
        if not self.handle:
            raise RuntimeError(error.value.decode(errors="replace"))
        self.watching = set()  # the channels that are showing a station

    def watch(self, channel, freq_hz, symbol_rate):
        self.stop_watching(channel)
        result = self.dll.ots_set_channel(self.handle, channel, freq_hz, symbol_rate)
        if result != 0:
            raise RuntimeError({-2: "the station is outside the capture",
                                -3: "the receiver cannot work at this rate"}.get(result, f"error {result}"))
        self.watching.add(channel)

    def read(self, channel, buffer):
        """The next piece of video, b"" if none came within a tenth of a second."""
        count = self.dll.ots_read_ts(self.handle, channel, buffer, len(buffer), 100)
        return buffer.raw[:count] if count > 0 else b""

    def channel(self, channel):
        status = ChannelStatus()
        self.dll.ots_get_channel_status(self.handle, channel, c.byref(status))
        return status

    def radio_status(self):
        status = RadioStatus()
        self.dll.ots_get_radio_status(self.handle, c.byref(status))
        return status

    def status(self, channel):
        s = self.channel(channel)
        if s.state < 2:
            return "searching for the signal..." if s.state == 0 else "signal found, locking..."
        name = s.service.decode(errors="replace")
        return (f"{name}  {s.modulation.decode()} {s.code_rate.decode()}, MER {s.mer_db:.1f} dB, "
                f"{s.blocks_bad} bad frames")

    def stop_watching(self, channel):
        if channel in self.watching:
            self.watching.discard(channel)
            self.dll.ots_set_channel(self.handle, channel, 0, 0)

    def close(self):
        if self.handle:
            for channel in list(self.watching):
                self.stop_watching(channel)
            self.dll.ots_destroy(self.handle)
            self.handle = None
