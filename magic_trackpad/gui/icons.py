# SPDX-License-Identifier: GPL-3.0-or-later
"""Painted icons so the tray shows a fill level without an SVG plugin."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

from magic_trackpad.gui import theme


def _pixmap(size: int) -> QPixmap:
    image = QPixmap(size, size)
    image.fill(Qt.GlobalColor.transparent)
    return image


def app_icon(size: int = 64) -> QIcon:
    p = theme.current()
    image = _pixmap(size)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = size / 64
    painter.scale(scale, scale)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(p.sidebar))
    painter.drawRoundedRect(2, 2, 60, 60, 14, 14)
    painter.setPen(QPen(QColor(p.bright), 3))
    painter.setBrush(QColor(p.raised))
    painter.drawRoundedRect(12, 20, 40, 30, 8, 8)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(p.accent))
    painter.drawEllipse(28, 10, 8, 8)
    painter.end()
    return QIcon(image)


def battery_icon(
    percent: int | None,
    *,
    charging: bool = False,
    connected: bool = True,
    low: bool = False,
    size: int = 64,
) -> QIcon:
    p = theme.current()
    image = _pixmap(size)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = size / 64
    painter.scale(scale, scale)
    border = QColor("#6d6478") if not connected else QColor(p.bright)
    painter.setPen(QPen(border, 2.4))
    painter.setBrush(Qt.GlobalColor.transparent)
    painter.drawRoundedRect(18, 16, 28, 36, 4, 4)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(border)
    painter.drawRoundedRect(26, 10, 12, 6, 2, 2)
    if connected and percent is not None:
        fill = QColor("#e0a15a") if low else QColor(p.accent)
        clamped = max(0, min(100, percent))
        inner_h = 30 * clamped / 100
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(21, 49 - inner_h, 22, inner_h), 2, 2)
        painter.setPen(QColor("#ffffff"))
        font = painter.font()
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(0, 46, 64, 16, int(Qt.AlignmentFlag.AlignHCenter), str(clamped))
    elif not connected:
        painter.setPen(QPen(QColor("#8d8498"), 2))
        painter.drawLine(26, 34, 38, 34)
    if charging:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f8f2ff"))
        bolt = QPolygonF(
            [
                QPointF(33, 22),
                QPointF(27, 35),
                QPointF(31, 35),
                QPointF(29, 46),
                QPointF(37, 31),
                QPointF(32, 31),
            ]
        )
        painter.drawPolygon(bolt)
    painter.end()
    icon = QIcon()
    icon.addPixmap(image)
    return icon


def nav_icon(name: str, size: int = 20) -> QIcon:
    """Line icons for the sidebar: muted normally, accent on the open page."""
    p = theme.current()
    icon = QIcon()
    for state, color in ((QIcon.State.Off, p.muted), (QIcon.State.On, p.bright)):
        image = _pixmap(size * 3)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size * 3 / 20, size * 3 / 20)
        pen = QPen(QColor(color), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        _NAV[name](painter)
        painter.end()
        icon.addPixmap(image, QIcon.Mode.Normal, state)
    return icon


def _line(painter: QPainter, *points: tuple[float, float]) -> None:
    painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


def _status(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(2.5, 4, 15, 12), 2.5, 2.5)
    _line(painter, (8, 13), (12, 13))


def _bluetooth(painter: QPainter) -> None:
    _line(painter, (5.5, 6.5), (14, 13.5), (10, 17), (10, 3), (14, 6.5), (5.5, 13.5))


def _touchpad(painter: QPainter) -> None:
    for y, knob in ((5, 13), (10, 7), (15, 11)):
        _line(painter, (3, y), (knob - 2, y))
        _line(painter, (knob + 2, y), (17, y))
        painter.drawEllipse(QPointF(knob, y), 2, 2)


def _fixes(painter: QPainter) -> None:
    _line(painter, (10, 2.5), (16, 5), (16, 10), (13.5, 14.5), (10, 17.5))
    _line(painter, (10, 2.5), (4, 5), (4, 10), (6.5, 14.5), (10, 17.5))
    _line(painter, (7.3, 9.8), (9.3, 11.8), (12.8, 7.8))


def _diagnostics(painter: QPainter) -> None:
    _line(painter, (2, 10), (6, 10), (8.5, 4), (11.5, 16), (14, 10), (18, 10))


def _appearance(painter: QPainter) -> None:
    painter.drawEllipse(QRectF(3, 3, 14, 14))
    painter.setBrush(painter.pen().color())
    painter.drawPie(QRectF(3, 3, 14, 14), 90 * 16, 180 * 16)


_NAV = {
    "Status": _status,
    "Bluetooth": _bluetooth,
    "Touchpad": _touchpad,
    "System fixes": _fixes,
    "Diagnostics": _diagnostics,
    "Appearance": _appearance,
}
