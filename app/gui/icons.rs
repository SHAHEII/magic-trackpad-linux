// SPDX-License-Identifier: GPL-3.0-or-later
//! The app icon, the tray battery, and the battery ring, drawn in the chosen colour.

use resvg::tiny_skia::{Pixmap, Transform};
use resvg::usvg::{Options, Tree};
use slint::{Rgba8Pixel, SharedPixelBuffer};

use super::theme::Palette;

pub const TRAY_SIZE: u32 = 64;

fn render(body: &str, size: u32) -> Pixmap {
    let svg = format!(
        r#"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">{body}</svg>"#
    );
    let mut image = Pixmap::new(size, size).expect("a valid size");
    if let Ok(tree) = Tree::from_str(&svg, &Options::default()) {
        let scale = size as f32 / 64.0;
        resvg::render(&tree, Transform::from_scale(scale, scale), &mut image.as_mut());
    }
    image
}

pub fn app_icon(p: &Palette, size: u32) -> slint::Image {
    let image = render(
        &format!(
            r#"<rect x="2" y="2" width="60" height="60" rx="14" fill="{}"/>
               <rect x="12" y="20" width="40" height="30" rx="8" fill="{}" stroke="{}" stroke-width="3"/>
               <circle cx="32" cy="14" r="4" fill="{}"/>"#,
            p.sidebar, p.raised, p.bright, p.accent
        ),
        size,
    );
    slint::Image::from_rgba8_premultiplied(SharedPixelBuffer::<Rgba8Pixel>::clone_from_slice(
        image.data(),
        size,
        size,
    ))
}

/// Digits as strokes in a 5 by 8 box, so the tray does not have to load fonts.
const DIGITS: [&str; 10] = [
    "M2.5 0 Q5 0 5 4 T2.5 8 T0 4 T2.5 0 Z",
    "M0.8 1.8 L3 0 V8",
    "M0.2 2 Q0.4 0 2.5 0 T4.8 2.2 Q4.8 3.6 0 8 H5",
    "M0.2 1 Q1 0 2.4 0 Q4.6 0 4.6 2 T2 3.8 Q5 3.8 5 5.9 T2.4 8 Q0.8 8 0 6.8",
    "M3.8 8 V0 L0 5.6 H5",
    "M4.6 0 H0.8 L0.4 3.6 Q1.4 3 2.5 3 Q5 3 5 5.5 T2.4 8 Q0.8 8 0 6.8",
    "M4.4 0.8 Q3.6 0 2.6 0 Q0 0 0 4.6 Q0 8 2.5 8 T5 5.6 T2.6 3.2 Q0.6 3.2 0 5",
    "M0 0 H5 L1.8 8",
    "M2.5 0 Q4.7 0 4.7 1.9 T2.5 3.8 T0.3 1.9 T2.5 0 Z M2.5 3.8 Q5 3.8 5 5.9 T2.5 8 T0 5.9 T2.5 3.8 Z",
    "M0.6 7.2 Q1.4 8 2.4 8 Q5 8 5 3.4 Q5 0 2.5 0 T0 2.4 T2.4 4.8 Q4.4 4.8 5 3",
];

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Battery {
    pub percent: Option<i64>,
    pub charging: bool,
    pub connected: bool,
    pub low: bool,
}

/// The tray battery as straight-alpha ARGB in network byte order.
pub fn battery_argb(p: &Palette, battery: Battery) -> Vec<u8> {
    let border = if battery.connected { p.bright.as_str() } else { "#6d6478" };
    let mut body = format!(
        r#"<rect x="18" y="16" width="28" height="36" rx="4" fill="none" stroke="{border}" stroke-width="2.4"/>
           <rect x="26" y="10" width="12" height="6" rx="2" fill="{border}"/>"#
    );
    match battery.percent {
        Some(percent) if battery.connected => {
            let percent = percent.clamp(0, 100);
            let height = 0.3 * percent as f64;
            let fill = if battery.low { "#e0a15a" } else { &p.accent };
            body += &format!(
                r#"<rect x="21" y="{}" width="22" height="{height}" rx="2" fill="{fill}"/>"#,
                49.0 - height
            );
            let digits = percent.to_string();
            let left = 32.0 - (digits.len() as f64 * 7.0 - 2.0) / 2.0;
            for (index, digit) in digits.bytes().enumerate() {
                body += &format!(
                    r##"<path d="{}" transform="translate({} 49)" fill="none" stroke="#ffffff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>"##,
                    DIGITS[usize::from(digit - b'0')],
                    left + 7.0 * index as f64
                );
            }
        }
        _ if !battery.connected => {
            body += r##"<path d="M26 34 H38" stroke="#8d8498" stroke-width="2"/>"##;
        }
        _ => {}
    }
    if battery.charging {
        body += r##"<path d="M33 22 L27 35 H31 L29 46 L37 31 H32 Z" fill="#f8f2ff"/>"##;
    }
    let image = render(&body, TRAY_SIZE);
    let argb = image.pixels().iter().flat_map(|pixel| {
        let color = pixel.demultiply();
        [color.alpha(), color.red(), color.green(), color.blue()]
    });
    argb.collect()
}

/// An arc from the top, clockwise, inside the 104 by 104 ring.
pub fn ring_arc(percent: i64) -> String {
    // A full circle needs two arcs, and a dot still shows at 0%.
    let end = (percent.clamp(0, 100) as f64 / 100.0).max(0.0001) * std::f64::consts::TAU;
    let point = |angle: f64| (52.0 + 45.0 * angle.sin(), 52.0 - 45.0 * angle.cos());
    let ((mid_x, mid_y), (x, y)) = (point(end / 2.0), point(end));
    format!(
        "M 52 7 A 45 45 0 0 1 {mid_x:.3} {mid_y:.3} A 45 45 0 0 1 {x:.3} {y:.3}{}",
        if percent >= 100 { " Z" } else { "" }
    )
}
