// SPDX-License-Identifier: GPL-3.0-or-later
//! Find Magic Trackpads from sysfs. This module never opens a display.

use std::path::{Path, PathBuf};

use crate::ids::{Generation, Transport, generation_for, is_magic_trackpad};
use crate::util::read_text;

#[derive(Clone, Debug)]
pub struct DetectedDevice {
    pub name: String,
    pub vendor: u32,
    pub product: u32,
    pub version: u32,
    pub transport: Transport,
    pub generation: Generation,
    pub uniq: String,
    pub driver: String,
    pub hid_path: String,
    pub event_node: String,
}

/// The device and its parents.
///
/// `/sys/class/input/eventN/device` is a symlink. Its lexical parents are not
/// the parents of the real device, so it is resolved before walking up.
fn ancestry(start: &Path) -> Vec<PathBuf> {
    let real = start.canonicalize().unwrap_or_else(|_| start.to_path_buf());
    real.ancestors().take(8).map(Path::to_path_buf).collect()
}

fn is_hid(path: &Path) -> bool {
    read_text(&path.join("uevent")).contains("HID_ID=")
}

fn driver_name(start: &Path) -> String {
    for current in ancestry(start) {
        if let Ok(target) = std::fs::read_link(current.join("driver")) {
            return target.file_name().unwrap_or_default().to_string_lossy().into_owned();
        }
        if is_hid(&current) {
            break; // An unbound HID device; its USB parent has another driver.
        }
    }
    String::new()
}

fn hid_device(start: &Path) -> String {
    let found = ancestry(start).into_iter().find(|path| is_hid(path));
    found.unwrap_or_else(|| start.to_path_buf()).display().to_string()
}

/// Directory entries sorted by name.
pub fn entries(dir: &Path) -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> =
        std::fs::read_dir(dir).into_iter().flatten().flatten().map(|entry| entry.path()).collect();
    found.sort();
    found
}

pub fn file_name(path: &Path) -> String {
    path.file_name().unwrap_or_default().to_string_lossy().into_owned()
}

pub fn scan_devices(sysfs: &Path) -> Vec<DetectedDevice> {
    let mut found: Vec<DetectedDevice> = Vec::new();
    let mut seen = Vec::new();
    for event in entries(&sysfs.join("class/input")) {
        let event_node = file_name(&event);
        if !event_node.starts_with("event") {
            continue;
        }
        let dev = event.join("device");
        let text = |name: &str| read_text(&dev.join(name)).trim().to_string();
        let id = |name: &str| u32::from_str_radix(&text(name), 16).unwrap_or(0);
        let name = text("name");
        let (vendor, product, version) = (id("id/vendor"), id("id/product"), id("id/version"));
        if !is_magic_trackpad(vendor, product, &name) {
            continue;
        }
        let uniq = text("uniq");
        let key = (vendor, product, if uniq.is_empty() { name.clone() } else { uniq.clone() });
        if seen.contains(&key) {
            continue;
        }
        seen.push(key);
        let mut transport = Transport::from_bustype(id("id/bustype"));
        if transport == Transport::Unknown {
            let phys = text("phys").to_lowercase();
            if phys.contains("usb") {
                transport = Transport::Usb;
            } else if phys.contains("bluetooth") || phys.contains("bt") {
                transport = Transport::Bluetooth;
            }
        }
        found.push(DetectedDevice {
            generation: generation_for(product, version, &name),
            name: if name.is_empty() { "Magic Trackpad".into() } else { name },
            vendor,
            product,
            version,
            transport,
            uniq,
            driver: driver_name(&dev),
            hid_path: hid_device(&dev),
            event_node,
        });
    }
    found
}
