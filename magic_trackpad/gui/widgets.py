# SPDX-License-Identifier: GPL-3.0-or-later
"""Small painted controls. They read the palette when painting, so a colour change repaints them."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from magic_trackpad.gui import theme


def label(text: str, role: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(True)
    if role:
        widget.setObjectName(role)
    return widget


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_role(widget: QWidget, role: str) -> None:
    widget.setObjectName(role)
    repolish(widget)


class Pill(QLabel):
    def __init__(self, text: str = "", tone: str = "plain") -> None:
        super().__init__(text)
        self.setProperty("tone", tone)

    def set(self, text: str, tone: str) -> None:
        self.setText(text)
        self.setProperty("tone", tone)
        repolish(self)


class Card(QFrame):
    """A titled group. Rows are separated by a thin line."""

    def __init__(self, title: str = "") -> None:
        super().__init__()
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 14, 18, 14)
        self._layout.setSpacing(12)
        self._rows = 0
        if title:
            self._layout.addWidget(label(title, "Section"))

    def add(self, widget: QWidget) -> QWidget:
        if self._rows:
            line = QFrame()
            line.setObjectName("Line")
            line.setFixedHeight(1)
            self._layout.addWidget(line)
        self._layout.addWidget(widget)
        self._rows += 1
        return widget


def setting_row(title: str, detail: str, control: QWidget) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(18)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(label(title, "RowTitle"))
    if detail:
        text.addWidget(label(detail, "Hint"))
    layout.addLayout(text, 1)
    layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    control.setAccessibleName(title)
    control.setAccessibleDescription(detail)
    return row


class Switch(QCheckBox):
    def __init__(self) -> None:
        super().__init__()
        self._position = 0.0
        self._animation = QPropertyAnimation(self, b"position", self)
        self._animation.setDuration(130)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._slide)

    def _slide(self, on: bool) -> None:
        self._animation.stop()
        if not self.isVisible():
            self.position = float(on)
            return
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(float(on))
        self._animation.start()

    def _get_position(self) -> float:
        return self._position

    def _set_position(self, value: float) -> None:
        self._position = value
        self.update()

    position = Property(float, _get_position, _set_position)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(46, 28)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.sizeHint()

    def hitButton(self, pos) -> bool:  # noqa: N802 - Qt API
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        track = QRectF(2, 3, 42, 22)
        if self.hasFocus():
            painter.setPen(QPen(QColor(p.text), 1.5))
            painter.drawRoundedRect(track.adjusted(-1, -1, 1, 1), 12, 12)
        on = self.isChecked()
        painter.setPen(QPen(QColor(p.bright if on else p.muted), 1))
        painter.setBrush(QColor(p.accent if on else p.raised))
        painter.drawRoundedRect(track, 11, 11)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.on_accent if on else p.muted))
        painter.drawEllipse(QRectF(5 + 20 * self._position, 6, 16, 16))


class Segmented(QFrame):
    changed = Signal()

    def __init__(self, options: list[tuple[str, str]]) -> None:
        super().__init__()
        self.setObjectName("Segmented")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._buttons: dict[str, QPushButton] = {}
        for text, data in options:
            button = QPushButton(text)
            button.setObjectName("Segment")
            button.setCheckable(True)
            self._group.addButton(button)
            self._buttons[data] = button
            layout.addWidget(button)
        next(iter(self._buttons.values())).setChecked(True)
        self._group.buttonToggled.connect(lambda _button, on: self.changed.emit() if on else None)

    def data(self) -> str:
        return next(key for key, button in self._buttons.items() if button.isChecked())

    def set_data(self, data: str) -> None:
        if data in self._buttons:
            self._buttons[data].setChecked(True)


class QuietSlider(QSlider):
    """Lets the page scroll instead of changing a value under the pointer."""

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt API
        event.ignore()


class ValueSlider(QWidget):
    changed = Signal()

    def __init__(self, low: float, high: float, step: float, form: str = "{:.2f}") -> None:
        super().__init__()
        self._step = step
        self._form = form
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.slider = QuietSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(round(low / step), round(high / step))
        self.slider.setFixedWidth(200)
        self.readout = QLabel()
        self.readout.setObjectName("Value")
        self.readout.setFixedWidth(48)
        self.readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.slider)
        layout.addWidget(self.readout)
        self.setFocusProxy(self.slider)
        self.slider.valueChanged.connect(self._moved)
        self._show()

    def setAccessibleName(self, name: str) -> None:  # noqa: N802 - Qt API
        super().setAccessibleName(name)
        self.slider.setAccessibleName(name)

    def _show(self) -> None:
        self.readout.setText(self._form.format(self.value()))

    def _moved(self) -> None:
        self._show()
        self.changed.emit()

    def value(self) -> float:
        return round(self.slider.value() * self._step, 4)

    def set_value(self, value: float) -> None:
        self.slider.setValue(round(value / self._step))


class BatteryRing(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(104, 104)
        self._percent: int | None = None
        self._connected = False
        self._low = False
        self._caption = ""

    def set(self, percent: int | None, connected: bool, low: bool, caption: str) -> None:
        self._percent, self._connected = percent, connected
        self._low, self._caption = low, caption
        self.setAccessibleName(
            f"Battery {percent}%" if percent is not None else f"Battery {caption or 'unknown'}"
        )
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(7, 7, 90, 90)
        pen = QPen(QColor(p.border), 8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(box, 0, 360 * 16)
        known = self._connected and self._percent is not None
        if known:
            pen.setColor(QColor(theme.WARN if self._low else p.bright))
            painter.setPen(pen)
            painter.drawArc(box, 90 * 16, round(-360 * 16 * self._percent / 100))
        font = painter.font()
        font.setPixelSize(24)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(p.text if known else p.muted))
        text = f"{self._percent}%" if known else "–"
        center = Qt.AlignmentFlag.AlignCenter
        if not self._caption:
            painter.drawText(self.rect(), center, text)
            return
        painter.drawText(QRectF(0, 30, 104, 28), center, text)
        font.setPixelSize(11)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(p.muted))
        painter.drawText(QRectF(0, 57, 104, 16), center, self._caption)


class Swatch(QAbstractButton):
    def __init__(self, name: str, color: str) -> None:
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setFixedSize(40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked() or self.hasFocus() or self.underMouse():
            painter.setPen(QPen(QColor(p.text if self.isChecked() else p.muted), 2))
            painter.drawEllipse(QRectF(2, 2, 36, 36))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.color))
        painter.drawEllipse(QRectF(7, 7, 26, 26))
