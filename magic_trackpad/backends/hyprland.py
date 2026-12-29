# SPDX-License-Identifier: GPL-3.0-or-later
"""Hyprland 0.57+ device config.

Per the current Hyprland wiki, ``hl.device`` takes input options (sensitivity,
accel_profile, natural_scroll, scroll_method, scroll_factor, and the touchpad
keys tap_to_click, tap_and_drag, drag_lock, disable_while_typing,
clickfinger_behavior). ``hyprctl eval`` runs that immediately. Persistence is
a ``magic_trackpad.lua`` file required from ``hyprland.lua``. Hyprlang configs
are left untouched.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from magic_trackpad.backends.result import ApplyResult
from magic_trackpad.ids import MARKER, looks_like_magic_trackpad_name
from magic_trackpad.model import TouchpadSettings
from magic_trackpad.paths import hypr_config_dir
from magic_trackpad.util import read_text, run_cmd

REQUIRE_MARKER = f"-- {MARKER}-require"
REQUIRE_LINE = 'pcall(require, "magic_trackpad")'
LUA_NAME = "magic_trackpad.lua"


def parse_hyprland_version(text: str) -> tuple[int, int, int] | None:
    match = re.search(r"(?:Hyprland|Tag:)\s*v?(\d+)\.(\d+)\.(\d+)", text)
    if not match:
        match = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def version_uses_lua(version: tuple[int, int, int] | None) -> bool | None:
    if version is None:
        return None
    return version >= (0, 57, 0)


def _walk_names(node, found: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "name" and isinstance(value, str):
                found.append(value)
            else:
                _walk_names(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk_names(item, found)


def names_from_hyprctl(text: str) -> list[str]:
    body = text.strip()
    found: list[str] = []
    if body.startswith("{") or body.startswith("["):
        try:
            _walk_names(json.loads(body), found)
        except json.JSONDecodeError:
            found = []
    if not found:
        for match in re.finditer(r"(?im)^\s*name\s*[:=]\s*[\"']?(.+?)[\"']?\s*$", text):
            found.append(match.group(1).strip())
    unique: list[str] = []
    for name in found:
        if looks_like_magic_trackpad_name(name) and name not in unique:
            unique.append(name)
    return unique


def names_from_lua(text: str) -> list[str]:
    """Trackpad names a previous apply saved in magic_trackpad.lua."""
    names: list[str] = []
    for match in re.finditer(r'(?m)^\s*name = "((?:\\.|[^"\\])*)",\s*$', text):
        name = re.sub(r"\\(.)", r"\1", match.group(1))
        if name not in names:
            names.append(name)
    return names


def lua_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "")
    return f'"{escaped}"'


def lua_bool(value: bool) -> str:
    return "true" if value else "false"


def device_call(name: str, settings: TouchpadSettings) -> str:
    touch = settings.sanitized()
    drag_lock = 1 if touch.tap_drag_lock else 0
    scroll_method = "2fg" if touch.two_finger_scroll else "edge"
    return "\n".join(
        [
            "hl.device({",
            f"    name = {lua_quote(name)},",
            f"    sensitivity = {touch.pointer_speed:.3f},",
            f"    accel_profile = {lua_quote(touch.accel_profile)},",
            f"    natural_scroll = {lua_bool(touch.natural_scroll)},",
            f"    scroll_method = {lua_quote(scroll_method)},",
            f"    scroll_factor = {touch.scroll_factor:.3f},",
            f"    tap_to_click = {lua_bool(touch.tap_to_click)},",
            f"    tap_and_drag = {lua_bool(touch.tap_and_drag)},",
            f"    drag_lock = {drag_lock},",
            f"    disable_while_typing = {lua_bool(touch.disable_while_typing)},",
            f"    clickfinger_behavior = {lua_bool(touch.click_method == 'clickfinger')},",
            "})",
        ]
    )


def lua_file(names: list[str], settings: TouchpadSettings) -> str:
    chunks = [
        f"-- {MARKER}",
        "-- Rewritten by Magic Trackpad. Loaded because hyprland.lua contains:",
        f"-- {REQUIRE_LINE}",
        "-- Keys follow https://wiki.hypr.land/configuring/core/devices/ (Hyprland 0.57+).",
        "",
    ]
    if not names:
        chunks.append("-- No Magic Trackpad name was available from hyprctl devices yet.")
    chunks.extend(device_call(name, settings) for name in names)
    return "\n".join(chunks).rstrip() + "\n"


def eval_script(names: list[str], settings: TouchpadSettings) -> str:
    return " ".join(device_call(name, settings).replace("\n", " ") for name in names)


def looks_like_hyprlang(text: str) -> bool:
    if "hl.config" in text or "hl.device" in text or "require(" in text:
        return False
    return bool(re.search(r"(?m)^\s*(monitor|bind|input)\s*=", text))


def ensure_require(text: str) -> str:
    if REQUIRE_MARKER in text or REQUIRE_LINE in text:
        return text if text.endswith("\n") else text + "\n"
    block = f"\n{REQUIRE_MARKER}\n{REQUIRE_LINE}\n"
    if text and not text.endswith("\n"):
        text += "\n"
    return text + block


def apply_hyprland(
    settings: TouchpadSettings, config_dir: Path | None = None, runner=run_cmd
) -> ApplyResult:
    directory = config_dir if config_dir is not None else hypr_config_dir()
    errors: list[str] = []
    warnings: list[str] = []
    applied: list[str] = []
    version_cmd = runner(["hyprctl", "version"])
    if version_cmd.code == 127:
        return ApplyResult("hyprland", False, errors=["hyprctl is not installed."])
    version = (
        parse_hyprland_version(version_cmd.stdout + "\n" + version_cmd.stderr)
        if version_cmd.ok
        else None
    )
    lua = version_uses_lua(version)
    if lua is False:
        return ApplyResult(
            "hyprland",
            False,
            errors=[
                f"Hyprland {'.'.join(map(str, version))} uses hyprlang. "
                "This app writes the 0.57+ Lua config and will not convert an older config."
            ],
        )

    devices_cmd = runner(["hyprctl", "devices", "-j"])
    names: list[str] = []
    if devices_cmd.ok:
        names = names_from_hyprctl(devices_cmd.stdout)
    else:
        fallback = runner(["hyprctl", "devices"])
        if fallback.ok:
            names = names_from_hyprctl(fallback.stdout)
        else:
            detail = (devices_cmd.stderr or devices_cmd.stdout or fallback.stderr).strip()
            errors.append(f"hyprctl devices failed: {detail or 'no output'}")

    live_ok = False
    if names:
        script = eval_script(names, settings)
        evaluated = runner(["hyprctl", "eval", script])
        output = (evaluated.stdout + evaluated.stderr).strip()
        if evaluated.ok and "error" not in output.lower():
            live_ok = True
            applied.append(f"hyprctl eval for {', '.join(names)}")
        else:
            errors.append(f"hyprctl eval failed: {output or f'exit {evaluated.code}'}")
    elif not errors:
        errors.append("hyprctl devices did not list a Magic Trackpad, so nothing was applied live.")

    persisted = False
    if lua is False:
        pass
    else:
        config_path = directory / "hyprland.lua"
        existing = (
            config_path.read_text(encoding="utf-8", errors="replace")
            if config_path.is_file()
            else ""
        )
        if existing and looks_like_hyprlang(existing):
            errors.append("hyprland.lua looks like hyprlang. It was not modified.")
        elif lua is None and not existing and not live_ok:
            warnings.append("Hyprland version was not detected, so hyprland.lua was not created.")
        else:
            try:
                directory.mkdir(parents=True, exist_ok=True)
                # A disconnected pad is missing from hyprctl. Keep the names saved
                # earlier so applying without it does not erase its settings.
                lua_path = directory / LUA_NAME
                saved = names_from_lua(read_text(lua_path))
                known = names + [name for name in saved if name not in names]
                lua_path.write_text(lua_file(known, settings), encoding="utf-8")
                config_path.write_text(ensure_require(existing), encoding="utf-8")
                persisted = True
                if not existing:
                    warnings.append(
                        "Created hyprland.lua containing only the Magic Trackpad include."
                    )
                if not known:
                    warnings.append(
                        "magic_trackpad.lua has no hl.device call until a trackpad name is known."
                    )
            except OSError as exc:
                errors.append(f"Could not write the Hyprland config: {exc}")

    return ApplyResult(
        "hyprland",
        live_ok,
        errors=errors,
        warnings=warnings,
        applied=applied,
        persisted=persisted,
    )
