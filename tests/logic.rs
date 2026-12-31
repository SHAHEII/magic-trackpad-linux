// SPDX-License-Identifier: GPL-3.0-or-later
//! Ported from the Python suite (tests/test_logic.py and test_regressions.py).

use std::collections::HashMap;
use std::fs;
use std::os::unix::fs::symlink;
use std::path::Path;
use std::process::Command;

use magic_trackpad::backends::hyprland::{self, apply_hyprland, names_from_lua};
use magic_trackpad::backends::plasma::{apply_plasma, live_properties};
use magic_trackpad::backends::x11::{
    apply_x11, parse_xinput_list, parse_xinput_props, plan_xinput,
};
use magic_trackpad::backends::{ApplyResult, format_apply_report, gnome};
use magic_trackpad::battery::{interpret_capacity, match_battery, scan_batteries};
use magic_trackpad::bluez::{capability_for, pair_hint, parse_modalias};
use magic_trackpad::detect::scan_devices;
use magic_trackpad::diagnostics::{Options, Status, collect_checks, render_report};
use magic_trackpad::fixes::{
    QUIRKS_TEXT, UDEV_TEXT, merge_input_conf, missing_bluetooth_keys, modprobe_text,
};
use magic_trackpad::ids::{Generation, Transport};
use magic_trackpad::inventory::{BlueZView, build_inventory, primary_device, status_line};
use magic_trackpad::kconfig::{group_header, plasma_entries, upsert_groups};
use magic_trackpad::kernel::{parse_kernel_version, usbc_supported};
use magic_trackpad::model::{AppSettings, KernelSettings, TouchpadSettings};
use magic_trackpad::notify::LowBatteryNotifier;
use magic_trackpad::paths::SystemPaths;
use magic_trackpad::session::{Desktop, Display, Env, desktop_and_display, x11_queries_allowed};
use magic_trackpad::store::SettingsStore;
use magic_trackpad::uevent::uevent_relevant;
use magic_trackpad::util::{BusValue, CmdResult, argv, parse_busctl_value, run_cmd_for};

fn write(path: &Path, text: &str) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}

fn read(path: &Path) -> String {
    fs::read_to_string(path).unwrap()
}

fn env(pairs: &[(&str, &str)]) -> Env {
    pairs.iter().map(|(key, value)| (key.to_string(), value.to_string())).collect()
}

fn strings(items: &[&str]) -> Vec<String> {
    argv(items)
}

#[test]
fn generations_and_ids() {
    let root = tempfile::tempdir().unwrap();
    let event = root.path().join("class/input/event5/device");
    write(&event.join("name"), "Apple Inc. Magic Trackpad\n");
    write(&event.join("id/vendor"), "004c\n");
    write(&event.join("id/product"), "0265\n");
    write(&event.join("id/version"), "0110\n");
    write(&event.join("id/bustype"), "0005\n");
    write(&event.join("uniq"), "aa:bb:cc:dd:ee:ff\n");
    symlink("/sys/bus/hid/drivers/magicmouse", event.join("driver")).unwrap();
    let supply = root.path().join("class/power_supply/hid-aa:bb:cc:dd:ee:ff-battery");
    write(&supply.join("capacity"), "73\n");
    write(&supply.join("status"), "Discharging\n");
    write(&supply.join("scope"), "Device\n");

    let found = scan_devices(root.path());
    assert_eq!(found.len(), 1);
    assert_eq!(found[0].generation, Generation::Mt2Year2021);
    assert_eq!(found[0].transport, Transport::Bluetooth);
    assert_eq!(found[0].driver, "magicmouse");
    let batteries = scan_batteries(root.path());
    let battery = match_battery(&found[0].uniq, &found[0].hid_path, &batteries).unwrap();
    assert_eq!(battery.percent, Some(73));
    let views = build_inventory(&found, &[], &batteries);
    assert_eq!(status_line(views.first()), "Magic Trackpad 2 (2021) · 73% · Bluetooth");
}

#[test]
fn usb_c_and_unreliable_zero() {
    let root = tempfile::tempdir().unwrap();
    let event = root.path().join("class/input/event2/device");
    write(&event.join("name"), "Apple Inc. Magic Trackpad USB-C\n");
    write(&event.join("id/vendor"), "05ac\n");
    write(&event.join("id/product"), "0324\n");
    write(&event.join("id/version"), "0314\n");
    write(&event.join("id/bustype"), "0003\n");
    write(&event.join("uniq"), "\n");
    let found = scan_devices(root.path());
    assert_eq!((found[0].generation, found[0].transport), (Generation::UsbC, Transport::Usb));
    assert_eq!(interpret_capacity(Some(0), "Unknown"), (None, true));
    assert_eq!(interpret_capacity(Some(0), "Discharging"), (Some(0), false));
}

#[test]
fn kernel_usbc_versions() {
    for good in
        ["6.12.48-amd64", "6.12.5-arch1-1", "6.13.0", "7.0.3", "6.6.66", "6.1.120", "7.3-rc1"]
    {
        assert!(usbc_supported(parse_kernel_version(good)), "{good}");
    }
    for bad in ["6.12.4", "6.6.65", "6.11.0", "nonsense"] {
        assert!(!usbc_supported(parse_kernel_version(bad)), "{bad}");
    }
}

#[test]
fn settings_are_clamped_and_survive_bad_values() {
    let mut settings = AppSettings { low_battery_percent: 99, ..AppSettings::default() };
    settings.touchpad.pointer_speed = 2.0;
    settings.touchpad.scroll_factor = 0.0;
    let loaded = AppSettings::from_json(&settings.to_json());
    assert_eq!(loaded.touchpad.pointer_speed, 1.0);
    assert_eq!(loaded.touchpad.scroll_factor, 0.1);
    assert_eq!(loaded.low_battery_percent, 50);

    let mixed = r#"{"close_to_tray": "what", "accent_color": 5, "low_battery_percent": 20}"#;
    let loaded = AppSettings::from_json(mixed);
    assert!(loaded.close_to_tray);
    assert_eq!((loaded.accent_color.as_str(), loaded.low_battery_percent), ("#a855f7", 20));
    assert_eq!(AppSettings::from_json("not json"), AppSettings::default());
}

#[test]
fn settings_file_round_trips() {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("sub/settings.json");
    let mut store = SettingsStore::at(path.clone());
    store.settings.touchpad.natural_scroll = false;
    store.save().unwrap();
    assert!(!SettingsStore::at(path.clone()).settings.touchpad.natural_scroll);
    let raw: serde_json::Value = serde_json::from_str(&read(&path)).unwrap();
    assert_eq!(raw["version"], 1);
}

#[test]
fn session_prefers_plasma_and_skips_xwayland() {
    let plasma =
        env(&[("XDG_CURRENT_DESKTOP", "KDE"), ("XDG_SESSION_TYPE", "x11"), ("DISPLAY", ":0")]);
    assert_eq!(desktop_and_display(&plasma), (Desktop::Plasma, Display::X11));
    let hypr = env(&[
        ("XDG_CURRENT_DESKTOP", "Hyprland"),
        ("WAYLAND_DISPLAY", "wayland-1"),
        ("DISPLAY", ":0"),
    ]);
    assert_eq!(desktop_and_display(&hypr), (Desktop::Hyprland, Display::Wayland));
    let ubuntu = env(&[("XDG_CURRENT_DESKTOP", "ubuntu:Unity")]);
    assert_eq!(desktop_and_display(&ubuntu).0, Desktop::Gnome);
    assert!(!x11_queries_allowed(&hypr));
    assert!(x11_queries_allowed(&env(&[("DISPLAY", ":99")])));
}

#[test]
fn xinput_plan() {
    let text = "⎜   ↳ Apple Inc. Magic Trackpad                \tid=10\t[slave  pointer  (2)]\n";
    let pads = parse_xinput_list(text);
    assert_eq!(pads, [("Apple Inc. Magic Trackpad".to_string(), "10".to_string())]);
    let props = parse_xinput_props(
        "\tlibinput Tapping Enabled (302):\t0\n\
         \tlibinput Tapping Enabled Default (303):\t0\n\
         \tlibinput Accel Profile Enabled (305):\t1, 0, 0\n",
    );
    assert_eq!(props.len(), 2);
    let plan = plan_xinput("10", &props, &TouchpadSettings::default());
    let profile = "xinput set-prop 10 libinput Accel Profile Enabled 1 0 0";
    assert!(plan.commands.iter().any(|command| command.join(" ") == profile));
    assert!(
        plan.errors
            .contains(&"xinput has no 'libinput Click Method Enabled' (click method).".into())
    );
}

#[test]
fn xinput_apply_sets_every_property() {
    let every = [
        "Tapping Enabled",
        "Tapping Drag Enabled",
        "Tapping Drag Lock Enabled",
        "Natural Scrolling Enabled",
        "Disable While Typing Enabled",
        "Scroll Method Enabled",
        "Click Method Enabled",
        "Accel Speed",
        "Accel Profile Enabled",
        "Scroll Factor",
    ];
    let props: String =
        every.iter().map(|name| format!("\tlibinput {name} (300):\t0, 0\n")).collect();
    let run = |command: &[String]| match command[1].as_str() {
        "list" => CmdResult::new(0, "Magic Trackpad   \tid=9\t[slave]\n", ""),
        "list-props" => CmdResult::new(0, &props, ""),
        _ => CmdResult::new(0, "", ""),
    };
    let result = apply_x11(&TouchpadSettings::default(), &run);
    assert!(result.ok, "{result:?}");
    assert_eq!(result.applied.len(), every.len());
    let missing = apply_x11(&TouchpadSettings::default(), &|_| CmdResult::new(127, "", ""));
    assert_eq!(missing.errors, ["xinput is not installed."]);
}

#[test]
fn plasma_keys_and_properties() {
    let header = group_header(76, 613, "Apple Inc. Magic Trackpad").unwrap();
    let entries = plasma_entries(&TouchpadSettings::default());
    let map: HashMap<_, _> = entries.iter().cloned().collect();
    assert_eq!((map["ClickMethod"].as_str(), map["ScrollMethod"].as_str()), ("2", "1"));
    assert_eq!(map["PointerAccelerationProfile"], "2");
    let text = upsert_groups("[Mouse]\nAcceleration=1\n", &[(header.clone(), entries.clone())]);
    assert!(text.contains(&format!("{header}\n")) && text.contains("Acceleration=1"));
    assert_eq!(upsert_groups(&text, &[(header.clone(), entries.clone())]), text);

    let custom = format!("{header}\nTapToClick=false\nMine=1\n\n[Other]\nA=b\n");
    let updated = upsert_groups(&custom, &[(header, entries)]);
    assert!(updated.contains("TapToClick=true\nMine=1\n"));
    assert!(updated.ends_with("ScrollFactor=1.000\n\n[Other]\nA=b\n"), "{updated}");

    let names: Vec<_> =
        live_properties(&TouchpadSettings::default()).iter().map(|item| item.0).collect();
    assert!(names.contains(&"scrollTwoFinger") && !names.contains(&"scrollEdge"));
    assert_eq!(group_header(1, 2, "a]b"), None);
}

#[test]
fn plasma_apply_reports_live_and_saved_state() {
    let root = tempfile::tempdir().unwrap();
    let rc = root.path().join("kcminputrc");
    let run = |command: &[String]| match command.last().unwrap().as_str() {
        "devicesSysNames" => CmdResult::new(0, "as 2 \"event3\" \"event9\"\n", ""),
        "vendor" => CmdResult::new(0, "u 1452\n", ""),
        "product" if command[4].ends_with("event9") => CmdResult::new(0, "u 804\n", ""),
        "product" => CmdResult::new(0, "u 1\n", ""),
        "name" if command[4].ends_with("event9") => {
            CmdResult::new(0, "s \"Apple Inc. Magic Trackpad\"\n", "")
        }
        "name" => CmdResult::new(0, "s \"Keyboard\"\n", ""),
        _ => CmdResult::new(0, "", ""),
    };
    let result = apply_plasma(&TouchpadSettings::default(), &[], &rc, &run);
    assert!(result.ok && result.persisted, "{result:?}");
    assert_eq!(result.applied.len(), 10);
    assert!(read(&rc).contains("[Libinput][1452][804][Apple Inc. Magic Trackpad]"));
    let absent =
        apply_plasma(&TouchpadSettings::default(), &[], &rc, &|_| CmdResult::new(1, "", "gone"));
    assert!(!absent.ok);
    assert_eq!(absent.errors, ["KWin InputDevice list failed: gone"]);
}

#[test]
fn hyprland_lua_and_require() {
    let version =
        hyprland::parse_hyprland_version("Hyprland 0.57.1 built from branch main\nTag: v0.57.1");
    assert_eq!(version, Some((0, 57, 1)));
    assert!(hyprland::version_uses_lua((0, 57, 0)) && !hyprland::version_uses_lua((0, 56, 1)));
    let json = r#"{"mice":[{"name":"other"}],"touchpads":[{"name":"apple-inc.-magic-trackpad"}]}"#;
    let names = hyprland::names_from_hyprctl(json);
    assert_eq!(names, ["apple-inc.-magic-trackpad"]);
    assert_eq!(hyprland::names_from_hyprctl("\tname: magic-trackpad\n"), ["magic-trackpad"]);
    let body = hyprland::lua_file(&names, &TouchpadSettings::default());
    for expected in [
        "name = \"apple-inc.-magic-trackpad\"",
        "natural_scroll = true",
        "clickfinger_behavior = true",
    ] {
        assert!(body.contains(expected), "{expected}");
    }
    let odd = strings(&["magic \"trackpad\" \\ x"]);
    assert_eq!(names_from_lua(&hyprland::lua_file(&odd, &TouchpadSettings::default())), odd);
    let updated = hyprland::ensure_require("hl.config({ autogenerated = false })");
    assert_eq!(updated.matches(hyprland::REQUIRE_LINE).count(), 1);
    assert_eq!(hyprland::ensure_require(&updated), updated);
    assert!(hyprland::looks_like_hyprlang(
        "monitor=,preferred,auto,1\nbind = SUPER, Q, killactive\n"
    ));
    assert!(!hyprland::looks_like_hyprlang(&updated));
}

fn hyprctl(names: &'static [&'static str]) -> impl Fn(&[String]) -> CmdResult {
    move |command| match command[1].as_str() {
        "version" => CmdResult::new(0, "Hyprland 0.57.2", ""),
        "devices" => {
            let mice: Vec<_> = names.iter().map(|name| serde_json::json!({"name": name})).collect();
            CmdResult::new(0, &serde_json::json!({"mice": mice}).to_string(), "")
        }
        _ => CmdResult::new(0, "ok", ""),
    }
}

#[test]
fn applying_while_disconnected_keeps_hyprland_devices() {
    let root = tempfile::tempdir().unwrap();
    let lua = root.path().join("magic_trackpad.lua");
    let usual = TouchpadSettings::default();
    apply_hyprland(&usual, root.path(), &hyprctl(&["apple-inc.-magic-trackpad"]));
    let faster = TouchpadSettings { pointer_speed: 0.5, ..usual.clone() };
    assert!(!apply_hyprland(&faster, root.path(), &hyprctl(&[])).ok);
    assert_eq!(names_from_lua(&read(&lua)), ["apple-inc.-magic-trackpad"]);
    assert!(read(&lua).contains("sensitivity = 0.500"));
    assert!(apply_hyprland(&usual, root.path(), &hyprctl(&["magic-trackpad"])).ok);
    assert_eq!(names_from_lua(&read(&lua)), ["magic-trackpad", "apple-inc.-magic-trackpad"]);
}

#[test]
fn old_hyprland_configs_are_left_alone() {
    let root = tempfile::tempdir().unwrap();
    let old = |command: &[String]| {
        CmdResult::new(0, if command[1] == "version" { "Hyprland 0.56.0" } else { "" }, "")
    };
    let result = apply_hyprland(&TouchpadSettings::default(), root.path(), &old);
    assert!(result.errors[0].starts_with("Hyprland 0.56.0 uses hyprlang."));
    let config = root.path().join("hyprland.lua");
    write(&config, "monitor = ,preferred\n");
    apply_hyprland(&TouchpadSettings::default(), root.path(), &hyprctl(&["magic-trackpad"]));
    assert_eq!(read(&config), "monitor = ,preferred\n");
}

#[test]
fn gnome_values() {
    let areas = TouchpadSettings {
        click_method: "areas".into(),
        two_finger_scroll: false,
        scroll_factor: 2.0,
        ..TouchpadSettings::default()
    };
    let values: HashMap<_, _> = gnome::planned_values(&areas).into_iter().collect();
    assert_eq!(
        (values["click-method"].as_str(), values["edge-scrolling-enabled"].as_str()),
        ("areas", "true")
    );
    let keys: String = values.keys().map(|key| format!("{key}\n")).collect();
    let result = gnome::apply_gnome(&areas, &|command| {
        CmdResult::new(0, if command[1] == "list-keys" { &keys } else { "" }, "")
    });
    assert!(result.ok && result.warnings[0].contains("no scroll-speed key"), "{result:?}");
}

#[test]
fn fix_texts() {
    for product in ["0x0324", "0x0265", "0x030E", "AttrPressureRange=3:0"] {
        assert!(QUIRKS_TEXT.contains(product));
    }
    assert!(UDEV_TEXT.contains("power/control"));
    let conf = merge_input_conf(
        "# comment\n[General]\nUserspaceHID = true\n#IdleTimeout=30\n[Other]\nX=1\n",
    );
    assert!(conf.ends_with(
        "# comment\n[General]\nUserspaceHID=false\nIdleTimeout=0\nClassicBondedOnly=false\n[Other]\nX=1\n"
    ), "{conf}");
    assert!(missing_bluetooth_keys(&conf).is_empty());
    assert_eq!(merge_input_conf(&conf), conf);
    assert!(missing_bluetooth_keys(&merge_input_conf("")).is_empty());
    assert_eq!(missing_bluetooth_keys("#IdleTimeout=0\n").len(), 3);
    let text = modprobe_text(&KernelSettings::default());
    assert!(text.contains("scroll_speed=45") && text.contains("emulate_3button=0"));
}

/// Runs the real binary as the root helper, inside a throwaway directory.
fn helper(root: &Path, args: &[&str]) -> (bool, serde_json::Value) {
    let output = Command::new(env!("CARGO_BIN_EXE_magic-trackpad"))
        .args(["--root-helper", "--root"])
        .arg(root)
        .args(args)
        .env("MAGIC_TRACKPAD_ALLOW_FAKE_ROOT", "1")
        .output()
        .unwrap();
    (output.status.success(), serde_json::from_slice(&output.stdout).unwrap())
}

#[test]
fn root_helper_installs_and_undoes_everything() {
    let root = tempfile::tempdir().unwrap();
    let paths = SystemPaths::under(root.path());
    write(&paths.driver_parameters().join("scroll_speed"), "32\n");
    let (ok, reply) = helper(root.path(), &["install", "all", "--scroll-speed", "40"]);
    assert!(ok, "{reply}");
    assert!(read(&paths.modprobe()).contains("scroll_speed=40"));
    assert_eq!(read(&paths.driver_parameters().join("scroll_speed")), "40");
    assert!(read(&paths.input_conf()).contains("UserspaceHID=false"));
    let status = helper(root.path(), &["status"]).1;
    for name in ["modprobe", "quirks", "udev", "bluetooth"] {
        assert_eq!(status["status"][name], true, "{name}");
    }
    assert!(helper(root.path(), &["undo", "all"]).0);
    assert_eq!(read(&paths.driver_parameters().join("scroll_speed")), "32");
    for path in [paths.modprobe(), paths.quirks(), paths.udev_rules(), paths.input_conf()] {
        assert!(!path.exists(), "{}", path.display());
    }
}

#[test]
fn fixes_keep_and_restore_files_the_user_wrote() {
    let root = tempfile::tempdir().unwrap();
    let paths = SystemPaths::under(root.path());
    let originals = [
        (paths.quirks(), "[My mouse]\nMatchVendor=0x1234\nModelBouncingKeys=1\n"),
        (paths.modprobe(), "options hid_magicmouse scroll_speed=10\n"),
        (paths.udev_rules(), "# my rule\n"),
        (paths.input_conf(), "[General]\nIdleTimeout=30\n"),
    ];
    for (path, text) in &originals {
        write(path, text);
    }
    assert!(helper(root.path(), &["install", "all"]).0);
    assert!(helper(root.path(), &["install", "all"]).0);
    let merged = read(&paths.quirks());
    assert_eq!(merged.matches("[My mouse]").count(), 1);
    assert_eq!(merged.matches(QUIRKS_TEXT).count(), 1);
    assert!(merged.find(QUIRKS_TEXT) < merged.find("[My mouse]"));
    assert!(helper(root.path(), &["undo", "all"]).0);
    for (path, text) in &originals {
        assert_eq!(read(path), *text);
    }
}

#[test]
fn undo_removes_the_quirks_file_from_version_1_0() {
    let root = tempfile::tempdir().unwrap();
    let quirks = SystemPaths::under(root.path()).quirks();
    write(&quirks, QUIRKS_TEXT);
    assert!(helper(root.path(), &["undo", "quirks"]).0);
    assert!(!quirks.exists());
}

#[test]
fn root_helper_refuses_bad_requests() {
    let root = tempfile::tempdir().unwrap();
    for bad in [
        &["install"][..],
        &["install", "everything"],
        &["remove", "udev"],
        &["install", "udev", "--emulate-3button", "7"],
        &["install", "udev", "--shell"],
        &[],
    ] {
        let (ok, reply) = helper(root.path(), bad);
        assert!(!ok, "{bad:?}");
        assert_eq!(reply["messages"][0], "invalid arguments");
    }
    let run = |args: &[&str]| {
        let mut command = Command::new(env!("CARGO_BIN_EXE_magic-trackpad"));
        command.arg("--root-helper").args(args).env_remove("MAGIC_TRACKPAD_ALLOW_FAKE_ROOT");
        String::from_utf8(command.output().unwrap().stdout).unwrap()
    };
    assert!(run(&["--root", "/nowhere", "install", "udev"]).contains("refusing --root"));
    if !rustix::process::geteuid().is_root() {
        assert!(run(&["install", "udev"]).contains("must be root"));
    }
}

#[test]
fn apply_report_is_honest() {
    let (ok, text) = format_apply_report(&[ApplyResult::failed("plasma", "KWin is not running")]);
    assert!(!ok && text.contains("Could not apply.") && !text.contains("Applied."));
}

#[test]
fn low_battery_fires_once() {
    let mut notifier = LowBatteryNotifier::default();
    assert!(notifier.update(Some(10), 15, true));
    assert!(!notifier.update(Some(9), 15, true));
    assert!(!notifier.update(Some(40), 15, true));
    assert!(notifier.update(Some(14), 15, true));
    assert!(!notifier.update(None, 15, true));
    assert!(!notifier.update(Some(5), 15, false));
}

#[test]
fn bluez_parsing() {
    assert_eq!(parse_modalias("bluetooth:v004Cp0324d0314"), Some((0x004C, 0x0324)));
    assert_eq!(capability_for("legacy"), "KeyboardOnly");
    assert!(pair_hint("Authentication Failed").contains("PIN 0000"));
    let value = parse_busctl_value("as 2 \"one \\\"two\\\"\" \"caf\\303\\251\"\n");
    assert_eq!(value, Some(BusValue::List(strings(&["one \"two\"", "café"]))));
    assert_eq!(parse_busctl_value("d -0.5"), Some(BusValue::Float(-0.5)));
}

#[test]
fn commands_time_out_and_report_missing_programs() {
    let slow = run_cmd_for(&strings(&["sleep", "5"]), std::time::Duration::from_millis(50));
    assert_eq!((slow.code, slow.stderr.as_str()), (124, "timed out"));
    let missing = run_cmd_for(&strings(&["no-such-program"]), std::time::Duration::from_secs(1));
    assert_eq!(missing.code, 127);
}

#[test]
fn uevent_filter() {
    assert!(uevent_relevant(b"ACTION=add\0SUBSYSTEM=hid\0PRODUCT=4c/265/110\0"));
    assert!(!uevent_relevant(b"ACTION=add\0SUBSYSTEM=net\0"));
    assert!(!uevent_relevant(b"ACTION=add\0SUBSYSTEM=usb\0PRODUCT=46d/c547\0"));
}

#[test]
fn inventory_keeps_disconnected_bluez() {
    let pad = BlueZView {
        address: "AA:BB:CC:DD:EE:FF".into(),
        name: "Magic Trackpad 2".into(),
        paired: true,
        vendor: 0x004C,
        product: 0x0265,
        ..BlueZView::default()
    };
    let headphones = BlueZView { name: "Headphones".into(), ..pad.clone() };
    let headphones = BlueZView { vendor: 0x1234, product: 1, ..headphones };
    let views = build_inventory(&[], &[headphones, pad], &[]);
    assert_eq!(views.len(), 1);
    assert!(!views[0].connected);
    assert!(status_line(primary_device(&views)).contains("disconnected"));
}

/// sysfs as the kernel lays it out, with class/input entries as symlinks.
fn fake_usb_pad(root: &Path, bound: bool) -> SystemPaths {
    let paths = SystemPaths::under(root);
    let interface = paths.sysfs.join("devices/usb1/1-1/1-1:1.0");
    let hid = interface.join("0003:05AC:0324.0001");
    let node = hid.join("input/input5");
    write(&node.join("name"), "Apple Inc. Magic Trackpad\n");
    write(&node.join("id/vendor"), "05ac\n");
    write(&node.join("id/product"), "0324\n");
    write(&node.join("id/bustype"), "0003\n");
    write(&hid.join("uevent"), "HID_ID=0003:000005AC:00000324\n");
    symlink("/sys/bus/usb/drivers/usbhid", interface.join("driver")).unwrap();
    if bound {
        symlink("/sys/bus/hid/drivers/magicmouse", hid.join("driver")).unwrap();
    }
    fs::create_dir(node.join("event5")).unwrap();
    symlink(&node, node.join("event5/device")).unwrap();
    fs::create_dir_all(paths.sysfs.join("class/input")).unwrap();
    symlink(node.join("event5"), paths.sysfs.join("class/input/event5")).unwrap();
    paths
}

fn checks(paths: &SystemPaths) -> HashMap<String, Status> {
    let run = |command: &[String]| {
        assert_ne!(command[0], "xinput", "xinput ran outside an X11 session");
        CmdResult::new(1, "", "absent")
    };
    let options =
        Options { env: Env::new(), paths: paths.clone(), run: &run, release: "7.3.0".into() };
    let found = collect_checks(&options);
    assert!(render_report(&found).starts_with("Magic Trackpad diagnostics\n===="));
    found
        .into_iter()
        .map(|check| (check.name.split(' ').next().unwrap().to_string(), check.status))
        .collect()
}

#[test]
fn driver_is_found_through_the_sysfs_symlink() {
    for (bound, driver, status) in [(true, "magicmouse", Status::Pass), (false, "", Status::Fail)] {
        let root = tempfile::tempdir().unwrap();
        let paths = fake_usb_pad(root.path(), bound);
        assert_eq!(scan_devices(&paths.sysfs)[0].driver, driver);
        assert_eq!(checks(&paths)["Driver"], status);
    }
}

#[test]
fn quirks_shipped_by_libinput_are_accepted() {
    let root = tempfile::tempdir().unwrap();
    let paths = fake_usb_pad(root.path(), true);
    assert_eq!(checks(&paths)["libinput"], Status::Info);
    let shipped = paths.system_quirks_dir().join("50-system-apple.quirks");
    let section = "[Apple Magic Trackpad v2 USB-C (2024)]\nMatchBus=usb\nMatchVendor=0x05AC\nMatchProduct=0x0324\n";
    write(&shipped, section);
    assert_eq!(checks(&paths)["libinput"], Status::Fail);
    write(&shipped, &format!("{section}AttrPressureRange=3:0\n"));
    assert_eq!(checks(&paths)["libinput"], Status::Pass);
}
