// SPDX-License-Identifier: GPL-3.0-or-later
//! What the app knows and does. Opening a page changes nothing on the system;
//! Apply, Pair, and the fix buttons do.

use std::cell::{Cell, RefCell};
use std::path::{Path, PathBuf};
use std::process::Command as Process;
use std::rc::{Rc, Weak};
use std::sync::Arc;
use std::time::Duration;

use slint::{
    CloseRequestResponse, ComponentHandle, ModelRc, SharedString, Timer, TimerMode, VecModel,
};

use super::icons::{self, Battery};
use super::post;
use super::theme::{self, Palette};
use super::tray::{self, Tray};
use super::ui::{
    App, CheckData, DeviceData, FixData, KernelForm, MainWindow, PillData, PrefsForm, SwatchData,
    Theme, TouchForm,
};
use crate::apply::apply_touchpad;
use crate::autostart::{autostart_enabled, launch_command, set_autostart};
use crate::backends::{ApplyResult, format_apply_report};
use crate::battery::{BatteryReading, scan_batteries};
use crate::bluez::{self, Command, Commands, Event, Listing};
use crate::detect::{DetectedDevice, scan_devices};
use crate::diagnostics::{Check, Options, Status, collect_checks, render_report};
use crate::explanations::explanation;
use crate::fixes::missing_bluetooth_keys;
use crate::ids::{APP_NAME, Generation, Transport};
use crate::inventory::{BlueZView, DeviceView, build_inventory, primary_device, status_line};
use crate::model::{KernelSettings, TouchpadSettings, normalize_accent, parse_accent};
use crate::notify::LowBatteryNotifier;
use crate::paths::{SystemPaths, autostart_path};
use crate::root_helper::{COMPONENTS, installed};
use crate::session::{Desktop, Display, desktop_and_display, is_nixos, session_env};
use crate::store::SettingsStore;
use crate::util::read_text;

const ROOT_HELPER: &str = "/usr/libexec/magic-trackpad/magic-trackpad-root";
const FIXES: [(&str, &str); 4] = [
    (
        "Kernel driver",
        "Turns off 3-button emulation, which makes clicks feel misplaced. Scroll options affect Magic Trackpad 1 only.",
    ),
    (
        "libinput quirks",
        "Palm and pressure values for older libinput releases. Diagnostics tells you if yours already has them.",
    ),
    (
        "USB power rules",
        "Stops USB power saving from interrupting a gesture on the Lightning and USB-C models.",
    ),
    (
        "Bluetooth input settings",
        "Lets the Apple kernel driver handle the trackpad over Bluetooth, and stops idle disconnects.",
    ),
];
const LOG_LIMIT: usize = 20_000;

type Apply = Arc<dyn Fn(&TouchpadSettings) -> Vec<ApplyResult> + Send + Sync>;

/// Everything outside the app. Tests replace it so nothing real is touched.
pub struct Services {
    pub scan: Box<dyn Fn() -> (Vec<DetectedDevice>, Vec<BatteryReading>)>,
    pub apply: Apply,
    pub autostart: PathBuf,
    pub paths: SystemPaths,
    /// Bluetooth, tray, and background threads. Off in tests and screenshots.
    pub live: bool,
}

impl Services {
    pub fn real() -> Self {
        Self {
            scan: Box::new(|| {
                let sysfs = Path::new("/sys");
                (scan_devices(sysfs), scan_batteries(sysfs))
            }),
            apply: Arc::new(apply_touchpad),
            autostart: autostart_path(),
            paths: SystemPaths::default(),
            live: true,
        }
    }

    /// Reads the real system but changes nothing and starts no threads.
    pub fn inline(self) -> Self {
        Self {
            apply: Arc::new(|_| vec![ApplyResult { ok: true, ..ApplyResult::new("none") }]),
            live: false,
            ..self
        }
    }
}

/// A line of feedback with its colour: "", "ok" or "bad".
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Message {
    pub text: String,
    pub tone: &'static str,
}

fn message(text: impl Into<String>, tone: &'static str) -> Message {
    Message { text: text.into(), tone }
}

struct State {
    store: SettingsStore,
    /// The touchpad form, including changes that are not applied yet.
    draft: TouchpadSettings,
    restart_bluetooth: bool,
    palette: Palette,
    page: i32,
    devices: Vec<DeviceView>,
    known_connected: Vec<String>,
    started: bool,
    low_battery: LowBatteryNotifier,
    note: String,
    banner: Message,
    tray_available: bool,
    listing: Listing,
    selected: String,
    log: String,
    scanning: bool,
    pairing: bool,
    pair_question: Option<BlueZView>,
    /// An apply is running; the value is what to run after it.
    applying: Option<Option<bool>>,
    fix_open: [bool; 4],
    fix_result: Message,
    fix_busy: bool,
    checks: Vec<Check>,
    checking: bool,
    dialog: &'static str,
}

pub struct Controller {
    me: Weak<Self>,
    services: Services,
    nixos: bool,
    state: RefCell<State>,
    window: RefCell<Option<MainWindow>>,
    bluez: Option<Commands>,
    tray: RefCell<Option<Tray>>,
    poll: Timer,
    settle: Timer,
    rescan: Timer,
    closing: Cell<bool>,
}

fn model<T: Clone + 'static>(items: Vec<T>) -> ModelRc<T> {
    ModelRc::new(VecModel::from(items))
}

fn pill(text: &str, tone: &str) -> PillData {
    PillData { text: text.into(), tone: tone.into() }
}

/// Slider values arrive as f32. Rounding keeps 0.4 from being saved as 0.4000000059.
fn tidy(value: f32) -> f64 {
    (f64::from(value) * 10_000.0).round() / 10_000.0 + 0.0
}

fn device_data(view: &DeviceView, threshold: i64) -> DeviceData {
    let percent = view.live_percent();
    let caption = match view.generation {
        _ if view.charging() => "charging",
        Generation::Mt1 => "AA cells",
        _ => "battery",
    };
    let mut pills = vec![];
    if view.connected {
        pills.push(pill("Connected", "ok"));
        pills.push(pill(
            match view.transport {
                Transport::Usb => "USB",
                Transport::Bluetooth => "Bluetooth",
                Transport::Unknown => "Unknown connection",
            },
            "plain",
        ));
        pills.push(if view.driver == "magicmouse" {
            pill("Apple driver active", "plain")
        } else {
            pill("Apple driver not active", "warn")
        });
    } else {
        pills.push(pill("Paired, not connected", "plain"));
    }
    DeviceData {
        title: view.generation.label().into(),
        known: percent.is_some(),
        percent: percent.unwrap_or(0) as i32,
        low: percent.is_some_and(|percent| percent <= threshold),
        caption: caption.into(),
        arc: icons::ring_arc(percent.unwrap_or(0)).into(),
        pills: model(pills),
    }
}

fn backend_sentence(desktop: Desktop, display: Display) -> &'static str {
    match (desktop, display) {
        (Desktop::Plasma, Display::X11) => "Applied through KDE Plasma and xinput.",
        (Desktop::Plasma, _) => "Applied through KDE Plasma.",
        (Desktop::Hyprland, _) => {
            "Applied through Hyprland and saved for the next login. Needs Hyprland 0.57 or newer."
        }
        (Desktop::Gnome, _) => "Applied through GNOME settings. GNOME has no scroll speed option.",
        (Desktop::Unknown, Display::X11) => "Applied through xinput.",
        _ => "No supported desktop was detected, so settings can be saved but not applied.",
    }
}

fn helper_arguments(
    component: &str,
    undo: bool,
    kernel: &KernelSettings,
    restart: bool,
) -> Vec<String> {
    let mut command = vec![if undo { "undo" } else { "install" }.to_string(), component.into()];
    if undo {
        return command;
    }
    for (name, value) in crate::fixes::parameter_values(kernel) {
        command.extend([format!("--{}", name.replace('_', "-")), value]);
    }
    if restart && matches!(component, "bluetooth" | "all") {
        command.push("--restart-bluetooth".into());
    }
    command
}

/// Runs pkexec and turns the helper's reply into a message. Blocks for the password.
fn run_helper(arguments: Vec<String>) -> Message {
    let Ok(output) = Process::new("pkexec").arg(ROOT_HELPER).args(arguments).output() else {
        return message("pkexec could not be started. Is polkit installed?", "bad");
    };
    let code = output.status.code().unwrap_or(-1);
    if code == 126 {
        return message("Cancelled. Nothing was changed.", "bad");
    }
    let reply: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap_or_default();
    let text = match reply["messages"].as_array() {
        Some(lines) => lines.iter().filter_map(|line| line.as_str()).collect::<Vec<_>>().join("\n"),
        None => {
            let raw = if output.stdout.is_empty() { &output.stderr } else { &output.stdout };
            String::from_utf8_lossy(raw).trim().to_string()
        }
    };
    let text = if text.is_empty() { format!("pkexec exited {code}") } else { text };
    message(text, if code == 0 { "ok" } else { "bad" })
}

impl Controller {
    pub fn new(store: SettingsStore, services: Services) -> Rc<Self> {
        let palette = Palette::new(&store.settings.accent_color);
        let bluez = services
            .live
            .then(|| bluez::spawn(|event| post(move |app| app.bluetooth_event(event))));
        Rc::new_cyclic(|me| Self {
            me: me.clone(),
            nixos: is_nixos(),
            state: RefCell::new(State {
                draft: store.settings.touchpad.clone(),
                store,
                restart_bluetooth: false,
                palette,
                page: 0,
                devices: vec![],
                known_connected: vec![],
                started: false,
                low_battery: LowBatteryNotifier::default(),
                note: String::new(),
                banner: Message::default(),
                tray_available: true,
                listing: Listing::default(),
                selected: String::new(),
                log: String::new(),
                scanning: false,
                pairing: false,
                pair_question: None,
                applying: None,
                fix_open: [false; 4],
                fix_result: Message::default(),
                fix_busy: false,
                checks: vec![],
                checking: false,
                dialog: "",
            }),
            services,
            window: RefCell::new(None),
            bluez,
            tray: RefCell::new(None),
            poll: Timer::default(),
            settle: Timer::default(),
            rescan: Timer::default(),
            closing: Cell::new(false),
        })
    }

    /// Starts the tray and the watchers, and shows what is connected.
    pub fn start(&self) {
        self.show_devices();
        if !self.services.live {
            return self.show_checks(collect_checks(&Options::default()));
        }
        let (palette, text) = {
            let state = self.state.borrow();
            (state.palette.clone(), status_line(primary_device(&state.devices)))
        };
        let tray = Tray::start(&palette, text);
        if tray.is_none() {
            self.tray_changed(false);
        }
        *self.tray.borrow_mut() = tray;
        self.update_tray();
        self.refresh();
        let me = self.me.clone();
        self.poll.start(TimerMode::Repeated, Duration::from_secs(15), move || {
            if let Some(app) = me.upgrade() {
                app.refresh();
            }
        });
    }

    pub fn stop(&self) {
        self.poll.stop();
        self.window.borrow_mut().take();
        self.tray.borrow_mut().take();
    }

    // Window

    pub fn window(&self) -> Option<MainWindow> {
        self.window.borrow().as_ref().map(ComponentHandle::clone_strong)
    }

    fn with_ui(&self, update: impl FnOnce(App)) {
        if let Some(window) = self.window() {
            update(window.global::<App>());
        }
    }

    pub(super) fn show_window(&self) {
        self.closing.set(false);
        // Wayland does not let an app raise itself, so an open window is mapped again.
        if let Some(window) = self.window() {
            let _ = window.hide();
            let _ = window.show();
        } else if let Err(error) = self.open_window() {
            eprintln!("magic-trackpad: could not open the window: {error}");
        }
    }

    pub fn open_window(&self) -> Result<(), slint::PlatformError> {
        let window = MainWindow::new()?;
        self.connect(&window);
        *self.window.borrow_mut() = Some(window.clone_strong());
        self.fill();
        window.show()
    }

    fn close_requested(&self) -> CloseRequestResponse {
        let keep = {
            let state = self.state.borrow();
            state.store.settings.close_to_tray && state.tray_available
        };
        if !keep || !self.services.live {
            let _ = slint::quit_event_loop();
            return CloseRequestResponse::HideWindow;
        }
        if self.state.borrow().scanning {
            self.toggle_scan();
        }
        if self.state.borrow().dialog == "colour" {
            self.close_picker(false);
        }
        self.state.borrow_mut().dialog = "";
        // Freed after this callback returns, because the window is running it.
        self.closing.set(true);
        let me = self.me.clone();
        Timer::single_shot(Duration::ZERO, move || {
            if let Some(app) = me.upgrade().filter(|app| app.closing.take()) {
                app.window.borrow_mut().take();
            }
        });
        CloseRequestResponse::HideWindow
    }

    fn connect(&self, window: &MainWindow) {
        let me = self.me.clone();
        window.window().on_close_requested(move || {
            me.upgrade().map_or(CloseRequestResponse::HideWindow, |app| app.close_requested())
        });
        let app = window.global::<App>();
        macro_rules! on {
            ($register:ident, |$this:ident $(, $argument:ident)*| $body:expr) => {
                let me = self.me.clone();
                app.$register(move |$($argument),*| {
                    if let Some($this) = me.upgrade() { $body }
                });
            };
        }
        app.on_decimals(|value, places, sign| {
            let value = tidy(value);
            let places = places.max(0) as usize;
            if sign { format!("{value:+.places$}") } else { format!("{value:.places$}") }.into()
        });
        on!(on_page_shown, |this, page| this.state.borrow_mut().page = page);
        on!(on_prefs_edited, |this| this.save_prefs());
        on!(on_login_toggled, |this| this.toggle_login());
        on!(on_select, |this, index| this.select(index));
        on!(on_scan, |this| this.toggle_scan());
        on!(on_pair, |this| this.pair_selected());
        on!(on_touch_edited, |this| this.touch_edited());
        on!(on_defaults, |this| this.set_draft(TouchpadSettings::default()));
        on!(on_apply, |this| this.apply(true));
        on!(on_kernel_edited, |this| this.kernel_edited());
        on!(on_toggle_details, |this, index| this.toggle_details(index));
        on!(on_toggle_fix, |this, index| this.toggle_fix(index));
        on!(on_install_all, |this| this.run_fix("all", false));
        on!(on_undo_all, |this| this.ask("undo"));
        on!(on_run_checks, |this| this.run_checks());
        on!(on_set_accent, |this, color| this.set_accent(&color));
        on!(on_accent_typed, |this| this.accent_typed());
        on!(on_open_picker, |this| this.open_picker());
        on!(on_picker_moved, |this| this.picker_moved());
        on!(on_close_picker, |this, keep| this.close_picker(keep));
        on!(on_answer, |this, yes| this.answer(yes));
    }

    /// Shows all state in a new window.
    fn fill(&self) {
        let (desktop, display) = desktop_and_display(&session_env());
        self.with_ui(|app| {
            let state = self.state.borrow();
            let settings = &state.store.settings;
            app.set_version(crate::VERSION.into());
            app.set_session(
                [desktop.label(), display.label()]
                    .iter()
                    .filter(|name| !name.is_empty())
                    .copied()
                    .collect::<Vec<_>>()
                    .join(" · ")
                    .into(),
            );
            app.set_page(state.page);
            app.set_backend_hint(backend_sentence(desktop, display).into());
            app.set_nixos(self.nixos);
            app.set_pairing_mode(settings.pairing_mode.as_str().into());
            app.set_prefs(PrefsForm {
                reapply: settings.reapply_on_connect,
                login: settings.start_at_login || autostart_enabled(&self.services.autostart),
                close_to_tray: settings.close_to_tray,
                notify: settings.notify_low_battery,
                threshold: settings.low_battery_percent as f32,
            });
            let kernel = &settings.kernel;
            app.set_kernel(KernelForm {
                speed: kernel.scroll_speed as f32,
                acceleration: kernel.scroll_acceleration,
                third_button: kernel.emulate_3button,
                wheel: kernel.emulate_scroll_wheel,
                restart_bluetooth: state.restart_bluetooth,
            });
            let swatches = theme::PRESETS.map(|(name, hex)| SwatchData {
                name: name.into(),
                hex: hex.into(),
                color: theme::slint_color(hex),
            });
            app.set_swatches(model(swatches.to_vec()));
            app.set_log(state.log.as_str().into());
        });
        self.show_palette();
        self.show_accent();
        self.show_touch_form();
        self.render_devices();
        self.render_bluetooth();
        self.render_messages();
        self.render_fixes();
        self.render_checks();
    }

    pub fn show_page(&self, page: i32) {
        self.state.borrow_mut().page = page;
        self.with_ui(|app| app.set_page(page));
    }

    fn render_messages(&self) {
        self.with_ui(|app| {
            let state = self.state.borrow();
            app.set_note(state.note.as_str().into());
            app.set_banner(state.banner.text.as_str().into());
            app.set_banner_tone(state.banner.tone.into());
            app.set_fix_result(state.fix_result.text.as_str().into());
            app.set_fix_tone(state.fix_result.tone.into());
            app.set_scanning(state.scanning);
            app.set_pairing(state.pairing);
            app.set_dialog(state.dialog.into());
            app.set_tray_hint(if state.tray_available { "" } else {
                "No system tray was found. On Hyprland, add a tray to your bar, such as the tray module in waybar."
            }.into());
        });
    }

    // Devices

    pub(super) fn tray_changed(&self, available: bool) {
        self.state.borrow_mut().tray_available = available;
        self.render_messages();
    }

    /// Waits for a burst of events to end, then looks once.
    pub(super) fn device_activity(&self) {
        let me = self.me.clone();
        self.settle.start(TimerMode::SingleShot, Duration::from_millis(400), move || {
            if let Some(app) = me.upgrade() {
                app.refresh();
            }
        });
    }

    fn send(&self, command: Command) {
        if let Some(bluez) = &self.bluez {
            let _ = bluez.unbounded_send(command);
        }
    }

    pub fn refresh(&self) {
        self.send(Command::List { full: true });
    }

    /// Reads the kernel's devices and shows them with the last Bluetooth list.
    fn show_devices(&self) {
        let (hid, batteries) = (self.services.scan)();
        {
            let mut state = self.state.borrow_mut();
            let devices = build_inventory(&hid, &state.listing.devices, &batteries);
            if hid.is_empty() && !state.listing.error.is_empty() {
                state.note = state.listing.error.clone();
            }
            state.devices = devices;
        }
        self.render_devices();
        self.render_fixes();
        self.render_messages();
        self.update_tray();
    }

    /// A full look at the system. Applies the settings when a pad has just connected.
    pub fn refreshed(&self, listing: Listing) {
        self.set_listing(listing);
        self.show_devices();
        let (low, reapply) = {
            let mut state = self.state.borrow_mut();
            let State { store, devices, known_connected, started, low_battery, .. } = &mut *state;
            let settings = &store.settings;
            let percent = primary_device(devices).and_then(DeviceView::live_percent);
            let low = low_battery
                .update(percent, settings.low_battery_percent, settings.notify_low_battery)
                .then_some(percent.unwrap_or(0));
            let connected: Vec<String> = devices
                .iter()
                .filter(|view| view.connected)
                .map(|view| view.key().to_string())
                .collect();
            let new = connected.iter().any(|key| !*started || !known_connected.contains(key));
            *known_connected = connected;
            *started = true;
            (low, new && settings.reapply_on_connect)
        };
        if let Some(percent) = low.filter(|_| self.services.live) {
            tray::notify("Magic Trackpad battery low", format!("{percent}% remaining"));
        }
        if reapply {
            self.apply(false);
        }
    }

    fn render_devices(&self) {
        self.with_ui(|app| {
            let state = self.state.borrow();
            let threshold = state.store.settings.low_battery_percent;
            let devices = state.devices.iter().map(|view| device_data(view, threshold)).collect();
            app.set_devices(model(devices));
        });
    }

    fn update_tray(&self) {
        let state = self.state.borrow();
        let view = primary_device(&state.devices);
        let percent = view.and_then(DeviceView::live_percent);
        let battery = Battery {
            percent,
            charging: view.is_some_and(DeviceView::charging),
            connected: view.is_some_and(|view| view.connected),
            low: percent.is_some_and(|percent| percent <= state.store.settings.low_battery_percent),
        };
        if let Some(tray) = &*self.tray.borrow() {
            tray.update(&state.palette, battery, status_line(view));
        }
    }

    // Settings

    /// Saves, or says why it could not.
    fn save(&self) {
        let result = self.state.borrow_mut().store.save();
        if let Err(error) = result {
            self.state.borrow_mut().note = format!("Could not save your settings: {error}");
            self.render_messages();
        }
    }

    fn save_prefs(&self) {
        self.with_ui(|app| {
            let form = app.get_prefs();
            let settings = &mut self.state.borrow_mut().store.settings;
            settings.reapply_on_connect = form.reapply;
            settings.start_at_login = form.login;
            settings.close_to_tray = form.close_to_tray;
            settings.notify_low_battery = form.notify;
            settings.low_battery_percent = form.threshold.round() as i64;
        });
        self.save();
        self.render_devices();
        self.update_tray();
    }

    fn toggle_login(&self) {
        self.save_prefs();
        let on = self.state.borrow().store.settings.start_at_login;
        if let Err(error) = set_autostart(&self.services.autostart, on) {
            self.state.borrow_mut().note = format!("Could not change the login entry: {error}");
            self.render_messages();
        }
    }

    fn show_touch_form(&self) {
        self.with_ui(|app| {
            let state = self.state.borrow();
            let touch = &state.draft;
            app.set_touch(TouchForm {
                tap: touch.tap_to_click,
                natural: touch.natural_scroll,
                two_finger: touch.two_finger_scroll,
                click: touch.click_method.as_str().into(),
                drag: touch.tap_and_drag,
                drag_lock: touch.tap_drag_lock,
                typing: touch.disable_while_typing,
                speed: touch.pointer_speed as f32,
                profile: touch.accel_profile.as_str().into(),
                scroll: touch.scroll_factor as f32,
            });
        });
    }

    fn touch_edited(&self) {
        let Some(window) = self.window() else { return };
        let form = window.global::<App>().get_touch();
        self.draft_changed(TouchpadSettings {
            tap_to_click: form.tap,
            natural_scroll: form.natural,
            two_finger_scroll: form.two_finger,
            click_method: form.click.into(),
            tap_and_drag: form.drag,
            tap_drag_lock: form.drag_lock,
            disable_while_typing: form.typing,
            pointer_speed: tidy(form.speed),
            accel_profile: form.profile.into(),
            scroll_factor: tidy(form.scroll),
        });
    }

    fn draft_changed(&self, draft: TouchpadSettings) {
        {
            let mut state = self.state.borrow_mut();
            state.draft = draft.sanitized();
            let changed = state.draft != state.store.settings.touchpad;
            state.banner = message(if changed { "Changes not applied yet." } else { "" }, "");
        }
        self.render_messages();
    }

    pub fn set_draft(&self, draft: TouchpadSettings) {
        self.draft_changed(draft);
        self.show_touch_form();
    }

    /// `interactive` is false after a reconnect, which applies what was saved
    /// and not edits still open in the form.
    pub fn apply(&self, interactive: bool) {
        if interactive {
            {
                let mut state = self.state.borrow_mut();
                state.store.settings.touchpad = state.draft.clone();
            }
            self.save();
        }
        let settings = {
            let mut state = self.state.borrow_mut();
            if let Some(next) = &mut state.applying {
                *next = Some(interactive || *next == Some(true));
                return;
            }
            state.applying = Some(None);
            state.store.settings.touchpad.clone()
        };
        let apply = self.services.apply.clone();
        if !self.services.live {
            return self.applied(interactive, &apply(&settings));
        }
        std::thread::spawn(move || {
            let results = apply(&settings);
            post(move |app| app.applied(interactive, &results));
        });
    }

    fn applied(&self, interactive: bool, results: &[ApplyResult]) {
        let (ok, text) = format_apply_report(results);
        let next = {
            let mut state = self.state.borrow_mut();
            if interactive {
                state.banner =
                    if ok { message("Applied.", "ok") } else { message(text.clone(), "bad") };
            } else if !ok {
                state.note = text;
            }
            if ok {
                state.note.clear();
            }
            state.applying.take().flatten()
        };
        self.render_messages();
        if !interactive && !ok && self.services.live {
            let body = "Could not apply settings. Open the app for the reason.";
            tray::notify(APP_NAME, body.into());
        }
        if let Some(interactive) = next {
            self.apply(interactive);
        }
    }

    // Bluetooth

    fn log(&self, text: &str) {
        {
            let log = &mut self.state.borrow_mut().log;
            if !log.is_empty() {
                log.push('\n');
            }
            log.push_str(text);
            if log.len() > LOG_LIMIT {
                let cut = log.len() - LOG_LIMIT / 2;
                let line = log.bytes().skip(cut).position(|byte| byte == b'\n').unwrap_or(0);
                *log = log.split_off(cut + line + 1);
            }
        }
        self.with_ui(|app| app.set_log(self.state.borrow().log.as_str().into()));
    }

    fn bluetooth_event(&self, event: Event) {
        match event {
            Event::Listed { listing, full: true } => self.refreshed(listing),
            Event::Listed { listing, .. } if listing.error.is_empty() => self.set_listing(listing),
            Event::Listed { .. } => {}
            Event::Log(text) => self.log(&text),
            Event::Activity => self.device_activity(),
            Event::Scanning(on) => {
                self.state.borrow_mut().scanning = on;
                self.render_messages();
                if on {
                    self.send(Command::List { full: false });
                    let me = self.me.clone();
                    self.rescan.start(
                        TimerMode::Repeated,
                        Duration::from_millis(1500),
                        move || {
                            if let Some(app) = me.upgrade() {
                                app.send(Command::List { full: false });
                            }
                        },
                    );
                } else {
                    self.rescan.stop();
                }
            }
            Event::Paired { ok, message } => {
                self.state.borrow_mut().pairing = false;
                let text = if ok { message } else { format!("Could not pair: {message}") };
                self.log(&text);
                self.render_messages();
                self.refresh();
            }
        }
    }

    /// Updates the list without losing the selection. Trackpads come first.
    pub fn set_listing(&self, mut listing: Listing) {
        listing.devices.sort_by_key(|device| !device.is_pad());
        {
            let mut state = self.state.borrow_mut();
            let kept = listing.devices.iter().any(|device| device.path == state.selected);
            if !kept {
                let pad = listing.devices.first().filter(|device| device.is_pad());
                state.selected = pad.map(|device| device.path.clone()).unwrap_or_default();
            }
            if state.listing == listing {
                return;
            }
            state.listing = listing;
        }
        self.render_bluetooth();
    }

    fn render_bluetooth(&self) {
        self.with_ui(|app| {
            let state = self.state.borrow();
            let row = |device: &BlueZView| -> SharedString {
                let name = if device.name.is_empty() { "Unknown device" } else { &device.name };
                let link = match device {
                    _ if device.connected => "Connected",
                    _ if device.paired => "Paired",
                    _ => "New",
                };
                format!("{name}   {link}   {}", device.address).into()
            };
            app.set_bluetooth(model(state.listing.devices.iter().map(row).collect()));
            let selected =
                state.listing.devices.iter().position(|device| device.path == state.selected);
            app.set_selected(selected.map_or(-1, |index| index as i32));
        });
    }

    pub fn select(&self, index: i32) {
        {
            let mut state = self.state.borrow_mut();
            let device = usize::try_from(index).ok().and_then(|at| state.listing.devices.get(at));
            state.selected = device.map(|device| device.path.clone()).unwrap_or_default();
        }
        self.with_ui(|app| app.set_selected(index));
    }

    pub fn selected(&self) -> Option<BlueZView> {
        let state = self.state.borrow();
        state.listing.devices.iter().find(|device| device.path == state.selected).cloned()
    }

    fn toggle_scan(&self) {
        let scanning = self.state.borrow().scanning;
        self.send(if scanning { Command::StopScan } else { Command::StartScan });
    }

    fn pair_selected(&self) {
        let Some(device) = self.selected() else { return self.log("Select a device first.") };
        if let Some(window) = self.window() {
            let mode = window.global::<App>().get_pairing_mode();
            self.state.borrow_mut().store.settings.pairing_mode = mode.into();
            self.save();
        }
        if device.might_be_pad() {
            return self.pair(device);
        }
        self.state.borrow_mut().pair_question = Some(device);
        self.ask("pair");
    }

    fn pair(&self, device: BlueZView) {
        let mode = {
            let mut state = self.state.borrow_mut();
            state.pairing = true;
            state.store.settings.pairing_mode.clone()
        };
        self.render_messages();
        self.send(Command::Pair { device, mode });
    }

    // System fixes

    fn installed_fixes(&self) -> [bool; 4] {
        let mut current = installed(&self.services.paths);
        if self.nixos {
            // The module writes input.conf without our marker.
            let conf = read_text(&self.services.paths.input_conf());
            current[3] = missing_bluetooth_keys(&conf).is_empty();
        }
        current
    }

    fn render_fixes(&self) {
        self.with_ui(|app| {
            let state = self.state.borrow();
            let current = self.installed_fixes();
            let fixes = (0..FIXES.len()).map(|index| FixData {
                title: FIXES[index].0.into(),
                summary: FIXES[index].1.into(),
                explanation: explanation(COMPONENTS[index]).into(),
                installed: current[index],
                open: state.fix_open[index],
            });
            app.set_fixes(model(fixes.collect()));
            app.set_any_installed(current.contains(&true));
            app.set_fix_busy(state.fix_busy);
        });
    }

    fn toggle_details(&self, index: i32) {
        if let Some(open) = self.state.borrow_mut().fix_open.get_mut(index as usize) {
            *open = !*open;
        }
        self.render_fixes();
    }

    fn kernel_edited(&self) {
        self.with_ui(|app| {
            let form = app.get_kernel();
            let mut state = self.state.borrow_mut();
            state.restart_bluetooth = form.restart_bluetooth;
            state.store.settings.kernel = KernelSettings {
                scroll_speed: form.speed.round() as i64,
                scroll_acceleration: form.acceleration,
                emulate_3button: form.third_button,
                emulate_scroll_wheel: form.wheel,
            };
        });
        self.save();
    }

    fn toggle_fix(&self, index: i32) {
        let index = index as usize;
        self.run_fix(COMPONENTS[index], self.installed_fixes()[index]);
    }

    fn run_fix(&self, component: &str, undo: bool) {
        if self.state.borrow().fix_busy || !self.services.live {
            return;
        }
        let arguments = {
            let state = self.state.borrow();
            let kernel = &state.store.settings.kernel;
            helper_arguments(component, undo, kernel, state.restart_bluetooth)
        };
        if !Path::new(ROOT_HELPER).is_file() {
            return self.fix_finished(message(
                format!(
                    "The administrator helper is not installed, so nothing was changed. \
                     Run this in a terminal instead:\nsudo {} --root-helper {}",
                    launch_command(),
                    arguments.join(" ")
                ),
                "bad",
            ));
        }
        {
            let mut state = self.state.borrow_mut();
            state.fix_busy = true;
            state.fix_result = message("Waiting for your administrator password…", "");
        }
        self.render_messages();
        self.render_fixes();
        std::thread::spawn(move || {
            let result = run_helper(arguments);
            post(move |app| app.fix_finished(result));
        });
    }

    fn fix_finished(&self, result: Message) {
        {
            let mut state = self.state.borrow_mut();
            state.fix_busy = false;
            state.fix_result = result;
        }
        self.render_messages();
        self.render_fixes();
    }

    // Diagnostics

    fn run_checks(&self) {
        if !self.services.live {
            return self.show_checks(collect_checks(&Options::default()));
        }
        self.state.borrow_mut().checking = true;
        self.render_checks();
        std::thread::spawn(|| {
            let checks = collect_checks(&Options::default());
            post(move |app| app.show_checks(checks));
        });
    }

    fn show_checks(&self, checks: Vec<Check>) {
        {
            let mut state = self.state.borrow_mut();
            state.checks = checks;
            state.checking = false;
        }
        self.render_checks();
    }

    fn render_checks(&self) {
        self.with_ui(|app| {
            let state = self.state.borrow();
            app.set_checking(state.checking);
            if state.checks.is_empty() {
                return;
            }
            app.set_report(render_report(&state.checks).into());
            // Problems first; checks with the same result keep their order.
            let mut sorted: Vec<&Check> = state.checks.iter().collect();
            sorted.sort_by_key(|check| check.status);
            let row = |check: &Check| CheckData {
                title: check.name.as_str().into(),
                detail: check.detail.as_str().into(),
                pill: match check.status {
                    Status::Fail => pill("Problem", "bad"),
                    Status::Warn => pill("Check", "warn"),
                    Status::Pass => pill("OK", "ok"),
                    Status::Info => pill("Info", "plain"),
                },
            };
            app.set_checks(model(sorted.into_iter().map(row).collect()));
        });
    }

    // Appearance

    fn show_palette(&self) {
        let Some(window) = self.window() else { return };
        let state = self.state.borrow();
        let p = &state.palette;
        let theme = window.global::<Theme>();
        theme.set_accent(theme::slint_color(&p.accent));
        theme.set_on_accent(theme::slint_color(&p.on_accent));
        theme.set_bright(theme::slint_color(&p.bright));
        theme.set_soft(theme::slint_color(&p.soft));
        theme.set_window(theme::slint_color(&p.window));
        theme.set_sidebar(theme::slint_color(&p.sidebar));
        theme.set_card(theme::slint_color(&p.card));
        theme.set_raised(theme::slint_color(&p.raised));
        theme.set_border(theme::slint_color(&p.border));
        theme.set_text(theme::slint_color(&p.text));
        theme.set_muted(theme::slint_color(&p.muted));
        window.global::<App>().set_logo(icons::app_icon(p, 128));
    }

    fn show_accent(&self) {
        self.with_ui(|app| {
            let accent: SharedString =
                self.state.borrow().store.settings.accent_color.as_str().into();
            app.set_accent(accent.clone());
            app.set_accent_text(accent);
        });
    }

    fn preview_accent(&self, color: &str) {
        self.state.borrow_mut().palette = Palette::new(color);
        self.show_palette();
        self.update_tray();
    }

    pub fn set_accent(&self, color: &str) {
        let color = normalize_accent(color);
        self.state.borrow_mut().store.settings.accent_color = color.clone();
        self.save();
        self.preview_accent(&color);
        self.show_accent();
    }

    fn accent_typed(&self) {
        if self.state.borrow().dialog == "colour" {
            return; // The field lost focus because the picker opened.
        }
        let Some(window) = self.window() else { return };
        let typed = parse_accent(&window.global::<App>().get_accent_text());
        let current = self.state.borrow().store.settings.accent_color.clone();
        match typed {
            Some(color) if color != current => self.set_accent(&color),
            _ => self.show_accent(),
        }
    }

    fn open_picker(&self) {
        self.show_accent();
        let current = self.state.borrow().store.settings.accent_color.clone();
        let (hue, saturation, brightness) = theme::to_hsv(&current);
        self.with_ui(|app| {
            app.set_hue(hue as f32);
            app.set_saturation(saturation as f32);
            app.set_brightness(brightness as f32);
        });
        self.ask("colour");
    }

    fn picker_moved(&self) {
        let Some(window) = self.window() else { return };
        let app = window.global::<App>();
        let [hue, saturation, brightness] =
            [app.get_hue(), app.get_saturation(), app.get_brightness()].map(f64::from);
        let color = theme::from_hsv(hue, saturation, brightness);
        app.set_accent_text(color.as_str().into());
        self.preview_accent(&color);
    }

    fn close_picker(&self, keep: bool) {
        self.ask("");
        let Some(window) = self.window() else { return };
        if keep {
            self.set_accent(&window.global::<App>().get_accent_text());
        } else {
            let saved = self.state.borrow().store.settings.accent_color.clone();
            self.preview_accent(&saved);
            self.show_accent();
        }
    }

    // Dialogs

    fn ask(&self, dialog: &'static str) {
        self.state.borrow_mut().dialog = dialog;
        self.render_messages();
    }

    fn answer(&self, yes: bool) {
        let dialog = self.state.borrow().dialog;
        self.ask("");
        let device = self.state.borrow_mut().pair_question.take();
        match (dialog, device) {
            ("undo", _) if yes => self.run_fix("all", true),
            ("pair", Some(device)) if yes => self.pair(device),
            _ => {}
        }
    }

    pub fn banner(&self) -> Message {
        self.state.borrow().banner.clone()
    }

    pub fn settings(&self) -> crate::model::AppSettings {
        self.state.borrow().store.settings.clone()
    }
}
