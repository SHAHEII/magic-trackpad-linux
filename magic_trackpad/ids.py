# SPDX-License-Identifier: GPL-3.0-or-later
"""Apple Magic Trackpad identifiers.

USB and Bluetooth ids match ``drivers/hid/hid-ids.h`` in Linux (the 2024
USB-C model is ``0x0324``). Bluetooth vendor ``0x004c`` is Apple's HID
vendor; the original trackpad uses ``0x05ac`` on Bluetooth as well.
"""

from __future__ import annotations

import re

APP_NAME = "Magic Trackpad"
APP_ID = "io.github.shaheii.MagicTrackpad"
BINARY_NAME = "magic-trackpad"
AGENT_PATH = "/io/github/shaheii/MagicTrackpad/Agent"
MARKER = "magic-trackpad-managed"

VENDOR_USB = 0x05AC
VENDOR_BT = 0x004C
PRODUCT_MT1 = 0x030E
PRODUCT_MT2 = 0x0265
PRODUCT_USBC = 0x0324

# bcdDevice / hid id version values from hid-magicmouse.c
VERSION_MT2_2021 = 0x0110
VERSION_USBC_2024 = 0x0314

APPLE_VENDORS = {VENDOR_USB, VENDOR_BT}
KNOWN_PRODUCTS = {PRODUCT_MT1, PRODUCT_MT2, PRODUCT_USBC}

# (vendor, product) -> generation before the firmware-version refinement.
KNOWN_IDS: dict[tuple[int, int], str] = {
    (VENDOR_USB, PRODUCT_MT1): "mt1",
    (VENDOR_BT, PRODUCT_MT1): "mt1",
    (VENDOR_USB, PRODUCT_MT2): "mt2",
    (VENDOR_BT, PRODUCT_MT2): "mt2",
    (VENDOR_USB, PRODUCT_USBC): "usbc",
    (VENDOR_BT, PRODUCT_USBC): "usbc",
}

GENERATION_LABELS = {
    "mt1": "Magic Trackpad 1",
    "mt2": "Magic Trackpad 2",
    "mt2-2021": "Magic Trackpad 2 (2021)",
    "usbc": "Magic Trackpad USB-C",
    "unknown": "Magic Trackpad",
}

BUS_USB = 0x0003
BUS_BLUETOOTH = 0x0005


def generation_for(vendor: int, product: int, version: int = 0, name: str = "") -> str:
    """Return mt1, mt2, mt2-2021, usbc, or unknown."""
    base = KNOWN_IDS.get((vendor, product))
    folded = name.lower()
    if product == PRODUCT_USBC or base == "usbc":
        return "usbc"
    if product == PRODUCT_MT1 or base == "mt1":
        return "mt1"
    if product == PRODUCT_MT2 or base == "mt2":
        if version == VERSION_MT2_2021 or "2021" in folded:
            return "mt2-2021"
        return "mt2"
    if "usb-c" in folded or "usbc" in folded:
        return "usbc"
    if "2021" in folded and "trackpad" in folded:
        return "mt2-2021"
    if looks_like_magic_trackpad_name(name):
        return "unknown"
    return "unknown"


def looks_like_magic_trackpad_name(name: str) -> bool:
    folded = re.sub(r"[^a-z0-9]+", "", name.lower())
    if "magictrackpad" in folded:
        return True
    return "apple" in folded and "trackpad" in folded


def is_magic_trackpad(vendor: int, product: int, name: str = "") -> bool:
    if (vendor, product) in KNOWN_IDS:
        return True
    if vendor in APPLE_VENDORS and product in KNOWN_PRODUCTS:
        return True
    if vendor in APPLE_VENDORS and looks_like_magic_trackpad_name(name):
        return True
    return vendor == 0 and looks_like_magic_trackpad_name(name)


def transport_from_bustype(bustype: int) -> str:
    if bustype == BUS_USB:
        return "usb"
    if bustype == BUS_BLUETOOTH:
        return "bluetooth"
    return "unknown"


def label_for(generation: str) -> str:
    return GENERATION_LABELS.get(generation, GENERATION_LABELS["unknown"])
