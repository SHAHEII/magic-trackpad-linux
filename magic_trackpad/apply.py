# SPDX-License-Identifier: GPL-3.0-or-later
"""Choose a backend and apply saved touchpad settings.

Plasma is first. On Plasma X11, KWin and xinput are both attempted; success
requires at least one of them to change the running session. A kcminputrc
write alone is not reported as applied.
"""

from __future__ import annotations

import shutil

from magic_trackpad.backends.gnome import apply_gnome
from magic_trackpad.backends.hyprland import apply_hyprland
from magic_trackpad.backends.plasma import apply_plasma
from magic_trackpad.backends.result import ApplyResult, format_apply_report
from magic_trackpad.backends.x11 import apply_x11
from magic_trackpad.detect import DetectedDevice, scan_devices
from magic_trackpad.model import TouchpadSettings
from magic_trackpad.paths import SystemPaths
from magic_trackpad.session import desktop_and_display
from magic_trackpad.util import run_cmd


def backends_for(env: dict[str, str] | None = None) -> list[str]:
    desktop, display = desktop_and_display(env)
    if desktop == "plasma":
        names = ["plasma"]
        if display == "x11":
            names.append("x11")
        return names
    if desktop == "hyprland":
        return ["hyprland"]
    if desktop == "gnome":
        return ["gnome"]
    if desktop == "unknown" and display == "wayland" and shutil.which("hyprctl"):
        return ["hyprland"]
    if display == "x11":
        return ["x11"]
    return []


def apply_touchpad(
    settings: TouchpadSettings,
    devices: list[DetectedDevice] | None = None,
    env: dict[str, str] | None = None,
    paths: SystemPaths | None = None,
    runner=run_cmd,
) -> list[ApplyResult]:
    if devices is None:
        devices = scan_devices(paths.sysfs if paths is not None else None)
    selected = backends_for(env)
    if not selected:
        return [
            ApplyResult(
                "none",
                False,
                errors=[
                    "No supported desktop session was detected. Settings stay saved until one is."
                ],
            )
        ]
    results: list[ApplyResult] = []
    for name in selected:
        if name == "plasma":
            results.append(apply_plasma(settings, devices, paths, runner))
        elif name == "x11":
            results.append(apply_x11(settings, runner))
        elif name == "gnome":
            results.append(apply_gnome(settings, runner))
        elif name == "hyprland":
            results.append(apply_hyprland(settings, runner=runner))
    return results


def apply_saved(
    store, env: dict[str, str] | None = None, paths: SystemPaths | None = None, runner=run_cmd
):
    results = apply_touchpad(store.settings.touchpad, env=env, paths=paths, runner=runner)
    ok, text = format_apply_report(True, results)
    return ok, text, results
