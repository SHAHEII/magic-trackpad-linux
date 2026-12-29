# Changelog

## 1.1.0

New

- Redesigned interface with a battery ring, switches, sliders, and a clearer layout.
- Appearance page: choose any colour for the app, its icons, and the tray.
- NixOS module with declarative system fixes, plus `nix run` support.
- Each system fix can be installed or undone separately.
- Ready-made Arch and Debian packages on the releases page.

Fixed

- Applying settings while the trackpad was disconnected erased its saved Hyprland settings.
- Installing system fixes overwrote existing libinput, modprobe, and udev files. They are now kept or backed up, and undo restores them.
- Diagnostics reported the Apple driver as unbound when it was working.
- Diagnostics reported missing libinput quirks when libinput already included them.
- The Debian package did not start because a dependency was missing.
- The Bluetooth list lost its selection on every scan update.
- Reconnecting the trackpad applied edits that had not been applied yet.
- The window no longer freezes while waiting for the administrator password.
