// SPDX-License-Identifier: GPL-3.0-or-later
//! Login autostart for the tray. Uses XDG autostart so the desktop environment is set.

use std::io;
use std::path::Path;

use crate::ids::{APP_ID, APP_NAME};
use crate::util::{read_text, which, write_text};

/// The command that starts this app, without arguments.
pub fn launch_command() -> String {
    match which("magic-trackpad") {
        // A store path is garbage collected after an upgrade. Look it up at login.
        Some(path) if path.starts_with("/nix/store") => "magic-trackpad".into(),
        Some(path) => path.display().to_string(),
        None => std::env::current_exe()
            .map_or_else(|_| "magic-trackpad".into(), |path| path.display().to_string()),
    }
}

pub fn autostart_desktop() -> String {
    format!(
        "[Desktop Entry]\n\
         Type=Application\n\
         Version=1.0\n\
         Name={APP_NAME}\n\
         Comment=Trackpad battery tray and reconnect helper\n\
         Exec={} --tray\n\
         Icon={APP_ID}\n\
         Terminal=false\n\
         Categories=Settings;HardwareSettings;\n\
         X-GNOME-Autostart-enabled=true\n",
        launch_command()
    )
}

pub fn set_autostart(path: &Path, on: bool) -> io::Result<()> {
    if on {
        return write_text(path, &autostart_desktop());
    }
    match std::fs::remove_file(path) {
        Err(error) if error.kind() != io::ErrorKind::NotFound => Err(error),
        _ => Ok(()),
    }
}

pub fn autostart_enabled(path: &Path) -> bool {
    let text = read_text(path);
    text.contains("magic-trackpad") || text.contains("magic_trackpad")
}
