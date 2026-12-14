# SPDX-License-Identifier: GPL-3.0-or-later
"""Battery from power_supply sysfs and, when present, BlueZ Battery1.

hid-magicmouse registers a HID power supply. A capacity of 0 with status
Unknown is the known kernel regression where the supply is created but the
report is never read; that is not a real empty battery.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from magic_trackpad.util import read_text


@dataclass
class BatteryReading:
    name: str
    percent: int | None
    status: str
    device_path: str
    unreliable_zero: bool = False

    @property
    def charging(self) -> bool:
        return self.status.lower() == "charging"

    @property
    def full(self) -> bool:
        return self.status.lower() == "full"


def _capacity(text: str) -> int | None:
    body = text.strip()
    if not body:
        return None
    try:
        value = int(float(body))
    except ValueError:
        return None
    if value < 0 or value > 100:
        return None
    return value


def interpret_capacity(percent: int | None, status: str) -> tuple[int | None, bool]:
    if percent is None:
        return None, False
    if percent == 0 and status.strip().lower() in {"", "unknown"}:
        return None, True
    return percent, False


def scan_batteries(sysfs: Path | None = None) -> list[BatteryReading]:
    root = sysfs if sysfs is not None else Path("/sys")
    base = root / "class" / "power_supply"
    if not base.is_dir():
        return []
    readings: list[BatteryReading] = []
    for entry in sorted(base.iterdir()):
        scope = read_text(entry / "scope").strip().lower()
        if scope == "system":
            continue
        name = entry.name
        status = read_text(entry / "status").strip()
        percent, unreliable = interpret_capacity(_capacity(read_text(entry / "capacity")), status)
        device = entry / "device"
        device_path = ""
        if device.exists():
            try:
                device_path = str(device.resolve())
            except OSError:
                device_path = str(device)
        readings.append(
            BatteryReading(
                name=name,
                percent=percent,
                status=status,
                device_path=device_path,
                unreliable_zero=unreliable,
            )
        )
    return readings


def match_battery(
    uniq: str, hid_path: str, readings: list[BatteryReading]
) -> BatteryReading | None:
    mac = uniq.lower().replace("-", ":")
    compact = mac.replace(":", "")
    for reading in readings:
        blob = f"{reading.name} {reading.device_path}".lower()
        if mac and mac in blob:
            return reading
        if compact and compact in blob.replace(":", ""):
            return reading
        if (
            hid_path
            and reading.device_path
            and (hid_path in reading.device_path or reading.device_path in hid_path)
        ):
            return reading
    device_readings = [item for item in readings if item.name.startswith("hid-")]
    if len(device_readings) == 1 and (mac or hid_path):
        return device_readings[0]
    return None
