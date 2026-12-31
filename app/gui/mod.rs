// SPDX-License-Identifier: GPL-3.0-or-later
//! The window and the tray.
//!
//! `Controller` holds all state and lives on the event loop thread. The window
//! only exists while it is open; closing to the tray frees it, and opening it
//! again fills a new one from the same state.

mod controller;
mod headless;
pub mod icons;
pub mod theme;
mod tray;
mod watch;

pub mod ui {
    #![allow(clippy::all)]
    slint::include_modules!();
}

use std::cell::RefCell;
use std::rc::Rc;
use std::time::Duration;

pub use controller::{Controller, Services};
pub use headless::{screenshot, use_headless_platform};

use crate::ids::APP_ID;
use crate::store::SettingsStore;

thread_local! {
    static CONTROLLER: RefCell<Option<Rc<Controller>>> = const { RefCell::new(None) };
}

/// Runs something on the event loop thread, from any thread.
fn post(action: impl FnOnce(&Controller) + Send + 'static) {
    // This only fails while the app is quitting.
    let _ = slint::invoke_from_event_loop(move || {
        let controller = CONTROLLER.with(|slot| slot.borrow().clone());
        if let Some(controller) = controller {
            action(&controller);
        }
    });
}

fn has_display() -> bool {
    ["WAYLAND_DISPLAY", "DISPLAY"]
        .iter()
        .any(|name| std::env::var_os(name).is_some_and(|value| !value.is_empty()))
}

pub fn run(start_hidden: bool, quit_after_start: bool) -> i32 {
    if quit_after_start && !has_display() {
        return headless::smoke_test();
    }
    // Asked before the display is opened, so a second launch is instant.
    if !quit_after_start && !watch::claim_instance() {
        return 0;
    }
    match run_event_loop(start_hidden, quit_after_start) {
        Ok(()) => 0,
        Err(error) => {
            eprintln!("magic-trackpad: could not open a window: {error}");
            1
        }
    }
}

fn run_event_loop(start_hidden: bool, quit_after_start: bool) -> Result<(), slint::PlatformError> {
    slint::BackendSelector::new().backend_name("winit".into()).select()?;
    slint::set_xdg_app_id(APP_ID)?;
    let controller = Controller::new(SettingsStore::open(), Services::real());
    CONTROLLER.with(|slot| *slot.borrow_mut() = Some(controller.clone()));
    if quit_after_start {
        controller.open_window()?;
        slint::Timer::single_shot(Duration::from_millis(300), || {
            let _ = slint::quit_event_loop();
        });
    } else {
        if !start_hidden {
            controller.open_window()?;
        }
        controller.start();
        watch::watch_kernel();
    }
    let result = slint::run_event_loop_until_quit();
    controller.stop();
    CONTROLLER.with(|slot| slot.borrow_mut().take());
    result
}
