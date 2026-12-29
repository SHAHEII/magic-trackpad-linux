# SPDX-License-Identifier: GPL-3.0-or-later
"""Pass/fail checks. X11 queries run only when a caller asks for them."""

from __future__ import annotations

import platform
from dataclasses import dataclass

from magic_trackpad.battery import scan_batteries
from magic_trackpad.detect import scan_devices
from magic_trackpad.fixes import BLUETOOTH_KEYS, is_managed, quirks_cover
from magic_trackpad.ids import PRODUCT_USBC
from magic_trackpad.inventory import build_inventory, primary_device
from magic_trackpad.kernel import mt2_supported, parse_kernel_version, usbc_supported
from magic_trackpad.paths import SystemPaths, settings_path
from magic_trackpad.session import desktop_and_display, x11_queries_allowed
from magic_trackpad.util import read_text, run_cmd


@dataclass
class Check:
    name: str
    status: str  # pass, fail, warn, info
    detail: str


def _add(checks: list[Check], name: str, status: str, detail: str) -> None:
    checks.append(Check(name, status, detail))


def _quirks_check(paths: SystemPaths, devices) -> tuple[str, str]:
    """Accept our file, the user's own, or the sections libinput ships itself."""
    products = sorted({device.product for device in devices}) or [PRODUCT_USBC]
    local = read_text(paths.quirks)
    if all(quirks_cover(local, product) for product in products):
        return "pass", f"{paths.quirks} covers this trackpad."
    shipped_files = sorted(paths.system_quirks_dir.glob("*.quirks"))
    shipped = "\n".join(read_text(path) for path in shipped_files)
    if all(quirks_cover(f"{shipped}\n{local}", product) for product in products):
        return "pass", "libinput already includes settings for this trackpad. No fix is needed."
    if not shipped_files:
        return "info", "libinput's own quirks were not found, so this could not be checked."
    return (
        "fail" if devices and PRODUCT_USBC in products else "warn",
        "This libinput has no complete settings for the trackpad. USB-C pads need "
        "AttrPressureRange=3:0 or touches jump or drop. Install the libinput quirks fix.",
    )


def _unbound_hint(transport: str) -> str:
    hint = "hid-magicmouse is not bound. "
    if transport == "bluetooth":
        hint += "UserspaceHID=true bypasses it; install the Bluetooth fix and reconnect. "
    return hint + "A too-old kernel also leaves USB-C on hid-generic."


def collect_checks(
    env: dict[str, str] | None = None,
    paths: SystemPaths | None = None,
    include_x11: bool | None = None,
    runner=run_cmd,
    release: str | None = None,
) -> list[Check]:
    paths = paths or SystemPaths()
    checks: list[Check] = []
    kernel_text = release if release is not None else platform.release()
    version = parse_kernel_version(kernel_text)
    usb_c_ok = usbc_supported(version)
    _add(
        checks,
        "Kernel",
        "pass" if usb_c_ok else "warn",
        f"{kernel_text}. USB-C Magic Trackpad (05ac/004c:0324) "
        + (
            "is covered by hid-magicmouse on this version."
            if usb_c_ok
            else "needs 6.12.5+, 6.6.66+, 6.1.120+, or 6.13+."
        ),
    )

    devices = scan_devices(paths.sysfs)
    batteries = scan_batteries(paths.sysfs)
    views = build_inventory(devices, [], batteries)
    desktop, display = desktop_and_display(env)
    _add(checks, "Session", "info", f"desktop={desktop} display={display}")

    if not devices:
        _add(
            checks,
            "Trackpad present",
            "warn",
            "No Magic Trackpad in sysfs. Plug it in or connect Bluetooth.",
        )
    else:
        for device in devices:
            driver = device.driver or "unbound"
            driver_ok = driver == "magicmouse"
            _add(
                checks,
                f"Driver {device.name}",
                "pass" if driver_ok else "fail",
                f"{device.generation} via {device.transport}, vendor={device.vendor:#06x} "
                f"product={device.product:#06x} version={device.version:#x} driver={driver}. "
                + ("hid-magicmouse is bound." if driver_ok else _unbound_hint(device.transport)),
            )
            if device.product == PRODUCT_USBC and not usb_c_ok:
                _add(
                    checks,
                    "USB-C kernel support",
                    "fail",
                    "This kernel does not list 0x0324 in hid-magicmouse. Upgrade to 6.12.5+, 6.6.66+, 6.1.120+, or 6.13+.",
                )
            if device.generation.startswith("mt2") and not mt2_supported(version):
                _add(
                    checks,
                    "Trackpad 2 kernel support",
                    "fail",
                    "Magic Trackpad 2 needs Linux 5.15 or newer.",
                )

    module = paths.sysfs / "module" / "hid_magicmouse" / "parameters"
    if module.is_dir():
        speed = read_text(module / "scroll_speed").strip()
        third = read_text(module / "emulate_3button").strip()
        detail = f"loaded, scroll_speed={speed or '?'} emulate_3button={third or '?'}"
        status = "warn" if third.upper().startswith("Y") or third == "1" else "pass"
        if status == "warn":
            detail += ". emulate_3button is on; that splits clicks by position and feels jumpy with clickfinger."
        _add(checks, "hid_magicmouse", status, detail)
    else:
        level = "fail" if devices else "warn"
        _add(
            checks,
            "hid_magicmouse",
            level,
            "Module is not loaded. modprobe hid_magicmouse, or the device is on hid-generic.",
        )

    primary = primary_device(views)
    if primary and primary.battery_percent is not None:
        _add(
            checks,
            "Battery",
            "pass",
            f"{primary.battery_percent}% from {primary.battery_source or 'unknown'} ({primary.battery_status or 'no status'}).",
        )
    elif primary and primary.unreliable_zero:
        _add(
            checks,
            "Battery",
            "warn",
            "power_supply capacity is 0 with status Unknown. hid-magicmouse registered the supply but did not read a report. The tray shows battery unknown instead of 0%.",
        )
    elif primary and primary.generation == "mt1":
        _add(
            checks,
            "Battery",
            "info",
            "Magic Trackpad 1 uses AA cells. The kernel does not report a percentage.",
        )
    elif primary:
        _add(
            checks, "Battery", "warn", "No battery percentage from power_supply or BlueZ Battery1."
        )
    else:
        _add(checks, "Battery", "info", "No trackpad to read a battery from.")

    _add(checks, "libinput quirks", *_quirks_check(paths, devices))

    rules = read_text(paths.udev_rules)
    _add(
        checks,
        "udev rules",
        "pass" if is_managed(rules) else "warn",
        str(paths.udev_rules)
        if is_managed(rules)
        else "Autosuspend rules are not installed. USB pads can sleep mid-gesture.",
    )

    input_conf = read_text(paths.input_conf)
    missing = [
        key
        for key, value in BLUETOOTH_KEYS.items()
        if f"{key}={value}" not in input_conf.replace(" ", "")
    ]
    if not missing:
        _add(
            checks,
            "BlueZ input.conf",
            "pass",
            "UserspaceHID=false, IdleTimeout=0, ClassicBondedOnly=false.",
        )
    else:
        _add(
            checks,
            "BlueZ input.conf",
            "warn",
            "Missing "
            + ", ".join(missing)
            + ". UserspaceHID=true bypasses hid-magicmouse and can drop Magic Trackpad 2 every ~22s.",
        )

    modprobe = read_text(paths.modprobe)
    _add(
        checks,
        "modprobe.d",
        "pass" if is_managed(modprobe) else "info",
        str(paths.modprobe)
        if is_managed(modprobe)
        else "No managed hid_magicmouse.conf. Trackpad 2 and USB-C ignore scroll_speed; Trackpad 1 uses it.",
    )

    bluetooth = runner(["systemctl", "is-active", "bluetooth"])
    active = bluetooth.ok and bluetooth.stdout.strip() == "active"
    _add(
        checks,
        "bluetooth.service",
        "pass" if active else "warn",
        bluetooth.stdout.strip()
        or bluetooth.stderr.strip()
        or "systemctl is-active bluetooth failed",
    )

    settings = settings_path()
    _add(
        checks,
        "Saved settings",
        "info",
        str(settings) + (" exists." if settings.is_file() else " is not created yet."),
    )

    if include_x11 is None:
        include_x11 = x11_queries_allowed(env)
    if include_x11:
        listed = runner(["xinput", "list"])
        if listed.code == 127:
            _add(checks, "xinput", "fail", "xinput is not installed.")
        elif not listed.ok:
            _add(
                checks,
                "xinput",
                "fail",
                (listed.stderr or listed.stdout).strip() or "xinput list failed",
            )
        else:
            from magic_trackpad.backends.x11 import parse_xinput_list

            found = parse_xinput_list(listed.stdout)
            if found:
                _add(
                    checks,
                    "xinput",
                    "pass",
                    ", ".join(f"{name} id={ident}" for name, ident in found),
                )
            else:
                _add(
                    checks, "xinput", "warn", "xinput is working and did not list a Magic Trackpad."
                )
    else:
        _add(
            checks,
            "xinput",
            "info",
            "Skipped. This is not an X11 session, so xinput would see Xwayland or nothing.",
        )

    if desktop == "hyprland":
        version_cmd = runner(["hyprctl", "version"])
        if version_cmd.code == 127:
            _add(checks, "hyprctl", "fail", "hyprctl is not installed.")
        elif not version_cmd.ok:
            _add(
                checks,
                "hyprctl",
                "warn",
                (version_cmd.stderr or version_cmd.stdout).strip() or "hyprctl version failed",
            )
        else:
            first = version_cmd.stdout.strip().splitlines()
            _add(checks, "hyprctl", "pass", first[0] if first else "hyprctl responded")
        from magic_trackpad.paths import hypr_config_dir

        config = hypr_config_dir() / "hyprland.lua"
        text = read_text(config)
        if 'pcall(require, "magic_trackpad")' in text:
            _add(checks, "Hyprland include", "pass", str(config))
        else:
            _add(
                checks, "Hyprland include", "warn", f"{config} does not require magic_trackpad yet."
            )

    return checks


def render_report(checks: list[Check]) -> str:
    counts = {key: 0 for key in ("pass", "fail", "warn", "info")}
    lines = ["Magic Trackpad diagnostics", "==========================", ""]
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
        lines.append(f"[{check.status.upper():4}] {check.name}: {check.detail}")
    lines.append("")
    lines.append(
        f"Summary: {counts['pass']} passed, {counts['fail']} failed, {counts['warn']} warnings, {counts['info']} info"
    )
    return "\n".join(lines) + "\n"


def build_report(**kwargs) -> str:
    return render_report(collect_checks(**kwargs))
