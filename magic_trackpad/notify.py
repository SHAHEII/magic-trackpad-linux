# SPDX-License-Identifier: GPL-3.0-or-later
"""Low-battery notification edge trigger. One shot until the level recovers."""

from __future__ import annotations


class LowBatteryNotifier:
    def __init__(self) -> None:
        self._fired = False

    def update(
        self, percent: int | None, threshold: int, connected: bool, enabled: bool = True
    ) -> bool:
        if not enabled or not connected or percent is None:
            self._fired = False
            return False
        if percent > threshold:
            self._fired = False
            return False
        if self._fired:
            return False
        self._fired = True
        return True
