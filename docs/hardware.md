# Magic Trackpad on Linux

This is the hardware and driver picture the app is built around. The ids and module behavior match current `hid-magicmouse` and `hid-ids.h`. The libinput values match upstream `50-system-apple.quirks`, including the 2024 USB-C sections. Desktop keys match KWin's `ConfigKey` table and the Hyprland 0.57 device documentation.

## Generations

| Generation | What it is | How you connect it | Ids |
| --- | --- | --- | --- |
| Magic Trackpad 1 | 2010 clickpad, two AA batteries, no cable | Bluetooth | `05ac:030e` |
| Magic Trackpad 2 | 2015 Lightning model | USB `05ac:0265` or Bluetooth `004c:0265` | product `0x0265` |
| Magic Trackpad 2 (2021) | Same product id, newer firmware | Same as Trackpad 2 | Bluetooth HID version `0x0110`. The driver renames it to "Apple Inc. Magic Trackpad 2021" |
| Magic Trackpad USB-C | 2024 USB-C model | USB `05ac:0324` or Bluetooth `004c:0324` | product `0x0324`, Bluetooth HID version `0x0314`. The driver renames the Bluetooth device to "Apple Inc. Magic Trackpad USB-C" |

Bluetooth vendor `0x004c` is Apple's HID vendor. The original trackpad still enumerates as `0x05ac`, which is what the kernel matches.

A personalized Bluetooth name such as "Ada's Trackpad" is normal. Over USB the kernel keeps the generic name. Over Bluetooth, `hid-magicmouse` rewrites the input device name so libinput settings match either transport.

## Kernel driver

The in-tree driver is `hid-magicmouse` (module `hid_magicmouse`). It covers Magic Mouse and Magic Trackpad.

USB-C (`0x0324`) support landed upstream and was backported:

- 6.13 and newer
- 6.12.5 and newer
- 6.6.66 and newer
- 6.1.120 and newer

Debian 13's 6.12 series is fine once it is at least 6.12.5. Older 6.7–6.11 kernels, and 6.12.0 through 6.12.4, do not know this id, so the pad binds to `hid-generic` and multitouch never starts. Lightning Trackpad 2 has been supported since well before 5.15.

The driver registers a HID power supply and polls battery for USB Trackpad 2, USB-C, and Bluetooth USB-C. Magic Trackpad 1 has AA cells and no percentage. A `capacity` of 0 with status `Unknown` means the supply was created but the report was never read (seen on some newer kernels). The app treats that as unknown, not as an empty battery, and says so in diagnostics.

### Module parameters

All of these are `0644`, so a write to `/sys/module/hid_magicmouse/parameters/` applies without reloading the module. The app's system fix writes both that sysfs node and `/etc/modprobe.d/hid_magicmouse.conf`.

| Parameter | Range | What it really does |
| --- | --- | --- |
| `scroll_speed` | 0–63, default 32 | How far a finger must move to emit a wheel tick. Higher is faster. |
| `scroll_acceleration` | bool, default off | Faster motion emits more ticks. |
| `emulate_scroll_wheel` | bool, default on | Turns a one-finger drag into wheel events. **Skipped for product `0x0265` and `0x0324`.** Trackpad 2 and USB-C scroll in libinput. Only Trackpad 1 (and Magic Mouse) use this path. |
| `emulate_3button` | bool, default on | Picks left, middle, or right from the X position of the touch. On a clickpad this fights libinput's clickfinger method and feels like a jumpy or wrong click. The recommended fix is off. |
| `report_undeciphered` | bool | Debug MSC_RAW events. The app does not enable it. |

`middle_button_start` and `middle_button_stop` exist in the driver as constants. They are not module parameters.

## Bluetooth

Magic Trackpads are BR/EDR HID, not BLE. Discovery is filtered to `Transport=bredr`.

Pairing:

- Hold the power button until the LED blinks.
- The app registers an `org.bluez.Agent1` object. **Automatic** uses capability `KeyboardDisplay`, answers PIN `0000` if asked, and accepts numeric comparison. **Legacy PIN 0000** uses `KeyboardOnly`, which is what Trackpad 1 needs when simple pairing fails. **Just Works** uses `NoInputNoOutput`.
- The pad sleeps. A page timeout or "Host is down" means it did not answer. Click the surface and pair again.
- The app sets `Trusted` so later reconnects do not ask again.

Dropped connections have two separate causes the system fix addresses in `/etc/bluetooth/input.conf`:

- `UserspaceHID=true` (the BlueZ default) handles HID in userspace. `hid-magicmouse` then never binds, so there is no multitouch and no kernel battery. It also causes the Magic Trackpad 2 disconnect loop: BlueZ sends battery `GET_REPORT` on the control channel, the pad answers on the interrupt channel, BlueZ retries forever, and the pad drops the link after about 22 seconds ([BlueZ #2112](https://github.com/bluez/bluez/issues/2112)). `UserspaceHID=false` uses kernel HIDP, the Apple driver binds, and the retries are bounded.
- `IdleTimeout=0` stops BlueZ from disconnecting an idle pad. The pad sleeps between gestures.
- `ClassicBondedOnly=false` lets Trackpad 1 connect when it does not complete a full bond.

Restart Bluetooth and pair again after changing `input.conf`. Undo restores the backup the app took first.

USB autosuspend is a third disconnect. Lightning and USB-C interfaces suspend mid-gesture. The udev rule sets `power/control=on` (and `autosuspend_delay_ms=-1`) for `05ac:0265` and `05ac:0324`.

## Palm rejection and a jumpy cursor

The firmware already filters a lot of false touches. libinput's generic palm and touch-size thresholds then drop real contacts, and a wrong size hint makes the pointer jump at the edges. USB-C also reports pressure on a small range; without `AttrPressureRange=3:0` touches are dropped or jump.

The app writes `/etc/libinput/local-overrides.quirks` (not a file under `/usr/share/libinput`, which package updates replace) with the upstream sizes:

- Trackpad 1: size `130x110`, touch `20:10`, palm `900`, thumb `700`
- Trackpad 2, USB and Bluetooth: size `162x115`, touch `20:10`, palm `900`, thumb `800`, palm pressure `190`
- USB-C, USB and Bluetooth: the same size and palm `900`, plus `AttrPressureRange=3:0`

libinput's old hwdb properties are not used. Quirks replaced them. Reconnect the pad after installing the file.

`emulate_3button=0` is the matching kernel-side fix so clickfinger, not the driver's X-position split, decides the button.

On some older kernels the pad showed up as a mouse, and the desktop then ignored touchpad settings. The udev rules set `ID_INPUT_TOUCHPAD=1` for these ids.

## Desktop settings

Apply reports failure when the running desktop did not change. Writing a config file is not counted as success by itself.

### KDE Plasma

Live settings go to `org.kde.KWin` `/org/kde/KWin/InputDevice/<sysname>` interface `org.kde.KWin.InputDevice` (`tapToClick`, `naturalScroll`, `scrollTwoFinger` or `scrollEdge`, `clickMethodClickfinger` or `clickMethodAreas`, `pointerAcceleration`, `pointerAccelerationProfileAdaptive` or `Flat`, `scrollFactor`, and the tap/drag/typing properties).

KWin stores the same device in `~/.config/kcminputrc` as `[Libinput][<vendor>][<product>][<name>]` with decimal ids. The keys it reads are `TapToClick`, `TapAndDrag`, `TapDragLock`, `NaturalScroll`, `DisableWhileTyping`, `PointerAcceleration`, `PointerAccelerationProfile` (1 flat, 2 adaptive), `ScrollMethod` (1 two-finger, 2 edge), `ClickMethod` (1 areas, 2 clickfinger), and `ScrollFactor`.

On Plasma X11 the app also sets the libinput xinput properties, because that is the path that moves the pointer immediately. It uses the `xinput` command. It does not use the XInput2 C structs.

Wayland sessions are not queried with xinput. `DISPLAY` is often set there for Xwayland, and those devices are not the trackpad.

### Hyprland 0.57 and newer

The config is Lua, `~/.config/hypr/hyprland.lua`. Per-device options are `hl.device({ name = ..., ... })`. The name is the one `hyprctl devices` prints. The keys used are the input options the devices page allows inside that table: `sensitivity`, `accel_profile`, `natural_scroll`, `scroll_method` (`2fg` or `edge`), `scroll_factor`, `tap_to_click`, `tap_and_drag`, `drag_lock`, `disable_while_typing`, and `clickfinger_behavior`.

`hyprctl eval 'hl.device({...})'` applies them immediately and returns `ok` or an error. The app also writes `~/.config/hypr/magic_trackpad.lua` and appends:

```lua
pcall(require, "magic_trackpad")
```

to `hyprland.lua`. A file that is still hyprlang is not modified. Hyprland older than 0.57 is reported as unsupported instead of being rewritten.

Runtime `hyprctl` changes are lost on reload unless that require line is present. The wiki notes that `hyprctl eval` of `hl.config` reverts on reload; the required file is what survives.

### GNOME

`gsettings` on `org.gnome.desktop.peripherals.touchpad`: `tap-to-click`, `natural-scroll`, `two-finger-scrolling-enabled`, `edge-scrolling-enabled`, `click-method` (`fingers` or `areas`), `tap-and-drag`, `tap-and-drag-lock`, `disable-while-typing`, `speed`, and `accel-profile`. There is no scroll-factor key. If you set a scroll speed other than 1, Apply says that GNOME did not change it.

### X11 without a known desktop

`xinput set-prop` for the libinput properties: tapping, drag, drag lock, natural scrolling, scroll method, click method, disable-while-typing, accel speed, accel profile, and scroll factor when that property exists. Missing properties are errors, not silent skips, except scroll factor left at 1.0.

## What is reapplied

Saved settings live in `$XDG_CONFIG_HOME/magic-trackpad/settings.json`. While the app or the tray is running it watches kernel uevents (input, hid, power_supply, bluetooth, usb) and BlueZ `PropertiesChanged`, and applies again when a trackpad connects. Login autostart is the XDG autostart file, so it inherits the Plasma or Hyprland environment. The systemd user unit is the same command for people who import that environment into systemd.

## Battery

The tray reads, in order:

1. `/sys/class/power_supply/` entries that are not scope `System` (the kernel HID supply, often named `hid-<mac>-battery`)
2. BlueZ `org.bluez.Battery1.Percentage` when sysfs has no reading

Charging and Full come from the sysfs `status` file. Trackpad 1 shows "AA batteries" because there is no percentage to invent.

The low-battery notification fires once when the level drops to the threshold or below (default 15%) and arms again after it rises above the threshold.
