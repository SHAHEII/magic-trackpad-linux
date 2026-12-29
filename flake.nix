{
  description = "Magic Trackpad setup tool for Linux";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        magic-trackpad = pkgs.callPackage ./nix/package.nix { };
        default = magic-trackpad;
      });

      overlays.default = final: _prev: {
        magic-trackpad = final.callPackage ./nix/package.nix { };
      };

      nixosModules.default = ./nix/module.nix;
      nixosModules.magic-trackpad = self.nixosModules.default;

      checks = forAll (pkgs: {
        package = self.packages.${pkgs.stdenv.hostPlatform.system}.default;

        # Builds /etc for a system with everything on, then reads the result.
        module =
          let
            system = nixpkgs.lib.nixosSystem {
              modules = [
                self.nixosModules.default
                {
                  nixpkgs.hostPlatform = pkgs.stdenv.hostPlatform.system;
                  programs.magic-trackpad = {
                    enable = true;
                    trayAtLogin = true;
                    systemFixes = { enable = true; quirks = true; };
                  };
                  boot.loader.grub.enable = false;
                  fileSystems."/" = { device = "none"; fsType = "tmpfs"; };
                  system.stateVersion = "26.05";
                }
              ];
            };
          in
          pkgs.runCommand "magic-trackpad-module-check" { } ''
            etc=${system.config.system.build.etc}/etc
            grep -q emulate_3button=0 $etc/modprobe.d/hid_magicmouse.conf
            grep -q AttrPressureRange=3:0 $etc/libinput/local-overrides.quirks
            grep -q 'power/control' $etc/udev/rules.d/99-magic-trackpad.rules
            grep -q UserspaceHID=false $etc/bluetooth/input.conf
            grep -q IdleTimeout=0 $etc/bluetooth/input.conf
            grep -q ClassicBondedOnly=false $etc/bluetooth/input.conf
            grep -q -- --tray $etc/xdg/autostart/io.github.shaheii.MagicTrackpad.desktop
            touch $out
          '';
      });
    };
}
