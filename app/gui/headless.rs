// SPDX-License-Identifier: GPL-3.0-or-later
//! Draws the real window into memory. Used for screenshots and tests.

use std::rc::Rc;

use slint::platform::software_renderer::{
    MinimalSoftwareWindow, PremultipliedRgbaColor, RepaintBufferType,
};
use slint::platform::{Platform, WindowAdapter};
use slint::{ComponentHandle, PhysicalSize, PlatformError};

use super::{Controller, Services};
use crate::model::parse_accent;
use crate::store::SettingsStore;

struct Headless(Rc<MinimalSoftwareWindow>);

impl Platform for Headless {
    fn create_window_adapter(&self) -> Result<Rc<dyn WindowAdapter>, PlatformError> {
        Ok(self.0.clone())
    }
}

/// The window every component on this thread is drawn into.
pub fn use_headless_platform() -> Rc<MinimalSoftwareWindow> {
    let window = MinimalSoftwareWindow::new(RepaintBufferType::NewBuffer);
    slint::platform::set_platform(Box::new(Headless(window.clone())))
        .expect("no other platform is set");
    window
}

fn draw(window: &MinimalSoftwareWindow, size: PhysicalSize) -> Vec<PremultipliedRgbaColor> {
    slint::platform::update_timers_and_animations();
    window.set_size(size);
    window.request_redraw();
    let mut buffer = vec![PremultipliedRgbaColor::default(); (size.width * size.height) as usize];
    window.draw_if_needed(|renderer| {
        renderer.render(&mut buffer, size.width as usize);
    });
    buffer
}

pub(super) fn smoke_test() -> i32 {
    let window = use_headless_platform();
    let controller = Controller::new(SettingsStore::open(), Services::real().inline());
    if let Err(error) = controller.open_window() {
        eprintln!("magic-trackpad: could not open a window: {error}");
        return 1;
    }
    let pixels = draw(&window, PhysicalSize::new(1000, 720));
    i32::from(pixels.iter().all(|pixel| pixel.alpha == 0))
}

/// `PAGE:FILE` or `PAGE:RRGGBB:FILE`, with pages counted from 0.
pub fn screenshot(target: &str) -> i32 {
    let mut parts: Vec<&str> = target.splitn(3, ':').collect();
    let file = parts.pop().unwrap_or_default();
    let page = parts.first().and_then(|page| page.parse().ok()).unwrap_or(0);
    let window = use_headless_platform();
    let mut store = SettingsStore::open();
    if let Some(accent) = parts.get(1).and_then(|accent| parse_accent(accent)) {
        store.settings.accent_color = accent;
    }
    let controller = Controller::new(store, Services::real().inline());
    if let Err(error) = controller.open_window() {
        eprintln!("magic-trackpad: {error}");
        return 1;
    }
    controller.start();
    controller.show_page(page);
    let size = PhysicalSize::new(1000, 720);
    draw(&window, size); // Lets change callbacks run before the picture is taken.
    let pixels = draw(&window, size);
    let bytes = pixels.iter().flat_map(|p| [p.red, p.green, p.blue, p.alpha]).collect();
    let size = resvg::tiny_skia::IntSize::from_wh(size.width, size.height);
    let saved = size
        .and_then(|size| resvg::tiny_skia::Pixmap::from_vec(bytes, size))
        .map(|image| image.save_png(file));
    if let Some(view) = controller.window() {
        let _ = view.hide();
    }
    match saved {
        Some(Ok(())) => 0,
        _ => {
            eprintln!("magic-trackpad: could not write {file}");
            1
        }
    }
}
