# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop session detection. Plasma is preferred over a nested compositor."""

from __future__ import annotations

import os
from pathlib import Path


def session_env(env: dict[str, str] | None = None) -> dict[str, str]:
    return dict(os.environ if env is None else env)


def is_nixos() -> bool:
    """NixOS builds /etc from its configuration, so the app cannot install fixes there."""
    return Path("/etc/NIXOS").exists()


def desktop_and_display(env: dict[str, str] | None = None) -> tuple[str, str]:
    """Return (plasma|hyprland|gnome|unknown, wayland|x11|none)."""
    current = session_env(env)
    blob = " ".join(
        current.get(key, "")
        for key in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
    ).lower()
    session_type = current.get("XDG_SESSION_TYPE", "").lower()
    if session_type == "wayland" or current.get("WAYLAND_DISPLAY"):
        display = "wayland"
    elif session_type == "x11" or current.get("DISPLAY"):
        display = "x11"
    else:
        display = "none"

    if "hyprland" in blob or current.get("HYPRLAND_INSTANCE_SIGNATURE"):
        desktop = "hyprland"
    elif "kde" in blob or "plasma" in blob:
        desktop = "plasma"
    elif "gnome" in blob or blob.strip() in {"ubuntu", "unity"} or "ubuntu" in blob.split(":"):
        desktop = "gnome"
    else:
        desktop = "unknown"
    return desktop, display


def x11_queries_allowed(env: dict[str, str] | None = None) -> bool:
    """True only for a real X11 session.

    Wayland sessions often set DISPLAY for Xwayland. Querying xinput then
    reports the wrong device, so those sessions are skipped. Xvfb sets
    DISPLAY and does not set WAYLAND_DISPLAY, so diagnostics still run there.
    """
    current = session_env(env)
    if current.get("WAYLAND_DISPLAY"):
        return False
    if current.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return False
    return bool(current.get("DISPLAY"))
