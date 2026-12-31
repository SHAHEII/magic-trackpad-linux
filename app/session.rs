// SPDX-License-Identifier: GPL-3.0-or-later
//! Desktop session detection. Plasma is preferred over a nested compositor.

use std::collections::HashMap;
use std::path::Path;

pub type Env = HashMap<String, String>;

pub fn session_env() -> Env {
    std::env::vars_os()
        .map(|(key, value)| {
            (key.to_string_lossy().into_owned(), value.to_string_lossy().into_owned())
        })
        .collect()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Desktop {
    Plasma,
    Hyprland,
    Gnome,
    Unknown,
}

impl Desktop {
    pub fn key(self) -> &'static str {
        match self {
            Self::Plasma => "plasma",
            Self::Hyprland => "hyprland",
            Self::Gnome => "gnome",
            Self::Unknown => "unknown",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Plasma => "KDE Plasma",
            Self::Hyprland => "Hyprland",
            Self::Gnome => "GNOME",
            Self::Unknown => "Unknown desktop",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Display {
    Wayland,
    X11,
    None,
}

impl Display {
    pub fn key(self) -> &'static str {
        match self {
            Self::Wayland => "wayland",
            Self::X11 => "x11",
            Self::None => "none",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Wayland => "Wayland",
            Self::X11 => "X11",
            Self::None => "",
        }
    }
}

fn get<'a>(env: &'a Env, key: &str) -> &'a str {
    env.get(key).map_or("", String::as_str)
}

/// NixOS builds /etc from its configuration, so the app cannot install fixes there.
pub fn is_nixos() -> bool {
    Path::new("/etc/NIXOS").exists()
}

pub fn desktop_and_display(env: &Env) -> (Desktop, Display) {
    let blob = ["XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"]
        .map(|key| get(env, key))
        .join(" ")
        .to_lowercase();
    let session_type = get(env, "XDG_SESSION_TYPE").to_lowercase();
    let display = if session_type == "wayland" || !get(env, "WAYLAND_DISPLAY").is_empty() {
        Display::Wayland
    } else if session_type == "x11" || !get(env, "DISPLAY").is_empty() {
        Display::X11
    } else {
        Display::None
    };
    let desktop =
        if blob.contains("hyprland") || !get(env, "HYPRLAND_INSTANCE_SIGNATURE").is_empty() {
            Desktop::Hyprland
        } else if blob.contains("kde") || blob.contains("plasma") {
            Desktop::Plasma
        } else if blob.contains("gnome")
            || blob.split([':', ' ']).any(|word| word == "ubuntu" || word == "unity")
        {
            Desktop::Gnome
        } else {
            Desktop::Unknown
        };
    (desktop, display)
}

/// True only for a real X11 session.
///
/// Wayland sessions often set DISPLAY for Xwayland. Querying xinput then
/// reports the wrong device, so those sessions are skipped.
pub fn x11_queries_allowed(env: &Env) -> bool {
    get(env, "WAYLAND_DISPLAY").is_empty()
        && get(env, "XDG_SESSION_TYPE").to_lowercase() != "wayland"
        && !get(env, "DISPLAY").is_empty()
}
