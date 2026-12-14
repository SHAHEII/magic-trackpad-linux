{
  description = "Magic Trackpad setup tool for Linux";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system:
        let pkgs = nixpkgs.legacyPackages.${system};
        in f pkgs);
    in {
      packages = forAll (pkgs:
        let
          magic-trackpad = pkgs.python3Packages.buildPythonApplication {
            pname = "magic-trackpad";
            version = "1.0.0";
            pyproject = true;
            src = ./.;
            build-system = [ pkgs.python3Packages.setuptools ];
            dependencies = [ pkgs.python3Packages.pyside6 ];
            nativeBuildInputs = [ pkgs.makeWrapper ];
            makeWrapperArgs = [
              "--prefix PATH : ${pkgs.lib.makeBinPath [
                pkgs.bluez
                pkgs.xorg.xinput
                pkgs.libinput
                pkgs.polkit
                pkgs.glib
                pkgs.systemd
              ]}"
            ];
            postInstall = ''
              bash packaging/install-extra.sh "$out" "$out"
            '';
          };
        in {
          inherit magic-trackpad;
          default = magic-trackpad;
        });
    };
}
