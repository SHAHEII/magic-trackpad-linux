// SPDX-License-Identifier: GPL-3.0-or-later
//! GNOME touchpad settings via gsettings.
//!
//! The schema has no scroll-factor key. Scroll speed is reported as unsupported
//! instead of being silently dropped when it is not the default.

use super::ApplyResult;
use crate::model::TouchpadSettings;
use crate::util::{Runner, argv};

const SCHEMA: &str = "org.gnome.desktop.peripherals.touchpad";

pub fn planned_values(settings: &TouchpadSettings) -> Vec<(&'static str, String)> {
    let touch = settings.sanitized();
    vec![
        ("tap-to-click", touch.tap_to_click.to_string()),
        ("natural-scroll", touch.natural_scroll.to_string()),
        ("two-finger-scrolling-enabled", touch.two_finger_scroll.to_string()),
        ("edge-scrolling-enabled", (!touch.two_finger_scroll).to_string()),
        ("click-method", if touch.clickfinger() { "fingers" } else { "areas" }.into()),
        ("tap-and-drag", touch.tap_and_drag.to_string()),
        ("tap-and-drag-lock", touch.tap_drag_lock.to_string()),
        ("disable-while-typing", touch.disable_while_typing.to_string()),
        ("speed", format!("{:.2}", touch.pointer_speed)),
        ("accel-profile", touch.accel_profile),
    ]
}

pub fn apply_gnome(settings: &TouchpadSettings, run: Runner) -> ApplyResult {
    let listed = run(&argv(&["gsettings", "list-keys", SCHEMA]));
    if listed.code == 127 {
        return ApplyResult::failed("gnome", "gsettings is not installed.");
    }
    if !listed.ok() {
        let error = format!("gsettings list-keys failed: {}", listed.detail());
        return ApplyResult::failed("gnome", error);
    }
    let keys: Vec<&str> = listed.stdout.lines().map(str::trim).collect();
    let mut result = ApplyResult::new("gnome");
    for (key, value) in planned_values(settings) {
        if !keys.contains(&key) {
            if key != "edge-scrolling-enabled" {
                result.warnings.push(format!("GNOME schema has no {key} key."));
            }
            continue;
        }
        let set = run(&argv(&["gsettings", "set", SCHEMA, key, &value]));
        if set.ok() {
            result.applied.push(format!("{key}={value}"));
        } else {
            result.errors.push(format!("gsettings set {key} failed: {}", set.detail()));
        }
    }
    if !keys.contains(&"scroll-factor") && (settings.scroll_factor - 1.0).abs() > 0.001 {
        result.warnings.push(
            "GNOME's touchpad schema has no scroll-speed key; scroll speed was not changed.".into(),
        );
    }
    result.ok = result.errors.is_empty() && !result.applied.is_empty();
    result
}
