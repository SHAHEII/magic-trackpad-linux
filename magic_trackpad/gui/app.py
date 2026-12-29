# SPDX-License-Identifier: GPL-3.0-or-later
"""QApplication bootstrap and a single-instance socket."""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from magic_trackpad.gui.theme import apply_theme
from magic_trackpad.gui.window import MainWindow
from magic_trackpad.ids import APP_ID, APP_NAME
from magic_trackpad.store import SettingsStore

SERVER_NAME = APP_ID


def _another_instance_is_running() -> bool:
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(200):
        return False
    socket.write(b"show\n")
    socket.flush()
    socket.waitForBytesWritten(200)
    return True


def claim_instance(app: QApplication, on_show) -> bool:
    server = QLocalServer(app)
    if not server.listen(SERVER_NAME):
        QLocalServer.removeServer(SERVER_NAME)
        if not server.listen(SERVER_NAME):
            return True
    server.newConnection.connect(lambda: _accept(server, on_show))
    app._magic_trackpad_server = server  # type: ignore[attr-defined]
    return True


def _accept(server: QLocalServer, on_show) -> None:
    conn = server.nextPendingConnection()
    if conn is None:
        return
    conn.waitForReadyRead(200)
    on_show()
    conn.disconnectFromServer()


def run_gui(start_hidden: bool = False, quit_after_start: bool = False) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("magic-trackpad")
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationDomain("io.github.shaheii")
    app.setDesktopFileName(APP_ID)
    app.setStyle("Fusion")
    store = SettingsStore()
    apply_theme(app, store.settings.accent_color)

    if not quit_after_start and _another_instance_is_running():
        return 0
    window = MainWindow(store=store, quit_after_start=quit_after_start)

    def show_window() -> None:
        window.show()
        window.raise_()
        window.activateWindow()

    if not quit_after_start:
        claim_instance(app, show_window)
    if not start_hidden:
        window.show()
    if quit_after_start:
        QTimer.singleShot(0, app.quit)
    return int(app.exec())
