# SPDX-License-Identifier: GPL-3.0-or-later
"""Root-level fix file contents and the input.conf merge.

These are the concrete workarounds, not just a settings form:

* hid-magicmouse parameters (scroll emulation only affects Trackpad 1)
* libinput local-overrides.quirks for palm rejection and the USB-C pressure range
* udev rules that disable USB autosuspend and mark the devices as touchpads
* BlueZ input.conf so the kernel driver binds and the link is not dropped
"""

from __future__ import annotations

import re

from magic_trackpad.ids import MARKER, PRODUCT_USBC
from magic_trackpad.model import KernelSettings

QUIRKS_TEXT = f"""# {MARKER}
# Local libinput overrides for Apple Magic Trackpads.
# Upstream ships similar sections in 50-system-apple.quirks. Older libinput
# builds are missing the 2024 USB-C pressure range, and the default palm
# thresholds are too aggressive for these pads (the firmware already filters
# stray touches). A wrong size hint also makes the cursor jump at the edges.
# Overrides live in /etc/libinput/local-overrides.quirks so package updates
# do not wipe them. Reconnect the trackpad after changing this file.

[Apple Magic Trackpad v1 (2010, clickpad)]
MatchUdevType=touchpad
MatchBus=bluetooth
MatchVendor=0x05AC
MatchProduct=0x030E
AttrSizeHint=130x110
AttrTouchSizeRange=20:10
AttrPalmSizeThreshold=900
AttrThumbSizeThreshold=700

[Apple Magic Trackpad v2 (2015, USB)]
MatchBus=usb
MatchVendor=0x05AC
MatchProduct=0x0265
AttrSizeHint=162x115
AttrTouchSizeRange=20:10
AttrPalmSizeThreshold=900
AttrThumbSizeThreshold=800
AttrPalmPressureThreshold=190

[Apple Magic Trackpad v2 (2015, Bluetooth)]
MatchBus=bluetooth
MatchVendor=0x004C
MatchProduct=0x0265
AttrSizeHint=162x115
AttrTouchSizeRange=20:10
AttrPalmSizeThreshold=900
AttrThumbSizeThreshold=800
AttrPalmPressureThreshold=190

[Apple Magic Trackpad USB-C (2024, Bluetooth)]
MatchBus=bluetooth
MatchVendor=0x004C
MatchProduct=0x0324
AttrSizeHint=162x115
AttrTouchSizeRange=20:10
AttrPressureRange=3:0
AttrPalmSizeThreshold=900
AttrThumbSizeThreshold=700

[Apple Magic Trackpad USB-C (2024, USB)]
MatchBus=usb
MatchVendor=0x05AC
MatchProduct=0x0324
AttrSizeHint=162x115
AttrTouchSizeRange=20:10
AttrPressureRange=3:0
AttrPalmSizeThreshold=900
AttrThumbSizeThreshold=700
"""

QUIRKS_END = f"# {MARKER}-end\n"

UDEV_TEXT = f"""# {MARKER}
# Lightning (05ac:0265) and USB-C (05ac:0324) drop out of a gesture when USB
# autosuspend suspends the interface. power/control=on keeps the interface
# active. The input rules cover kernels that enumerated the pad as a mouse,
# which makes libinput ignore touchpad settings.

ACTION=="add|change", SUBSYSTEM=="usb", ATTR{{idVendor}}=="05ac", ATTR{{idProduct}}=="0265", ATTR{{power/control}}="on"
ACTION=="add|change", SUBSYSTEM=="usb", ATTR{{idVendor}}=="05ac", ATTR{{idProduct}}=="0324", ATTR{{power/control}}="on"
ACTION=="add|change", SUBSYSTEM=="usb", ATTR{{idVendor}}=="05ac", ATTR{{idProduct}}=="0265", ATTR{{power/autosuspend_delay_ms}}="-1"
ACTION=="add|change", SUBSYSTEM=="usb", ATTR{{idVendor}}=="05ac", ATTR{{idProduct}}=="0324", ATTR{{power/autosuspend_delay_ms}}="-1"

SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{idVendor}}=="05ac", ATTRS{{idProduct}}=="0265", ENV{{ID_INPUT_TOUCHPAD}}="1"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{idVendor}}=="05ac", ATTRS{{idProduct}}=="0324", ENV{{ID_INPUT_TOUCHPAD}}="1"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{idVendor}}=="004c", ATTRS{{idProduct}}=="0265", ENV{{ID_INPUT_TOUCHPAD}}="1"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{idVendor}}=="004c", ATTRS{{idProduct}}=="0324", ENV{{ID_INPUT_TOUCHPAD}}="1"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{idVendor}}=="05ac", ATTRS{{idProduct}}=="030e", ENV{{ID_INPUT_TOUCHPAD}}="1"
"""

BLUETOOTH_KEYS = {
    "UserspaceHID": "false",
    "IdleTimeout": "0",
    "ClassicBondedOnly": "false",
}

FIX_EXPLANATIONS = {
    "modprobe": (
        "Writes /etc/modprobe.d/hid_magicmouse.conf and the live sysfs parameters. "
        "scroll_speed (0–63) and scroll_acceleration only change the emulated wheel, "
        "and the driver skips that path for Magic Trackpad 2 and the USB-C model "
        "(product 0x0265 and 0x0324). They still matter for Magic Trackpad 1. "
        "emulate_3button splits a click into left, middle, and right from the finger "
        "position. On a clickpad that fights libinput's clickfinger method and feels "
        "like a jumpy or mis-aimed click, so the recommended value is off. "
        "The parameters are world-readable and root-writable; a sysfs write applies "
        "immediately, and the conf file applies the next time the module loads. "
        "Undo removes the conf file, puts back one you had before, and restores the "
        "previous sysfs values."
    ),
    "quirks": (
        "Writes /etc/libinput/local-overrides.quirks. Palm rejection uses the same "
        "thresholds as upstream libinput (palm 900, touch size 20:10) because the "
        "pad's firmware already drops most false touches; libinput's generic "
        "thresholds steal real contacts and the cursor jumps. The 2024 USB-C model "
        "also needs AttrPressureRange=3:0 or touches are dropped. Reconnect the "
        "trackpad afterwards. Current libinput releases already ship these values, so check "
        "Diagnostics first. Your own sections in the file are kept, and undo removes only "
        "the ones this app added."
    ),
    "udev": (
        "Writes /etc/udev/rules.d/99-magic-trackpad.rules. USB autosuspend on the "
        "Lightning and USB-C models suspends the device mid-gesture; the rules set "
        "power/control=on. They also set ID_INPUT_TOUCHPAD for kernels that exposed "
        "the pad as a plain mouse, which makes the desktop ignore touchpad settings. "
        "Undo deletes the file, puts back one you had before, and reloads udev."
    ),
    "bluetooth": (
        "Merges three keys into /etc/bluetooth/input.conf and keeps a backup for undo. "
        "UserspaceHID=false hands Bluetooth HID back to the kernel so hid-magicmouse "
        "binds. With the default (userspace UHID) the Apple driver never attaches, so "
        "there is no multitouch and no kernel battery supply. It is also the practical "
        "fix for the Magic Trackpad 2 disconnect loop: BlueZ retries a battery "
        "GET_REPORT forever and the pad drops the link after about 22 seconds "
        "(BlueZ issue 2112); kernel HIDP bounds those retries. IdleTimeout=0 stops "
        "BlueZ from disconnecting the pad when it sleeps between gestures. "
        "ClassicBondedOnly=false lets the original trackpad connect when it does not "
        "complete a full bond. Restart bluetooth and pair again after installing. "
        "Undo restores the backup."
    ),
}


def modprobe_text(settings: KernelSettings) -> str:
    kernel = settings.sanitized()
    accel = 1 if kernel.scroll_acceleration else 0
    third = 1 if kernel.emulate_3button else 0
    wheel = 1 if kernel.emulate_scroll_wheel else 0
    return (
        f"# {MARKER}\n"
        "# hid-magicmouse parameters.\n"
        "# scroll_speed and scroll_acceleration apply to Magic Trackpad 1 (and Magic Mouse).\n"
        "# Magic Trackpad 2 and USB-C ignore emulate_scroll_wheel; libinput scrolls those.\n"
        "# emulate_3button=0 avoids the kernel splitting clicks by X position.\n"
        "options hid_magicmouse "
        f"scroll_speed={kernel.scroll_speed} "
        f"scroll_acceleration={accel} "
        f"emulate_3button={third} "
        f"emulate_scroll_wheel={wheel}\n"
    )


def sysfs_parameter_values(settings: KernelSettings) -> dict[str, str]:
    kernel = settings.sanitized()
    return {
        "scroll_speed": str(kernel.scroll_speed),
        "scroll_acceleration": "1" if kernel.scroll_acceleration else "0",
        "emulate_3button": "1" if kernel.emulate_3button else "0",
        "emulate_scroll_wheel": "1" if kernel.emulate_scroll_wheel else "0",
    }


def _set_ini_key(lines: list[str], key: str, value: str) -> list[str]:
    prefix = f"{key}="
    replaced = False
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if (
            stripped.startswith(prefix)
            or stripped.startswith(f"#{prefix}")
            or stripped.startswith(f"# {prefix}")
        ):
            if not replaced:
                output.append(f"{key}={value}")
                replaced = True
            elif stripped.startswith("#"):
                output.append(line)
            continue
        output.append(line)
    if not replaced:
        output.append(f"{key}={value}")
    return output


def merge_input_conf(text: str) -> str:
    """Set the three BlueZ keys inside [General], preserving other sections."""
    body = text.replace("\r\n", "\n")
    if MARKER not in body:
        banner = f"# {MARKER}\n"
        body = banner + body if body else banner
    lines = body.split("\n")
    start = None
    for index, line in enumerate(lines):
        if line.strip() == "[General]":
            start = index
            break
    if start is None:
        if lines and lines[-1] == "":
            lines = lines[:-1]
        lines.extend(["", "[General]"])
        start = len(lines) - 1
    end = len(lines)
    for index in range(start + 1, len(lines)):
        stripped = lines[index].strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            end = index
            break
    section = lines[start + 1 : end]
    for key, value in BLUETOOTH_KEYS.items():
        section = _set_ini_key(section, key, value)
    merged = lines[: start + 1] + section + lines[end:]
    rendered = "\n".join(merged)
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered


def split_quirks(text: str) -> tuple[bool, str]:
    """Return whether our block was found, and the rest of the file.

    libinput reads a single local-overrides.quirks, so our sections share the
    file with whatever the user wrote. Version 1.0 had no end marker; its text
    is matched exactly.
    """
    start = text.find(QUIRKS_TEXT)
    if start < 0:
        return False, text
    end = start + len(QUIRKS_TEXT)
    if text[end:].startswith(QUIRKS_END):
        end += len(QUIRKS_END)
    rest = (text[:start] + text[end:]).strip("\n")
    return True, rest + "\n" if rest else ""


def merge_quirks(text: str) -> str:
    """Put our sections first. libinput lets later sections win, so the user's do."""
    _found, rest = split_quirks(text)
    rest = rest.strip("\n")
    return QUIRKS_TEXT + QUIRKS_END + (f"\n{rest}\n" if rest else "")


def quirks_cover(text: str, product: int) -> bool:
    """True when a quirks file has a usable section for this product id."""
    for section in re.split(r"(?m)^(?=\[)", text):
        if not re.search(rf"(?mi)^MatchProduct=.*0x{product:04x}\b", section):
            continue
        if product != PRODUCT_USBC or re.search(r"(?m)^AttrPressureRange=", section):
            return True
    return False


def bluetooth_ready(text: str) -> bool:
    compact = text.replace(" ", "")
    return all(f"{key}={value}" in compact for key, value in BLUETOOTH_KEYS.items())


def is_managed(text: str) -> bool:
    return MARKER in text
