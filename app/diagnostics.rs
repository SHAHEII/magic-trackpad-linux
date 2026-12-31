// SPDX-License-Identifier: GPL-3.0-or-later
//! Pass/fail checks. X11 queries run only when a caller asks for them.

use std::path::Path;

use crate::backends::hyprland::REQUIRE_LINE;
use crate::backends::x11::parse_xinput_list;
use crate::battery::scan_batteries;
use crate::detect::{DetectedDevice, entries, scan_devices};
use crate::fixes::{is_managed, missing_bluetooth_keys, quirks_cover};
use crate::ids::{Generation, PRODUCT_USBC, Transport};
use crate::inventory::{build_inventory, primary_device};
use crate::kernel::{mt2_supported, parse_kernel_version, usbc_supported};
use crate::paths::{SystemPaths, hypr_config_dir, settings_path};
use crate::session::{Desktop, Env, desktop_and_display, session_env, x11_queries_allowed};
use crate::util::{Runner, argv, read_text, run_cmd};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Status {
    Fail,
    Warn,
    Pass,
    Info,
}

impl Status {
    fn tag(self) -> &'static str {
        match self {
            Self::Pass => "PASS",
            Self::Fail => "FAIL",
            Self::Warn => "WARN",
            Self::Info => "INFO",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Check {
    pub name: String,
    pub status: Status,
    pub detail: String,
}

pub struct Options<'a> {
    pub env: Env,
    pub paths: SystemPaths,
    pub run: Runner<'a>,
    pub release: String,
}

impl Default for Options<'_> {
    fn default() -> Self {
        Self {
            env: session_env(),
            paths: SystemPaths::default(),
            run: &run_cmd,
            release: rustix::system::uname().release().to_string_lossy().into_owned(),
        }
    }
}

/// Accept our file, the user's own, or the sections libinput ships itself.
fn quirks_check(paths: &SystemPaths, devices: &[DetectedDevice]) -> (Status, String) {
    let mut products: Vec<u32> = devices.iter().map(|device| device.product).collect();
    if products.is_empty() {
        products.push(PRODUCT_USBC);
    }
    let covered = |text: &str| products.iter().all(|product| quirks_cover(text, *product));
    let local = read_text(&paths.quirks());
    if covered(&local) {
        return (Status::Pass, format!("{} covers this trackpad.", paths.quirks().display()));
    }
    let shipped: Vec<_> = entries(&paths.system_quirks_dir())
        .into_iter()
        .filter(|path| path.extension().is_some_and(|kind| kind == "quirks"))
        .collect();
    let mut all: Vec<String> = shipped.iter().map(|path| read_text(path)).collect();
    all.push(local);
    if covered(&all.join("\n")) {
        let detail = "libinput already includes settings for this trackpad. No fix is needed.";
        return (Status::Pass, detail.into());
    }
    if shipped.is_empty() {
        let detail = "libinput's own quirks were not found, so this could not be checked.";
        return (Status::Info, detail.into());
    }
    let affected = !devices.is_empty() && products.contains(&PRODUCT_USBC);
    (
        if affected { Status::Fail } else { Status::Warn },
        "This libinput has no complete settings for the trackpad. USB-C pads need \
         AttrPressureRange=3:0 or touches jump or drop. Install the libinput quirks fix."
            .into(),
    )
}

fn unbound_hint(transport: Transport) -> String {
    let bluetooth = if transport == Transport::Bluetooth {
        "UserspaceHID=true bypasses it; install the Bluetooth fix and reconnect. "
    } else {
        ""
    };
    format!(
        "hid-magicmouse is not bound. {bluetooth}A too-old kernel also leaves USB-C on hid-generic."
    )
}

fn or(text: &str, fallback: &str) -> String {
    if text.is_empty() { fallback } else { text }.to_string()
}

pub fn collect_checks(options: &Options) -> Vec<Check> {
    use Status::{Fail, Info, Pass, Warn};
    let Options { env, paths, run, release } = options;
    let mut checks = Vec::new();
    let mut add = |name: &str, status: Status, detail: String| {
        checks.push(Check { name: name.into(), status, detail });
    };

    let version = parse_kernel_version(release);
    let usb_c_ok = usbc_supported(version);
    add(
        "Kernel",
        if usb_c_ok { Pass } else { Warn },
        format!(
            "{release}. USB-C Magic Trackpad (05ac/004c:0324) {}",
            if usb_c_ok {
                "is covered by hid-magicmouse on this version."
            } else {
                "needs 6.12.5+, 6.6.66+, 6.1.120+, or 6.13+."
            }
        ),
    );

    let devices = scan_devices(&paths.sysfs);
    let views = build_inventory(&devices, &[], &scan_batteries(&paths.sysfs));
    let (desktop, display) = desktop_and_display(env);
    add("Session", Info, format!("desktop={} display={}", desktop.key(), display.key()));

    if devices.is_empty() {
        let detail = "No Magic Trackpad in sysfs. Plug it in or connect Bluetooth.";
        add("Trackpad present", Warn, detail.into());
    }
    for device in &devices {
        let bound = device.driver == "magicmouse";
        add(
            &format!("Driver {}", device.name),
            if bound { Pass } else { Fail },
            format!(
                "{} via {}, vendor={:#06x} product={:#06x} version={:#x} driver={}. {}",
                device.generation.key(),
                device.transport.key(),
                device.vendor,
                device.product,
                device.version,
                or(&device.driver, "unbound"),
                if bound {
                    "hid-magicmouse is bound.".into()
                } else {
                    unbound_hint(device.transport)
                }
            ),
        );
        if device.product == PRODUCT_USBC && !usb_c_ok {
            add(
                "USB-C kernel support",
                Fail,
                "This kernel does not list 0x0324 in hid-magicmouse. \
                 Upgrade to 6.12.5+, 6.6.66+, 6.1.120+, or 6.13+."
                    .into(),
            );
        }
        let second = matches!(device.generation, Generation::Mt2 | Generation::Mt2Year2021);
        if second && !mt2_supported(version) {
            let detail = "Magic Trackpad 2 needs Linux 5.15 or newer.";
            add("Trackpad 2 kernel support", Fail, detail.into());
        }
    }

    let module = paths.driver_parameters();
    if module.is_dir() {
        let read = |name: &str| read_text(&module.join(name)).trim().to_string();
        let (speed, third) = (read("scroll_speed"), read("emulate_3button"));
        let mut detail =
            format!("loaded, scroll_speed={} emulate_3button={}", or(&speed, "?"), or(&third, "?"));
        let on = third.to_uppercase().starts_with('Y') || third == "1";
        if on {
            detail += ". emulate_3button is on; that splits clicks by position and feels jumpy \
                       with clickfinger.";
        }
        add("hid_magicmouse", if on { Warn } else { Pass }, detail);
    } else {
        add(
            "hid_magicmouse",
            if devices.is_empty() { Warn } else { Fail },
            "Module is not loaded. modprobe hid_magicmouse, or the device is on hid-generic."
                .into(),
        );
    }

    let (status, detail) = match primary_device(&views) {
        None => (Info, "No trackpad to read a battery from.".into()),
        Some(view) => match view.battery_percent {
            Some(percent) => (
                Pass,
                format!(
                    "{percent}% from {} ({}).",
                    or(view.battery_source, "unknown"),
                    or(&view.battery_status, "no status")
                ),
            ),
            None if view.unreliable_zero => (
                Warn,
                "power_supply capacity is 0 with status Unknown. hid-magicmouse registered the \
                 supply but did not read a report. The tray shows battery unknown instead of 0%."
                    .into(),
            ),
            None if view.generation == Generation::Mt1 => (
                Info,
                "Magic Trackpad 1 uses AA cells. The kernel does not report a percentage.".into(),
            ),
            None => (Warn, "No battery percentage from power_supply or BlueZ Battery1.".into()),
        },
    };
    add("Battery", status, detail);

    let (status, detail) = quirks_check(paths, &devices);
    add("libinput quirks", status, detail);

    let managed = |path: &Path| is_managed(&read_text(path));
    let rules = paths.udev_rules();
    if managed(&rules) {
        add("udev rules", Pass, rules.display().to_string());
    } else {
        let detail = "Autosuspend rules are not installed. USB pads can sleep mid-gesture.";
        add("udev rules", Warn, detail.into());
    }

    let missing = missing_bluetooth_keys(&read_text(&paths.input_conf()));
    if missing.is_empty() {
        let detail = "UserspaceHID=false, IdleTimeout=0, ClassicBondedOnly=false.";
        add("BlueZ input.conf", Pass, detail.into());
    } else {
        add(
            "BlueZ input.conf",
            Warn,
            format!(
                "Missing {}. UserspaceHID=true bypasses hid-magicmouse and can drop \
                 Magic Trackpad 2 every ~22s.",
                missing.join(", ")
            ),
        );
    }

    let conf = paths.modprobe();
    if managed(&conf) {
        add("modprobe.d", Pass, conf.display().to_string());
    } else {
        add(
            "modprobe.d",
            Info,
            "No managed hid_magicmouse.conf. Trackpad 2 and USB-C ignore scroll_speed; \
             Trackpad 1 uses it."
                .into(),
        );
    }

    let bluetooth = run(&argv(&["systemctl", "is-active", "bluetooth"]));
    let state = or(bluetooth.stdout.trim(), bluetooth.stderr.trim());
    add(
        "bluetooth.service",
        if bluetooth.ok() && state == "active" { Pass } else { Warn },
        or(&state, "systemctl is-active bluetooth failed"),
    );

    let settings = settings_path();
    let state = if settings.is_file() { "exists" } else { "is not created yet" };
    add("Saved settings", Info, format!("{} {state}.", settings.display()));

    if x11_queries_allowed(env) {
        let listed = run(&argv(&["xinput", "list"]));
        let found = parse_xinput_list(&listed.stdout);
        let (status, detail) = if listed.code == 127 {
            (Fail, "xinput is not installed.".into())
        } else if !listed.ok() {
            (Fail, or(&listed.message(), "xinput list failed"))
        } else if found.is_empty() {
            (Warn, "xinput is working and did not list a Magic Trackpad.".into())
        } else {
            let pads: Vec<_> = found.iter().map(|(name, id)| format!("{name} id={id}")).collect();
            (Pass, pads.join(", "))
        };
        add("xinput", status, detail);
    } else {
        add(
            "xinput",
            Info,
            "Skipped. This is not an X11 session, so xinput would see Xwayland or nothing.".into(),
        );
    }

    if desktop == Desktop::Hyprland {
        let version = run(&argv(&["hyprctl", "version"]));
        let (status, detail) = if version.code == 127 {
            (Fail, "hyprctl is not installed.".into())
        } else if !version.ok() {
            (Warn, or(&version.message(), "hyprctl version failed"))
        } else {
            let first = version.stdout.trim().lines().next().unwrap_or("");
            (Pass, or(first, "hyprctl responded"))
        };
        add("hyprctl", status, detail);
        let config = hypr_config_dir().join("hyprland.lua");
        if read_text(&config).contains(REQUIRE_LINE) {
            add("Hyprland include", Pass, config.display().to_string());
        } else {
            let detail = format!("{} does not require magic_trackpad yet.", config.display());
            add("Hyprland include", Warn, detail);
        }
    }
    checks
}

pub fn render_report(checks: &[Check]) -> String {
    let count = |status: Status| checks.iter().filter(|check| check.status == status).count();
    let mut lines = vec![
        "Magic Trackpad diagnostics".to_string(),
        "==========================".to_string(),
        String::new(),
    ];
    lines.extend(checks.iter().map(|c| format!("[{}] {}: {}", c.status.tag(), c.name, c.detail)));
    lines.push(String::new());
    lines.push(format!(
        "Summary: {} passed, {} failed, {} warnings, {} info",
        count(Status::Pass),
        count(Status::Fail),
        count(Status::Warn),
        count(Status::Info)
    ));
    lines.join("\n") + "\n"
}
