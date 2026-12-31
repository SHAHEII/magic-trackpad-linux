// SPDX-License-Identifier: GPL-3.0-or-later
//! KDE Plasma: KWin InputDevice properties over the user bus, plus kcminputrc.
//!
//! Live changes go through `busctl set-property` on `org.kde.KWin.InputDevice`.
//! KWin writes kcminputrc itself when a property sticks. We also write the same
//! keys so a pad that connects later picks them up from
//! `[Libinput][vendor][product][name]`. Setting only the desired scroll method,
//! click method, and accel profile to true matches KWin's setters: setting the
//! other value to false would flip the option.

use std::path::Path;

use super::ApplyResult;
use crate::detect::DetectedDevice;
use crate::ids::is_magic_trackpad;
use crate::kconfig::{group_header, plasma_entries, write_kcminputrc};
use crate::model::TouchpadSettings;
use crate::util::{BusValue, Runner, argv, parse_busctl_value};

const INTERFACE: &str = "org.kde.KWin.InputDevice";
const SERVICE: &str = "org.kde.KWin";
const MANAGER_PATH: &str = "/org/kde/KWin/InputDevice";

/// Property name, D-Bus type, and value for every setting.
pub fn live_properties(settings: &TouchpadSettings) -> Vec<(&'static str, &'static str, String)> {
    let touch = settings.sanitized();
    let on = || "true".to_string();
    vec![
        ("tapToClick", "b", touch.tap_to_click.to_string()),
        ("tapAndDrag", "b", touch.tap_and_drag.to_string()),
        ("tapDragLock", "b", touch.tap_drag_lock.to_string()),
        ("naturalScroll", "b", touch.natural_scroll.to_string()),
        ("disableWhileTyping", "b", touch.disable_while_typing.to_string()),
        ("pointerAcceleration", "d", format!("{:.3}", touch.pointer_speed)),
        ("scrollFactor", "d", format!("{:.3}", touch.scroll_factor)),
        (if touch.two_finger_scroll { "scrollTwoFinger" } else { "scrollEdge" }, "b", on()),
        (
            if touch.clickfinger() { "clickMethodClickfinger" } else { "clickMethodAreas" },
            "b",
            on(),
        ),
        (
            if touch.adaptive() {
                "pointerAccelerationProfileAdaptive"
            } else {
                "pointerAccelerationProfileFlat"
            },
            "b",
            on(),
        ),
    ]
}

fn get(run: Runner, path: &str, interface: &str, name: &str) -> Result<Option<BusValue>, String> {
    let result = run(&argv(&["busctl", "--user", "get-property", SERVICE, path, interface, name]));
    if result.ok() { Ok(parse_busctl_value(&result.stdout)) } else { Err(result.detail()) }
}

pub fn apply_plasma(
    settings: &TouchpadSettings,
    devices: &[DetectedDevice],
    kcminputrc: &Path,
    run: Runner,
) -> ApplyResult {
    let mut result = ApplyResult::new("plasma");
    let mut names: Vec<(u32, u32, String)> = Vec::new();
    let sysnames =
        match get(run, MANAGER_PATH, "org.kde.KWin.InputDeviceManager", "devicesSysNames") {
            Ok(Some(BusValue::List(names))) => names,
            Ok(_) => Vec::new(),
            Err(detail) => {
                result.errors.push(format!("KWin InputDevice list failed: {detail}"));
                Vec::new()
            }
        };
    for sysname in sysnames.iter().filter(|name| !name.is_empty() && !name.contains('/')) {
        let path = format!("{MANAGER_PATH}/{sysname}");
        let read = |name: &str| get(run, &path, INTERFACE, name).ok().flatten();
        let (Some(BusValue::Int(vendor)), Some(BusValue::Int(product))) =
            (read("vendor"), read("product"))
        else {
            continue;
        };
        let (vendor, product) = (vendor as u32, product as u32);
        let name = match read("name") {
            Some(BusValue::Text(name)) => name,
            _ => String::new(),
        };
        if !is_magic_trackpad(vendor, product, &name) {
            continue;
        }
        let title = if name.is_empty() { sysname.clone() } else { name.clone() };
        names.push((vendor, product, name));
        let failures = result.errors.len();
        for (property, kind, value) in live_properties(settings) {
            let set = run(&argv(&[
                "busctl",
                "--user",
                "set-property",
                SERVICE,
                &path,
                INTERFACE,
                property,
                kind,
                &value,
            ]));
            if set.ok() {
                result.applied.push(format!("{title}: {property}"));
            } else {
                let detail = set.detail();
                result.errors.push(format!("KWin refused {property} on {title}: {detail}"));
            }
        }
        result.ok |= result.errors.len() == failures;
    }

    for device in devices {
        if names.iter().all(|(_, _, name)| *name != device.name) {
            names.push((device.vendor, device.product, device.name.clone()));
        }
    }
    let mut groups = Vec::new();
    for (vendor, product, name) in &names {
        match group_header(*vendor, *product, name) {
            Some(header) => groups.push((header, plasma_entries(settings))),
            None => result.warnings.push(format!(
                "Skipped kcminputrc for '{name}' because the name contains brackets."
            )),
        }
    }
    if !groups.is_empty() {
        match write_kcminputrc(kcminputrc, &groups) {
            Ok(()) => result.persisted = true,
            Err(error) => result.errors.push(format!("Could not write kcminputrc: {error}")),
        }
    } else if names.is_empty() {
        result.warnings.push(
            "No Magic Trackpad was found in KWin or sysfs, so kcminputrc was not changed.".into(),
        );
    }
    if !result.ok && result.persisted {
        result
            .warnings
            .push("kcminputrc was updated. KWin reads it when the device appears.".into());
    }
    result
}
