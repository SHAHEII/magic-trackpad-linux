// SPDX-License-Identifier: GPL-3.0-or-later
//! Command line. `--diagnose`, `--apply` and `--root-helper` never open a window.

use crate::apply::apply_saved;
use crate::diagnostics::{Options, Status, collect_checks, render_report};
use crate::store::SettingsStore;

const USAGE: &str =
    "usage: magic-trackpad [-h] [--version] [--diagnose] [--strict] [--apply] [--tray]";
const HELP: &str = "
Magic Trackpad setup for Linux

options:
  -h, --help  show this help message and exit
  --version   show the version and exit
  --diagnose  Print a pass/fail report and exit
  --strict    With --diagnose, exit 1 if any check failed
  --apply     Apply saved touchpad settings and exit
  --tray      Start in the tray without showing the window
";

#[derive(Default, Debug)]
struct Args {
    diagnose: bool,
    strict: bool,
    apply: bool,
    tray: bool,
    quit_after_start: bool,
    screenshot: Option<String>,
}

pub fn main(raw: Vec<String>) -> i32 {
    if raw.first().is_some_and(|arg| arg == "--root-helper") {
        return crate::root_helper::main(&raw[1..]);
    }
    let mut args = Args::default();
    let mut rest = raw.into_iter();
    while let Some(arg) = rest.next() {
        match arg.as_str() {
            "-h" | "--help" => {
                println!("{USAGE}\n{HELP}");
                return 0;
            }
            "--version" => {
                println!("magic-trackpad {}", crate::VERSION);
                return 0;
            }
            "--diagnose" => args.diagnose = true,
            "--strict" => args.strict = true,
            "--apply" => args.apply = true,
            "--tray" => args.tray = true,
            "--quit-after-start" => args.quit_after_start = true,
            // Renders one page to a PNG without a display. Used for docs and tests.
            "--screenshot" => args.screenshot = rest.next(),
            other => {
                eprintln!("{USAGE}\nmagic-trackpad: error: unrecognized arguments: {other}");
                return 2;
            }
        }
    }
    if args.diagnose {
        let checks = collect_checks(&Options::default());
        print!("{}", render_report(&checks));
        let failed = checks.iter().any(|check| check.status == Status::Fail);
        return i32::from(args.strict && failed);
    }
    if args.apply && !args.tray && !args.quit_after_start {
        let (ok, text) = apply_saved(&SettingsStore::open());
        println!("{text}");
        return i32::from(!ok);
    }
    if let Some(target) = args.screenshot {
        return crate::gui::screenshot(&target);
    }
    crate::gui::run(args.tray, args.quit_after_start)
}
