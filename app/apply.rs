// SPDX-License-Identifier: GPL-3.0-or-later
//! Choose a backend and apply saved touchpad settings.
//!
//! Plasma is first. On Plasma X11, KWin and xinput are both attempted; success
//! requires at least one of them to change the running session. A kcminputrc
//! write alone is not reported as applied.

use std::path::Path;

use crate::backends::gnome::apply_gnome;
use crate::backends::hyprland::apply_hyprland;
use crate::backends::plasma::apply_plasma;
use crate::backends::x11::apply_x11;
use crate::backends::{ApplyResult, format_apply_report};
use crate::detect::scan_devices;
use crate::model::TouchpadSettings;
use crate::paths::{hypr_config_dir, kcminputrc_path};
use crate::session::{Desktop, Display, Env, desktop_and_display, session_env};
use crate::store::SettingsStore;
use crate::util::{run_cmd, which};

pub fn backends_for(env: &Env) -> &'static [&'static str] {
    match desktop_and_display(env) {
        (Desktop::Plasma, Display::X11) => &["plasma", "x11"],
        (Desktop::Plasma, _) => &["plasma"],
        (Desktop::Hyprland, _) => &["hyprland"],
        (Desktop::Gnome, _) => &["gnome"],
        (Desktop::Unknown, Display::Wayland) if which("hyprctl").is_some() => &["hyprland"],
        (Desktop::Unknown, Display::X11) => &["x11"],
        _ => &[],
    }
}

pub fn apply_touchpad(settings: &TouchpadSettings) -> Vec<ApplyResult> {
    let selected = backends_for(&session_env());
    if selected.is_empty() {
        return vec![ApplyResult::failed(
            "none",
            "No supported desktop session was detected. Settings stay saved until one is.",
        )];
    }
    let apply = |name: &&str| match *name {
        "plasma" => {
            let devices = scan_devices(Path::new("/sys"));
            apply_plasma(settings, &devices, &kcminputrc_path(), &run_cmd)
        }
        "x11" => apply_x11(settings, &run_cmd),
        "gnome" => apply_gnome(settings, &run_cmd),
        _ => apply_hyprland(settings, &hypr_config_dir(), &run_cmd),
    };
    selected.iter().map(apply).collect()
}

pub fn apply_saved(store: &SettingsStore) -> (bool, String) {
    format_apply_report(&apply_touchpad(&store.settings.touchpad))
}
