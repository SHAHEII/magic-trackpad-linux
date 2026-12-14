# SPDX-License-Identifier: GPL-3.0-or-later
import os
import subprocess
import sys

from magic_trackpad.backends.result import ApplyResult
from magic_trackpad.gui.icons import battery_icon
from magic_trackpad.gui.window import MainWindow
from magic_trackpad.store import SettingsStore
from magic_trackpad.util import CmdResult


def _quiet_run(argv, timeout=8):
    if argv and argv[0] == "xinput":
        raise AssertionError("xinput ran without an explicit apply or diagnose")
    return CmdResult(list(argv), 1, "", "not available")


def test_opening_window_does_not_query_x(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr("magic_trackpad.gui.window.run_cmd", _quiet_run)
    monkeypatch.setattr("magic_trackpad.bluez.run_cmd", _quiet_run)
    window = MainWindow(
        store=SettingsStore(tmp_path / "settings.json"),
        scanner=lambda: [],
        quit_after_start=True,
    )
    qapp.processEvents()
    window.show()
    qapp.processEvents()
    assert window.report.toPlainText() == ""
    window.close()


def test_apply_reports_failure(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr("magic_trackpad.gui.window.run_cmd", _quiet_run)
    monkeypatch.setattr("magic_trackpad.bluez.run_cmd", _quiet_run)

    def fail(_settings):
        return [ApplyResult("plasma", False, errors=["KWin is not running"])]

    window = MainWindow(
        store=SettingsStore(tmp_path / "settings.json"),
        scanner=lambda: [],
        apply_fn=fail,
        quit_after_start=True,
    )
    window.apply_button.click()
    assert window.last_apply_ok is False
    assert "Could not apply." in window.banner.text()
    assert "Applied." not in window.banner.text()
    window.close()


def test_battery_icon_reflects_state(qapp):
    disconnected = battery_icon(None, connected=False, size=64).pixmap(64, 64).toImage()
    full = battery_icon(100, connected=True, size=64).pixmap(64, 64).toImage()
    low = battery_icon(10, connected=True, low=True, size=64).pixmap(64, 64).toImage()
    assert disconnected.pixel(32, 40) != full.pixel(32, 40)
    assert low.pixel(32, 40) != full.pixel(32, 40)


def test_cli_diagnose_and_launch():
    env = os.environ.copy()
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    diagnose = subprocess.run(
        [sys.executable, "-m", "magic_trackpad", "--diagnose"],
        cwd=Path_repo(),
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )
    assert diagnose.returncode == 0, diagnose.stderr
    assert "Magic Trackpad diagnostics" in diagnose.stdout
    launch = subprocess.run(
        [sys.executable, "-m", "magic_trackpad", "--quit-after-start"],
        cwd=Path_repo(),
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )
    assert launch.returncode == 0, launch.stderr


def Path_repo():
    from pathlib import Path

    return Path(__file__).resolve().parents[1]
