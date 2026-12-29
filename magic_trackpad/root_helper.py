# SPDX-License-Identifier: GPL-3.0-or-later
"""Install and undo root-owned fixes. Invoked by pkexec, never from a page open."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from magic_trackpad.fixes import (
    UDEV_TEXT,
    is_managed,
    merge_input_conf,
    merge_quirks,
    modprobe_text,
    split_quirks,
    sysfs_parameter_values,
)
from magic_trackpad.model import KernelSettings
from magic_trackpad.paths import SystemPaths
from magic_trackpad.util import read_text, run_cmd

ABSENT = "MAGIC_TRACKPAD_ABSENT\n"


def _emit(ok: bool, messages: list[str], action: str) -> int:
    print(json.dumps({"ok": ok, "action": action, "messages": messages}))
    return 0 if ok else 1


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _backup_foreign(path: Path, backup: Path) -> list[str]:
    """Save a file this app did not write before it is replaced."""
    if not path.exists() or is_managed(read_text(path)):
        return []
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(path.read_bytes())
    return [f"Saved your existing {path} to {backup}."]


def _restore_foreign(path: Path, backup: Path) -> list[str]:
    if not backup.is_file() or path.exists():
        return []
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(backup.read_bytes())
    backup.unlink()
    return [f"Restored your original {path}."]


def _read_params(paths: SystemPaths) -> dict[str, str]:
    base = paths.sysfs / "module" / "hid_magicmouse" / "parameters"
    found: dict[str, str] = {}
    if not base.is_dir():
        return found
    for name in sysfs_parameter_values(KernelSettings()):
        found[name] = read_text(base / name).strip()
    return found


def _write_params(paths: SystemPaths, values: dict[str, str]) -> list[str]:
    base = paths.sysfs / "module" / "hid_magicmouse" / "parameters"
    if not base.is_dir():
        return [
            "hid_magicmouse is not loaded. The conf file applies the next time the module loads."
        ]
    notes: list[str] = []
    for name, value in values.items():
        target = base / name
        try:
            target.write_text(value, encoding="utf-8")
            notes.append(f"Set {name}={value} live.")
        except OSError as exc:
            notes.append(f"Could not set {name} live: {exc}")
    return notes


def install_modprobe(paths: SystemPaths, settings: KernelSettings) -> list[str]:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    previous = _read_params(paths)
    if previous and not paths.modprobe_backup.exists():
        paths.modprobe_backup.write_text(json.dumps(previous), encoding="utf-8")
    notes = _backup_foreign(paths.modprobe, paths.modprobe_file_backup)
    _write(paths.modprobe, modprobe_text(settings))
    notes.append(f"Wrote {paths.modprobe}.")
    notes.extend(_write_params(paths, sysfs_parameter_values(settings)))
    return notes


def install_quirks(paths: SystemPaths) -> list[str]:
    current = read_text(paths.quirks)
    notes: list[str] = []
    if current and not split_quirks(current)[0]:
        paths.state_dir.mkdir(parents=True, exist_ok=True)
        paths.quirks_backup.write_bytes(paths.quirks.read_bytes())
        notes.append(f"Kept your sections in {paths.quirks}. A copy is in {paths.quirks_backup}.")
    _write(paths.quirks, merge_quirks(current))
    return notes + [f"Wrote {paths.quirks}. Reconnect the trackpad so libinput re-reads quirks."]


def install_udev(paths: SystemPaths, runner=run_cmd) -> list[str]:
    notes = _backup_foreign(paths.udev_rules, paths.udev_backup)
    _write(paths.udev_rules, UDEV_TEXT)
    notes.append(f"Wrote {paths.udev_rules}.")
    if paths.etc != Path("/etc"):
        notes.append("Skipped udevadm reload because this is not the system /etc.")
        return notes
    reload = runner(["udevadm", "control", "--reload"])
    trigger_input = runner(["udevadm", "trigger", "--subsystem-match=input", "--action=change"])
    trigger_usb = runner(["udevadm", "trigger", "--subsystem-match=usb", "--action=change"])
    if reload.code == 127:
        notes.append("udevadm is not installed; reload the rules yourself.")
    elif not reload.ok or not trigger_input.ok or not trigger_usb.ok:
        notes.append(
            "udev reload reported an error. Replug the trackpad if the rules do not apply."
        )
    else:
        notes.append("Reloaded udev rules.")
    return notes


def install_bluetooth(paths: SystemPaths, restart: bool, runner=run_cmd) -> list[str]:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    current = read_text(paths.input_conf) if paths.input_conf.exists() else ""
    if not paths.input_conf_backup.exists():
        paths.input_conf_backup.write_text(
            current if paths.input_conf.exists() else ABSENT, encoding="utf-8"
        )
    _write(paths.input_conf, merge_input_conf(current))
    notes = [f"Updated {paths.input_conf}. Pair the trackpad again after Bluetooth restarts."]
    if restart:
        result = runner(["systemctl", "restart", "bluetooth"])
        if result.ok:
            notes.append("Restarted bluetooth.service. Other Bluetooth devices will reconnect.")
        else:
            notes.append(f"Could not restart bluetooth: {(result.stderr or result.stdout).strip()}")
    else:
        notes.append("Bluetooth was not restarted. Restart it before the new input.conf applies.")
    return notes


def _remove_managed(path: Path) -> str:
    text = read_text(path)
    if not path.exists():
        return f"{path} is not installed."
    if not is_managed(text):
        return f"Refusing to delete {path}; it is not managed by Magic Trackpad."
    path.unlink()
    return f"Removed {path}."


def undo_modprobe(paths: SystemPaths) -> list[str]:
    notes = [_remove_managed(paths.modprobe)]
    notes.extend(_restore_foreign(paths.modprobe, paths.modprobe_file_backup))
    if paths.modprobe_backup.is_file():
        try:
            previous = json.loads(paths.modprobe_backup.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            previous = {}
        if isinstance(previous, dict) and previous:
            notes.extend(
                _write_params(paths, {str(key): str(value) for key, value in previous.items()})
            )
        paths.modprobe_backup.unlink()
    return notes


def undo_quirks(paths: SystemPaths) -> list[str]:
    current = read_text(paths.quirks)
    found, rest = split_quirks(current)
    if not found:
        if is_managed(current):
            return [f"Refusing to change {paths.quirks}; its managed sections were edited."]
        return [f"No Magic Trackpad sections are installed in {paths.quirks}."]
    if rest:
        _write(paths.quirks, rest)
        return [f"Removed the Magic Trackpad sections from {paths.quirks} and kept yours."]
    paths.quirks.unlink()
    return [f"Removed {paths.quirks}."]


def undo_udev(paths: SystemPaths, runner=run_cmd) -> list[str]:
    notes = [_remove_managed(paths.udev_rules)]
    notes.extend(_restore_foreign(paths.udev_rules, paths.udev_backup))
    if paths.etc == Path("/etc"):
        runner(["udevadm", "control", "--reload"])
    return notes


def undo_bluetooth(paths: SystemPaths) -> list[str]:
    backup = paths.input_conf_backup
    if not backup.is_file():
        return ["No input.conf backup exists, so nothing was restored."]
    payload = backup.read_text(encoding="utf-8")
    if payload == ABSENT:
        if paths.input_conf.exists():
            paths.input_conf.unlink()
        note = f"Removed {paths.input_conf} because it did not exist before."
    else:
        _write(paths.input_conf, payload)
        note = f"Restored {paths.input_conf} from backup."
    backup.unlink()
    return [note]


def status(paths: SystemPaths) -> dict:
    return {
        "modprobe": paths.modprobe.is_file() and is_managed(read_text(paths.modprobe)),
        "quirks": paths.quirks.is_file() and is_managed(read_text(paths.quirks)),
        "udev": paths.udev_rules.is_file() and is_managed(read_text(paths.udev_rules)),
        "bluetooth": paths.input_conf.is_file() and is_managed(read_text(paths.input_conf)),
        "parameters": _read_params(paths),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="magic-trackpad-root")
    parser.add_argument("--root", default="", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser("install")
    install.add_argument("component", choices=["modprobe", "quirks", "udev", "bluetooth", "all"])
    install.add_argument("--scroll-speed", type=int, default=45)
    install.add_argument("--scroll-acceleration", type=int, choices=(0, 1), default=1)
    install.add_argument("--emulate-3button", type=int, choices=(0, 1), default=0)
    install.add_argument("--emulate-scroll-wheel", type=int, choices=(0, 1), default=1)
    install.add_argument("--restart-bluetooth", action="store_true")

    undo = sub.add_parser("undo")
    undo.add_argument("component", choices=["modprobe", "quirks", "udev", "bluetooth", "all"])

    sub.add_parser("status")
    return parser


def kernel_from_args(args) -> KernelSettings:
    return KernelSettings(
        scroll_speed=args.scroll_speed,
        scroll_acceleration=bool(args.scroll_acceleration),
        emulate_3button=bool(args.emulate_3button),
        emulate_scroll_wheel=bool(args.emulate_scroll_wheel),
    ).sanitized()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return _emit(False, ["invalid arguments"], "parse") if code != 0 else code

    paths = SystemPaths()
    if args.root:
        if os.environ.get("MAGIC_TRACKPAD_ALLOW_FAKE_ROOT") != "1":
            return _emit(
                False, ["refusing --root without MAGIC_TRACKPAD_ALLOW_FAKE_ROOT=1"], args.command
            )
        paths = paths.under(Path(args.root))
    elif args.command != "status" and hasattr(os, "geteuid") and os.geteuid() != 0:
        return _emit(False, ["must be root (pkexec)"], args.command)

    messages: list[str] = []
    if args.command == "status":
        print(json.dumps({"ok": True, "action": "status", "status": status(paths)}))
        return 0
    if args.command == "install":
        kernel = kernel_from_args(args)
        if args.component in {"modprobe", "all"}:
            messages.extend(install_modprobe(paths, kernel))
        if args.component in {"quirks", "all"}:
            messages.extend(install_quirks(paths))
        if args.component in {"udev", "all"}:
            messages.extend(install_udev(paths))
        if args.component in {"bluetooth", "all"}:
            messages.extend(install_bluetooth(paths, args.restart_bluetooth))
    elif args.command == "undo":
        if args.component in {"modprobe", "all"}:
            messages.extend(undo_modprobe(paths))
        if args.component in {"quirks", "all"}:
            messages.extend(undo_quirks(paths))
        if args.component in {"udev", "all"}:
            messages.extend(undo_udev(paths))
        if args.component in {"bluetooth", "all"}:
            messages.extend(undo_bluetooth(paths))
    failed = any(
        message.startswith("Could not") or message.startswith("Refusing") for message in messages
    )
    return _emit(not failed, messages, f"{args.command} {getattr(args, 'component', '')}".strip())


if __name__ == "__main__":
    sys.exit(main())
