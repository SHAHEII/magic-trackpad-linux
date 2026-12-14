# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit kcminputrc groups without dropping the rest of the file.

KWin stores a device at ``[Libinput][<vendor>][<product>][<name>]`` with
decimal vendor and product ids. See kwin ``Libinput::Connection::applyDeviceConfig``.
"""

from __future__ import annotations

from pathlib import Path


def group_header(vendor: int, product: int, name: str) -> str | None:
    if "]" in name or "[" in name or "\n" in name:
        return None
    return f"[Libinput][{vendor}][{product}][{name}]"


def plasma_entries(settings) -> dict[str, str]:
    """Keys KWin actually reads (device.cpp ConfigKey table)."""
    from magic_trackpad.model import TouchpadSettings

    touch: TouchpadSettings = settings.sanitized()
    scroll_method = 1 if touch.two_finger_scroll else 2  # 2FG=1, edge=2
    click_method = 2 if touch.click_method == "clickfinger" else 1
    profile = 2 if touch.accel_profile == "adaptive" else 1  # adaptive=2, flat=1
    return {
        "Enabled": "true",
        "TapToClick": "true" if touch.tap_to_click else "false",
        "TapAndDrag": "true" if touch.tap_and_drag else "false",
        "TapDragLock": "true" if touch.tap_drag_lock else "false",
        "NaturalScroll": "true" if touch.natural_scroll else "false",
        "DisableWhileTyping": "true" if touch.disable_while_typing else "false",
        "PointerAcceleration": f"{touch.pointer_speed:.3f}",
        "PointerAccelerationProfile": str(profile),
        "ScrollMethod": str(scroll_method),
        "ClickMethod": str(click_method),
        "ScrollFactor": f"{touch.scroll_factor:.3f}",
    }


def upsert_groups(text: str, groups: dict[str, dict[str, str]]) -> str:
    lines = text.splitlines()
    remaining = dict(groups)
    output: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        header = line.strip()
        if header in remaining:
            entries = remaining.pop(header)
            output.append(line)
            index += 1
            body: list[str] = []
            while index < len(lines) and not (
                lines[index].startswith("[") and lines[index].endswith("]")
            ):
                body.append(lines[index])
                index += 1
            seen: set[str] = set()
            for body_line in body:
                if (
                    not body_line.strip()
                    or body_line.lstrip().startswith("#")
                    or "=" not in body_line
                ):
                    output.append(body_line)
                    continue
                key, _sep, _value = body_line.partition("=")
                key = key.strip()
                if key in entries:
                    output.append(f"{key}={entries[key]}")
                    seen.add(key)
                else:
                    output.append(body_line)
            for key, value in entries.items():
                if key not in seen:
                    output.append(f"{key}={value}")
            continue
        output.append(line)
        index += 1
    if remaining and output and output[-1].strip():
        output.append("")
    for header, entries in remaining.items():
        output.append(header)
        for key, value in entries.items():
            output.append(f"{key}={value}")
        output.append("")
    rendered = "\n".join(output).rstrip() + "\n"
    return rendered


def write_kcminputrc(path: Path, groups: dict[str, dict[str, str]]) -> None:
    current = ""
    if path.is_file():
        current = path.read_text(encoding="utf-8", errors="replace")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(upsert_groups(current, groups), encoding="utf-8")
