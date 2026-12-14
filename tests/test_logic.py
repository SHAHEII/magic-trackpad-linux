# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path

from magic_trackpad.backends.gnome import planned_values
from magic_trackpad.backends.hyprland import (
    ensure_require,
    eval_script,
    looks_like_hyprlang,
    lua_file,
    names_from_hyprctl,
    parse_hyprland_version,
    version_uses_lua,
)
from magic_trackpad.backends.plasma import bool_commands, live_commands
from magic_trackpad.backends.result import ApplyResult, format_apply_report
from magic_trackpad.backends.x11 import parse_xinput_list, parse_xinput_props, plan_xinput
from magic_trackpad.battery import interpret_capacity, match_battery, scan_batteries
from magic_trackpad.bluez_util import (
    address_from_path,
    capability_for,
    discovery_filter_argv,
    parse_bluez_tree,
    parse_modalias,
)
from magic_trackpad.detect import scan_devices
from magic_trackpad.diagnostics import collect_checks, render_report
from magic_trackpad.fixes import QUIRKS_TEXT, UDEV_TEXT, merge_input_conf, modprobe_text
from magic_trackpad.inventory import BlueZView, build_inventory, status_line
from magic_trackpad.kconfig import group_header, plasma_entries, upsert_groups
from magic_trackpad.kernel import parse_kernel_version, usbc_supported
from magic_trackpad.model import AppSettings, KernelSettings, TouchpadSettings
from magic_trackpad.notify import LowBatteryNotifier
from magic_trackpad.paths import SystemPaths
from magic_trackpad.root_helper import main as root_main
from magic_trackpad.session import desktop_and_display, x11_queries_allowed
from magic_trackpad.uevent import uevent_relevant
from magic_trackpad.util import CmdResult


def test_generations_and_ids(tmp_path: Path):
    event = tmp_path / "class" / "input" / "event5" / "device"
    (event / "id").mkdir(parents=True)
    (event / "name").write_text("Apple Inc. Magic Trackpad\n")
    (event / "id" / "vendor").write_text("004c\n")
    (event / "id" / "product").write_text("0265\n")
    (event / "id" / "version").write_text("0110\n")
    (event / "id" / "bustype").write_text("0005\n")
    (event / "uniq").write_text("aa:bb:cc:dd:ee:ff\n")
    driver = tmp_path / "bus" / "hid" / "drivers" / "magicmouse"
    driver.mkdir(parents=True)
    (event / "driver").symlink_to(driver)
    supply = tmp_path / "class" / "power_supply" / "hid-aa:bb:cc:dd:ee:ff-battery"
    supply.mkdir(parents=True)
    (supply / "capacity").write_text("73\n")
    (supply / "status").write_text("Discharging\n")
    (supply / "scope").write_text("Device\n")

    found = scan_devices(tmp_path)
    assert len(found) == 1
    assert found[0].generation == "mt2-2021"
    assert found[0].transport == "bluetooth"
    assert found[0].driver == "magicmouse"
    battery = match_battery(found[0].uniq, found[0].hid_path, scan_batteries(tmp_path))
    assert battery is not None and battery.percent == 73
    views = build_inventory(found, [], scan_batteries(tmp_path))
    assert status_line(views[0]) == "Magic Trackpad 2 (2021) · 73% · Bluetooth"


def test_usb_c_and_unreliable_zero(tmp_path: Path):
    event = tmp_path / "class" / "input" / "event2" / "device"
    (event / "id").mkdir(parents=True)
    (event / "name").write_text("Apple Inc. Magic Trackpad USB-C\n")
    (event / "id" / "vendor").write_text("05ac\n")
    (event / "id" / "product").write_text("0324\n")
    (event / "id" / "version").write_text("0314\n")
    (event / "id" / "bustype").write_text("0003\n")
    (event / "uniq").write_text("\n")
    found = scan_devices(tmp_path)
    assert found[0].generation == "usbc"
    assert found[0].transport == "usb"
    assert interpret_capacity(0, "Unknown") == (None, True)
    assert interpret_capacity(0, "Discharging") == (0, False)


def test_kernel_usbc_versions():
    assert usbc_supported(parse_kernel_version("6.12.48-amd64"))
    assert usbc_supported(parse_kernel_version("6.12.5-arch1-1"))
    assert not usbc_supported(parse_kernel_version("6.12.4"))
    assert usbc_supported((6, 13, 0))
    assert usbc_supported((7, 0, 3))
    assert usbc_supported((6, 6, 66))
    assert not usbc_supported((6, 6, 65))
    assert usbc_supported((6, 1, 120))
    assert not usbc_supported((6, 11, 0))


def test_settings_roundtrip():
    raw = AppSettings(
        touchpad=TouchpadSettings(pointer_speed=2, scroll_factor=0), low_battery_percent=99
    ).to_dict()
    loaded = AppSettings.from_dict(raw)
    assert loaded.touchpad.pointer_speed == 1
    assert loaded.touchpad.scroll_factor == 0.1
    assert loaded.low_battery_percent == 50


def test_session_prefers_plasma_and_skips_xwayland():
    assert desktop_and_display(
        {"XDG_CURRENT_DESKTOP": "KDE", "XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}
    ) == (
        "plasma",
        "x11",
    )
    assert (
        desktop_and_display(
            {"XDG_CURRENT_DESKTOP": "Hyprland", "WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}
        )[0]
        == "hyprland"
    )
    assert not x11_queries_allowed({"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"})
    assert x11_queries_allowed({"DISPLAY": ":99"})


def test_xinput_plan_does_not_run_x():
    text = "⎜   ↳ Apple Inc. Magic Trackpad                \tid=10\t[slave  pointer  (2)]\n"
    assert parse_xinput_list(text) == [("Apple Inc. Magic Trackpad", "10")]
    props = parse_xinput_props(
        "\tlibinput Tapping Enabled (302):\t0\n"
        "\tlibinput Tapping Enabled Default (303):\t0\n"
        "\tlibinput Accel Profile Enabled (305):\t1, 0, 0\n"
    )
    assert "libinput Tapping Enabled Default" not in props
    commands, errors, _warnings = plan_xinput("10", props, TouchpadSettings())
    assert commands
    assert all(cmd[0] == "xinput" and cmd[1] == "set-prop" for cmd in commands)
    assert errors


def test_plasma_keys_and_commands():
    header = group_header(76, 613, "Apple Inc. Magic Trackpad")
    entries = plasma_entries(
        TouchpadSettings(
            click_method="clickfinger", two_finger_scroll=True, accel_profile="adaptive"
        )
    )
    assert entries["ClickMethod"] == "2"
    assert entries["ScrollMethod"] == "1"
    assert entries["PointerAccelerationProfile"] == "2"
    text = upsert_groups("[Mouse]\nAcceleration=1\n", {header: entries})
    assert f"{header}\n" in text
    assert "Acceleration=1" in text
    commands = live_commands("event5", TouchpadSettings())
    flat = [" ".join(item) for item in commands]
    assert any("tapToClick" in item and item.endswith("b true") for item in flat)
    assert any("scrollTwoFinger" in item for item in flat)
    assert not any("scrollEdge" in item for item in flat)
    assert bool_commands("event5", "naturalScroll", False)[-1] == "false"


def test_hyprland_lua_and_require(tmp_path: Path):
    assert parse_hyprland_version("Hyprland 0.57.1 built from branch main\nTag: v0.57.1") == (
        0,
        57,
        1,
    )
    assert version_uses_lua((0, 57, 0)) is True
    assert version_uses_lua((0, 56, 1)) is False
    names = names_from_hyprctl(
        '{"mice":[{"name":"other"}],"touchpads":[{"name":"apple-inc.-magic-trackpad"}]}'
    )
    assert names == ["apple-inc.-magic-trackpad"]
    body = lua_file(names, TouchpadSettings(natural_scroll=True, click_method="clickfinger"))
    assert 'name = "apple-inc.-magic-trackpad"' in body
    assert "natural_scroll = true" in body
    assert "clickfinger_behavior = true" in body
    assert "hl.device" in eval_script(names, TouchpadSettings())
    original = "hl.config({ autogenerated = false })\n"
    updated = ensure_require(original)
    assert updated.count('pcall(require, "magic_trackpad")') == 1
    assert ensure_require(updated) == updated
    assert looks_like_hyprlang("monitor=,preferred,auto,1\nbind = SUPER, Q, killactive\n")
    assert not looks_like_hyprlang(updated)


def test_gnome_commands_include_clickfinger():
    values = planned_values(TouchpadSettings(click_method="areas", two_finger_scroll=False))
    assert values["click-method"] == "areas"
    assert values["edge-scrolling-enabled"] == "true"


def test_fixes_and_root_roundtrip(tmp_path: Path, monkeypatch):
    assert "AttrPressureRange=3:0" in QUIRKS_TEXT
    assert "0x0324" in QUIRKS_TEXT and "0x0265" in QUIRKS_TEXT and "0x030E" in QUIRKS_TEXT
    assert "power/control" in UDEV_TEXT
    conf = merge_input_conf("# comment\n[General]\nUserspaceHID=true\nIdleTimeout=30\n")
    assert "UserspaceHID=false" in conf
    assert "IdleTimeout=0" in conf
    assert "ClassicBondedOnly=false" in conf
    assert "comment" in conf
    text = modprobe_text(KernelSettings(scroll_speed=45, emulate_3button=False))
    assert "scroll_speed=45" in text and "emulate_3button=0" in text
    monkeypatch.setenv("MAGIC_TRACKPAD_ALLOW_FAKE_ROOT", "1")
    code = root_main(["--root", str(tmp_path), "install", "all", "--scroll-speed", "40"])
    assert code == 0
    paths = SystemPaths().under(tmp_path)
    assert "scroll_speed=40" in paths.modprobe.read_text()
    assert paths.quirks.is_file() and paths.udev_rules.is_file()
    assert "UserspaceHID=false" in paths.input_conf.read_text()
    assert root_main(["--root", str(tmp_path), "undo", "all"]) == 0
    assert not paths.modprobe.exists()
    assert not paths.quirks.exists()


def test_apply_report_is_honest():
    ok, text = format_apply_report(
        True,
        [ApplyResult("plasma", False, errors=["KWin is not running"])],
    )
    assert ok is False
    assert "Could not apply." in text
    assert "Applied." not in text


def test_low_battery_fires_once():
    notifier = LowBatteryNotifier()
    assert notifier.update(10, 15, True)
    assert not notifier.update(9, 15, True)
    assert not notifier.update(40, 15, True)
    assert notifier.update(14, 15, True)


def test_bluez_parsing():
    adapters, devices = parse_bluez_tree("/org/bluez/hci0\n/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF\n")
    assert adapters == ["/org/bluez/hci0"]
    assert address_from_path(devices[0]) == "AA:BB:CC:DD:EE:FF"
    assert parse_modalias("bluetooth:v004Cp0324d0314") == (0x004C, 0x0324)
    assert capability_for("legacy") == "KeyboardOnly"
    argv = discovery_filter_argv("/org/bluez/hci0")
    assert "bredr" in argv and "SetDiscoveryFilter" in argv


def test_diagnostics_skip_x_when_asked(tmp_path: Path):
    def runner(argv, timeout=8):
        if argv and argv[0] == "xinput":
            raise AssertionError("xinput was called")
        if argv[:3] == ["systemctl", "is-active", "bluetooth"]:
            return CmdResult(argv, 0, "inactive\n", "")
        return CmdResult(argv, 1, "", "absent")

    checks = collect_checks(
        env={"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"},
        paths=SystemPaths().under(tmp_path),
        include_x11=False,
        runner=runner,
        release="6.12.11",
    )
    report = render_report(checks)
    assert "Magic Trackpad diagnostics" in report
    assert any(check.name == "xinput" and check.status == "info" for check in checks)


def test_no_ctypes_x_struct():
    root = Path(__file__).resolve().parents[1] / "magic_trackpad"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "XIDeviceInfo" not in text
        assert "ctypes" not in text


def test_uevent_filter():
    blob = b"ACTION=add\x00SUBSYSTEM=hid\x00PRODUCT=4c/265/110\x00"
    assert uevent_relevant(blob)
    assert not uevent_relevant(b"ACTION=add\x00SUBSYSTEM=net\x00")


def test_inventory_keeps_disconnected_bluez():
    views = build_inventory(
        [],
        [
            BlueZView(
                path="/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF",
                address="AA:BB:CC:DD:EE:FF",
                name="Magic Trackpad 2",
                paired=True,
                connected=False,
                trusted=True,
                vendor=0x004C,
                product=0x0265,
                battery=None,
            )
        ],
    )
    assert views[0].connected is False
    assert "disconnected" in status_line(views[0])


def test_settings_json(tmp_path: Path):
    from magic_trackpad.store import SettingsStore

    store = SettingsStore(tmp_path / "settings.json")
    store.settings.touchpad.natural_scroll = False
    store.save()
    again = SettingsStore(tmp_path / "settings.json")
    assert again.settings.touchpad.natural_scroll is False
    assert json.loads((tmp_path / "settings.json").read_text())["version"] == 1
