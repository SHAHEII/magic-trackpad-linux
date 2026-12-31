// SPDX-License-Identifier: GPL-3.0-or-later
//! Apply libinput properties through the xinput command.

use regex_lite::Regex;

use super::ApplyResult;
use crate::ids::looks_like_magic_trackpad_name;
use crate::model::TouchpadSettings;
use crate::util::{Runner, argv};

const PROP_TAP: &str = "libinput Tapping Enabled";
const PROP_DRAG: &str = "libinput Tapping Drag Enabled";
const PROP_DRAG_LOCK: &str = "libinput Tapping Drag Lock Enabled";
const PROP_NATURAL: &str = "libinput Natural Scrolling Enabled";
const PROP_SCROLL: &str = "libinput Scroll Method Enabled";
const PROP_CLICK: &str = "libinput Click Method Enabled";
const PROP_DWT: &str = "libinput Disable While Typing Enabled";
const PROP_SPEED: &str = "libinput Accel Speed";
const PROP_PROFILE: &str = "libinput Accel Profile Enabled";
const PROP_FACTOR: &str = "libinput Scroll Factor";

/// Magic Trackpads in `xinput list`, as (name, id).
pub fn parse_xinput_list(text: &str) -> Vec<(String, String)> {
    let row = Regex::new(r"(.{3,}?)\s+id=(\d+)\s").expect("valid regex");
    let found = text.lines().filter_map(|line| {
        let fields = row.captures(line)?;
        let name = fields[1].trim_start_matches(|c: char| !c.is_ascii_alphanumeric()).trim();
        looks_like_magic_trackpad_name(name).then(|| (name.to_string(), fields[2].to_string()))
    });
    found.collect()
}

/// Property names with how many values each one takes.
pub fn parse_xinput_props(text: &str) -> Vec<(String, usize)> {
    let row = Regex::new(r"^\s*(.*?)\s+\(\d+\):\s*(.*)$").expect("valid regex");
    let found = text.lines().filter_map(|line| {
        let fields = row.captures(line)?;
        let count = fields[2].split(',').filter(|part| !part.trim().is_empty()).count();
        (!fields[1].ends_with("Default")).then(|| (fields[1].to_string(), count))
    });
    found.collect()
}

#[derive(Debug, Default)]
pub struct Plan {
    pub commands: Vec<Vec<String>>,
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
}

pub fn plan_xinput(id: &str, props: &[(String, usize)], settings: &TouchpadSettings) -> Plan {
    let touch = settings.sanitized();
    let values_of = |prop: &str| props.iter().find(|(name, _)| name == prop).map(|item| item.1);
    let flag = |on: bool| if on { "1" } else { "0" }.to_string();
    let choice = |first: bool, size: usize| {
        let picked = usize::from(!first);
        (0..size).map(|index| flag(index == picked)).collect::<Vec<_>>().join(" ")
    };
    let profile_values = if values_of(PROP_PROFILE).unwrap_or(2) >= 3 { 3 } else { 2 };
    let wanted = [
        (PROP_TAP, "tap to click", flag(touch.tap_to_click)),
        (PROP_DRAG, "tap and drag", flag(touch.tap_and_drag)),
        (PROP_DRAG_LOCK, "tap drag lock", flag(touch.tap_drag_lock)),
        (PROP_NATURAL, "natural scroll", flag(touch.natural_scroll)),
        (PROP_DWT, "disable while typing", flag(touch.disable_while_typing)),
        (PROP_SCROLL, "two-finger scroll", choice(touch.two_finger_scroll, 3)),
        (PROP_CLICK, "click method", choice(!touch.clickfinger(), 2)),
        (PROP_SPEED, "pointer speed", format!("{:.3}", touch.pointer_speed)),
        (PROP_PROFILE, "accel profile", choice(touch.adaptive(), profile_values)),
    ];
    let mut plan = Plan::default();
    let set = |prop: &str, values: &str| {
        let mut command = argv(&["xinput", "set-prop", id, prop]);
        command.extend(values.split(' ').map(str::to_string));
        command
    };
    for (prop, label, values) in wanted {
        if values_of(prop).is_some() {
            plan.commands.push(set(prop, &values));
        } else {
            plan.errors.push(format!("xinput has no '{prop}' ({label})."));
        }
    }
    if values_of(PROP_FACTOR).is_some() {
        plan.commands.push(set(PROP_FACTOR, &format!("{:.3}", touch.scroll_factor)));
    } else if (touch.scroll_factor - 1.0).abs() > 0.001 {
        plan.errors.push(
            "This X server has no libinput Scroll Factor property, so scroll speed was not applied."
                .into(),
        );
    } else {
        plan.warnings.push(
            "libinput Scroll Factor is not available; scroll speed is already at 1.0.".into(),
        );
    }
    plan
}

pub fn apply_x11(settings: &TouchpadSettings, run: Runner) -> ApplyResult {
    let listed = run(&argv(&["xinput", "list"]));
    if listed.code == 127 {
        return ApplyResult::failed("x11", "xinput is not installed.");
    }
    if !listed.ok() {
        return ApplyResult::failed("x11", format!("xinput list failed: {}", listed.detail()));
    }
    let devices = parse_xinput_list(&listed.stdout);
    if devices.is_empty() {
        return ApplyResult::failed("x11", "xinput did not list a Magic Trackpad.");
    }
    let mut result = ApplyResult::new("x11");
    for (name, id) in devices {
        let props = run(&argv(&["xinput", "list-props", &id]));
        if !props.ok() {
            let detail = props.stderr.trim();
            result.errors.push(format!("xinput list-props {id} ({name}) failed: {detail}"));
            continue;
        }
        let plan = plan_xinput(&id, &parse_xinput_props(&props.stdout), settings);
        result.errors.extend(plan.errors);
        result.warnings.extend(plan.warnings);
        for command in plan.commands {
            let set = run(&command);
            let label = command[3..].join(" ");
            if set.ok() {
                result.applied.push(format!("{name}: {label}"));
            } else {
                let detail = set.detail();
                result
                    .errors
                    .push(format!("xinput set-prop failed for {name} ({label}): {detail}"));
            }
        }
    }
    result.ok = result.errors.is_empty() && !result.applied.is_empty();
    result
}
