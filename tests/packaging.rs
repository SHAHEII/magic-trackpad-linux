// SPDX-License-Identifier: GPL-3.0-or-later
//! The packages agree with each other and with the program.

use std::fs;
use std::path::Path;
use std::process::Command;

const ROOT: &str = env!("CARGO_MANIFEST_DIR");
const VERSION: &str = env!("CARGO_PKG_VERSION");

fn read(name: &str) -> String {
    fs::read_to_string(Path::new(ROOT).join(name)).unwrap()
}

#[test]
fn every_package_has_the_same_version() {
    assert!(read("packaging/arch/PKGBUILD").contains(&format!("\npkgver={VERSION}\n")));
    assert!(read("packaging/debian/control").contains(&format!("\nVersion: {VERSION}-1\n")));
    assert!(
        read("packaging/debian/build-deb.sh").contains(&format!("\nversion=\"{VERSION}-1\"\n"))
    );
    assert!(read("CHANGELOG.md").contains(&format!("\n## {VERSION}")));
}

#[test]
fn packages_depend_on_the_programs_the_app_runs() {
    let (arch, debian) = (read("packaging/arch/PKGBUILD"), read("packaging/debian/control"));
    for name in ["bluez", "polkit", "xorg-xinput", "libinput", "glib2", "systemd", "libxkbcommon"] {
        assert!(arch.contains(&format!("'{name}'")), "{name}");
    }
    for name in ["bluez", "pkexec", "xinput", "libinput-tools", "libglib2.0-bin", "systemd"] {
        assert!(debian.contains(&format!(" {name}")), "{name}");
    }
}

#[test]
fn pkgbuild_finds_the_source_from_both_directories() {
    for (directory, file) in [("", "packaging/arch/PKGBUILD"), ("packaging/arch", "./PKGBUILD")] {
        let output = Command::new("bash")
            .args(["-c", &format!("source {file}; startdir=\"$PWD\"; _magic_trackpad_root")])
            .current_dir(Path::new(ROOT).join(directory))
            .output()
            .unwrap();
        assert_eq!(String::from_utf8_lossy(&output.stdout).trim(), ROOT);
    }
}

/// makepkg's srcdir is packaging/arch/src, which sits inside packaging/.
#[test]
fn source_copy_survives_a_nested_destination() {
    let root = tempfile::tempdir().unwrap();
    let source = root.path().join("repo");
    let put = |name: &str| {
        let path = source.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, "x").unwrap();
    };
    for name in [
        "Cargo.toml",
        "Cargo.lock",
        "build.rs",
        "README.md",
        "LICENSE",
        "app/main.rs",
        "ui/main.slint",
        "share/a.desktop",
        "packaging/install-extra.sh",
        "src/old",
        "target/big",
        "packaging/arch/magic-trackpad-1.0.0-1-any.pkg.tar.zst",
    ] {
        put(name);
    }
    for nested in ["packaging/arch/src/magic-trackpad", "src/magic-trackpad"] {
        for _ in 0..2 {
            let dest = source.join(nested);
            let status = Command::new("bash")
                .arg(Path::new(ROOT).join("packaging/copy-source.sh"))
                .args([&source, &dest])
                .status()
                .unwrap();
            assert!(status.success());
            assert!(dest.join("app/main.rs").is_file());
            assert!(dest.join("packaging/install-extra.sh").is_file());
            assert!(!dest.join("packaging/arch").exists());
            assert!(!dest.join("src").exists() && !dest.join("target").exists());
        }
    }
}
