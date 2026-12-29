# SPDX-License-Identifier: GPL-3.0-or-later
"""User settings. Desktop scroll speed is separate from the kernel module."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


DEFAULT_ACCENT = "#a855f7"


def normalize_accent(value) -> str:
    """Return #rrggbb, or the default when the value is not a colour."""
    text = str(value).strip().lower()
    if re.fullmatch(r"#?[0-9a-f]{6}", text):
        return "#" + text.lstrip("#")
    return DEFAULT_ACCENT


@dataclass
class TouchpadSettings:
    tap_to_click: bool = True
    natural_scroll: bool = True
    two_finger_scroll: bool = True
    click_method: str = "clickfinger"  # clickfinger | areas
    tap_and_drag: bool = True
    tap_drag_lock: bool = False
    disable_while_typing: bool = True
    pointer_speed: float = 0.0  # libinput accel speed, -1..1
    accel_profile: str = "adaptive"  # adaptive | flat
    scroll_factor: float = 1.0

    def sanitized(self) -> TouchpadSettings:
        click = (
            self.click_method if self.click_method in {"clickfinger", "areas"} else "clickfinger"
        )
        profile = self.accel_profile if self.accel_profile in {"adaptive", "flat"} else "adaptive"
        return TouchpadSettings(
            tap_to_click=bool(self.tap_to_click),
            natural_scroll=bool(self.natural_scroll),
            two_finger_scroll=bool(self.two_finger_scroll),
            click_method=click,
            tap_and_drag=bool(self.tap_and_drag),
            tap_drag_lock=bool(self.tap_drag_lock),
            disable_while_typing=bool(self.disable_while_typing),
            pointer_speed=_clamp(float(self.pointer_speed), -1.0, 1.0),
            accel_profile=profile,
            scroll_factor=_clamp(float(self.scroll_factor), 0.1, 5.0),
        )


@dataclass
class KernelSettings:
    """hid-magicmouse parameters. scroll_* affect Magic Trackpad 1 only."""

    scroll_speed: int = 45
    scroll_acceleration: bool = True
    emulate_3button: bool = False
    emulate_scroll_wheel: bool = True

    def sanitized(self) -> KernelSettings:
        return KernelSettings(
            scroll_speed=max(0, min(63, int(self.scroll_speed))),
            scroll_acceleration=bool(self.scroll_acceleration),
            emulate_3button=bool(self.emulate_3button),
            emulate_scroll_wheel=bool(self.emulate_scroll_wheel),
        )


@dataclass
class AppSettings:
    touchpad: TouchpadSettings = field(default_factory=TouchpadSettings)
    kernel: KernelSettings = field(default_factory=KernelSettings)
    low_battery_percent: int = 15
    notify_low_battery: bool = True
    close_to_tray: bool = True
    start_at_login: bool = False
    reapply_on_connect: bool = True
    pairing_mode: str = "automatic"  # automatic | legacy | justworks
    accent_color: str = DEFAULT_ACCENT

    def sanitized(self) -> AppSettings:
        mode = (
            self.pairing_mode
            if self.pairing_mode in {"automatic", "legacy", "justworks"}
            else "automatic"
        )
        return AppSettings(
            touchpad=self.touchpad.sanitized(),
            kernel=self.kernel.sanitized(),
            low_battery_percent=max(1, min(50, int(self.low_battery_percent))),
            notify_low_battery=bool(self.notify_low_battery),
            close_to_tray=bool(self.close_to_tray),
            start_at_login=bool(self.start_at_login),
            reapply_on_connect=bool(self.reapply_on_connect),
            pairing_mode=mode,
            accent_color=normalize_accent(self.accent_color),
        )

    def to_dict(self) -> dict:
        data = asdict(self.sanitized())
        data["version"] = 1
        return data

    @classmethod
    def from_dict(cls, data: dict | None) -> AppSettings:
        if not isinstance(data, dict):
            return cls()
        touch = data.get("touchpad") if isinstance(data.get("touchpad"), dict) else {}
        kernel = data.get("kernel") if isinstance(data.get("kernel"), dict) else {}
        known_touch = {f.name for f in TouchpadSettings.__dataclass_fields__.values()}
        known_kernel = {f.name for f in KernelSettings.__dataclass_fields__.values()}
        settings = cls(
            touchpad=TouchpadSettings(**{k: v for k, v in touch.items() if k in known_touch}),
            kernel=KernelSettings(**{k: v for k, v in kernel.items() if k in known_kernel}),
            low_battery_percent=data.get("low_battery_percent", 15),
            notify_low_battery=data.get("notify_low_battery", True),
            close_to_tray=data.get("close_to_tray", True),
            start_at_login=data.get("start_at_login", False),
            reapply_on_connect=data.get("reapply_on_connect", True),
            pairing_mode=data.get("pairing_mode", "automatic"),
            accent_color=data.get("accent_color", DEFAULT_ACCENT),
        )
        return settings.sanitized()
