// SPDX-License-Identifier: GPL-3.0-or-later
//! User settings. Desktop scroll speed is separate from the kernel module.

use serde::Serialize;
use serde_json::{Map, Value};

pub const DEFAULT_ACCENT: &str = "#a855f7";

/// Returns `#rrggbb`, or None when the text is not a colour.
pub fn parse_accent(value: &str) -> Option<String> {
    let text = value.trim().to_lowercase();
    let digits = text.strip_prefix('#').unwrap_or(&text);
    (digits.len() == 6 && digits.bytes().all(|byte| byte.is_ascii_hexdigit()))
        .then(|| format!("#{digits}"))
}

pub fn normalize_accent(value: &str) -> String {
    parse_accent(value).unwrap_or_else(|| DEFAULT_ACCENT.to_string())
}

fn one_of(value: &str, allowed: &[&str]) -> String {
    let known = allowed.iter().find(|item| **item == value);
    known.unwrap_or(&allowed[0]).to_string()
}

fn clamp(value: f64, low: f64, high: f64) -> f64 {
    if value.is_nan() { low } else { value.clamp(low, high) }
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct TouchpadSettings {
    pub tap_to_click: bool,
    pub natural_scroll: bool,
    pub two_finger_scroll: bool,
    /// clickfinger | areas
    pub click_method: String,
    pub tap_and_drag: bool,
    pub tap_drag_lock: bool,
    pub disable_while_typing: bool,
    /// libinput accel speed, -1..1
    pub pointer_speed: f64,
    /// adaptive | flat
    pub accel_profile: String,
    pub scroll_factor: f64,
}

impl Default for TouchpadSettings {
    fn default() -> Self {
        Self {
            tap_to_click: true,
            natural_scroll: true,
            two_finger_scroll: true,
            click_method: "clickfinger".into(),
            tap_and_drag: true,
            tap_drag_lock: false,
            disable_while_typing: true,
            pointer_speed: 0.0,
            accel_profile: "adaptive".into(),
            scroll_factor: 1.0,
        }
    }
}

impl TouchpadSettings {
    pub fn sanitized(&self) -> Self {
        Self {
            click_method: one_of(&self.click_method, &["clickfinger", "areas"]),
            pointer_speed: clamp(self.pointer_speed, -1.0, 1.0),
            accel_profile: one_of(&self.accel_profile, &["adaptive", "flat"]),
            scroll_factor: clamp(self.scroll_factor, 0.1, 5.0),
            ..self.clone()
        }
    }

    pub fn clickfinger(&self) -> bool {
        self.click_method == "clickfinger"
    }

    pub fn adaptive(&self) -> bool {
        self.accel_profile == "adaptive"
    }
}

/// hid-magicmouse parameters. scroll_* affect Magic Trackpad 1 only.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct KernelSettings {
    pub scroll_speed: i64,
    pub scroll_acceleration: bool,
    pub emulate_3button: bool,
    pub emulate_scroll_wheel: bool,
}

impl Default for KernelSettings {
    fn default() -> Self {
        Self {
            scroll_speed: 45,
            scroll_acceleration: true,
            emulate_3button: false,
            emulate_scroll_wheel: true,
        }
    }
}

impl KernelSettings {
    pub fn sanitized(&self) -> Self {
        Self { scroll_speed: self.scroll_speed.clamp(0, 63), ..self.clone() }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct AppSettings {
    pub touchpad: TouchpadSettings,
    pub kernel: KernelSettings,
    pub low_battery_percent: i64,
    pub notify_low_battery: bool,
    pub close_to_tray: bool,
    pub start_at_login: bool,
    pub reapply_on_connect: bool,
    /// automatic | legacy | justworks
    pub pairing_mode: String,
    pub accent_color: String,
    pub version: u32,
}

impl Default for AppSettings {
    fn default() -> Self {
        Self {
            touchpad: TouchpadSettings::default(),
            kernel: KernelSettings::default(),
            low_battery_percent: 15,
            notify_low_battery: true,
            close_to_tray: true,
            start_at_login: false,
            reapply_on_connect: true,
            pairing_mode: "automatic".into(),
            accent_color: DEFAULT_ACCENT.into(),
            version: 1,
        }
    }
}

/// Reads one key at a time, so a single bad value does not lose the others.
struct Fields<'a>(Option<&'a Map<String, Value>>);

impl Fields<'_> {
    fn get(&self, key: &str) -> Option<&Value> {
        self.0.and_then(|map| map.get(key))
    }

    fn flag(&self, key: &str, default: bool) -> bool {
        match self.get(key) {
            Some(Value::Bool(value)) => *value,
            Some(Value::Number(value)) => value.as_f64() != Some(0.0),
            _ => default,
        }
    }

    fn number(&self, key: &str, default: f64) -> f64 {
        self.get(key).and_then(Value::as_f64).unwrap_or(default)
    }

    fn text(&self, key: &str, default: &str) -> String {
        self.get(key).and_then(Value::as_str).unwrap_or(default).to_string()
    }
}

impl AppSettings {
    pub fn sanitized(&self) -> Self {
        Self {
            touchpad: self.touchpad.sanitized(),
            kernel: self.kernel.sanitized(),
            low_battery_percent: self.low_battery_percent.clamp(1, 50),
            pairing_mode: one_of(&self.pairing_mode, &["automatic", "legacy", "justworks"]),
            accent_color: normalize_accent(&self.accent_color),
            ..self.clone()
        }
    }

    pub fn to_json(&self) -> String {
        serde_json::to_string_pretty(&self.sanitized()).expect("settings are plain data") + "\n"
    }

    pub fn from_json(text: &str) -> Self {
        let value: Value = serde_json::from_str(text).unwrap_or_default();
        let root = Fields(value.as_object());
        let touch = Fields(root.get("touchpad").and_then(Value::as_object));
        let kernel = Fields(root.get("kernel").and_then(Value::as_object));
        let base = Self::default();
        let (t, k) = (base.touchpad, base.kernel);
        Self {
            touchpad: TouchpadSettings {
                tap_to_click: touch.flag("tap_to_click", t.tap_to_click),
                natural_scroll: touch.flag("natural_scroll", t.natural_scroll),
                two_finger_scroll: touch.flag("two_finger_scroll", t.two_finger_scroll),
                click_method: touch.text("click_method", &t.click_method),
                tap_and_drag: touch.flag("tap_and_drag", t.tap_and_drag),
                tap_drag_lock: touch.flag("tap_drag_lock", t.tap_drag_lock),
                disable_while_typing: touch.flag("disable_while_typing", t.disable_while_typing),
                pointer_speed: touch.number("pointer_speed", t.pointer_speed),
                accel_profile: touch.text("accel_profile", &t.accel_profile),
                scroll_factor: touch.number("scroll_factor", t.scroll_factor),
            },
            kernel: KernelSettings {
                scroll_speed: kernel.number("scroll_speed", k.scroll_speed as f64) as i64,
                scroll_acceleration: kernel.flag("scroll_acceleration", k.scroll_acceleration),
                emulate_3button: kernel.flag("emulate_3button", k.emulate_3button),
                emulate_scroll_wheel: kernel.flag("emulate_scroll_wheel", k.emulate_scroll_wheel),
            },
            low_battery_percent: root.number("low_battery_percent", base.low_battery_percent as f64)
                as i64,
            notify_low_battery: root.flag("notify_low_battery", base.notify_low_battery),
            close_to_tray: root.flag("close_to_tray", base.close_to_tray),
            start_at_login: root.flag("start_at_login", base.start_at_login),
            reapply_on_connect: root.flag("reapply_on_connect", base.reapply_on_connect),
            pairing_mode: root.text("pairing_mode", &base.pairing_mode),
            accent_color: root.text("accent_color", &base.accent_color),
            version: 1,
        }
        .sanitized()
    }
}
