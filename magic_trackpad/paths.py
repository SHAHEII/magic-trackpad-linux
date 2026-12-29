# SPDX-License-Identifier: GPL-3.0-or-later
"""Filesystem locations. Tests redirect etc/var/sysfs with ``under``."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def config_home() -> Path:
    override = os.environ.get("MAGIC_TRACKPAD_CONFIG_HOME")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base)
    return Path.home() / ".config"


def settings_path() -> Path:
    return config_home() / "magic-trackpad" / "settings.json"


def hypr_config_dir() -> Path:
    override = os.environ.get("MAGIC_TRACKPAD_HYPR_DIR")
    if override:
        return Path(override)
    return config_home() / "hypr"


def autostart_path() -> Path:
    return config_home() / "autostart" / "io.github.shaheii.MagicTrackpad.desktop"


@dataclass(frozen=True)
class SystemPaths:
    etc: Path = Path("/etc")
    var: Path = Path("/var")
    sysfs: Path = Path("/sys")
    usr: Path = Path("/usr")

    @property
    def modprobe(self) -> Path:
        return self.etc / "modprobe.d" / "hid_magicmouse.conf"

    @property
    def quirks(self) -> Path:
        return self.etc / "libinput" / "local-overrides.quirks"

    @property
    def udev_rules(self) -> Path:
        return self.etc / "udev" / "rules.d" / "99-magic-trackpad.rules"

    @property
    def input_conf(self) -> Path:
        return self.etc / "bluetooth" / "input.conf"

    @property
    def state_dir(self) -> Path:
        return self.var / "lib" / "magic-trackpad"

    @property
    def system_quirks_dir(self) -> Path:
        return self.usr / "share" / "libinput"

    @property
    def modprobe_file_backup(self) -> Path:
        return self.state_dir / "hid_magicmouse.conf.bak"

    @property
    def udev_backup(self) -> Path:
        return self.state_dir / "99-magic-trackpad.rules.bak"

    @property
    def quirks_backup(self) -> Path:
        return self.state_dir / "local-overrides.quirks.bak"

    @property
    def input_conf_backup(self) -> Path:
        return self.state_dir / "input.conf.bak"

    @property
    def modprobe_backup(self) -> Path:
        return self.state_dir / "modprobe-previous.json"

    @property
    def kcminputrc(self) -> Path:
        return config_home() / "kcminputrc"

    def under(self, root: Path) -> SystemPaths:
        return SystemPaths(etc=root / "etc", var=root / "var", sysfs=root / "sys", usr=root / "usr")
