{ config, lib, pkgs, ... }:

let
  cfg = config.programs.magic-trackpad;
  fixes = cfg.systemFixes;
  flag = value: if value then "1" else "0";
in
{
  options.programs.magic-trackpad = {
    enable = lib.mkEnableOption "Magic Trackpad, a setup app for the Apple Magic Trackpad";

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ./package.nix { };
      defaultText = lib.literalExpression "pkgs.callPackage ./package.nix { }";
      description = "The Magic Trackpad package to install.";
    };

    trayAtLogin = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Start the tray icon at login for every user, through XDG autostart.";
    };

    systemFixes = {
      enable = lib.mkEnableOption "the system fixes the app installs itself on other distributions";
      kernelDriver = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Set the hid_magicmouse module options.";
      };
      quirks = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Install libinput quirks in /etc/libinput/local-overrides.quirks.
          Current libinput already includes them.
        '';
      };
      usbPower = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Stop USB autosuspend from interrupting gestures.";
      };
      bluetooth = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Hand Bluetooth input to the kernel driver and disable the idle timeout.";
      };
      scrollSpeed = lib.mkOption {
        type = lib.types.ints.between 0 63;
        default = 45;
        description = "Emulated wheel speed. Affects Magic Trackpad 1 only.";
      };
      emulate3Button = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Split clicks into left, middle, and right by finger position.";
      };
    };
  };

  config = lib.mkIf cfg.enable (lib.mkMerge [
    {
      environment.systemPackages = [ cfg.package ];
      hardware.bluetooth.enable = lib.mkDefault true;
    }

    (lib.mkIf cfg.trayAtLogin {
      environment.etc."xdg/autostart/io.github.shaheii.MagicTrackpad.desktop".text = ''
        [Desktop Entry]
        Type=Application
        Name=Magic Trackpad
        Exec=${lib.getExe cfg.package} --tray
        Icon=io.github.shaheii.MagicTrackpad
        Terminal=false
      '';
    })

    (lib.mkIf fixes.enable {
      services.udev.packages = lib.mkIf fixes.usbPower [ cfg.package ];

      environment.etc."modprobe.d/hid_magicmouse.conf" = lib.mkIf fixes.kernelDriver {
        text = ''
          # magic-trackpad-managed
          options hid_magicmouse scroll_speed=${toString fixes.scrollSpeed} scroll_acceleration=1 emulate_3button=${flag fixes.emulate3Button} emulate_scroll_wheel=1
        '';
      };

      environment.etc."libinput/local-overrides.quirks" = lib.mkIf fixes.quirks {
        source = "${cfg.package}/share/magic-trackpad/local-overrides.quirks";
      };

      hardware.bluetooth.input = lib.mkIf fixes.bluetooth {
        General = {
          UserspaceHID = false;
          IdleTimeout = 0;
          ClassicBondedOnly = false;
        };
      };
    })
  ]);
}
