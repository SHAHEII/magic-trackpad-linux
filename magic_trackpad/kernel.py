# SPDX-License-Identifier: GPL-3.0-or-later
"""Kernel version checks for hid-magicmouse USB-C support."""

from __future__ import annotations

import re


def parse_kernel_version(release: str) -> tuple[int, int, int]:
    match = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", release.strip())
    if not match:
        return (0, 0, 0)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def usbc_supported(version: tuple[int, int, int]) -> bool:
    """USB-C Magic Trackpad (0x0324) needs the hid-magicmouse id addition.

    Upstream and the stable backports are 6.13 and newer, 6.12.5+, 6.6.66+,
    and 6.1.120+. Other 6.x branches did not all receive it.
    """
    major, minor, patch = version
    if (major, minor) >= (6, 13):
        return True
    if (major, minor) == (6, 12):
        return patch >= 5
    if (major, minor) == (6, 6):
        return patch >= 66
    if (major, minor) == (6, 1):
        return patch >= 120
    return False


def mt2_supported(version: tuple[int, int, int]) -> bool:
    """Lightning Magic Trackpad 2 has been in hid-magicmouse since Linux 4.x/5.15."""
    return version >= (5, 15, 0)
