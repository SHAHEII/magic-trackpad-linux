# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply results. ``ok`` is true only when the live settings were changed."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ApplyResult:
    backend: str
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    persisted: bool = False


def format_apply_report(saved: bool, results: list[ApplyResult]) -> tuple[bool, str]:
    ok = any(result.ok for result in results)
    lines: list[str] = []
    if saved:
        lines.append("Settings saved.")
    lines.append("Applied." if ok else "Could not apply.")
    if not results:
        lines.append("No desktop backend was selected.")
    for result in results:
        lines.append(f"{result.backend}: {'ok' if result.ok else 'failed'}")
        lines.extend(f"  {error}" for error in result.errors)
        lines.extend(f"  {warning}" for warning in result.warnings)
        if result.persisted and not result.ok:
            lines.append("  Saved for the next session, but the running desktop was not changed.")
    return ok, "\n".join(lines)
