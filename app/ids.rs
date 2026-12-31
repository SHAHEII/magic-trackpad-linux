// SPDX-License-Identifier: GPL-3.0-or-later
//! Apple Magic Trackpad identifiers.
//!
//! USB and Bluetooth ids match `drivers/hid/hid-ids.h` in Linux (the 2024
//! USB-C model is `0x0324`). Bluetooth vendor `0x004c` is Apple's HID vendor;
//! the original trackpad uses `0x05ac` on Bluetooth as well.

pub const APP_NAME: &str = "Magic Trackpad";
pub const APP_ID: &str = "io.github.shaheii.MagicTrackpad";
pub const AGENT_PATH: &str = "/io/github/shaheii/MagicTrackpad/Agent";
pub const MARKER: &str = "magic-trackpad-managed";

pub const VENDOR_USB: u32 = 0x05AC;
pub const VENDOR_BT: u32 = 0x004C;
pub const PRODUCT_MT1: u32 = 0x030E;
pub const PRODUCT_MT2: u32 = 0x0265;
pub const PRODUCT_USBC: u32 = 0x0324;

/// HID version value from hid-magicmouse.c.
pub const VERSION_MT2_2021: u32 = 0x0110;

const BUS_USB: u32 = 0x0003;
const BUS_BLUETOOTH: u32 = 0x0005;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Generation {
    Mt1,
    Mt2,
    Mt2Year2021,
    UsbC,
    Unknown,
}

impl Generation {
    pub fn key(self) -> &'static str {
        match self {
            Self::Mt1 => "mt1",
            Self::Mt2 => "mt2",
            Self::Mt2Year2021 => "mt2-2021",
            Self::UsbC => "usbc",
            Self::Unknown => "unknown",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Mt1 => "Magic Trackpad 1",
            Self::Mt2 => "Magic Trackpad 2",
            Self::Mt2Year2021 => "Magic Trackpad 2 (2021)",
            Self::UsbC => "Magic Trackpad USB-C",
            Self::Unknown => "Magic Trackpad",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Transport {
    Usb,
    Bluetooth,
    Unknown,
}

impl Transport {
    pub fn key(self) -> &'static str {
        match self {
            Self::Usb => "usb",
            Self::Bluetooth => "bluetooth",
            Self::Unknown => "unknown",
        }
    }

    pub fn from_bustype(bustype: u32) -> Self {
        match bustype {
            BUS_USB => Self::Usb,
            BUS_BLUETOOTH => Self::Bluetooth,
            _ => Self::Unknown,
        }
    }
}

pub fn generation_for(product: u32, version: u32, name: &str) -> Generation {
    let folded = name.to_lowercase();
    match product {
        PRODUCT_USBC => Generation::UsbC,
        PRODUCT_MT1 => Generation::Mt1,
        PRODUCT_MT2 if version == VERSION_MT2_2021 || folded.contains("2021") => {
            Generation::Mt2Year2021
        }
        PRODUCT_MT2 => Generation::Mt2,
        _ if folded.contains("usb-c") || folded.contains("usbc") => Generation::UsbC,
        _ if folded.contains("2021") && folded.contains("trackpad") => Generation::Mt2Year2021,
        _ => Generation::Unknown,
    }
}

pub fn looks_like_magic_trackpad_name(name: &str) -> bool {
    let folded: String = name.to_lowercase().chars().filter(char::is_ascii_alphanumeric).collect();
    folded.contains("magictrackpad") || (folded.contains("apple") && folded.contains("trackpad"))
}

pub fn is_magic_trackpad(vendor: u32, product: u32, name: &str) -> bool {
    match vendor {
        VENDOR_USB | VENDOR_BT => {
            matches!(product, PRODUCT_MT1 | PRODUCT_MT2 | PRODUCT_USBC)
                || looks_like_magic_trackpad_name(name)
        }
        0 => looks_like_magic_trackpad_name(name),
        _ => false,
    }
}
