// SPDX-License-Identifier: GPL-3.0-or-later
//! Kernel uevent filter used to reapply settings on hotplug.

pub fn uevent_relevant(blob: &[u8]) -> bool {
    let text = String::from_utf8_lossy(blob);
    let field = |name: &str| {
        text.split(['\0', '\n']).find_map(|line| line.strip_prefix(name)?.strip_prefix('='))
    };
    let known_action = matches!(
        field("ACTION").unwrap_or(""),
        "" | "add" | "remove" | "change" | "bind" | "unbind"
    );
    match field("SUBSYSTEM") {
        Some("hid" | "power_supply" | "bluetooth") => known_action,
        Some("input" | "usb") => {
            let folded = text.to_lowercase();
            let interesting = [
                "trackpad",
                "05ac",
                "004c",
                "0265",
                "0324",
                "030e",
                "magicmouse",
                "hid",
                "power_supply",
                "bluetooth",
            ];
            known_action && interesting.iter().any(|token| folded.contains(token))
        }
        _ => false,
    }
}
