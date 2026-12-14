# SPDX-License-Identifier: GPL-3.0-or-later
"""Subprocess helper. No X11 calls happen at import time."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass


@dataclass
class CmdResult:
    argv: list[str]
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0


def run_cmd(argv: list[str], timeout: float = 8) -> CmdResult:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return CmdResult(list(argv), 127, "", f"{argv[0]} not found")
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        return CmdResult(list(argv), 124, stdout, stderr or "timed out")
    return CmdResult(list(argv), proc.returncode, proc.stdout or "", proc.stderr or "")


def parse_busctl_strings(text: str) -> list[str]:
    return [
        bytes(item, "utf-8").decode("unicode_escape")
        for item in re.findall(r'"((?:\\.|[^"\\])*)"', text)
    ]


def parse_busctl_value(text: str):
    body = text.strip()
    if not body:
        return None
    kind = body.split(maxsplit=1)[0]
    if kind == "s":
        values = parse_busctl_strings(body)
        return values[0] if values else ""
    if kind == "b":
        return body.split()[1] == "true"
    if kind == "as":
        return parse_busctl_strings(body)
    if kind in {"u", "i", "n", "q", "y", "t", "x"}:
        return int(body.split()[1])
    if kind == "d":
        return float(body.split()[1])
    return body


def read_text(path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def bool_text(value: bool) -> str:
    return "true" if value else "false"
