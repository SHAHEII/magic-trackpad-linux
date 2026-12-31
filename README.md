# Magic Trackpad

Linux setup tool for the Apple Magic Trackpad. It pairs the pad over BlueZ, applies touchpad settings on KDE Plasma, X11, GNOME, and Hyprland, and can install the kernel, libinput, udev, and Bluetooth fixes that actually make these devices usable.

Supported hardware:

| Model | Connection | USB id | Bluetooth id |
| --- | --- | --- | --- |
| Magic Trackpad 1 (2010, AA batteries) | Bluetooth only | — | `05ac:030e` |
| Magic Trackpad 2 (Lightning, 2015 and 2021) | USB or Bluetooth | `05ac:0265` | `004c:0265` |
| Magic Trackpad USB-C (2024) | USB or Bluetooth | `05ac:0324` | `004c:0324` |

The 2021 trackpad is the same `0265` id with HID version `0x0110`. Details, including driver bugs and the fixes this app installs, are in [docs/hardware.md](docs/hardware.md).

Plasma is the primary desktop (X11 and Wayland). Hyprland 0.57 and newer is configured with `hyprctl eval` of `hl.device`, persisted by making `hyprland.lua` require a generated file. GNOME uses `gsettings`.

![The Status page](docs/images/status.png)

The app takes its whole look from one colour. Pick a preset or any colour of your own on the **Appearance** page.

![The Touchpad page in teal](docs/images/touchpad-teal.png)

## Download

Ready-made Arch and Debian packages are on the [releases page](https://github.com/SHAHEII/magic-trackpad-linux/releases/latest).

```bash
sudo pacman -U magic-trackpad-2.0.0-1-x86_64.pkg.tar.zst   # Arch and CachyOS
sudo apt install ./magic-trackpad_2.0.0-1_amd64.deb  # Debian 13
```

## Install on Debian 13 (trixie)

Build the package, then install it. Debian 13 ships an older Rust than the app needs, so get a current one from [rustup.rs](https://rustup.rs) first:

```bash
sudo apt install build-essential dpkg-dev pkg-config libfontconfig-dev
./packaging/debian/build-deb.sh
sudo apt install ./dist/magic-trackpad_2.0.0-1_amd64.deb
```

`apt` will pull the runtime dependencies listed in the package.

## Install on Arch Based Distros

From the repository root, or from `packaging/arch`. Both work:

```bash
makepkg -si
```

```bash
cd packaging/arch
makepkg -si
```

The root `PKGBUILD` is a symlink to `packaging/arch/PKGBUILD`. `makepkg` looks for the file in the current directory, and the script locates the source tree from either place.

## Install on NixOS

Add the flake and import its module:

```nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  inputs.magic-trackpad.url = "github:SHAHEII/magic-trackpad-linux";

  outputs = { nixpkgs, magic-trackpad, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      modules = [
        ./configuration.nix
        magic-trackpad.nixosModules.default
        {
          programs.magic-trackpad = {
            enable = true;
            trayAtLogin = true;          # optional
            systemFixes.enable = true;   # optional
          };
        }
      ];
    };
  };
}
```

NixOS builds `/etc` from your configuration, so the app does not install system fixes there. `systemFixes` does the same job. Its options are `kernelDriver`, `usbPower`, `bluetooth`, `quirks` (off by default, current libinput has them), `scrollSpeed`, and `emulate3Button`.

To try the app without installing it, on NixOS or any distribution with Nix and flakes:

```bash
nix run github:SHAHEII/magic-trackpad-linux
```

## From a checkout

Rust 1.95 or newer:

```bash
cargo run --release
```

System fixes from a checkout, until the package's polkit helper is installed:

```bash
sudo target/release/magic-trackpad --root-helper install all
```

Run the tests with `cargo test`. The interface tests drive the real window and need no display.

## First run

1. Open **Magic Trackpad**.
2. For Bluetooth, put the pad in pairing mode and use **Pair and connect**. Choose **PIN 0000** if the original trackpad refuses to pair. A Lightning or USB-C cable does not need pairing.
3. Set tap, scrolling, click method, and pointer speed, then **Apply**. The app says **Could not apply** when the desktop did not take the change.
4. Run **Diagnostics**. If it recommends a fix, install it from **System fixes** (administrator password). Files you already had are kept or backed up, and **Undo** puts them back.

The tray icon shows a battery fill, a charging mark when the kernel reports it, and a disconnected state. The tooltip is the exact percentage and USB or Bluetooth. Its menu opens the app, shows that status, applies settings, and quits. **Start at login** writes an XDG autostart entry so the process has your Plasma or Hyprland session. A systemd user unit is installed but not enabled; enable it only if your session environment is imported into systemd (`systemctl --user enable --now magic-trackpad.service`).

KDE Plasma provides the Status Notifier watcher the tray uses. Hyprland does not. Use a bar that implements it, for example waybar:

```ini
# ~/.config/waybar/config.jsonc
{
  "modules-right": ["tray"]
}
```

## Diagnostics

The Diagnostics page and the CLI print the same pass/fail report. X11 is queried only for an X11 session, and in the app only after you press Run.

```bash
magic-trackpad --diagnose
magic-trackpad --diagnose --strict   # exit 1 if a check failed
magic-trackpad --apply               # reapply saved settings once
```

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
