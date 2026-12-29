# SPDX-License-Identifier: GPL-3.0-or-later
"""Find Magic Trackpads from sysfs. This module never opens an X display."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from magic_trackpad.ids import (
    generation_for,
    is_magic_trackpad,
    transport_from_bustype,
)
from magic_trackpad.util import read_text


@dataclass
class DetectedDevice:
    name: str
    vendor: int
    product: int
    version: int
    transport: str
    generation: str
    uniq: str
    driver: str
    hid_path: str
    event_node: str
    connected: bool = True


def _parse_id(text: str) -> int:
    body = text.strip().lower()
    if not body:
        return 0
    try:
        return int(body, 16)
    except ValueError:
        return 0


def _driver_name(start: Path) -> str:
    # /sys/class/input/eventN/device is a symlink. Its lexical parents are not
    # the parents of the real device, so resolve it before walking up.
    current = start.resolve()
    for _ in range(8):
        link = current / "driver"
        if link.is_symlink():
            return Path(os.readlink(link)).name
        if "HID_ID=" in read_text(current / "uevent"):
            return ""  # An unbound HID device; its USB parent has another driver.
        parent = current.parent
        if parent == current:
            break
        current = parent
    return ""


def _hid_device(start: Path) -> str:
    current = start.resolve()
    for _ in range(8):
        uevent = current / "uevent"
        if uevent.is_file() and "HID_ID=" in read_text(uevent):
            return str(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    return str(start)


def scan_devices(sysfs: Path | None = None) -> list[DetectedDevice]:
    root = sysfs if sysfs is not None else Path("/sys")
    base = root / "class" / "input"
    if not base.is_dir():
        return []
    found: list[DetectedDevice] = []
    seen: set[tuple[int, int, str]] = set()
    for event in sorted(base.glob("event*")):
        dev = event / "device"
        name = read_text(dev / "name").strip()
        vendor = _parse_id(read_text(dev / "id" / "vendor"))
        product = _parse_id(read_text(dev / "id" / "product"))
        version = _parse_id(read_text(dev / "id" / "version"))
        bustype = _parse_id(read_text(dev / "id" / "bustype"))
        if not is_magic_trackpad(vendor, product, name):
            continue
        uniq = read_text(dev / "uniq").strip()
        transport = transport_from_bustype(bustype)
        if transport == "unknown":
            phys = read_text(dev / "phys").lower()
            if "usb" in phys:
                transport = "usb"
            elif "bluetooth" in phys or "bt" in phys:
                transport = "bluetooth"
        key = (vendor, product, uniq or name)
        if key in seen:
            continue
        seen.add(key)
        found.append(
            DetectedDevice(
                name=name or "Magic Trackpad",
                vendor=vendor,
                product=product,
                version=version,
                transport=transport,
                generation=generation_for(vendor, product, version, name),
                uniq=uniq,
                driver=_driver_name(dev),
                hid_path=_hid_device(dev),
                event_node=event.name,
                connected=True,
            )
        )
    return found
