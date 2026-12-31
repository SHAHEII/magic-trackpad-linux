// SPDX-License-Identifier: GPL-3.0-or-later
//! StatusNotifierItem tray icon and desktop notifications.
//!
//! Plasma provides the watcher. On Hyprland the bar has to implement one;
//! waybar's tray module does. The icon is a battery glyph with a fill level.

use std::collections::HashMap;

use ksni::blocking::{Handle, TrayMethods};
use ksni::menu::StandardItem;
use ksni::{Icon, MenuItem, ToolTip};

use super::icons::{Battery, TRAY_SIZE, battery_argb};
use super::theme::Palette;
use super::{Controller, post};
use crate::ids::{APP_ID, APP_NAME};

struct Item {
    pixels: Vec<u8>,
    text: String,
}

impl ksni::Tray for Item {
    fn id(&self) -> String {
        "magic-trackpad".into()
    }

    fn title(&self) -> String {
        APP_NAME.into()
    }

    fn category(&self) -> ksni::Category {
        ksni::Category::Hardware
    }

    fn icon_pixmap(&self) -> Vec<Icon> {
        let size = TRAY_SIZE as i32;
        vec![Icon { width: size, height: size, data: self.pixels.clone() }]
    }

    fn tool_tip(&self) -> ToolTip {
        ToolTip { title: self.text.clone(), ..ToolTip::default() }
    }

    fn activate(&mut self, _x: i32, _y: i32, _token: Option<String>) {
        post(Controller::show_window);
    }

    fn menu(&self) -> Vec<MenuItem<Self>> {
        let entry = |label: &str, action: fn(&Controller)| {
            StandardItem {
                label: label.into(),
                activate: Box::new(move |_: &mut Self, _| post(action)),
                ..StandardItem::default()
            }
            .into()
        };
        vec![
            entry("Open Magic Trackpad", Controller::show_window),
            StandardItem { label: self.text.clone(), enabled: false, ..StandardItem::default() }
                .into(),
            MenuItem::Separator,
            entry("Apply settings", |app| app.apply(true)),
            MenuItem::Separator,
            entry("Quit", |_| {
                let _ = slint::quit_event_loop();
            }),
        ]
    }

    fn tray_available(&self) {
        post(|app| app.tray_changed(true));
    }

    fn tray_unavailable(&self, _reason: ksni::Error) -> bool {
        post(|app| app.tray_changed(false));
        true // Keep waiting: a bar can start after the app.
    }
}

pub struct Tray(Handle<Item>);

impl Tray {
    /// None without a session bus.
    pub fn start(palette: &Palette, text: String) -> Option<Self> {
        let pixels = battery_argb(palette, Battery::default());
        let item = Item { pixels, text }.assume_sni_available(true);
        item.spawn().ok().map(Self)
    }

    pub fn update(&self, palette: &Palette, battery: Battery, text: String) {
        let pixels = battery_argb(palette, battery);
        self.0.update(|item| *item = Item { pixels, text });
    }
}

/// Shows a desktop notification without holding up the window.
pub fn notify(title: &'static str, body: String) {
    let send = async move || -> zbus::Result<()> {
        let bus = zbus::Connection::session().await?;
        let hints = HashMap::from([
            ("urgency", zbus::Variant::from(1_u8)),
            ("desktop-entry", zbus::Variant::from(APP_ID)),
        ]);
        let no_actions: &[&str] = &[];
        let note = (APP_NAME, 0_u32, APP_ID, title, body.as_str(), no_actions, hints, 8000_i32);
        bus.call_method(
            Some("org.freedesktop.Notifications"),
            "/org/freedesktop/Notifications",
            Some("org.freedesktop.Notifications"),
            "Notify",
            &note,
        )
        .await?;
        Ok(())
    };
    std::thread::spawn(move || {
        if let Err(error) = zbus::block_on(send()) {
            eprintln!("magic-trackpad: could not show a notification: {error}");
        }
    });
}
