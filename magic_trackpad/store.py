# SPDX-License-Identifier: GPL-3.0-or-later
"""JSON settings under $XDG_CONFIG_HOME/magic-trackpad/settings.json."""

from __future__ import annotations

import json
from pathlib import Path

from magic_trackpad.model import AppSettings
from magic_trackpad.paths import settings_path


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else settings_path()
        self.settings = AppSettings()
        self.load()

    def load(self) -> AppSettings:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.settings = AppSettings()
            return self.settings
        self.settings = AppSettings.from_dict(raw)
        return self.settings

    def save(self) -> None:
        self.settings = self.settings.sanitized()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.settings.to_dict(), indent=2) + "\n"
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(payload, encoding="utf-8")
        temporary.replace(self.path)
