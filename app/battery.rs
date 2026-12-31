// SPDX-License-Identifier: GPL-3.0-or-later
//! Battery from power_supply sysfs.
//!
//! hid-magicmouse registers a HID power supply. A capacity of 0 with status
//! Unknown is the known kernel regression where the supply is created but the
//! report is never read; that is not a real empty battery.

use std::path::Path;

use crate::detect::{entries, file_name};
use crate::util::read_text;

#[derive(Clone, Debug, Default)]
pub struct BatteryReading {
    pub name: String,
    pub percent: Option<i64>,
    pub status: String,
    pub device_path: String,
    pub unreliable_zero: bool,
}

/// Returns the usable percentage, and whether it was the kernel's false zero.
pub fn interpret_capacity(percent: Option<i64>, status: &str) -> (Option<i64>, bool) {
    let unknown = matches!(status.trim().to_lowercase().as_str(), "" | "unknown");
    if percent == Some(0) && unknown { (None, true) } else { (percent, false) }
}

pub fn scan_batteries(sysfs: &Path) -> Vec<BatteryReading> {
    let mut readings = Vec::new();
    for entry in entries(&sysfs.join("class/power_supply")) {
        let text = |name: &str| read_text(&entry.join(name)).trim().to_string();
        if text("scope").to_lowercase() == "system" {
            continue;
        }
        let status = text("status");
        let capacity = text("capacity").parse::<f64>().ok().map(|value| value as i64);
        let (percent, unreliable_zero) =
            interpret_capacity(capacity.filter(|value| (0..=100).contains(value)), &status);
        let device = entry.join("device").canonicalize();
        readings.push(BatteryReading {
            name: file_name(&entry),
            percent,
            status,
            device_path: device.map(|path| path.display().to_string()).unwrap_or_default(),
            unreliable_zero,
        });
    }
    readings
}

pub fn match_battery<'a>(
    uniq: &str,
    hid_path: &str,
    readings: &'a [BatteryReading],
) -> Option<&'a BatteryReading> {
    let compact = uniq.to_lowercase().replace([':', '-'], "");
    let direct = readings.iter().find(|reading| {
        let blob = format!("{} {}", reading.name, reading.device_path).to_lowercase();
        let device = &reading.device_path;
        (!compact.is_empty() && blob.replace([':', '-'], "").contains(&compact))
            || (!hid_path.is_empty()
                && !device.is_empty()
                && (device.contains(hid_path) || hid_path.contains(device.as_str())))
    });
    direct.or_else(|| {
        let mut hid = readings.iter().filter(|reading| reading.name.starts_with("hid-"));
        let only = hid.next().filter(|_| hid.next().is_none());
        only.filter(|_| !uniq.is_empty() || !hid_path.is_empty())
    })
}
