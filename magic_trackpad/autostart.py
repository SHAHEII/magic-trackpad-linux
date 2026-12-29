# SPDX-License-Identifier: GPL-3.0-or-later
"""Login autostart for the tray. Uses XDG autostart so the desktop environment is set."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from magic_trackpad.ids import APP_ID, APP_NAME
from magic_trackpad.paths import autostart_path

DESKTOP = f"""[Desktop Entry]
Type=Application
Version=1.0
Name={APP_NAME}
Comment=Trackpad battery tray and reconnect helper
Exec={"{exec}"}
Icon={APP_ID}
Terminal=false
Categories=Settings;HardwareSettings;
X-GNOME-Autostart-enabled=true
"""


def launch_command() -> str:
    exe = shutil.which("magic-trackpad")
    if exe and exe.startswith("/nix/store/"):
        # A store path is garbage collected after an upgrade. Look it up at login.
        return "magic-trackpad --tray"
    if exe and Path(exe).name == "magic-trackpad":
        return f"{exe} --tray"
    return f"{sys.executable} -m magic_trackpad --tray"


def autostart_desktop() -> str:
    return DESKTOP.format(exec=launch_command())


def enable_autostart(path: Path | None = None) -> Path:
    target = path if path is not None else autostart_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(autostart_desktop(), encoding="utf-8")
    return target


def disable_autostart(path: Path | None = None) -> None:
    target = path if path is not None else autostart_path()
    if target.is_file():
        target.unlink()


def autostart_enabled(path: Path | None = None) -> bool:
    target = path if path is not None else autostart_path()
    if not target.is_file():
        return False
    text = target.read_text(encoding="utf-8", errors="replace")
    return "magic_trackpad" in text or "magic-trackpad" in text


def user_unit_text() -> str:
    return f"""[Unit]
Description=Magic Trackpad tray and hotplug helper
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart={launch_command()}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
"""


def installed_unit_path() -> Path | None:
    for candidate in (
        Path("/usr/lib/systemd/user/magic-trackpad.service"),
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        / "systemd/user/magic-trackpad.service",
    ):
        if candidate.is_file():
            return candidate
    return None
