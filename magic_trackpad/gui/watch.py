# SPDX-License-Identifier: GPL-3.0-or-later
"""Reconnect watcher: kernel uevents plus BlueZ PropertiesChanged, with a poll."""

from __future__ import annotations

import socket

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal, Slot
from PySide6.QtDBus import QDBusConnection

from magic_trackpad.uevent import uevent_relevant

NETLINK_KOBJECT_UEVENT = 15


class HotplugWatcher(QObject):
    activity = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._sock: socket.socket | None = None
        self._notifier: QSocketNotifier | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(400)
        self._debounce.timeout.connect(self.activity.emit)
        self._poll = QTimer(self)
        self._poll.setInterval(15000)
        self._poll.timeout.connect(self.activity.emit)
        self._start_uevent()
        self._start_bluez()
        self._poll.start()

    def _poke(self) -> None:
        self._debounce.start()

    def _start_uevent(self) -> None:
        try:
            sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_KOBJECT_UEVENT)
            sock.setblocking(False)
            sock.bind((0, 1))
        except OSError:
            return
        self._sock = sock
        self._notifier = QSocketNotifier(sock.fileno(), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._on_uevent)

    def _on_uevent(self, *_args) -> None:
        if self._sock is None:
            return
        try:
            blob = self._sock.recv(65535)
        except OSError:
            return
        if uevent_relevant(blob):
            self._poke()

    def _start_bluez(self) -> None:
        try:
            bus = QDBusConnection.systemBus()
            if not bus.isConnected():
                return
            bus.connect(
                "org.bluez",
                "",
                "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                self._on_bluez,
            )
        except (RuntimeError, TypeError):
            return

    @Slot(str, "QVariantMap", list)
    def _on_bluez(self, interface: str, _changed, _invalidated) -> None:
        if interface in {"org.bluez.Device1", "org.bluez.Battery1"}:
            self._poke()
