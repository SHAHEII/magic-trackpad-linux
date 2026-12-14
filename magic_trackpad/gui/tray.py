# SPDX-License-Identifier: GPL-3.0-or-later
"""StatusNotifierItem tray icon via QSystemTrayIcon.

Plasma provides the watcher. On Hyprland the bar has to implement one;
waybar's tray module does. The icon is a battery glyph with a fill level.
"""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from magic_trackpad.gui.icons import battery_icon
from magic_trackpad.inventory import DeviceView, status_line


class TrackpadTray:
    def __init__(self, parent) -> None:
        self.icon = QSystemTrayIcon(parent)
        self.menu = QMenu(parent)
        self.open_action = QAction("Open Magic Trackpad", self.menu)
        self.status_action = QAction("Magic Trackpad — disconnected", self.menu)
        self.status_action.setEnabled(False)
        self.apply_action = QAction("Apply settings", self.menu)
        self.quit_action = QAction("Quit", self.menu)
        self.menu.addAction(self.open_action)
        self.menu.addAction(self.status_action)
        self.menu.addSeparator()
        self.menu.addAction(self.apply_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)
        self.icon.setContextMenu(self.menu)
        self.icon.setIcon(battery_icon(None, connected=False))
        self.icon.setToolTip("Magic Trackpad — disconnected")

    def available(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def show(self) -> None:
        if self.available():
            self.icon.show()

    def update(self, view: DeviceView | None, low_threshold: int) -> None:
        connected = bool(view and view.connected)
        percent = view.battery_percent if view else None
        charging = bool(view and view.charging)
        low = connected and percent is not None and percent <= low_threshold
        self.icon.setIcon(battery_icon(percent, charging=charging, connected=connected, low=low))
        text = status_line(view)
        self.icon.setToolTip(text)
        self.status_action.setText(text)

    def notify_low(self, percent: int) -> None:
        self.icon.showMessage(
            "Magic Trackpad battery low",
            f"{percent}% remaining",
            QSystemTrayIcon.MessageIcon.Warning,
            8000,
        )
