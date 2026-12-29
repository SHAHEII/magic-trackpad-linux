# SPDX-License-Identifier: GPL-3.0-or-later
import os
import subprocess
import sys

from magic_trackpad.backends.result import ApplyResult
from magic_trackpad.gui import theme
from magic_trackpad.gui.icons import battery_icon
from magic_trackpad.gui.window import MainWindow
from magic_trackpad.inventory import BlueZView
from magic_trackpad.store import SettingsStore
from magic_trackpad.util import CmdResult


def _quiet_run(argv, timeout=8):
    if argv and argv[0] == "xinput":
        raise AssertionError("xinput ran without an explicit apply or diagnose")
    return CmdResult(list(argv), 1, "", "not available")


def test_opening_window_does_not_query_x(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr("magic_trackpad.bluez.run_cmd", _quiet_run)
    window = MainWindow(
        store=SettingsStore(tmp_path / "settings.json"),
        scanner=lambda: [],
        quit_after_start=True,
    )
    qapp.processEvents()
    window.show()
    qapp.processEvents()
    assert window.report_text == ""
    window.close()


def test_apply_reports_failure(qapp, monkeypatch, tmp_path):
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


def _window(monkeypatch, tmp_path, **kwargs):
    monkeypatch.setattr("magic_trackpad.bluez.run_cmd", _quiet_run)
    store = SettingsStore(tmp_path / "settings.json")
    return MainWindow(store=store, scanner=lambda: [], quit_after_start=True, **kwargs)


def test_any_colour_gives_readable_text():
    colors = [color for _name, color in theme.PRESETS]
    for color in [*colors, "#000000", "#ffffff", "#0000ff", "#ffff00", "#010203"]:
        p = theme.build_palette(color)
        assert p.accent == color
        assert theme.contrast(p.on_accent, p.accent) >= 3.6
        assert theme.contrast(p.bright, p.card) >= 4.5
        assert theme.contrast(p.text, p.card) >= 7
        assert theme.contrast(p.muted, p.raised) >= 4.5


def test_colour_choice_is_applied_and_saved(qapp, monkeypatch, tmp_path):
    window = _window(monkeypatch, tmp_path)
    window.set_accent("#14b8a6")
    assert "#14b8a6" in qapp.styleSheet()
    assert SettingsStore(tmp_path / "settings.json").settings.accent_color == "#14b8a6"
    assert [swatch.color for swatch in window.swatches if swatch.isChecked()] == ["#14b8a6"]
    window.accent_edit.setText("123ABC")
    window.accent_edit.editingFinished.emit()
    assert window.store.settings.accent_color == "#123abc"
    window.accent_edit.setText("nonsense")
    window.accent_edit.editingFinished.emit()
    assert window.store.settings.accent_color == window.accent_edit.text() == "#123abc"
    window.close()


def test_reconnect_does_not_apply_unsaved_edits(qapp, monkeypatch, tmp_path):
    applied = []

    def record(settings):
        applied.append(settings)
        return [ApplyResult("test", True)]

    window = _window(monkeypatch, tmp_path, apply_fn=record)
    window.speed.set_value(0.4)
    assert window.banner.text() == "Changes not applied yet."
    window.apply_settings(interactive=False)
    assert applied[-1].pointer_speed == 0
    window.apply_button.click()
    assert applied[-1].pointer_speed == 0.4
    assert window.banner.text() == "Applied."
    window.close()


def test_scan_refresh_keeps_the_selected_device(qapp, monkeypatch, tmp_path):
    window = _window(monkeypatch, tmp_path)
    window._bluez_devices = [
        BlueZView(f"/dev{i}", f"AA:0{i}", name, False, False, False, 0, 0, None)
        for i, name in enumerate(("Headphones", "Magic Trackpad", "Keyboard"))
    ]
    window._fill_bluetooth_list()
    assert window._selected_bluez().name == "Magic Trackpad"
    window.bt_list.setCurrentRow(2)
    chosen = window._selected_bluez().name
    window._fill_bluetooth_list()
    assert window._selected_bluez().name == chosen != "Magic Trackpad"
    window.close()


def test_cli_diagnose_and_launch():
    env = os.environ.copy()
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env.pop("QT_QPA_PLATFORMTHEME", None)  # A GTK theme plugin exits without a display.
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
