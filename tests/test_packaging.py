# SPDX-License-Identifier: GPL-3.0-or-later
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from magic_trackpad import __version__

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DEB = [
    "python3",
    "python3-pyside6.qtcore",
    "python3-pyside6.qtgui",
    "python3-pyside6.qtwidgets",
    "python3-pyside6.qtdbus",
    "python3-pyside6.qtnetwork",
    "qt6-qpa-plugins",
    "qt6-wayland",
    "bluez",
    "dbus",
    "systemd",
    "pkexec",
    "polkitd",
    "xinput",
    "libinput-tools",
    "libglib2.0-bin",
]

REQUIRED_ARCH = [
    "python",
    "pyside6",
    "bluez",
    "polkit",
    "xorg-xinput",
    "libinput",
    "glib2",
    "systemd",
]


def test_debian_control_declares_runtime_dependencies():
    text = (ROOT / "packaging" / "debian" / "control").read_text(encoding="utf-8")
    depends = text.split("Depends:", 1)[1].split("Homepage:", 1)[0]
    for package in REQUIRED_DEB:
        assert package in depends


def test_pkgbuild_depends_and_finds_root_from_both_directories():
    text = (ROOT / "packaging" / "arch" / "PKGBUILD").read_text(encoding="utf-8")
    for package in REQUIRED_ARCH:
        assert package in text
    env = os.environ.copy()
    from_root = subprocess.run(
        [
            "bash",
            "-c",
            'source packaging/arch/PKGBUILD; startdir="$PWD"; _magic_trackpad_root',
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert from_root.returncode == 0, from_root.stderr
    assert Path(from_root.stdout.strip()) == ROOT
    from_arch = subprocess.run(
        [
            "bash",
            "-c",
            'source ./PKGBUILD; startdir="$PWD"; _magic_trackpad_root',
        ],
        cwd=ROOT / "packaging" / "arch",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert from_arch.returncode == 0, from_arch.stderr
    assert Path(from_arch.stdout.strip()) == ROOT


def test_copy_source_survives_srcdir_inside_packaging(tmp_path: Path):
    """makepkg's srcdir is packaging/arch/src, which sits inside packaging/."""
    source = tmp_path / "magic-trackpad-linux"
    (source / "magic_trackpad").mkdir(parents=True)
    (source / "magic_trackpad" / "__init__.py").write_text('__version__ = "1.0.1"\n')
    (source / "share" / "applications").mkdir(parents=True)
    (source / "share" / "applications" / "app.desktop").write_text("[Desktop Entry]\n")
    (source / "packaging").mkdir()
    (source / "pyproject.toml").write_text("[project]\nname='magic-trackpad'\n")
    (source / "README.md").write_text("readme\n")
    (source / "LICENSE").write_text("GPL\n")
    script = ROOT / "packaging" / "install-extra.sh"
    (source / "packaging" / "install-extra.sh").write_text(script.read_text(encoding="utf-8"))
    arch = source / "packaging" / "arch"
    (arch / "src").mkdir(parents=True)
    (arch / "pkg").mkdir()
    (arch / "magic-trackpad-1.0.1-1-any.pkg.tar.zst").write_bytes(b"not a real package")
    (source / "src").mkdir()
    (source / "magic-trackpad-1.0.1-1-any.pkg.tar.zst").write_bytes(b"root leftover")

    def run_copy(dest: Path) -> None:
        result = subprocess.run(
            ["bash", str(ROOT / "packaging" / "copy-source.sh"), str(source), str(dest)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert (dest / "pyproject.toml").is_file()
        assert (dest / "packaging" / "install-extra.sh").is_file()
        assert not (dest / "packaging" / "arch").exists()
        assert not (dest / "src").exists()
        assert list(dest.glob("*.pkg.tar*")) == []

    nested = arch / "src" / "magic-trackpad"
    run_copy(nested)
    run_copy(nested)
    run_copy(source / "src" / "magic-trackpad")
    run_copy(source / "src" / "magic-trackpad")


def test_every_package_has_the_same_version():
    for name, pattern in {
        "pyproject.toml": r'(?m)^version = "(.+)"',
        "packaging/arch/PKGBUILD": r"(?m)^pkgver=(.+)$",
        "packaging/debian/control": r"(?m)^Version: (.+)-1$",
        "packaging/debian/build-deb.sh": r'(?m)^version="(.+)-1"',
    }.items():
        assert re.findall(pattern, (ROOT / name).read_text(encoding="utf-8")) == [__version__], name


@pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="dpkg-deb is not installed")
def test_deb_builds_and_ships_helper():
    subprocess.run(["bash", "packaging/debian/build-deb.sh"], cwd=ROOT, check=True)
    deb = ROOT / "dist" / f"magic-trackpad_{__version__}-1_all.deb"
    info = subprocess.run(["dpkg-deb", "-I", str(deb)], capture_output=True, text=True, check=True)
    for package in REQUIRED_DEB:
        assert package in info.stdout
    listing = subprocess.run(
        ["dpkg-deb", "-c", str(deb)], capture_output=True, text=True, check=True
    )
    assert "./usr/bin/magic-trackpad" in listing.stdout
    assert "libexec/magic-trackpad/magic-trackpad-root" in listing.stdout
    assert "io.github.shaheii.MagicTrackpad.desktop" in listing.stdout
    assert "io.github.shaheii.MagicTrackpad.policy" in listing.stdout
    assert "magic-trackpad.service" in listing.stdout
