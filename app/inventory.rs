// SPDX-License-Identifier: GPL-3.0-or-later
//! Combine kernel devices, BlueZ devices, and battery readings into one view.

use crate::battery::{BatteryReading, match_battery};
use crate::detect::DetectedDevice;
use crate::ids::looks_like_magic_trackpad_name;
use crate::ids::{Generation, Transport, generation_for, is_magic_trackpad};

#[derive(Clone, Debug, Default, PartialEq)]
pub struct BlueZView {
    pub path: String,
    pub address: String,
    pub name: String,
    pub paired: bool,
    pub connected: bool,
    pub trusted: bool,
    pub vendor: u32,
    pub product: u32,
    pub battery: Option<i64>,
}

impl BlueZView {
    pub fn is_pad(&self) -> bool {
        is_magic_trackpad(self.vendor, self.product, &self.name)
    }

    pub fn might_be_pad(&self) -> bool {
        self.is_pad() || self.name.to_lowercase().contains("trackpad")
    }

    pub fn title(&self) -> &str {
        if self.name.is_empty() { &self.address } else { &self.name }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct DeviceView {
    pub name: String,
    pub generation: Generation,
    pub transport: Transport,
    pub connected: bool,
    pub address: String,
    pub driver: String,
    pub battery_percent: Option<i64>,
    /// sysfs | bluez | ""
    pub battery_source: &'static str,
    pub battery_status: String,
    pub unreliable_zero: bool,
}

impl DeviceView {
    pub fn charging(&self) -> bool {
        self.battery_status.eq_ignore_ascii_case("charging")
    }

    /// The level, only while it means something.
    pub fn live_percent(&self) -> Option<i64> {
        self.battery_percent.filter(|_| self.connected)
    }

    /// Identifies a pad across refreshes.
    pub fn key(&self) -> &str {
        if self.address.is_empty() { &self.name } else { &self.address }
    }
}

fn from_hid(
    device: &DetectedDevice,
    battery: Option<&BatteryReading>,
    bluez: Option<&BlueZView>,
) -> DeviceView {
    let mut percent = battery.and_then(|battery| battery.percent);
    let mut source = if percent.is_some() { "sysfs" } else { "" };
    let unreliable = battery.is_some_and(|battery| battery.unreliable_zero);
    if percent.is_none() {
        let reported = bluez.and_then(|bluez| bluez.battery);
        percent = reported.filter(|level| !(*level == 0 && unreliable));
        source = if percent.is_some() { "bluez" } else { "" };
    }
    let mut address = device.uniq.clone();
    if let (true, Some(bluez)) = (address.is_empty(), bluez) {
        address = bluez.address.clone();
    }
    DeviceView {
        name: device.name.clone(),
        generation: device.generation,
        transport: match device.transport {
            Transport::Unknown if bluez.is_some() => Transport::Bluetooth,
            known => known,
        },
        connected: true,
        address,
        driver: device.driver.clone(),
        battery_percent: percent,
        battery_source: source,
        battery_status: battery.map(|battery| battery.status.clone()).unwrap_or_default(),
        unreliable_zero: unreliable && percent.is_none(),
    }
}

fn from_bluez(device: &BlueZView) -> DeviceView {
    DeviceView {
        name: if device.name.is_empty() { "Magic Trackpad".into() } else { device.name.clone() },
        generation: generation_for(device.product, 0, &device.name),
        transport: Transport::Bluetooth,
        connected: device.connected,
        address: device.address.clone(),
        driver: String::new(),
        battery_percent: device.battery,
        battery_source: if device.battery.is_some() { "bluez" } else { "" },
        battery_status: String::new(),
        unreliable_zero: false,
    }
}

pub fn build_inventory(
    hid: &[DetectedDevice],
    bluez: &[BlueZView],
    batteries: &[BatteryReading],
) -> Vec<DeviceView> {
    let mut used = Vec::new();
    let mut views = Vec::new();
    for device in hid {
        let same = bluez.iter().find(|item| {
            !item.address.is_empty() && item.address.eq_ignore_ascii_case(&device.uniq)
        });
        used.extend(same.map(|item| &item.address));
        views.push(from_hid(
            device,
            match_battery(&device.uniq, &device.hid_path, batteries),
            same,
        ));
    }
    let others = bluez.iter().filter(|item| {
        !used.contains(&&item.address)
            && (item.is_pad() || looks_like_magic_trackpad_name(&item.name))
    });
    views.extend(others.map(from_bluez));
    views
}

/// Tooltip and menu text: exact percent and connection type when known.
pub fn status_line(view: Option<&DeviceView>) -> String {
    let Some(view) = view.filter(|view| view.connected) else {
        return "Magic Trackpad — disconnected".into();
    };
    let battery = match view.battery_percent {
        Some(percent) => format!("{percent}%"),
        None if view.generation == Generation::Mt1 => "AA batteries".into(),
        None => "battery unknown".into(),
    };
    let connection = match view.transport {
        Transport::Usb => "USB",
        Transport::Bluetooth => "Bluetooth",
        Transport::Unknown => "connection unknown",
    };
    let mut parts = vec![view.generation.label(), &battery, connection];
    if view.charging() {
        parts.push("Charging");
    } else if view.battery_status.eq_ignore_ascii_case("full") {
        parts.push("Full");
    }
    parts.join(" · ")
}

/// The pad the tray shows: a connected one first, USB before Bluetooth.
pub fn primary_device(views: &[DeviceView]) -> Option<&DeviceView> {
    let usb = |view: &&DeviceView| view.connected && view.transport == Transport::Usb;
    views
        .iter()
        .find(usb)
        .or_else(|| views.iter().find(|view| view.connected))
        .or_else(|| views.first())
}
