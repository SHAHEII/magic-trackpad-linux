# SPDX-License-Identifier: GPL-3.0-or-later
"""GNOME touchpad settings via gsettings.

The schema has no scroll-factor key. Scroll speed is reported as unsupported
instead of being silently dropped when it is not the default.
"""

from __future__ import annotations

from magic_trackpad.backends.result import ApplyResult
from magic_trackpad.model import TouchpadSettings
from magic_trackpad.util import run_cmd

SCHEMA = "org.gnome.desktop.peripherals.touchpad"


def planned_values(settings: TouchpadSettings) -> dict[str, str]:
    touch = settings.sanitized()
    return {
        "tap-to-click": "true" if touch.tap_to_click else "false",
        "natural-scroll": "true" if touch.natural_scroll else "false",
        "two-finger-scrolling-enabled": "true" if touch.two_finger_scroll else "false",
        "edge-scrolling-enabled": "false" if touch.two_finger_scroll else "true",
        "click-method": "fingers" if touch.click_method == "clickfinger" else "areas",
        "tap-and-drag": "true" if touch.tap_and_drag else "false",
        "tap-and-drag-lock": "true" if touch.tap_drag_lock else "false",
        "disable-while-typing": "true" if touch.disable_while_typing else "false",
        "speed": f"{touch.pointer_speed:.2f}",
        "accel-profile": touch.accel_profile,
    }


def apply_gnome(settings: TouchpadSettings, runner=run_cmd) -> ApplyResult:
    listed = runner(["gsettings", "list-keys", SCHEMA])
    if listed.code == 127:
        return ApplyResult("gnome", False, errors=["gsettings is not installed."])
    if not listed.ok:
        detail = (listed.stderr or listed.stdout).strip() or f"exit {listed.code}"
        return ApplyResult("gnome", False, errors=[f"gsettings list-keys failed: {detail}"])
    keys = {line.strip() for line in listed.stdout.splitlines() if line.strip()}
    errors: list[str] = []
    warnings: list[str] = []
    applied: list[str] = []
    touch = settings.sanitized()
    for key, value in planned_values(touch).items():
        if key not in keys:
            if key == "edge-scrolling-enabled":
                continue
            warnings.append(f"GNOME schema has no {key} key.")
            continue
        result = runner(["gsettings", "set", SCHEMA, key, value])
        if result.ok:
            applied.append(f"{key}={value}")
        else:
            detail = (result.stderr or result.stdout).strip() or f"exit {result.code}"
            errors.append(f"gsettings set {key} failed: {detail}")
    if "scroll-factor" not in keys and abs(touch.scroll_factor - 1.0) > 0.001:
        warnings.append(
            "GNOME's touchpad schema has no scroll-speed key; scroll speed was not changed."
        )
    return ApplyResult(
        "gnome", not errors and bool(applied), errors=errors, warnings=warnings, applied=applied
    )
