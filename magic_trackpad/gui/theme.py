# SPDX-License-Identifier: GPL-3.0-or-later
"""The whole palette is derived from one colour the user picks."""

from __future__ import annotations

import colorsys
from dataclasses import dataclass

from magic_trackpad.model import DEFAULT_ACCENT, normalize_accent

PRESETS = (
    ("Purple", DEFAULT_ACCENT),
    ("Blue", "#3b82f6"),
    ("Teal", "#14b8a6"),
    ("Green", "#22c55e"),
    ("Yellow", "#eab308"),
    ("Orange", "#f97316"),
    ("Red", "#ef4444"),
    ("Pink", "#ec4899"),
    ("Graphite", "#94a3b8"),
)

OK = "#6ee7a0"
WARN = "#f5c26b"
BAD = "#ff9b9b"


def _rgb(value: str) -> tuple[float, float, float]:
    return tuple(int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def _hex(hue: float, light: float, saturation: float) -> str:
    red, green, blue = colorsys.hls_to_rgb(hue, light, saturation)
    return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"


def luminance(value: str) -> float:
    parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in _rgb(value)]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@dataclass(frozen=True)
class Palette:
    accent: str
    on_accent: str  # text on a filled accent button
    bright: str  # the accent, lightened until it is readable on a card
    soft: str
    window: str
    sidebar: str
    card: str
    raised: str
    border: str
    text: str
    muted: str


def build_palette(accent: str) -> Palette:
    accent = normalize_accent(accent)
    hue, light, saturation = colorsys.rgb_to_hls(*_rgb(accent))
    tint = min(saturation, 0.16)
    card = _hex(hue, 0.125, tint)
    bright = accent
    while contrast(bright, card) < 4.5 and light < 0.98:
        light += 0.02
        bright = _hex(hue, light, saturation)
    dark, white = "#111014", "#ffffff"
    return Palette(
        accent=accent,
        on_accent=white if contrast(white, accent) >= 3.6 else dark,
        bright=bright,
        soft=_hex(hue, 0.21, min(saturation, 0.4)),
        window=_hex(hue, 0.08, tint),
        sidebar=_hex(hue, 0.1, tint),
        card=card,
        raised=_hex(hue, 0.18, tint),
        border=_hex(hue, 0.225, tint),
        text=_hex(hue, 0.95, tint),
        muted=_hex(hue, 0.7, min(tint, 0.1)),
    )


_current = build_palette(DEFAULT_ACCENT)


def current() -> Palette:
    """The palette painted widgets and icons read."""
    return _current


def set_accent(accent: str) -> Palette:
    global _current
    _current = build_palette(accent)
    return _current


def stylesheet(p: Palette) -> str:
    return f"""
QWidget {{ color: {p.text}; font-size: 14px; }}
QMainWindow, QDialog, QMessageBox, QWidget#Page {{ background: {p.window}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {p.raised}; color: {p.text}; border: 1px solid {p.border}; padding: 4px; }}
QScrollArea {{ background: transparent; border: none; }}
QFrame#Sidebar {{ background: {p.sidebar}; border: none; border-right: 1px solid {p.border}; }}
QFrame#Footer {{ background: {p.sidebar}; border: none; border-top: 1px solid {p.border}; }}
QFrame#Card {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 14px; }}
QFrame#Line {{ background: {p.border}; border: none; }}
QLabel#Brand {{ font-size: 16px; font-weight: 700; }}
QLabel#Title {{ font-size: 26px; font-weight: 700; }}
QLabel#Section {{ font-size: 13px; font-weight: 600; color: {p.muted}; }}
QLabel#DeviceName {{ font-size: 20px; font-weight: 600; }}
QLabel#RowTitle {{ font-weight: 600; }}
QLabel#Muted, QLabel#Hint {{ color: {p.muted}; }}
QLabel#Hint {{ font-size: 13px; }}
QLabel#Value {{ color: {p.bright}; font-weight: 600; }}
QLabel[tone] {{
    background: {p.raised}; color: {p.muted}; border-radius: 9px;
    padding: 3px 10px; font-size: 12px; font-weight: 600;
}}
QLabel[tone="ok"] {{ background: #17352a; color: {OK}; }}
QLabel[tone="warn"] {{ background: #3a2d14; color: {WARN}; }}
QLabel[tone="bad"] {{ background: #41201f; color: {BAD}; }}
QLabel#BannerOk {{ color: {OK}; }}
QLabel#BannerBad {{ color: {BAD}; }}
QPushButton {{
    background: {p.raised}; border: 1px solid {p.border}; border-radius: 9px;
    padding: 8px 16px; font-weight: 600;
}}
QPushButton:hover {{ background: {p.soft}; }}
QPushButton:focus {{ border-color: {p.bright}; }}
QPushButton:disabled {{ color: {p.muted}; background: {p.card}; }}
QPushButton#Primary {{ background: {p.accent}; border-color: {p.accent}; color: {p.on_accent}; }}
QPushButton#Primary:hover, QPushButton#Primary:focus {{ border-color: {p.text}; }}
QPushButton#Primary:disabled {{ background: {p.raised}; border-color: {p.border}; color: {p.muted}; }}
QPushButton#Nav {{
    text-align: left; background: transparent; border: 1px solid transparent;
    padding: 9px 12px; color: {p.muted};
}}
QPushButton#Nav:hover {{ background: {p.card}; color: {p.text}; }}
QPushButton#Nav:checked {{ background: {p.soft}; color: {p.text}; }}
QPushButton#Nav:focus {{ border-color: {p.bright}; }}
QPushButton#Link {{
    background: transparent; border: none; padding: 2px 0; color: {p.bright}; font-size: 13px;
}}
QPushButton#Link:hover, QPushButton#Link:focus {{ text-decoration: underline; }}
QFrame#Segmented {{ background: {p.window}; border: 1px solid {p.border}; border-radius: 10px; }}
QPushButton#Segment {{
    background: transparent; border: 1px solid transparent; border-radius: 7px;
    padding: 5px 12px; color: {p.muted}; font-size: 13px;
}}
QPushButton#Segment:hover {{ color: {p.text}; }}
QPushButton#Segment:checked {{ background: {p.accent}; color: {p.on_accent}; }}
QPushButton#Segment:focus {{ border-color: {p.text}; }}
QLineEdit, QSpinBox, QPlainTextEdit, QListWidget {{
    background: {p.window}; border: 1px solid {p.border}; border-radius: 9px; padding: 6px 8px;
    selection-background-color: {p.accent}; selection-color: {p.on_accent};
}}
QLineEdit:focus, QListWidget:focus, QPlainTextEdit:focus {{ border-color: {p.bright}; }}
QListWidget::item {{ padding: 9px 8px; border-radius: 7px; }}
QListWidget::item:hover {{ background: {p.raised}; }}
QListWidget::item:selected {{ background: {p.soft}; color: {p.text}; }}
QSlider {{ min-height: 24px; background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {p.border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p.bright}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {p.text}; border: 3px solid {p.bright}; width: 12px; margin: -7px 0; border-radius: 9px;
}}
QSlider::handle:horizontal:focus {{ background: {p.bright}; border-color: {p.text}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QMenu {{ background: {p.card}; border: 1px solid {p.border}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p.soft}; }}
QMenu::item:disabled {{ color: {p.muted}; }}
QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px 8px; }}
"""


def apply_theme(app, accent: str) -> Palette:
    from PySide6.QtGui import QColor, QPalette

    p = set_accent(accent)
    role = QPalette.ColorRole
    colors = QPalette()
    for target, value in (
        (role.Window, p.window),
        (role.Base, p.window),
        (role.AlternateBase, p.card),
        (role.Button, p.raised),
        (role.WindowText, p.text),
        (role.Text, p.text),
        (role.ButtonText, p.text),
        (role.PlaceholderText, p.muted),
        (role.Highlight, p.accent),
        (role.HighlightedText, p.on_accent),
    ):
        colors.setColor(target, QColor(value))
    app.setPalette(colors)
    app.setStyleSheet(stylesheet(p))
    return p
