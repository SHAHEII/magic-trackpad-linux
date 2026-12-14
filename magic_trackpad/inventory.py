# SPDX-License-Identifier: GPL-3.0-or-later
"""Combine kernel devices, BlueZ devices, and battery readings into one view."""

from __future__ import annotations

from dataclasses import dataclass

from magic_trackpad.battery import BatteryReading, match_battery
from magic_trackpad.detect import DetectedDevice
from magic_trackpad.ids import (
    generation_for,
    is_magic_trackpad,
    label_for,
    looks_like_magic_trackpad_name,
)


@dataclass
class BlueZView:
    path: str
    address: str
    name: str
    paired: bool
    connected: bool
    trusted: bool
    vendor: int
    product: int
    battery: int | None


@dataclass
class DeviceView:
    name: str
    generation: str
    transport: str
    connected: bool
    address: str
    vendor: int
    product: int
    driver: str
    battery_percent: int | None
    battery_source: str
    charging: bool
    battery_status: str
    unreliable_zero: bool
    version: int
    event_node: str = ""

    @property
    def label(self) -> str:
        return label_for(self.generation)


def _from_hid(
    device: DetectedDevice, battery: BatteryReading | None, bluez: BlueZView | None
) -> DeviceView:
    percent = battery.percent if battery else None
    source = "sysfs" if battery and battery.percent is not None else ""
    status = battery.status if battery else ""
    unreliable = bool(battery and battery.unreliable_zero)
    charging = bool(battery and battery.charging)
    if (
        percent is None
        and bluez
        and bluez.battery is not None
        and not (bluez.battery == 0 and unreliable)
    ):
        percent = bluez.battery
        source = "bluez"
        unreliable = False
    connected = device.connected or bool(bluez and bluez.connected)
    transport = device.transport
    if transport == "unknown" and bluez:
        transport = "bluetooth"
    return DeviceView(
        name=device.name,
        generation=device.generation,
        transport=transport,
        connected=connected,
        address=device.uniq or (bluez.address if bluez else ""),
        vendor=device.vendor,
        product=device.product,
        driver=device.driver,
        battery_percent=percent,
        battery_source=source,
        charging=charging,
        battery_status=status,
        unreliable_zero=unreliable and percent is None,
        version=device.version,
        event_node=device.event_node,
    )


def _from_bluez(device: BlueZView) -> DeviceView:
    generation = generation_for(device.vendor, device.product, 0, device.name)
    if generation == "unknown" and not is_magic_trackpad(
        device.vendor, device.product, device.name
    ):
        if not looks_like_magic_trackpad_name(device.name):
            generation = "unknown"
    return DeviceView(
        name=device.name or "Magic Trackpad",
        generation=generation,
        transport="bluetooth",
        connected=device.connected,
        address=device.address,
        vendor=device.vendor,
        product=device.product,
        driver="",
        battery_percent=device.battery,
        battery_source="bluez" if device.battery is not None else "",
        charging=False,
        battery_status="",
        unreliable_zero=False,
        version=0,
    )


def build_inventory(
    hid: list[DetectedDevice],
    bluez: list[BlueZView] | None = None,
    batteries: list[BatteryReading] | None = None,
) -> list[DeviceView]:
    bluez = bluez or []
    batteries = batteries or []
    used_addresses: set[str] = set()
    views: list[DeviceView] = []
    by_address = {item.address.lower(): item for item in bluez if item.address}
    for device in hid:
        match = None
        if device.uniq:
            match = by_address.get(device.uniq.lower())
        if match:
            used_addresses.add(match.address.lower())
        battery = match_battery(device.uniq, device.hid_path, batteries)
        views.append(_from_hid(device, battery, match))
    for device in bluez:
        if device.address.lower() in used_addresses:
            continue
        if not is_magic_trackpad(
            device.vendor, device.product, device.name
        ) and not looks_like_magic_trackpad_name(device.name):
            continue
        views.append(_from_bluez(device))
    return views


def status_line(view: DeviceView | None) -> str:
    """Tooltip and menu text: exact percent and connection type when known."""
    if view is None or not view.connected:
        return "Magic Trackpad — disconnected"
    parts = [view.label]
    if view.battery_percent is None:
        parts.append("AA batteries" if view.generation == "mt1" else "battery unknown")
    else:
        parts.append(f"{view.battery_percent}%")
    if view.transport == "usb":
        parts.append("USB")
    elif view.transport == "bluetooth":
        parts.append("Bluetooth")
    else:
        parts.append("connection unknown")
    if view.charging:
        parts.append("Charging")
    elif view.battery_status.lower() == "full":
        parts.append("Full")
    return " · ".join(parts)


def primary_device(views: list[DeviceView]) -> DeviceView | None:
    connected = [view for view in views if view.connected]
    if connected:
        usb = [view for view in connected if view.transport == "usb"]
        return usb[0] if usb else connected[0]
    return views[0] if views else None
