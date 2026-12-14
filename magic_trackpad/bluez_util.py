# SPDX-License-Identifier: GPL-3.0-or-later
"""BlueZ path and modalias parsing. No D-Bus connection at import."""

from __future__ import annotations

import re

from magic_trackpad.ids import AGENT_PATH

_PATH = re.compile(r"/org/bluez/hci\d+(?:/dev_[0-9A-Fa-f_]+)?")


def parse_bluez_tree(text: str) -> tuple[list[str], list[str]]:
    adapters: list[str] = []
    devices: list[str] = []
    for match in _PATH.finditer(text):
        path = match.group(0)
        rest = path[len("/org/bluez/") :]
        parts = rest.split("/")
        if len(parts) == 1 and parts[0].startswith("hci") and path not in adapters:
            adapters.append(path)
        elif len(parts) == 2 and parts[1].startswith("dev_") and path not in devices:
            devices.append(path)
    return adapters, devices


def address_from_path(path: str) -> str:
    match = re.search(r"dev_([0-9A-Fa-f_]+)$", path)
    if not match:
        return ""
    return match.group(1).replace("_", ":").upper()


def parse_modalias(value: str) -> tuple[int, int] | None:
    match = re.search(r"v([0-9A-Fa-f]{4})p([0-9A-Fa-f]{4})", value)
    if not match:
        return None
    return int(match.group(1), 16), int(match.group(2), 16)


def discovery_filter_argv(adapter: str) -> list[str]:
    return [
        "busctl",
        "call",
        "org.bluez",
        adapter,
        "org.bluez.Adapter1",
        "SetDiscoveryFilter",
        "a{sv}",
        "1",
        "Transport",
        "s",
        "bredr",
    ]


def register_agent_argv(capability: str) -> list[str]:
    return [
        "busctl",
        "call",
        "org.bluez",
        "/org/bluez",
        "org.bluez.AgentManager1",
        "RegisterAgent",
        "os",
        AGENT_PATH,
        capability,
    ]


def capability_for(mode: str) -> str:
    if mode == "legacy":
        return "KeyboardOnly"
    if mode == "justworks":
        return "NoInputNoOutput"
    return "KeyboardDisplay"
