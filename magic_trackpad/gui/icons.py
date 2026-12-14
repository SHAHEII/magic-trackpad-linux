# SPDX-License-Identifier: GPL-3.0-or-later
"""Painted icons so the tray shows a fill level without an SVG plugin."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF


def _pixmap(size: int) -> QPixmap:
    image = QPixmap(size, size)
    image.fill(Qt.GlobalColor.transparent)
    return image


def app_icon(size: int = 64) -> QIcon:
    image = _pixmap(size)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = size / 64
    painter.scale(scale, scale)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#1a1022"))
    painter.drawRoundedRect(2, 2, 60, 60, 14, 14)
    painter.setPen(QPen(QColor("#c084fc"), 3))
    painter.setBrush(QColor("#2a1a38"))
    painter.drawRoundedRect(12, 20, 40, 30, 8, 8)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#a855f7"))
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
    image = _pixmap(size)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = size / 64
    painter.scale(scale, scale)
    border = QColor("#6d6478") if not connected else QColor("#c084fc")
    painter.setPen(QPen(border, 2.4))
    painter.setBrush(Qt.GlobalColor.transparent)
    painter.drawRoundedRect(18, 16, 28, 36, 4, 4)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(border)
    painter.drawRoundedRect(26, 10, 12, 6, 2, 2)
    if connected and percent is not None:
        fill = QColor("#e0a15a") if low else QColor("#a855f7")
        clamped = max(0, min(100, percent))
        inner_h = 30 * clamped / 100
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(21, 49 - inner_h, 22, inner_h), 2, 2)
        painter.setPen(QColor("#f8f2ff"))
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
