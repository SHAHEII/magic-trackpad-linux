// SPDX-License-Identifier: GPL-3.0-or-later
//! Magic Trackpad setup tool for Linux.

pub mod apply;
pub mod autostart;
pub mod backends;
pub mod battery;
pub mod bluez;
pub mod cli;
pub mod detect;
pub mod diagnostics;
pub mod explanations;
pub mod fixes;
pub mod gui;
pub mod ids;
pub mod inventory;
pub mod kconfig;
pub mod kernel;
pub mod model;
pub mod notify;
pub mod paths;
pub mod root_helper;
pub mod session;
pub mod store;
pub mod uevent;
pub mod util;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
