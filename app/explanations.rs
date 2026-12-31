// SPDX-License-Identifier: GPL-3.0-or-later
//! What each fix does and why, shown under "Show details".

pub fn explanation(key: &str) -> &'static str {
    match key {
        "modprobe" => {
            "Writes /etc/modprobe.d/hid_magicmouse.conf and the live sysfs parameters. \
             scroll_speed (0–63) and scroll_acceleration only change the emulated wheel, and the \
             driver skips that path for Magic Trackpad 2 and the USB-C model (product 0x0265 and \
             0x0324). They still matter for Magic Trackpad 1. emulate_3button splits a click into \
             left, middle, and right from the finger position. On a clickpad that fights \
             libinput's clickfinger method and feels like a jumpy or mis-aimed click, so the \
             recommended value is off. The parameters are world-readable and root-writable; a \
             sysfs write applies immediately, and the conf file applies the next time the module \
             loads. Undo removes the conf file, puts back one you had before, and restores the \
             previous sysfs values."
        }
        "quirks" => {
            "Writes /etc/libinput/local-overrides.quirks. Palm rejection uses the same thresholds \
             as upstream libinput (palm 900, touch size 20:10) because the pad's firmware already \
             drops most false touches; libinput's generic thresholds steal real contacts and the \
             cursor jumps. The 2024 USB-C model also needs AttrPressureRange=3:0 or touches are \
             dropped. Reconnect the trackpad afterwards. Current libinput releases already ship \
             these values, so check Diagnostics first. Your own sections in the file are kept, \
             and undo removes only the ones this app added."
        }
        "udev" => {
            "Writes /etc/udev/rules.d/99-magic-trackpad.rules. USB autosuspend on the Lightning \
             and USB-C models suspends the device mid-gesture; the rules set power/control=on. \
             They also set ID_INPUT_TOUCHPAD for kernels that exposed the pad as a plain mouse, \
             which makes the desktop ignore touchpad settings. Undo deletes the file, puts back \
             one you had before, and reloads udev."
        }
        "bluetooth" => {
            "Merges three keys into /etc/bluetooth/input.conf and keeps a backup for undo. \
             UserspaceHID=false hands Bluetooth HID back to the kernel so hid-magicmouse binds. \
             With the default (userspace UHID) the Apple driver never attaches, so there is no \
             multitouch and no kernel battery supply. It is also the practical fix for the Magic \
             Trackpad 2 disconnect loop: BlueZ retries a battery GET_REPORT forever and the pad \
             drops the link after about 22 seconds (BlueZ issue 2112); kernel HIDP bounds those \
             retries. IdleTimeout=0 stops BlueZ from disconnecting the pad when it sleeps between \
             gestures. ClassicBondedOnly=false lets the original trackpad connect when it does \
             not complete a full bond. Restart bluetooth and pair again after installing. Undo \
             restores the backup."
        }
        _ => "",
    }
}
