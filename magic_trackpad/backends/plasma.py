# SPDX-License-Identifier: GPL-3.0-or-later
"""KDE Plasma: KWin InputDevice properties over the user bus, plus kcminputrc.

Live changes go through ``busctl set-property`` on ``org.kde.KWin.InputDevice``.
KWin writes kcminputrc itself when a property sticks. We also write the same
keys so a pad that connects later picks them up from
``[Libinput][vendor][product][name]``. Setting only the desired scroll method,
click method, and accel profile to true matches KWin's setters: setting the
other value to false would flip the option.
"""

from __future__ import annotations

from pathlib import Path

from magic_trackpad.backends.result import ApplyResult
from magic_trackpad.detect import DetectedDevice
from magic_trackpad.ids import is_magic_trackpad
from magic_trackpad.kconfig import group_header, plasma_entries, write_kcminputrc
from magic_trackpad.model import TouchpadSettings
from magic_trackpad.paths import SystemPaths
from magic_trackpad.util import parse_busctl_value, run_cmd

INTERFACE = "org.kde.KWin.InputDevice"
SERVICE = "org.kde.KWin"
MANAGER_PATH = "/org/kde/KWin/InputDevice"


def _device_path(sysname: str) -> str:
    return f"/org/kde/KWin/InputDevice/{sysname}"


def bool_commands(sysname: str, prop: str, value: bool) -> list[str]:
    return [
        "busctl",
        "--user",
        "set-property",
        SERVICE,
        _device_path(sysname),
        INTERFACE,
        prop,
        "b",
        "true" if value else "false",
    ]


def double_commands(sysname: str, prop: str, value: float) -> list[str]:
    return [
        "busctl",
        "--user",
        "set-property",
        SERVICE,
        _device_path(sysname),
        INTERFACE,
        prop,
        "d",
        f"{value:.3f}",
    ]


def live_commands(sysname: str, settings: TouchpadSettings) -> list[list[str]]:
    touch = settings.sanitized()
    commands = [
        bool_commands(sysname, "tapToClick", touch.tap_to_click),
        bool_commands(sysname, "tapAndDrag", touch.tap_and_drag),
        bool_commands(sysname, "tapDragLock", touch.tap_drag_lock),
        bool_commands(sysname, "naturalScroll", touch.natural_scroll),
        bool_commands(sysname, "disableWhileTyping", touch.disable_while_typing),
        double_commands(sysname, "pointerAcceleration", touch.pointer_speed),
        double_commands(sysname, "scrollFactor", touch.scroll_factor),
    ]
    if touch.two_finger_scroll:
        commands.append(bool_commands(sysname, "scrollTwoFinger", True))
    else:
        commands.append(bool_commands(sysname, "scrollEdge", True))
    if touch.click_method == "clickfinger":
        commands.append(bool_commands(sysname, "clickMethodClickfinger", True))
    else:
        commands.append(bool_commands(sysname, "clickMethodAreas", True))
    if touch.accel_profile == "adaptive":
        commands.append(bool_commands(sysname, "pointerAccelerationProfileAdaptive", True))
    else:
        commands.append(bool_commands(sysname, "pointerAccelerationProfileFlat", True))
    return commands


def _get(runner, path: str, prop: str):
    result = runner(["busctl", "--user", "get-property", SERVICE, path, INTERFACE, prop])
    if not result.ok:
        return None, result
    return parse_busctl_value(result.stdout), result


def apply_plasma(
    settings: TouchpadSettings,
    devices: list[DetectedDevice] | None = None,
    paths: SystemPaths | None = None,
    runner=run_cmd,
) -> ApplyResult:
    devices = devices or []
    paths = paths or SystemPaths()
    errors: list[str] = []
    warnings: list[str] = []
    applied: list[str] = []
    names: list[tuple[int, int, str]] = []

    listed = runner(
        [
            "busctl",
            "--user",
            "get-property",
            SERVICE,
            MANAGER_PATH,
            "org.kde.KWin.InputDeviceManager",
            "devicesSysNames",
        ]
    )
    sysnames: list[str] = []
    if listed.ok:
        value = parse_busctl_value(listed.stdout)
        if isinstance(value, list):
            sysnames = [str(item) for item in value]
    else:
        detail = (listed.stderr or listed.stdout).strip() or f"exit {listed.code}"
        errors.append(f"KWin InputDevice list failed: {detail}")

    live_ok = False
    for sysname in sysnames:
        if "/" in sysname or not sysname:
            continue
        vendor, _vendor_cmd = _get(runner, _device_path(sysname), "vendor")
        product, _product_cmd = _get(runner, _device_path(sysname), "product")
        name, _name_cmd = _get(runner, _device_path(sysname), "name")
        if not isinstance(vendor, int) or not isinstance(product, int):
            continue
        device_name = name if isinstance(name, str) else ""
        if not is_magic_trackpad(vendor, product, device_name):
            continue
        names.append((vendor, product, device_name))
        device_failed = False
        for command in live_commands(sysname, settings):
            result = runner(command)
            prop = command[7]
            if result.ok:
                applied.append(f"{device_name or sysname}: {prop}")
            else:
                device_failed = True
                detail = (result.stderr or result.stdout).strip() or f"exit {result.code}"
                errors.append(f"KWin refused {prop} on {device_name or sysname}: {detail}")
        if not device_failed:
            live_ok = True

    for device in devices:
        if device.name and all(device.name != existing[2] for existing in names):
            names.append((device.vendor, device.product, device.name))

    groups: dict[str, dict[str, str]] = {}
    entries = plasma_entries(settings)
    for vendor, product, name in names:
        header = group_header(vendor, product, name)
        if header is None:
            warnings.append(f"Skipped kcminputrc for {name!r} because the name contains brackets.")
            continue
        groups[header] = entries
    persisted = False
    if groups:
        try:
            write_kcminputrc(Path(paths.kcminputrc), groups)
            persisted = True
        except OSError as exc:
            errors.append(f"Could not write kcminputrc: {exc}")
    elif not names:
        warnings.append(
            "No Magic Trackpad was found in KWin or sysfs, so kcminputrc was not changed."
        )

    if not live_ok and persisted:
        warnings.append("kcminputrc was updated. KWin reads it when the device appears.")
    return ApplyResult(
        "plasma",
        live_ok,
        errors=errors,
        warnings=warnings,
        applied=applied,
        persisted=persisted,
    )
