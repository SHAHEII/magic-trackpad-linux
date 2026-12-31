// SPDX-License-Identifier: GPL-3.0-or-later
//! Hyprland 0.57+ device config.
//!
//! Per the current Hyprland wiki, `hl.device` takes input options (sensitivity,
//! accel_profile, natural_scroll, scroll_method, scroll_factor, and the touchpad
//! keys tap_to_click, tap_and_drag, drag_lock, disable_while_typing,
//! clickfinger_behavior). `hyprctl eval` runs that immediately. Persistence is
//! a `magic_trackpad.lua` file required from `hyprland.lua`. Hyprlang configs
//! are left untouched.

use std::path::Path;

use regex_lite::Regex;
use serde_json::Value;

use super::ApplyResult;
use crate::ids::{MARKER, looks_like_magic_trackpad_name};
use crate::model::TouchpadSettings;
use crate::util::{Runner, argv, read_text};

pub const REQUIRE_LINE: &str = r#"pcall(require, "magic_trackpad")"#;
const LUA_NAME: &str = "magic_trackpad.lua";

type Version = (u32, u32, u32);

pub fn parse_hyprland_version(text: &str) -> Option<Version> {
    let patterns = [r"(?:Hyprland|Tag:)\s*v?(\d+)\.(\d+)\.(\d+)", r"(\d+)\.(\d+)\.(\d+)"];
    let fields = patterns
        .iter()
        .find_map(|pattern| Regex::new(pattern).expect("valid regex").captures(text))?;
    let part = |index: usize| fields[index].parse().ok();
    Some((part(1)?, part(2)?, part(3)?))
}

pub fn version_uses_lua(version: Version) -> bool {
    version >= (0, 57, 0)
}

fn walk_names(node: &Value, found: &mut Vec<String>) {
    match node {
        Value::Object(map) => {
            for (key, value) in map {
                match value {
                    Value::String(name) if key == "name" => found.push(name.clone()),
                    other => walk_names(other, found),
                }
            }
        }
        Value::Array(items) => items.iter().for_each(|item| walk_names(item, found)),
        _ => {}
    }
}

fn push_new(names: &mut Vec<String>, name: String) {
    if !names.contains(&name) {
        names.push(name);
    }
}

pub fn names_from_hyprctl(text: &str) -> Vec<String> {
    let mut found = Vec::new();
    if let Ok(node) = serde_json::from_str(text) {
        walk_names(&node, &mut found);
    }
    if found.is_empty() {
        let row = Regex::new(r#"(?im)^\s*name\s*[:=]\s*["']?(.+?)["']?\s*$"#).expect("valid regex");
        found.extend(row.captures_iter(text).map(|fields| fields[1].trim().to_string()));
    }
    let mut unique = Vec::new();
    for name in found.into_iter().filter(|name| looks_like_magic_trackpad_name(name)) {
        push_new(&mut unique, name);
    }
    unique
}

/// Trackpad names a previous apply saved in magic_trackpad.lua.
pub fn names_from_lua(text: &str) -> Vec<String> {
    let row = Regex::new(r#"(?m)^\s*name = "((?:\\.|[^"\\])*)",\s*$"#).expect("valid regex");
    let mut names = Vec::new();
    for fields in row.captures_iter(text) {
        let mut name = String::new();
        let mut chars = fields[1].chars();
        while let Some(c) = chars.next() {
            name.extend(if c == '\\' { chars.next() } else { Some(c) });
        }
        push_new(&mut names, name);
    }
    names
}

fn lua_quote(value: &str) -> String {
    let escaped = value.replace('\\', "\\\\").replace('"', "\\\"").replace(['\n', '\r'], "");
    format!("\"{escaped}\"")
}

pub fn device_call(name: &str, settings: &TouchpadSettings) -> String {
    let touch = settings.sanitized();
    let fields = [
        ("name", lua_quote(name)),
        ("sensitivity", format!("{:.3}", touch.pointer_speed)),
        ("accel_profile", lua_quote(&touch.accel_profile)),
        ("natural_scroll", touch.natural_scroll.to_string()),
        ("scroll_method", lua_quote(if touch.two_finger_scroll { "2fg" } else { "edge" })),
        ("scroll_factor", format!("{:.3}", touch.scroll_factor)),
        ("tap_to_click", touch.tap_to_click.to_string()),
        ("tap_and_drag", touch.tap_and_drag.to_string()),
        ("drag_lock", u8::from(touch.tap_drag_lock).to_string()),
        ("disable_while_typing", touch.disable_while_typing.to_string()),
        ("clickfinger_behavior", touch.clickfinger().to_string()),
    ];
    let body: String =
        fields.iter().map(|(key, value)| format!("    {key} = {value},\n")).collect();
    format!("hl.device({{\n{body}}})")
}

pub fn lua_file(names: &[String], settings: &TouchpadSettings) -> String {
    let mut text = format!(
        "-- {MARKER}\n\
         -- Rewritten by Magic Trackpad. Loaded because hyprland.lua contains:\n\
         -- {REQUIRE_LINE}\n\
         -- Keys follow https://wiki.hypr.land/configuring/core/devices/ (Hyprland 0.57+).\n\n"
    );
    if names.is_empty() {
        text += "-- No Magic Trackpad name was available from hyprctl devices yet.\n";
    }
    for name in names {
        text += &device_call(name, settings);
        text.push('\n');
    }
    text
}

pub fn eval_script(names: &[String], settings: &TouchpadSettings) -> String {
    let calls: Vec<String> =
        names.iter().map(|name| device_call(name, settings).replace('\n', " ")).collect();
    calls.join(" ")
}

pub fn looks_like_hyprlang(text: &str) -> bool {
    let lua = ["hl.config", "hl.device", "require("].iter().any(|token| text.contains(token));
    let old = Regex::new(r"(?m)^\s*(monitor|bind|input)\s*=").expect("valid regex");
    !lua && old.is_match(text)
}

pub fn ensure_require(text: &str) -> String {
    let marker = format!("-- {MARKER}-require");
    let mut text = text.to_string();
    if !text.is_empty() && !text.ends_with('\n') {
        text.push('\n');
    }
    if !text.contains(&marker) && !text.contains(REQUIRE_LINE) {
        text += &format!("\n{marker}\n{REQUIRE_LINE}\n");
    }
    text
}

pub fn apply_hyprland(settings: &TouchpadSettings, directory: &Path, run: Runner) -> ApplyResult {
    let version_cmd = run(&argv(&["hyprctl", "version"]));
    if version_cmd.code == 127 {
        return ApplyResult::failed("hyprland", "hyprctl is not installed.");
    }
    let version = version_cmd
        .ok()
        .then(|| parse_hyprland_version(&format!("{}\n{}", version_cmd.stdout, version_cmd.stderr)))
        .flatten();
    if let Some(old @ (major, minor, patch)) = version
        && !version_uses_lua(old)
    {
        return ApplyResult::failed(
            "hyprland",
            format!(
                "Hyprland {major}.{minor}.{patch} uses hyprlang. \
                 This app writes the 0.57+ Lua config and will not convert an older config."
            ),
        );
    }

    let mut result = ApplyResult::new("hyprland");
    let mut names = Vec::new();
    let listed = run(&argv(&["hyprctl", "devices", "-j"]));
    if listed.ok() {
        names = names_from_hyprctl(&listed.stdout);
    } else {
        let fallback = run(&argv(&["hyprctl", "devices"]));
        if fallback.ok() {
            names = names_from_hyprctl(&fallback.stdout);
        } else {
            result.errors.push(format!("hyprctl devices failed: {}", listed.detail()));
        }
    }

    if !names.is_empty() {
        let evaluated = run(&argv(&["hyprctl", "eval", &eval_script(&names, settings)]));
        let output = format!("{}{}", evaluated.stdout, evaluated.stderr).trim().to_string();
        if evaluated.ok() && !output.to_lowercase().contains("error") {
            result.ok = true;
            result.applied.push(format!("hyprctl eval for {}", names.join(", ")));
        } else {
            result.errors.push(format!(
                "hyprctl eval failed: {}",
                if output.is_empty() { format!("exit {}", evaluated.code) } else { output }
            ));
        }
    } else if result.errors.is_empty() {
        result.errors.push(
            "hyprctl devices did not list a Magic Trackpad, so nothing was applied live.".into(),
        );
    }

    let config = directory.join("hyprland.lua");
    let existing = read_text(&config);
    if looks_like_hyprlang(&existing) {
        result.errors.push("hyprland.lua looks like hyprlang. It was not modified.".into());
    } else if version.is_none() && existing.is_empty() && !result.ok {
        result
            .warnings
            .push("Hyprland version was not detected, so hyprland.lua was not created.".into());
    } else {
        // A disconnected pad is missing from hyprctl. Keep the names saved
        // earlier so applying without it does not erase its settings.
        let lua_path = directory.join(LUA_NAME);
        for name in names_from_lua(&read_text(&lua_path)) {
            push_new(&mut names, name);
        }
        let updated = ensure_require(&existing);
        let written =
            std::fs::create_dir_all(directory)
                .and_then(|()| std::fs::write(&lua_path, lua_file(&names, settings)))
                .and_then(|()| {
                    if updated == existing { Ok(()) } else { std::fs::write(&config, &updated) }
                });
        match written {
            Ok(()) => {
                result.persisted = true;
                if existing.is_empty() {
                    result.warnings.push(
                        "Created hyprland.lua containing only the Magic Trackpad include.".into(),
                    );
                }
                if names.is_empty() {
                    result.warnings.push(
                        "magic_trackpad.lua has no hl.device call until a trackpad name is known."
                            .into(),
                    );
                }
            }
            Err(error) => {
                result.errors.push(format!("Could not write the Hyprland config: {error}"));
            }
        }
    }
    result
}
