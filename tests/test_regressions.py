# SPDX-License-Identifier: GPL-3.0-or-later
"""Bugs fixed in 1.1.0."""

import json
from pathlib import Path

import pytest
from magic_trackpad.backends.hyprland import apply_hyprland, names_from_lua
from magic_trackpad.detect import scan_devices
from magic_trackpad.diagnostics import collect_checks
from magic_trackpad.fixes import QUIRKS_TEXT
from magic_trackpad.model import TouchpadSettings
from magic_trackpad.paths import SystemPaths
from magic_trackpad.root_helper import main as root_main
from magic_trackpad.util import CmdResult

SHIPPED = """[Apple Magic Trackpad v2 USB-C (2024)]
MatchBus=usb
MatchVendor=0x05AC
MatchProduct=0x0324
AttrPressureRange=3:0
"""


def _hyprctl(names):
    def run(argv, timeout=8):
        if argv[1] == "version":
            return CmdResult(argv, 0, "Hyprland 0.57.2", "")
        if argv[1] == "devices":
            return CmdResult(argv, 0, json.dumps({"mice": [{"name": n} for n in names]}), "")
        return CmdResult(argv, 0, "ok", "")

    return run


def test_applying_while_disconnected_keeps_hyprland_devices(tmp_path: Path):
    usb, bluetooth = "apple-inc.-magic-trackpad", "magic-trackpad"
    lua = tmp_path / "magic_trackpad.lua"
    apply_hyprland(TouchpadSettings(), tmp_path, _hyprctl([usb]))
    result = apply_hyprland(TouchpadSettings(pointer_speed=0.5), tmp_path, _hyprctl([]))
    assert not result.ok
    assert names_from_lua(lua.read_text()) == [usb]
    assert "sensitivity = 0.500" in lua.read_text()
    apply_hyprland(TouchpadSettings(), tmp_path, _hyprctl([bluetooth]))
    assert names_from_lua(lua.read_text()) == [bluetooth, usb]


@pytest.fixture
def system(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MAGIC_TRACKPAD_ALLOW_FAKE_ROOT", "1")
    return SystemPaths().under(tmp_path), lambda *args: root_main(["--root", str(tmp_path), *args])


def test_fixes_keep_and_restore_files_the_user_wrote(system):
    paths, run = system
    originals = {
        paths.quirks: "[My mouse]\nMatchVendor=0x1234\nModelBouncingKeys=1\n",
        paths.modprobe: "options hid_magicmouse scroll_speed=10\n",
        paths.udev_rules: "# my rule\n",
    }
    for path, text in originals.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert run("install", "all") == 0
    assert run("install", "all") == 0
    merged = paths.quirks.read_text()
    assert merged.count("[My mouse]") == 1 and merged.count(QUIRKS_TEXT) == 1
    assert merged.index(QUIRKS_TEXT) < merged.index("[My mouse]")
    assert run("undo", "all") == 0
    for path, text in originals.items():
        assert path.read_text() == text


def test_undo_removes_the_quirks_file_from_version_1_0(system):
    paths, run = system
    paths.quirks.parent.mkdir(parents=True)
    paths.quirks.write_text(QUIRKS_TEXT)
    assert run("undo", "quirks") == 0
    assert not paths.quirks.exists()


def _fake_usb_pad(root: Path, bound: bool) -> SystemPaths:
    """sysfs as the kernel lays it out, with class/input entries as symlinks."""
    paths = SystemPaths().under(root)
    interface = paths.sysfs / "devices/usb1/1-1/1-1:1.0"
    hid = interface / "0003:05AC:0324.0001"
    node = hid / "input/input5"
    (node / "event5").mkdir(parents=True)
    (node / "id").mkdir()
    (node / "name").write_text("Apple Inc. Magic Trackpad\n")
    for key, value in {"vendor": "05ac", "product": "0324", "bustype": "0003"}.items():
        (node / "id" / key).write_text(value + "\n")
    (hid / "uevent").write_text("HID_ID=0003:000005AC:00000324\n")
    (interface / "driver").symlink_to("/sys/bus/usb/drivers/usbhid")
    if bound:
        (hid / "driver").symlink_to("/sys/bus/hid/drivers/magicmouse")
    (node / "event5/device").symlink_to(node)
    (paths.sysfs / "class/input").mkdir(parents=True)
    (paths.sysfs / "class/input/event5").symlink_to(node / "event5")
    return paths


def _checks(paths: SystemPaths) -> dict[str, str]:
    checks = collect_checks(
        env={},
        paths=paths,
        include_x11=False,
        runner=lambda argv, timeout=8: CmdResult(argv, 1, "", ""),
        release="7.3.0",
    )
    return {check.name.split()[0]: check.status for check in checks}


@pytest.mark.parametrize(
    ("bound", "driver", "status"), [(True, "magicmouse", "pass"), (False, "", "fail")]
)
def test_driver_is_found_through_the_sysfs_symlink(tmp_path, bound, driver, status):
    paths = _fake_usb_pad(tmp_path, bound)
    assert scan_devices(paths.sysfs)[0].driver == driver
    assert _checks(paths)["Driver"] == status


def test_quirks_shipped_by_libinput_are_accepted(tmp_path):
    paths = _fake_usb_pad(tmp_path, True)
    assert _checks(paths)["libinput"] == "info"
    paths.system_quirks_dir.mkdir(parents=True)
    shipped = paths.system_quirks_dir / "50-system-apple.quirks"
    shipped.write_text(SHIPPED.replace("AttrPressureRange=3:0\n", ""))
    assert _checks(paths)["libinput"] == "fail"
    shipped.write_text(SHIPPED)
    assert _checks(paths)["libinput"] == "pass"
