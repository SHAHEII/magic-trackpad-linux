# SPDX-License-Identifier: GPL-3.0-or-later
"""Kernel uevent filter used to reapply settings on hotplug."""

from __future__ import annotations

_RELEVANT = {"input", "hid", "power_supply", "bluetooth", "usb"}


def parse_uevent(blob: bytes) -> dict[str, str]:
    text = blob.replace(b"\x00", b"\n").decode(errors="replace")
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        fields[key] = value
    return fields


def uevent_relevant(blob: bytes) -> bool:
    fields = parse_uevent(blob)
    if fields.get("SUBSYSTEM") not in _RELEVANT:
        return False
    action = fields.get("ACTION", "")
    if action and action not in {"add", "remove", "change", "bind", "unbind"}:
        return False
    blob_text = blob.decode(errors="replace").lower()
    interesting = (
        "trackpad",
        "05ac",
        "004c",
        "0265",
        "0324",
        "030e",
        "magicmouse",
        "hid",
        "power_supply",
        "bluetooth",
    )
    return any(token in blob_text for token in interesting) or fields.get("SUBSYSTEM") in {
        "hid",
        "power_supply",
        "bluetooth",
    }
