// SPDX-License-Identifier: GPL-3.0-or-later
//! Install and undo root-owned fixes. Invoked by pkexec, never from a page open.
//!
//! It runs as root, so it takes a fixed list of arguments, writes only to the
//! paths in `SystemPaths`, and never opens a display or reads user settings.

use std::fs;
use std::io;
use std::path::Path;

use serde_json::{Map, Value, json};

use crate::fixes::{
    UDEV_TEXT, is_managed, merge_input_conf, merge_quirks, modprobe_text, parameter_values,
    without_our_quirks,
};
use crate::model::KernelSettings;
use crate::paths::SystemPaths;
use crate::util::{argv, read_text, run_cmd, write_text};

const ABSENT: &str = "MAGIC_TRACKPAD_ABSENT\n";
pub const COMPONENTS: [&str; 4] = ["modprobe", "quirks", "udev", "bluetooth"];

type Notes = Vec<String>;

/// Runs a file operation and names the file if it fails.
fn on<T>(path: &Path, result: io::Result<T>) -> Result<T, String> {
    result.map_err(|error| format!("Could not change {}: {error}", path.display()))
}

fn write(path: &Path, text: &str) -> Result<(), String> {
    on(path, write_text(path, text))
}

fn copy(from: &Path, to: &Path) -> Result<(), String> {
    let made = to.parent().map_or(Ok(()), fs::create_dir_all);
    on(to, made.and_then(|()| fs::read(from)).and_then(|bytes| fs::write(to, bytes)))
}

fn remove(path: &Path) -> Result<(), String> {
    on(path, fs::remove_file(path))
}

/// Save a file this app did not write before it is replaced.
fn backup_foreign(path: &Path, backup: &Path) -> Result<Notes, String> {
    if !path.exists() || is_managed(&read_text(path)) {
        return Ok(vec![]);
    }
    copy(path, backup)?;
    Ok(vec![format!("Saved your existing {} to {}.", path.display(), backup.display())])
}

fn restore_foreign(path: &Path, backup: &Path) -> Result<Notes, String> {
    if !backup.is_file() || path.exists() {
        return Ok(vec![]);
    }
    copy(backup, path)?;
    remove(backup)?;
    Ok(vec![format!("Restored your original {}.", path.display())])
}

fn read_params(paths: &SystemPaths) -> Map<String, Value> {
    let base = paths.driver_parameters();
    if !base.is_dir() {
        return Map::new();
    }
    let names = parameter_values(&KernelSettings::default()).map(|(name, _)| name);
    names.iter().map(|name| (name.to_string(), read_text(&base.join(name)).trim().into())).collect()
}

fn write_params<'a>(
    paths: &SystemPaths,
    values: impl Iterator<Item = (&'a str, &'a str)>,
) -> Notes {
    let base = paths.driver_parameters();
    if !base.is_dir() {
        return vec![
            "hid_magicmouse is not loaded. The conf file applies the next time the module loads."
                .into(),
        ];
    }
    let set = |(name, value): (&str, &str)| match fs::write(base.join(name), value) {
        Ok(()) => format!("Set {name}={value} live."),
        Err(error) => format!("Could not set {name} live: {error}"),
    };
    values.map(set).collect()
}

fn install_modprobe(paths: &SystemPaths, settings: &KernelSettings) -> Result<Notes, String> {
    let previous = read_params(paths);
    if !previous.is_empty() && !paths.modprobe_backup().exists() {
        write(&paths.modprobe_backup(), &Value::from(previous).to_string())?;
    }
    let path = paths.modprobe();
    let mut notes = backup_foreign(&path, &paths.modprobe_file_backup())?;
    write(&path, &modprobe_text(settings))?;
    notes.push(format!("Wrote {}.", path.display()));
    let values = parameter_values(settings);
    notes.extend(write_params(paths, values.iter().map(|(name, value)| (*name, value.as_str()))));
    Ok(notes)
}

fn install_quirks(paths: &SystemPaths) -> Result<Notes, String> {
    let path = paths.quirks();
    let current = read_text(&path);
    let mut notes = vec![];
    if !current.is_empty() && without_our_quirks(&current).is_none() {
        copy(&path, &paths.quirks_backup())?;
        notes.push(format!(
            "Kept your sections in {}. A copy is in {}.",
            path.display(),
            paths.quirks_backup().display()
        ));
    }
    write(&path, &merge_quirks(&current))?;
    notes.push(format!(
        "Wrote {}. Reconnect the trackpad so libinput re-reads quirks.",
        path.display()
    ));
    Ok(notes)
}

fn install_udev(paths: &SystemPaths) -> Result<Notes, String> {
    let path = paths.udev_rules();
    let mut notes = backup_foreign(&path, &paths.udev_backup())?;
    write(&path, UDEV_TEXT)?;
    notes.push(format!("Wrote {}.", path.display()));
    if !paths.is_real_system() {
        notes.push("Skipped udevadm reload because this is not the system /etc.".into());
        return Ok(notes);
    }
    let results = [
        run_cmd(&argv(&["udevadm", "control", "--reload"])),
        run_cmd(&argv(&["udevadm", "trigger", "--subsystem-match=input", "--action=change"])),
        run_cmd(&argv(&["udevadm", "trigger", "--subsystem-match=usb", "--action=change"])),
    ];
    notes.push(
        if results[0].code == 127 {
            "udevadm is not installed; reload the rules yourself."
        } else if results.iter().all(|result| result.ok()) {
            "Reloaded udev rules."
        } else {
            "udev reload reported an error. Replug the trackpad if the rules do not apply."
        }
        .into(),
    );
    Ok(notes)
}

fn install_bluetooth(paths: &SystemPaths, restart: bool) -> Result<Notes, String> {
    let path = paths.input_conf();
    if !paths.input_conf_backup().exists() {
        if path.exists() {
            copy(&path, &paths.input_conf_backup())?;
        } else {
            write(&paths.input_conf_backup(), ABSENT)?;
        }
    }
    write(&path, &merge_input_conf(&read_text(&path)))?;
    let mut notes = vec![format!(
        "Updated {}. Pair the trackpad again after Bluetooth restarts.",
        path.display()
    )];
    if !restart {
        notes.push(
            "Bluetooth was not restarted. Restart it before the new input.conf applies.".into(),
        );
        return Ok(notes);
    }
    let result = run_cmd(&argv(&["systemctl", "restart", "bluetooth"]));
    notes.push(if result.ok() {
        "Restarted bluetooth.service. Other Bluetooth devices will reconnect.".into()
    } else {
        format!("Could not restart bluetooth: {}", result.message())
    });
    Ok(notes)
}

fn remove_managed(path: &Path) -> Result<String, String> {
    let shown = path.display();
    if !path.exists() {
        return Ok(format!("{shown} is not installed."));
    }
    if !is_managed(&read_text(path)) {
        return Ok(format!("Refusing to delete {shown}; it is not managed by Magic Trackpad."));
    }
    remove(path)?;
    Ok(format!("Removed {shown}."))
}

fn undo_modprobe(paths: &SystemPaths) -> Result<Notes, String> {
    let mut notes = vec![remove_managed(&paths.modprobe())?];
    notes.extend(restore_foreign(&paths.modprobe(), &paths.modprobe_file_backup())?);
    let backup = paths.modprobe_backup();
    if backup.is_file() {
        let previous: Map<String, Value> =
            serde_json::from_str(&read_text(&backup)).unwrap_or_default();
        // The state file is root's own, but only ever write parameters we know.
        let known = parameter_values(&KernelSettings::default()).map(|(name, _)| name);
        let values = previous.iter().filter_map(|(name, value)| {
            known.contains(&name.as_str()).then_some((name.as_str(), value.as_str()?))
        });
        if !previous.is_empty() {
            notes.extend(write_params(paths, values));
        }
        remove(&backup)?;
    }
    Ok(notes)
}

fn undo_quirks(paths: &SystemPaths) -> Result<Notes, String> {
    let path = paths.quirks();
    let shown = path.display();
    let current = read_text(&path);
    let note = match without_our_quirks(&current) {
        None if is_managed(&current) => {
            format!("Refusing to change {shown}; its managed sections were edited.")
        }
        None => format!("No Magic Trackpad sections are installed in {shown}."),
        Some(rest) if rest.is_empty() => {
            remove(&path)?;
            format!("Removed {shown}.")
        }
        Some(rest) => {
            write(&path, &rest)?;
            format!("Removed the Magic Trackpad sections from {shown} and kept yours.")
        }
    };
    Ok(vec![note])
}

fn undo_udev(paths: &SystemPaths) -> Result<Notes, String> {
    let mut notes = vec![remove_managed(&paths.udev_rules())?];
    notes.extend(restore_foreign(&paths.udev_rules(), &paths.udev_backup())?);
    if paths.is_real_system() {
        run_cmd(&argv(&["udevadm", "control", "--reload"]));
    }
    Ok(notes)
}

fn undo_bluetooth(paths: &SystemPaths) -> Result<Notes, String> {
    let (path, backup) = (paths.input_conf(), paths.input_conf_backup());
    if !backup.is_file() {
        return Ok(vec!["No input.conf backup exists, so nothing was restored.".into()]);
    }
    let note = if read_text(&backup) == ABSENT {
        if path.exists() {
            remove(&path)?;
        }
        format!("Removed {} because it did not exist before.", path.display())
    } else {
        copy(&backup, &path)?;
        format!("Restored {} from backup.", path.display())
    };
    remove(&backup)?;
    Ok(vec![note])
}

/// Which fixes are installed, in the order of `COMPONENTS`.
pub fn installed(paths: &SystemPaths) -> [bool; 4] {
    [paths.modprobe(), paths.quirks(), paths.udev_rules(), paths.input_conf()]
        .map(|path| is_managed(&read_text(&path)))
}

#[derive(Debug, Default)]
struct Args {
    root: Option<String>,
    words: Vec<String>,
    kernel: KernelSettings,
    restart_bluetooth: bool,
}

fn parse(raw: &[String]) -> Result<Args, String> {
    let mut args = Args::default();
    let mut rest = raw.iter();
    while let Some(arg) = rest.next() {
        let (name, inline) = match arg.split_once('=') {
            Some((name, value)) if name.starts_with("--") => (name, Some(value.to_string())),
            _ => (arg.as_str(), None),
        };
        let mut value = || {
            inline.clone().or_else(|| rest.next().cloned()).ok_or(format!("{name} needs a value"))
        };
        let flag = |text: String| match text.as_str() {
            "0" => Ok(false),
            "1" => Ok(true),
            _ => Err(format!("{name} must be 0 or 1")),
        };
        match name {
            "--root" => args.root = Some(value()?),
            "--scroll-speed" => {
                args.kernel.scroll_speed =
                    value()?.parse().map_err(|_| format!("{name} must be a number"))?;
            }
            "--scroll-acceleration" => args.kernel.scroll_acceleration = flag(value()?)?,
            "--emulate-3button" => args.kernel.emulate_3button = flag(value()?)?,
            "--emulate-scroll-wheel" => args.kernel.emulate_scroll_wheel = flag(value()?)?,
            "--restart-bluetooth" if inline.is_none() => args.restart_bluetooth = true,
            _ if name.starts_with('-') => return Err(format!("unknown option {name}")),
            word => args.words.push(word.to_string()),
        }
    }
    let words: Vec<&str> = args.words.iter().map(String::as_str).collect();
    match words[..] {
        ["status"] => Ok(args),
        ["install" | "undo", component]
            if component == "all" || COMPONENTS.contains(&component) =>
        {
            Ok(args)
        }
        _ => Err("expected install, undo or status, and a component".into()),
    }
}

fn emit(ok: bool, action: &str, messages: &[String]) -> i32 {
    println!("{}", json!({"ok": ok, "action": action, "messages": messages}));
    i32::from(!ok)
}

pub fn main(raw: &[String]) -> i32 {
    let args = match parse(raw) {
        Ok(args) => args,
        Err(error) => {
            eprintln!("magic-trackpad-root: {error}");
            return emit(false, "parse", &["invalid arguments".into()]);
        }
    };
    let command = args.words[0].as_str();
    let mut paths = SystemPaths::default();
    if let Some(root) = &args.root {
        if std::env::var("MAGIC_TRACKPAD_ALLOW_FAKE_ROOT").as_deref() != Ok("1") {
            let refusal = "refusing --root without MAGIC_TRACKPAD_ALLOW_FAKE_ROOT=1";
            return emit(false, command, &[refusal.into()]);
        }
        paths = SystemPaths::under(Path::new(root));
    } else if command != "status" && !rustix::process::geteuid().is_root() {
        return emit(false, command, &["must be root (pkexec)".into()]);
    }
    if command == "status" {
        let mut status: Map<String, Value> = COMPONENTS
            .iter()
            .zip(installed(&paths))
            .map(|(name, on)| (name.to_string(), on.into()))
            .collect();
        status.insert("parameters".into(), read_params(&paths).into());
        println!("{}", json!({"ok": true, "action": "status", "status": status}));
        return 0;
    }

    let wanted = args.words[1].as_str();
    let mut messages = Notes::new();
    for component in COMPONENTS.iter().filter(|name| wanted == "all" || **name == wanted) {
        let notes = match (command, *component) {
            ("install", "modprobe") => install_modprobe(&paths, &args.kernel.sanitized()),
            ("install", "quirks") => install_quirks(&paths),
            ("install", "udev") => install_udev(&paths),
            ("install", _) => install_bluetooth(&paths, args.restart_bluetooth),
            (_, "modprobe") => undo_modprobe(&paths),
            (_, "quirks") => undo_quirks(&paths),
            (_, "udev") => undo_udev(&paths),
            _ => undo_bluetooth(&paths),
        };
        match notes {
            Ok(notes) => messages.extend(notes),
            Err(error) => messages.push(error),
        }
    }
    let failed = messages
        .iter()
        .any(|message| message.starts_with("Could not") || message.starts_with("Refusing"));
    emit(!failed, &format!("{command} {wanted}"), &messages)
}
