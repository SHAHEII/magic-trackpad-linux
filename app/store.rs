// SPDX-License-Identifier: GPL-3.0-or-later
//! JSON settings under `$XDG_CONFIG_HOME/magic-trackpad/settings.json`.

use std::path::PathBuf;

use crate::model::AppSettings;
use crate::paths::settings_path;
use crate::util::{read_text, write_text};

pub struct SettingsStore {
    pub path: PathBuf,
    pub settings: AppSettings,
}

impl SettingsStore {
    pub fn open() -> Self {
        Self::at(settings_path())
    }

    pub fn at(path: PathBuf) -> Self {
        let settings = AppSettings::from_json(&read_text(&path));
        Self { path, settings }
    }

    pub fn save(&mut self) -> std::io::Result<()> {
        self.settings = self.settings.sanitized();
        let temporary = self.path.with_extension("json.tmp");
        write_text(&temporary, &self.settings.to_json())?;
        std::fs::rename(&temporary, &self.path)
    }
}
