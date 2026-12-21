"""Draws the icon and the wordmark from logo.svg:  python assets/make_logo.py"""
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from PyQt6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

HERE = Path(__file__).resolve().parent
app = QApplication([])
logo = QSvgRenderer(str(HERE / "logo.svg"))


def draw(size):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    logo.render(painter)
    painter.end()
    return image


def png_bytes(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


# the Windows icon: one picture for each size
sizes = [16, 24, 32, 48, 64, 128, 256]
pictures = [png_bytes(draw(s)) for s in sizes]
offset = 6 + 16 * len(sizes)
directory = struct.pack("<HHH", 0, 1, len(sizes))
for size, data in zip(sizes, pictures):
    directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
(HERE / "tezukatv.ico").write_bytes(directory + b"".join(pictures))
draw(512).save(str(HERE / "logo.png"))

# the wordmark: icon and name side by side
font = QFont("Segoe UI")
font.setPixelSize(190)
font.setWeight(QFont.Weight.Bold)
metrics = QFontMetrics(font)
first, second = metrics.horizontalAdvance("Tezuka"), metrics.horizontalAdvance("TV")
banner = QImage(40 + 300 + 50 + first + second + 60, 380, QImage.Format.Format_ARGB32)
banner.fill(QColor("#171513"))
painter = QPainter(banner)
painter.setRenderHint(QPainter.RenderHint.Antialiasing)
logo.render(painter, QRectF(40, 40, 300, 300))
painter.setFont(font)
painter.setPen(QColor("#ffffff"))
painter.drawText(390, 215, "Tezuka")
painter.setPen(QColor("#f5a623"))
painter.drawText(390 + first, 215, "TV")
font.setPixelSize(54)
font.setWeight(QFont.Weight.Normal)
painter.setFont(font)
painter.setPen(QColor("#9d958c"))
painter.drawText(398, 300, "QO-100 wideband DATV  ·  by HB9IIU")
painter.end()
banner.save(str(HERE / "banner.png"))
print("RESULT ok")

# the small star next to "Claude" in the credits
logo = QSvgRenderer(str(HERE / "claude.svg"))
draw(64).save(str(HERE / "claude.png"))
