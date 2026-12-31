// SPDX-License-Identifier: GPL-3.0-or-later
//! Kernel version checks for hid-magicmouse USB-C support.

pub type Version = (u32, u32, u32);

pub fn parse_kernel_version(release: &str) -> Version {
    let mut parts = release.trim().splitn(3, '.').map(|part| {
        let digits: String = part.chars().take_while(char::is_ascii_digit).collect();
        digits.parse::<u32>().ok()
    });
    match (parts.next().flatten(), parts.next().flatten()) {
        (Some(major), Some(minor)) => (major, minor, parts.next().flatten().unwrap_or(0)),
        _ => (0, 0, 0),
    }
}

/// The USB-C pad (0x0324) needs the hid-magicmouse id addition.
///
/// Upstream and the stable backports are 6.13 and newer, 6.12.5+, 6.6.66+,
/// and 6.1.120+. Other 6.x branches did not all receive it.
pub fn usbc_supported((major, minor, patch): Version) -> bool {
    match (major, minor) {
        newer if newer >= (6, 13) => true,
        (6, 12) => patch >= 5,
        (6, 6) => patch >= 66,
        (6, 1) => patch >= 120,
        _ => false,
    }
}

pub fn mt2_supported(version: Version) -> bool {
    version >= (5, 15, 0)
}
