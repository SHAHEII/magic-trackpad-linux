// SPDX-License-Identifier: GPL-3.0-or-later
//! Low-battery notification edge trigger. One shot until the level recovers.

#[derive(Default)]
pub struct LowBatteryNotifier {
    fired: bool,
}

impl LowBatteryNotifier {
    /// `percent` is None when the pad is disconnected or its level is unknown.
    pub fn update(&mut self, percent: Option<i64>, threshold: i64, enabled: bool) -> bool {
        let low = enabled && percent.is_some_and(|percent| percent <= threshold);
        let fire = low && !self.fired;
        self.fired = low;
        fire
    }
}
