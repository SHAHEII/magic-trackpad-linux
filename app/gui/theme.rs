// SPDX-License-Identifier: GPL-3.0-or-later
//! The whole palette is derived from one colour the user picks.

use crate::model::{DEFAULT_ACCENT, normalize_accent};

pub const PRESETS: [(&str, &str); 9] = [
    ("Purple", DEFAULT_ACCENT),
    ("Blue", "#3b82f6"),
    ("Teal", "#14b8a6"),
    ("Green", "#22c55e"),
    ("Yellow", "#eab308"),
    ("Orange", "#f97316"),
    ("Red", "#ef4444"),
    ("Pink", "#ec4899"),
    ("Graphite", "#94a3b8"),
];

type Rgb = [f64; 3];

/// Takes `#rrggbb`, which `normalize_accent` guarantees.
pub fn rgb(value: &str) -> Rgb {
    let part = |at: usize| u8::from_str_radix(&value[at..at + 2], 16).unwrap_or(0);
    [part(1), part(3), part(5)].map(|byte| f64::from(byte) / 255.0)
}

pub fn slint_color(value: &str) -> slint::Color {
    let [red, green, blue] = rgb(value).map(|part| (part * 255.0).round() as u8);
    slint::Color::from_rgb_u8(red, green, blue)
}

fn hex(color: Rgb) -> String {
    let [red, green, blue] =
        color.map(|part| (part.clamp(0.0, 1.0) * 255.0).round_ties_even() as u8);
    format!("#{red:02x}{green:02x}{blue:02x}")
}

/// Hue in degrees with the largest and smallest channel.
fn hue_and_range([red, green, blue]: Rgb) -> (f64, f64, f64) {
    let high = red.max(green).max(blue);
    let low = red.min(green).min(blue);
    let span = high - low;
    let sector = if span == 0.0 {
        0.0
    } else if high == red {
        (green - blue) / span
    } else if high == green {
        (blue - red) / span + 2.0
    } else {
        (red - green) / span + 4.0
    };
    ((sector * 60.0).rem_euclid(360.0), high, low)
}

/// Hue, lightness, saturation.
fn to_hls(color: Rgb) -> (f64, f64, f64) {
    let (hue, high, low) = hue_and_range(color);
    let light = (high + low) / 2.0;
    let room = 1.0 - (2.0 * light - 1.0).abs();
    (hue, light, if room <= 0.0 { 0.0 } else { (high - low) / room })
}

fn from_chroma(hue: f64, chroma: f64, low: f64) -> Rgb {
    let sector = hue.rem_euclid(360.0) / 60.0;
    let middle = chroma * (1.0 - (sector % 2.0 - 1.0).abs());
    let color = match sector as u8 {
        0 => [chroma, middle, 0.0],
        1 => [middle, chroma, 0.0],
        2 => [0.0, chroma, middle],
        3 => [0.0, middle, chroma],
        4 => [middle, 0.0, chroma],
        _ => [chroma, 0.0, middle],
    };
    color.map(|part| part + low)
}

fn hls(hue: f64, light: f64, saturation: f64) -> String {
    let chroma = (1.0 - (2.0 * light - 1.0).abs()) * saturation;
    hex(from_chroma(hue, chroma, light - chroma / 2.0))
}

/// Hue in degrees, saturation and value from 0 to 1. Used by the colour picker.
pub fn to_hsv(value: &str) -> (f64, f64, f64) {
    let (hue, high, low) = hue_and_range(rgb(value));
    (hue, if high == 0.0 { 0.0 } else { (high - low) / high }, high)
}

pub fn from_hsv(hue: f64, saturation: f64, value: f64) -> String {
    let chroma = value * saturation;
    hex(from_chroma(hue, chroma, value - chroma))
}

fn luminance(value: &str) -> f64 {
    let linear =
        |part: f64| if part <= 0.04045 { part / 12.92 } else { ((part + 0.055) / 1.055).powf(2.4) };
    let [red, green, blue] = rgb(value).map(linear);
    0.2126 * red + 0.7152 * green + 0.0722 * blue
}

pub fn contrast(first: &str, second: &str) -> f64 {
    let (first, second) = (luminance(first), luminance(second));
    (first.max(second) + 0.05) / (first.min(second) + 0.05)
}

#[derive(Clone, Debug, PartialEq)]
pub struct Palette {
    pub accent: String,
    /// Text on a filled accent button.
    pub on_accent: String,
    /// The accent, lightened until it is readable on a card.
    pub bright: String,
    pub soft: String,
    pub window: String,
    pub sidebar: String,
    pub card: String,
    pub raised: String,
    pub border: String,
    pub text: String,
    pub muted: String,
}

impl Palette {
    pub fn new(accent: &str) -> Self {
        let accent = normalize_accent(accent);
        let (hue, mut light, saturation) = to_hls(rgb(&accent));
        let tint = saturation.min(0.16);
        let card = hls(hue, 0.125, tint);
        let mut bright = accent.clone();
        while contrast(&bright, &card) < 4.5 && light < 0.98 {
            light += 0.02;
            bright = hls(hue, light, saturation);
        }
        let white = contrast("#ffffff", &accent) >= 3.6;
        Self {
            on_accent: if white { "#ffffff" } else { "#111014" }.into(),
            bright,
            soft: hls(hue, 0.21, saturation.min(0.4)),
            window: hls(hue, 0.08, tint),
            sidebar: hls(hue, 0.1, tint),
            card,
            raised: hls(hue, 0.18, tint),
            border: hls(hue, 0.225, tint),
            text: hls(hue, 0.95, tint),
            muted: hls(hue, 0.7, tint.min(0.1)),
            accent,
        }
    }
}
