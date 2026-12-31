// SPDX-License-Identifier: GPL-3.0-or-later
//! Drives the real window, without a display. Ported from tests/test_gui.py.

use std::cell::RefCell;
use std::path::Path;
use std::process::Command;
use std::rc::Rc;
use std::sync::{Arc, Mutex};

use i_slint_backend_testing::{AccessibleRole, ElementHandle, ElementRoot};
use magic_trackpad::backends::ApplyResult;
use magic_trackpad::battery::BatteryReading;
use magic_trackpad::bluez::Listing;
use magic_trackpad::detect::DetectedDevice;
use magic_trackpad::gui::icons::{Battery, battery_argb};
use magic_trackpad::gui::theme::{PRESETS, Palette, contrast, from_hsv, to_hsv};
use magic_trackpad::gui::ui::{App, MainWindow, Theme};
use magic_trackpad::gui::{Controller, Services};
use magic_trackpad::ids::{Generation, Transport};
use magic_trackpad::inventory::BlueZView;
use magic_trackpad::model::TouchpadSettings;
use magic_trackpad::paths::SystemPaths;
use magic_trackpad::store::SettingsStore;
use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, Model};

type Applied = Arc<Mutex<Vec<TouchpadSettings>>>;
type Pads = Rc<RefCell<Vec<DetectedDevice>>>;

struct Fixture {
    app: Rc<Controller>,
    window: MainWindow,
    applied: Applied,
    pads: Pads,
    root: tempfile::TempDir,
}

fn fixture(ok: bool) -> Fixture {
    i_slint_backend_testing::init_no_event_loop();
    let root = tempfile::tempdir().unwrap();
    let applied = Applied::default();
    let pads = Pads::default();
    let (record, scan) = (applied.clone(), pads.clone());
    let services = Services {
        scan: Box::new(move || {
            let battery = BatteryReading {
                name: "hid-pad".into(),
                percent: Some(10),
                status: "Discharging".into(),
                ..BatteryReading::default()
            };
            (scan.borrow().clone(), vec![battery])
        }),
        apply: Arc::new(move |settings| {
            record.lock().unwrap().push(settings.clone());
            let mut result = ApplyResult::failed("plasma", "KWin is not running");
            result.ok = ok;
            vec![result]
        }),
        autostart: root.path().join("autostart/app.desktop"),
        paths: SystemPaths::under(root.path()),
        live: false,
    };
    let app = Controller::new(SettingsStore::at(root.path().join("settings.json")), services);
    app.open_window().unwrap();
    let window = app.window().unwrap();
    Fixture { app, window, applied, pads, root }
}

impl Fixture {
    fn ui(&self) -> App<'_> {
        self.window.global::<App>()
    }

    /// Presses a control the way a screen reader does.
    fn press(&self, label: &str) {
        let found = ElementHandle::find_by_accessible_label(&self.window, label)
            .find(|item| item.accessible_role() != Some(AccessibleRole::Text));
        found
            .unwrap_or_else(|| panic!("no control named {label}"))
            .invoke_accessible_default_action();
    }

    fn saved(&self) -> magic_trackpad::model::AppSettings {
        SettingsStore::at(self.root.path().join("settings.json")).settings
    }
}

fn usb_pad() -> DetectedDevice {
    DetectedDevice {
        name: "Apple Inc. Magic Trackpad".into(),
        vendor: 0x05AC,
        product: 0x0324,
        version: 0x0314,
        transport: Transport::Usb,
        generation: Generation::UsbC,
        uniq: String::new(),
        driver: "magicmouse".into(),
        hid_path: "/sys/devices/pad".into(),
        event_node: "event5".into(),
    }
}

#[test]
fn every_page_opens_and_changes_nothing() {
    let f = fixture(true);
    let pages = ["Status", "Bluetooth", "Touchpad", "System fixes", "Diagnostics", "Appearance"];
    for (index, title) in pages.iter().enumerate() {
        f.press(title);
        assert_eq!(f.ui().get_page(), index as i32);
        let root = f.window.root_element();
        let filled = root
            .query_descendants()
            .match_inherits("ScrollPage")
            .find_first()
            .unwrap_or_else(|| panic!("{title} did not open"));
        assert!(filled.size().width > 700.0, "{title} is {:?}", filled.size());
    }
    assert!(f.applied.lock().unwrap().is_empty());
    assert!(!f.root.path().join("settings.json").exists());
    assert_eq!(f.ui().get_report(), "");
}

#[test]
fn a_failed_apply_says_so() {
    let f = fixture(false);
    f.press("Touchpad");
    f.press("Apply");
    assert!(f.ui().get_banner().contains("Could not apply."));
    assert!(f.ui().get_banner().contains("KWin is not running"));
    assert!(!f.ui().get_banner().contains("Applied."));
    assert_eq!(f.ui().get_banner_tone(), "bad");
}

#[test]
fn reconnecting_applies_saved_settings_and_not_open_edits() {
    let f = fixture(true);
    f.press("Touchpad");
    let sliders = ElementHandle::find_by_accessible_label(&f.window, "Pointer speed");
    sliders.last().unwrap().set_accessible_value("0.4");
    f.press("Natural scrolling");
    assert_eq!(f.app.banner().text, "Changes not applied yet.");

    f.app.refreshed(Listing::default());
    assert!(f.applied.lock().unwrap().is_empty(), "nothing is connected");
    f.pads.borrow_mut().push(usb_pad());
    f.app.refreshed(Listing::default());
    f.app.refreshed(Listing::default());
    assert_eq!(*f.applied.lock().unwrap(), [TouchpadSettings::default()]);
    assert_eq!(f.app.banner().text, "Changes not applied yet.");

    f.press("Apply");
    let last = f.applied.lock().unwrap().last().cloned().unwrap();
    assert_eq!((last.pointer_speed, last.natural_scroll), (0.4, false));
    assert_eq!(f.app.banner().text, "Applied.");
    assert_eq!(f.saved().touchpad, last);

    f.press("Defaults");
    assert_eq!(f.ui().get_touch().speed, 0.0);
    assert_eq!(f.saved().touchpad, last);
}

#[test]
fn slider_steps_and_readouts_are_exact() {
    let f = fixture(true);
    f.press("Touchpad");
    let sliders = ElementHandle::find_by_accessible_label(&f.window, "Pointer speed");
    let speed = sliders.last().unwrap();
    assert_eq!(speed.accessible_value().unwrap(), "+0.00");
    for _ in 0..3 {
        speed.invoke_accessible_decrement_action();
    }
    assert_eq!(speed.accessible_value().unwrap(), "-0.03");
    for _ in 0..3 {
        speed.invoke_accessible_increment_action();
    }
    assert_eq!(speed.accessible_value().unwrap(), "+0.00");
    assert_eq!(f.app.banner().text, "");
}

#[test]
fn the_status_page_shows_the_pad() {
    let f = fixture(true);
    f.pads.borrow_mut().push(usb_pad());
    f.app.refreshed(Listing::default());
    let device = f.ui().get_devices().row_data(0).unwrap();
    assert_eq!(device.title, "Magic Trackpad USB-C");
    assert_eq!((device.known, device.percent, device.low), (true, 10, true));
    let pills: Vec<_> = device.pills.iter().map(|pill| pill.text.to_string()).collect();
    assert_eq!(pills, ["Connected", "USB", "Apple driver active"]);
}

#[test]
fn preferences_and_login_entry_are_saved() {
    let f = fixture(true);
    let entry = f.root.path().join("autostart/app.desktop");
    f.press("Close to tray");
    assert!(!f.saved().close_to_tray);
    f.press("Start at login");
    assert!(std::fs::read_to_string(&entry).unwrap().contains(" --tray\n"));
    f.press("Start at login");
    assert!(!entry.exists());
}

#[test]
fn colour_choice_is_applied_and_saved() {
    let f = fixture(true);
    f.press("Appearance");
    f.press("Teal");
    assert_eq!(f.saved().accent_color, "#14b8a6");
    let accent = f.window.global::<Theme>().get_accent();
    assert_eq!((accent.red(), accent.green(), accent.blue()), (0x14, 0xb8, 0xa6));
    for (typed, expected) in [("123ABC", "#123abc"), ("nonsense", "#123abc"), ("#éé", "#123abc")]
    {
        f.ui().set_accent_text(typed.into());
        f.ui().invoke_accent_typed();
        assert_eq!(f.app.settings().accent_color, expected);
        assert_eq!(f.ui().get_accent_text(), expected);
    }
}

#[test]
fn the_colour_picker_previews_and_can_be_cancelled() {
    let f = fixture(true);
    f.press("Appearance");
    f.press("Choose…");
    assert_eq!(f.ui().get_dialog(), "colour");
    f.ui().set_hue(120.0);
    f.ui().set_saturation(1.0);
    f.ui().set_brightness(1.0);
    f.ui().invoke_picker_moved();
    assert_eq!(f.window.global::<Theme>().get_accent().green(), 255);
    f.press("Cancel");
    assert_eq!(f.app.settings().accent_color, "#a855f7");
    assert_eq!(f.window.global::<Theme>().get_accent().green(), 0x55);
    f.press("Choose…");
    f.ui().set_hue(120.0);
    f.ui().invoke_picker_moved();
    let chosen = f.ui().get_accent_text();
    f.press("Use colour");
    assert_eq!(f.saved().accent_color, chosen.as_str());
}

#[test]
fn scan_refresh_keeps_the_selected_device() {
    let f = fixture(true);
    f.press("Bluetooth");
    let names = ["Headphones", "Magic Trackpad", "Keyboard"];
    let devices = names.iter().enumerate().map(|(index, name)| BlueZView {
        path: format!("/dev{index}"),
        address: format!("AA:0{index}"),
        name: name.to_string(),
        ..BlueZView::default()
    });
    let listing = Listing { devices: devices.collect(), ..Listing::default() };
    f.app.set_listing(listing.clone());
    assert_eq!(f.app.selected().unwrap().name, "Magic Trackpad");
    f.app.select(2);
    let mut more = listing;
    more.devices.insert(0, BlueZView { path: "/new".into(), ..BlueZView::default() });
    f.app.set_listing(more);
    assert_eq!(f.app.selected().unwrap().name, "Keyboard");
    f.press("Pair and connect");
    assert_eq!(f.ui().get_dialog(), "pair", "asks before pairing something else");
    f.press("No");
    assert_eq!(f.ui().get_dialog(), "");
}

#[test]
fn closing_and_reopening_keeps_the_open_page_and_edits() {
    let f = fixture(true);
    f.press("Touchpad");
    f.press("Tap to click");
    f.app.open_window().unwrap();
    let again = f.app.window().unwrap();
    assert_eq!(again.global::<App>().get_page(), 2);
    assert!(!again.global::<App>().get_touch().tap);
    assert_eq!(again.global::<App>().get_banner(), "Changes not applied yet.");
}

#[test]
fn any_colour_gives_readable_text() {
    let extra = ["#000000", "#ffffff", "#0000ff", "#ffff00", "#010203"];
    for color in PRESETS.iter().map(|preset| preset.1).chain(extra) {
        let p = Palette::new(color);
        assert_eq!(p.accent, color);
        assert!(contrast(&p.on_accent, &p.accent) >= 3.6, "{color}");
        assert!(contrast(&p.bright, &p.card) >= 4.5, "{color}");
        assert!(contrast(&p.text, &p.card) >= 7.0, "{color}");
        assert!(contrast(&p.muted, &p.raised) >= 4.5, "{color}");
        let (hue, saturation, value) = to_hsv(color);
        assert_eq!(from_hsv(hue, saturation, value), color);
    }
}

/// Every colour the Python version derived, in the order of `Palette`.
#[test]
fn colours_match_the_python_version() {
    let expected = [
        "#a855f7 #ffffff #ad5ff7 #36204b #141118 #1a151e #201b25 #2e2735 #3a3043 #f2f0f4 #b3abba",
        "#3b82f6 #ffffff #4588f6 #20304b #111418 #15191e #1b1f25 #272c35 #303743 #f0f2f4 #abb1ba",
        "#14b8a6 #111014 #14b8a6 #204b46 #111817 #151e1d #1b2524 #273534 #304341 #f0f4f4 #abbab8",
        "#22c55e #111014 #22c55e #204b30 #111814 #151e18 #1b251f #27352c #304337 #f0f4f2 #abbab0",
        "#eab308 #111014 #eab308 #4b4120 #181611 #1e1c15 #25221b #353227 #433e30 #f4f3f0 #bab6ab",
        "#f97316 #111014 #f97316 #4b3220 #181411 #1e1915 #251f1b #352d27 #433830 #f4f2f0 #bab1ab",
        "#ef4444 #ffffff #f04d4d #4b2020 #181111 #1e1515 #251b1b #352727 #433030 #f4f0f0 #baabab",
        "#ec4899 #111014 #ec4899 #4b2035 #181114 #1e1519 #251b20 #35272e #433039 #f4f0f2 #baabb2",
        "#94a3b8 #111014 #94a3b8 #2b3440 #111418 #15191e #1b1f25 #272d35 #303843 #f0f2f4 #abb1ba",
        "#000000 #ffffff #8a8a8a #363636 #141414 #1a1a1a #202020 #2e2e2e #393939 #f2f2f2 #b2b2b2",
        "#ffffff #111014 #ffffff #363636 #141414 #1a1a1a #202020 #2e2e2e #393939 #f2f2f2 #b2b2b2",
        "#0000ff #ffffff #7a7aff #20204b #111118 #15151e #1b1b25 #272735 #303043 #f0f0f4 #ababba",
    ];
    for line in expected {
        let p = Palette::new(line.split(' ').next().unwrap());
        let ours = [
            p.accent,
            p.on_accent,
            p.bright,
            p.soft,
            p.window,
            p.sidebar,
            p.card,
            p.raised,
            p.border,
            p.text,
            p.muted,
        ];
        assert_eq!(ours.join(" "), line);
    }
}

#[test]
fn battery_icon_reflects_state() {
    let p = Palette::new("#a855f7");
    let pixel = |battery: Battery| {
        let at = (40 * 64 + 24) * 4;
        battery_argb(&p, battery)[at..at + 4].to_vec()
    };
    let on = Battery { connected: true, ..Battery::default() };
    let gone = pixel(Battery::default());
    let full = pixel(Battery { percent: Some(100), ..on });
    let low = pixel(Battery { percent: Some(30), low: true, ..on });
    assert_eq!(gone, [0, 0, 0, 0]);
    assert_eq!(full, [255, 0xa8, 0x55, 0xf7]);
    assert!(low != full && low != gone);
}

#[test]
fn command_line() {
    let run = |args: &[&str]| {
        let home = tempfile::tempdir().unwrap();
        let output = Command::new(env!("CARGO_BIN_EXE_magic-trackpad"))
            .args(args)
            .env_remove("DISPLAY")
            .env_remove("WAYLAND_DISPLAY")
            .env("XDG_CONFIG_HOME", home.path())
            .output()
            .unwrap();
        (output.status.code(), String::from_utf8_lossy(&output.stdout).into_owned())
    };
    assert_eq!(run(&["--version"]).1, format!("magic-trackpad {}\n", env!("CARGO_PKG_VERSION")));
    let (code, report) = run(&["--diagnose"]);
    assert!(code == Some(0) && report.contains("Magic Trackpad diagnostics"));
    assert_eq!(run(&["--quit-after-start"]).0, Some(0));
    assert_eq!(run(&["--nonsense"]).0, Some(2));
    let image = tempfile::tempdir().unwrap();
    let file = image.path().join("page.png");
    assert_eq!(run(&["--screenshot", &format!("5:{}", file.display())]).0, Some(0));
    assert!(Path::new(&file).metadata().unwrap().len() > 10_000);
}

impl Fixture {
    fn control(&self, label: &str) -> ElementHandle {
        ElementHandle::find_by_accessible_label(&self.window, label)
            .find(|item| item.accessible_role() != Some(AccessibleRole::Text))
            .unwrap()
    }

    /// Presses the left button at a share of the control's width, and lets go at another.
    fn drag(&self, label: &str, from: f32, to: f32) {
        let control = self.control(label);
        let (at, size) = (control.absolute_position(), control.size());
        let point =
            |share: f32| LogicalPosition::new(at.x + size.width * share, at.y + size.height / 2.0);
        let button = PointerEventButton::Left;
        let send = |event| self.window.window().dispatch_event(event);
        send(WindowEvent::PointerMoved { position: point(from) });
        send(WindowEvent::PointerPressed { position: point(from), button });
        send(WindowEvent::PointerMoved { position: point(to) });
        send(WindowEvent::PointerReleased { position: point(to), button });
    }

    fn key(&self, key: impl Into<slint::SharedString>) {
        let text = key.into();
        self.window.window().dispatch_event(WindowEvent::KeyPressed { text: text.clone() });
        self.window.window().dispatch_event(WindowEvent::KeyReleased { text });
    }
}

#[test]
fn the_mouse_works() {
    let f = fixture(true);
    f.drag("Touchpad", 0.5, 0.5);
    assert_eq!(f.ui().get_page(), 2);
    f.drag("Natural scrolling", 0.5, 0.5);
    assert!(!f.ui().get_touch().natural);
    // The track is 200 wide in a control of 260.
    f.drag("Pointer speed", 0.2, 100.0 / 260.0);
    assert_eq!(f.ui().get_touch().speed, 0.0);
    f.drag("Pointer speed", 0.2, 0.9);
    assert_eq!(f.ui().get_touch().speed, 1.0);

    let before = f.control("Pointer speed").absolute_position();
    let position = LogicalPosition::new(before.x + 20.0, before.y + 10.0);
    let wheel = WindowEvent::PointerScrolled { position, delta_x: 0.0, delta_y: -60.0 };
    f.window.window().dispatch_event(wheel);
    i_slint_backend_testing::mock_elapsed_time(std::time::Duration::from_secs(1));
    assert!(f.control("Pointer speed").absolute_position().y < before.y - 30.0, "scrolls");
    assert_eq!(f.ui().get_touch().speed, 1.0, "the wheel leaves the slider alone");
}

#[test]
fn the_keyboard_works() {
    let f = fixture(true);
    f.window.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    f.press("Touchpad");
    // Six pages come first, then the pointer speed.
    for _ in 0..7 {
        f.key(Key::Tab);
    }
    f.key(Key::RightArrow);
    assert_eq!(tidy(f.ui().get_touch().speed), 0.01);
    f.key(Key::End);
    assert_eq!(f.ui().get_touch().speed, 1.0);
    // Controls scrolled out of the page are not reported.
    let last = || {
        ElementHandle::find_by_accessible_label(&f.window, "Ignore while typing")
            .find(|item| item.accessible_role() == Some(AccessibleRole::Switch))
    };
    assert!(last().is_none());
    // Two segments, a slider, two switches, a switch, two segments, three switches.
    for _ in 0..11 {
        f.key(Key::Tab);
    }
    f.key(" ");
    assert!(!f.ui().get_touch().typing, "focus reached the last switch");
    assert!(last().is_some(), "the page followed the focus");

    f.press("Appearance");
    f.press("Choose…");
    f.key(Key::Escape);
    assert_eq!(f.ui().get_dialog(), "");
}

fn tidy(value: f32) -> f64 {
    (f64::from(value) * 1000.0).round() / 1000.0
}
