// SPDX-License-Identifier: GPL-3.0-or-later
//! Desktop backends. `ok` is true only when the live settings were changed.

pub mod gnome;
pub mod hyprland;
pub mod plasma;
pub mod x11;

#[derive(Clone, Debug, Default)]
pub struct ApplyResult {
    pub backend: &'static str,
    pub ok: bool,
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
    pub applied: Vec<String>,
    pub persisted: bool,
}

impl ApplyResult {
    pub fn new(backend: &'static str) -> Self {
        Self { backend, ..Self::default() }
    }

    pub fn failed(backend: &'static str, error: impl Into<String>) -> Self {
        Self { backend, errors: vec![error.into()], ..Self::default() }
    }
}

/// The settings are always saved before they are applied.
pub fn format_apply_report(results: &[ApplyResult]) -> (bool, String) {
    let ok = results.iter().any(|result| result.ok);
    let mut lines = vec!["Settings saved.".to_string()];
    lines.push(if ok { "Applied." } else { "Could not apply." }.into());
    if results.is_empty() {
        lines.push("No desktop backend was selected.".into());
    }
    for result in results {
        lines.push(format!("{}: {}", result.backend, if result.ok { "ok" } else { "failed" }));
        lines.extend(result.errors.iter().chain(&result.warnings).map(|text| format!("  {text}")));
        if result.persisted && !result.ok {
            lines.push(
                "  Saved for the next session, but the running desktop was not changed.".into(),
            );
        }
    }
    (ok, lines.join("\n"))
}
