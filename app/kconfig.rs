// SPDX-License-Identifier: GPL-3.0-or-later
//! Edit kcminputrc groups without dropping the rest of the file.
//!
//! KWin stores a device at `[Libinput][<vendor>][<product>][<name>]` with
//! decimal vendor and product ids. See kwin `Libinput::Connection::applyDeviceConfig`.

use std::path::Path;

use crate::model::TouchpadSettings;
use crate::util::{read_text, write_text};

pub type Entries = Vec<(&'static str, String)>;

pub fn group_header(vendor: u32, product: u32, name: &str) -> Option<String> {
    (!name.contains([']', '[', '\n'])).then(|| format!("[Libinput][{vendor}][{product}][{name}]"))
}

/// Keys KWin actually reads (device.cpp ConfigKey table).
pub fn plasma_entries(settings: &TouchpadSettings) -> Entries {
    let touch = settings.sanitized();
    let pick = |first: bool, yes: &str, no: &str| if first { yes } else { no }.to_string();
    vec![
        ("Enabled", "true".into()),
        ("TapToClick", touch.tap_to_click.to_string()),
        ("TapAndDrag", touch.tap_and_drag.to_string()),
        ("TapDragLock", touch.tap_drag_lock.to_string()),
        ("NaturalScroll", touch.natural_scroll.to_string()),
        ("DisableWhileTyping", touch.disable_while_typing.to_string()),
        ("PointerAcceleration", format!("{:.3}", touch.pointer_speed)),
        ("PointerAccelerationProfile", pick(touch.adaptive(), "2", "1")),
        ("ScrollMethod", pick(touch.two_finger_scroll, "1", "2")), // 2FG=1, edge=2
        ("ClickMethod", pick(touch.clickfinger(), "2", "1")),
        ("ScrollFactor", format!("{:.3}", touch.scroll_factor)),
    ]
}

pub fn upsert_groups(text: &str, groups: &[(String, Entries)]) -> String {
    let mut remaining: Vec<&(String, Entries)> = groups.iter().collect();
    let mut output: Vec<String> = Vec::new();
    let mut lines = text.lines().peekable();
    while let Some(line) = lines.next() {
        output.push(line.to_string());
        let Some(found) = remaining.iter().position(|(header, _)| header == line.trim()) else {
            continue;
        };
        let (_, entries) = remaining.remove(found);
        let mut seen = Vec::new();
        while let Some(body) = lines.next_if(|next| !(next.starts_with('[') && next.ends_with(']')))
        {
            let key = match body.split_once('=') {
                Some((key, _)) if !body.trim_start().starts_with('#') => key.trim(),
                _ => "",
            };
            match entries.iter().find(|(name, _)| *name == key) {
                Some((name, value)) => {
                    output.push(format!("{name}={value}"));
                    seen.push(*name);
                }
                None => output.push(body.to_string()),
            }
        }
        // Keep the blank line that separates this group from the next one last.
        let blanks = output.iter().rev().take_while(|line| line.trim().is_empty()).count();
        let at = output.len() - blanks;
        let missing = entries.iter().filter(|(name, _)| !seen.contains(name));
        output.splice(at..at, missing.map(|(name, value)| format!("{name}={value}")));
    }
    if !remaining.is_empty() && output.last().is_some_and(|line| !line.trim().is_empty()) {
        output.push(String::new());
    }
    for (header, entries) in remaining {
        output.push(header.clone());
        output.extend(entries.iter().map(|(name, value)| format!("{name}={value}")));
        output.push(String::new());
    }
    output.join("\n").trim_end().to_string() + "\n"
}

pub fn write_kcminputrc(path: &Path, groups: &[(String, Entries)]) -> std::io::Result<()> {
    write_text(path, &upsert_groups(&read_text(path), groups))
}
