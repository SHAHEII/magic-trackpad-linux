# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI entry. --diagnose and --root-helper do not import the GUI."""

from __future__ import annotations

import argparse
import sys

from magic_trackpad import __version__
from magic_trackpad.ids import APP_NAME


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="magic-trackpad", description=f"{APP_NAME} setup for Linux"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--diagnose", action="store_true", help="Print a pass/fail report and exit")
    parser.add_argument(
        "--strict", action="store_true", help="With --diagnose, exit 1 if any check failed"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Apply saved touchpad settings and exit"
    )
    parser.add_argument(
        "--tray", action="store_true", help="Start in the tray without showing the window"
    )
    parser.add_argument("--quit-after-start", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--root-helper", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] == "--root-helper":
        from magic_trackpad.root_helper import main as root_main

        return root_main(raw[1:])
    args = parse_args(raw)
    if args.root_helper:
        from magic_trackpad.root_helper import main as root_main

        return root_main([])
    if args.diagnose:
        from magic_trackpad.diagnostics import collect_checks, render_report

        try:
            checks = collect_checks()
            sys.stdout.write(render_report(checks))
        except Exception as exc:  # noqa: BLE001 - the CLI should report a crash as a failed run
            sys.stderr.write(f"diagnostics failed: {exc}\n")
            return 1
        if args.strict and any(check.status == "fail" for check in checks):
            return 1
        return 0
    if args.apply and not args.tray and not args.quit_after_start:
        from magic_trackpad.apply import apply_saved
        from magic_trackpad.store import SettingsStore

        ok, text, _results = apply_saved(SettingsStore())
        sys.stdout.write(text + "\n")
        return 0 if ok else 1
    from magic_trackpad.gui.app import run_gui

    return run_gui(
        start_hidden=args.tray and not args.quit_after_start, quit_after_start=args.quit_after_start
    )


if __name__ == "__main__":
    raise SystemExit(main())
