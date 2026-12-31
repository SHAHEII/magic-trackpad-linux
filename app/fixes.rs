// SPDX-License-Identifier: GPL-3.0-or-later
//! Root-level fix file contents and the merges into files the user may own.
//!
//! * hid-magicmouse parameters (scroll emulation only affects Trackpad 1)
//! * libinput local-overrides.quirks for palm rejection and the USB-C pressure range
//! * udev rules that disable USB autosuspend and mark the devices as touchpads
//! * BlueZ input.conf so the kernel driver binds and the link is not dropped

use regex_lite::Regex;

use crate::ids::{MARKER, PRODUCT_USBC};
use crate::model::KernelSettings;

pub const QUIRKS_TEXT: &str = include_str!("../share/fixes/local-overrides.quirks");
pub const QUIRKS_END: &str = "# magic-trackpad-managed-end\n";
pub const UDEV_TEXT: &str = include_str!("../share/fixes/99-magic-trackpad.rules");

pub const BLUETOOTH_KEYS: [(&str, &str); 3] =
    [("UserspaceHID", "false"), ("IdleTimeout", "0"), ("ClassicBondedOnly", "false")];

/// Module parameters in the order the driver documents them.
pub fn parameter_values(settings: &KernelSettings) -> [(&'static str, String); 4] {
    let kernel = settings.sanitized();
    let flag = |on: bool| u8::from(on).to_string();
    [
        ("scroll_speed", kernel.scroll_speed.to_string()),
        ("scroll_acceleration", flag(kernel.scroll_acceleration)),
        ("emulate_3button", flag(kernel.emulate_3button)),
        ("emulate_scroll_wheel", flag(kernel.emulate_scroll_wheel)),
    ]
}

pub fn modprobe_text(settings: &KernelSettings) -> String {
    let options = parameter_values(settings).map(|(name, value)| format!("{name}={value}"));
    format!(
        "# {MARKER}\n\
         # hid-magicmouse parameters.\n\
         # scroll_speed and scroll_acceleration apply to Magic Trackpad 1 (and Magic Mouse).\n\
         # Magic Trackpad 2 and USB-C ignore emulate_scroll_wheel; libinput scrolls those.\n\
         # emulate_3button=0 avoids the kernel splitting clicks by X position.\n\
         options hid_magicmouse {}\n",
        options.join(" ")
    )
}

fn set_ini_key(lines: &[&str], key: &str, value: &str) -> Vec<String> {
    let mut replaced = false;
    let mut output = Vec::new();
    for line in lines {
        let stripped = line.trim();
        let commented = stripped.starts_with('#');
        let body = stripped.strip_prefix('#').unwrap_or(stripped);
        let body = body.strip_prefix(' ').filter(|_| commented).unwrap_or(body);
        // "UserspaceHID = true" is valid too, so compare the key alone.
        if body.split_once('=').is_none_or(|(name, _)| name.trim_end() != key) {
            output.push(line.to_string());
        } else if !replaced {
            output.push(format!("{key}={value}"));
            replaced = true;
        } else if commented {
            output.push(line.to_string());
        }
    }
    if !replaced {
        output.push(format!("{key}={value}"));
    }
    output
}

/// Set the three BlueZ keys inside [General], preserving other sections.
pub fn merge_input_conf(text: &str) -> String {
    let mut body = text.replace("\r\n", "\n");
    if !body.contains(MARKER) {
        body = format!("# {MARKER}\n{body}");
    }
    if !body.split('\n').any(|line| line.trim() == "[General]") {
        body = format!("{}\n\n[General]", body.strip_suffix('\n').unwrap_or(&body));
    }
    let lines: Vec<&str> = body.split('\n').collect();
    let start = lines.iter().position(|line| line.trim() == "[General]").unwrap_or(0) + 1;
    let is_section = |line: &&str| line.trim().starts_with('[') && line.trim().ends_with(']');
    let end = lines[start..].iter().position(is_section).map_or(lines.len(), |at| start + at);
    let mut section: Vec<String> = lines[start..end].iter().map(|line| line.to_string()).collect();
    for (key, value) in BLUETOOTH_KEYS {
        let current: Vec<&str> = section.iter().map(String::as_str).collect();
        section = set_ini_key(&current, key, value);
    }
    let own = |part: &[&str]| part.iter().map(|line| line.to_string()).collect::<Vec<_>>();
    let mut rendered = [own(&lines[..start]), section, own(&lines[end..])].concat().join("\n");
    if !rendered.ends_with('\n') {
        rendered.push('\n');
    }
    rendered
}

/// The rest of the file when our block is in it, or None.
///
/// libinput reads a single local-overrides.quirks, so our sections share the
/// file with whatever the user wrote. Version 1.0 had no end marker; its text
/// is matched exactly.
pub fn without_our_quirks(text: &str) -> Option<String> {
    let (before, after) = text.split_once(QUIRKS_TEXT)?;
    let after = after.strip_prefix(QUIRKS_END).unwrap_or(after);
    let rest = format!("{before}{after}");
    let rest = rest.trim_matches('\n');
    Some(if rest.is_empty() { String::new() } else { format!("{rest}\n") })
}

/// Put our sections first. libinput lets later sections win, so the user's do.
pub fn merge_quirks(text: &str) -> String {
    let rest = without_our_quirks(text).unwrap_or_else(|| text.to_string());
    let rest = rest.trim_matches('\n');
    let user = if rest.is_empty() { String::new() } else { format!("\n{rest}\n") };
    format!("{QUIRKS_TEXT}{QUIRKS_END}{user}")
}

/// True when a quirks file has a usable section for this product id.
pub fn quirks_cover(text: &str, product: u32) -> bool {
    let matches =
        Regex::new(&format!(r"(?mi)^MatchProduct=.*0x{product:04x}\b")).expect("valid regex");
    let pressure = Regex::new(r"(?m)^AttrPressureRange=").expect("valid regex");
    let mut sections = vec![String::new()];
    for line in text.lines() {
        if line.starts_with('[') {
            sections.push(String::new());
        }
        let section = sections.last_mut().expect("never empty");
        section.push_str(line);
        section.push('\n');
    }
    sections.iter().any(|section| {
        matches.is_match(section) && (product != PRODUCT_USBC || pressure.is_match(section))
    })
}

/// The BlueZ keys that input.conf does not set the way the fix does.
pub fn missing_bluetooth_keys(text: &str) -> Vec<&'static str> {
    let compact = text.replace(' ', "");
    let set = |key: &str, value: &str| compact.lines().any(|line| line == format!("{key}={value}"));
    let missing = BLUETOOTH_KEYS.iter().filter(|(key, value)| !set(key, value));
    missing.map(|(key, _)| *key).collect()
}

pub fn is_managed(text: &str) -> bool {
    text.contains(MARKER)
}
