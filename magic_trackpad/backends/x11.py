# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply libinput properties through the xinput command.

An earlier tool got the XInput2 device-info layout wrong and segfaulted.
This backend only shells out to xinput, and only when a caller asks it to.
"""

from __future__ import annotations

import re

from magic_trackpad.backends.result import ApplyResult
from magic_trackpad.ids import looks_like_magic_trackpad_name
from magic_trackpad.model import TouchpadSettings
from magic_trackpad.util import CmdResult, run_cmd

PROP_TAP = "libinput Tapping Enabled"
PROP_DRAG = "libinput Tapping Drag Enabled"
PROP_DRAG_LOCK = "libinput Tapping Drag Lock Enabled"
PROP_NATURAL = "libinput Natural Scrolling Enabled"
PROP_SCROLL = "libinput Scroll Method Enabled"
PROP_CLICK = "libinput Click Method Enabled"
PROP_DWT = "libinput Disable While Typing Enabled"
PROP_SPEED = "libinput Accel Speed"
PROP_PROFILE = "libinput Accel Profile Enabled"
PROP_FACTOR = "libinput Scroll Factor"


def parse_xinput_list(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = re.search(r"(.{3,}?)\s+id=(\d+)\s", line)
        if not match:
            continue
        name = match.group(1)
        name = re.sub(r"^[^A-Za-z0-9]+", "", name).strip()
        if looks_like_magic_trackpad_name(name):
            found.append((name, match.group(2)))
    return found


def parse_xinput_props(text: str) -> dict[str, int]:
    props: dict[str, int] = {}
    for line in text.splitlines():
        match = re.match(r"\s*(.*?)\s+\(\d+\):\s*(.*)$", line)
        if not match:
            continue
        name = match.group(1).strip()
        if name.endswith(" Default") or name.endswith("Default"):
            continue
        raw = match.group(2).strip()
        count = len([part for part in raw.split(",") if part.strip()]) if raw else 0
        props[name] = count
    return props


def plan_xinput(
    device_id: str, props: dict[str, int], settings: TouchpadSettings
) -> tuple[list[list[str]], list[str], list[str]]:
    touch = settings.sanitized()
    commands: list[list[str]] = []
    errors: list[str] = []
    warnings: list[str] = []

    def add_flag(prop: str, enabled: bool, label: str) -> None:
        if prop not in props:
            errors.append(f"xinput has no {prop!r} ({label}).")
            return
        commands.append(["xinput", "set-prop", device_id, prop, "1" if enabled else "0"])

    add_flag(PROP_TAP, touch.tap_to_click, "tap to click")
    add_flag(PROP_DRAG, touch.tap_and_drag, "tap and drag")
    add_flag(PROP_DRAG_LOCK, touch.tap_drag_lock, "tap drag lock")
    add_flag(PROP_NATURAL, touch.natural_scroll, "natural scroll")
    add_flag(PROP_DWT, touch.disable_while_typing, "disable while typing")

    if PROP_SCROLL not in props:
        errors.append(f"xinput has no {PROP_SCROLL!r} (two-finger scroll).")
    else:
        values = ["1", "0", "0"] if touch.two_finger_scroll else ["0", "1", "0"]
        commands.append(["xinput", "set-prop", device_id, PROP_SCROLL, *values])

    if PROP_CLICK not in props:
        errors.append(f"xinput has no {PROP_CLICK!r} (click method).")
    else:
        values = ["0", "1"] if touch.click_method == "clickfinger" else ["1", "0"]
        commands.append(["xinput", "set-prop", device_id, PROP_CLICK, *values])

    if PROP_SPEED not in props:
        errors.append(f"xinput has no {PROP_SPEED!r} (pointer speed).")
    else:
        commands.append(["xinput", "set-prop", device_id, PROP_SPEED, f"{touch.pointer_speed:.3f}"])

    if PROP_PROFILE not in props:
        errors.append(f"xinput has no {PROP_PROFILE!r} (accel profile).")
    else:
        adaptive = touch.accel_profile == "adaptive"
        count = props.get(PROP_PROFILE, 2)
        if count >= 3:
            values = ["1", "0", "0"] if adaptive else ["0", "1", "0"]
        else:
            values = ["1", "0"] if adaptive else ["0", "1"]
        commands.append(["xinput", "set-prop", device_id, PROP_PROFILE, *values])

    if PROP_FACTOR in props:
        commands.append(
            ["xinput", "set-prop", device_id, PROP_FACTOR, f"{touch.scroll_factor:.3f}"]
        )
    elif abs(touch.scroll_factor - 1.0) > 0.001:
        errors.append(
            "This X server has no libinput Scroll Factor property, so scroll speed was not applied."
        )
    else:
        warnings.append("libinput Scroll Factor is not available; scroll speed is already at 1.0.")

    return commands, errors, warnings


def apply_x11(settings: TouchpadSettings, runner=run_cmd) -> ApplyResult:
    listed = runner(["xinput", "list"])
    if listed.code == 127:
        return ApplyResult("x11", False, errors=["xinput is not installed."])
    if not listed.ok:
        detail = (listed.stderr or listed.stdout).strip() or f"exit {listed.code}"
        return ApplyResult("x11", False, errors=[f"xinput list failed: {detail}"])
    devices = parse_xinput_list(listed.stdout)
    if not devices:
        return ApplyResult("x11", False, errors=["xinput did not list a Magic Trackpad."])

    errors: list[str] = []
    warnings: list[str] = []
    applied: list[str] = []
    any_ok = False
    for name, device_id in devices:
        props_cmd = runner(["xinput", "list-props", device_id])
        if not props_cmd.ok:
            errors.append(
                f"xinput list-props {device_id} ({name}) failed: {(props_cmd.stderr or '').strip()}"
            )
            continue
        commands, plan_errors, plan_warnings = plan_xinput(
            device_id, parse_xinput_props(props_cmd.stdout), settings
        )
        errors.extend(plan_errors)
        warnings.extend(plan_warnings)
        device_ok = not plan_errors
        for command in commands:
            result: CmdResult = runner(command)
            label = " ".join(command[3:])
            if result.ok:
                applied.append(f"{name}: {label}")
            else:
                device_ok = False
                detail = (result.stderr or result.stdout).strip() or f"exit {result.code}"
                errors.append(f"xinput set-prop failed for {name} ({label}): {detail}")
        any_ok = any_ok or (device_ok and bool(commands))
    return ApplyResult(
        "x11", any_ok and not errors, errors=errors, warnings=warnings, applied=applied
    )
