// SPDX-License-Identifier: GPL-3.0-or-later
//! Filesystem locations. Tests redirect etc/var/sysfs/usr with `under`.

use std::env::{home_dir, var_os};
use std::path::{Path, PathBuf};

fn from_env(name: &str) -> Option<PathBuf> {
    var_os(name).filter(|value| !value.is_empty()).map(PathBuf::from)
}

pub fn config_home() -> PathBuf {
    from_env("MAGIC_TRACKPAD_CONFIG_HOME")
        .or_else(|| from_env("XDG_CONFIG_HOME"))
        .unwrap_or_else(|| home_dir().unwrap_or_default().join(".config"))
}

pub fn settings_path() -> PathBuf {
    config_home().join("magic-trackpad/settings.json")
}

pub fn hypr_config_dir() -> PathBuf {
    from_env("MAGIC_TRACKPAD_HYPR_DIR").unwrap_or_else(|| config_home().join("hypr"))
}

pub fn autostart_path() -> PathBuf {
    config_home().join("autostart/io.github.shaheii.MagicTrackpad.desktop")
}

pub fn kcminputrc_path() -> PathBuf {
    config_home().join("kcminputrc")
}

#[derive(Clone, Debug)]
pub struct SystemPaths {
    pub etc: PathBuf,
    pub var: PathBuf,
    pub sysfs: PathBuf,
    pub usr: PathBuf,
}

impl Default for SystemPaths {
    fn default() -> Self {
        Self { etc: "/etc".into(), var: "/var".into(), sysfs: "/sys".into(), usr: "/usr".into() }
    }
}

impl SystemPaths {
    pub fn under(root: &Path) -> Self {
        Self {
            etc: root.join("etc"),
            var: root.join("var"),
            sysfs: root.join("sys"),
            usr: root.join("usr"),
        }
    }

    pub fn is_real_system(&self) -> bool {
        self.etc == Path::new("/etc")
    }

    pub fn modprobe(&self) -> PathBuf {
        self.etc.join("modprobe.d/hid_magicmouse.conf")
    }

    pub fn quirks(&self) -> PathBuf {
        self.etc.join("libinput/local-overrides.quirks")
    }

    pub fn udev_rules(&self) -> PathBuf {
        self.etc.join("udev/rules.d/99-magic-trackpad.rules")
    }

    pub fn input_conf(&self) -> PathBuf {
        self.etc.join("bluetooth/input.conf")
    }

    pub fn system_quirks_dir(&self) -> PathBuf {
        self.usr.join("share/libinput")
    }

    pub fn driver_parameters(&self) -> PathBuf {
        self.sysfs.join("module/hid_magicmouse/parameters")
    }

    fn state(&self, name: &str) -> PathBuf {
        self.var.join("lib/magic-trackpad").join(name)
    }

    pub fn modprobe_file_backup(&self) -> PathBuf {
        self.state("hid_magicmouse.conf.bak")
    }

    pub fn udev_backup(&self) -> PathBuf {
        self.state("99-magic-trackpad.rules.bak")
    }

    pub fn quirks_backup(&self) -> PathBuf {
        self.state("local-overrides.quirks.bak")
    }

    pub fn input_conf_backup(&self) -> PathBuf {
        self.state("input.conf.bak")
    }

    pub fn modprobe_backup(&self) -> PathBuf {
        self.state("modprobe-previous.json")
    }
}
