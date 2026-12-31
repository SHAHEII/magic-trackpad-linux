{ lib, rustPlatform, fontconfig, glib, libinput, libxkbcommon, systemd, wayland, xinput, libx11, libxcursor, libxi, libxcb
, makeWrapper, patchelf, pkg-config }:

rustPlatform.buildRustPackage {
  pname = "magic-trackpad";
  version = (lib.importTOML ../Cargo.toml).package.version;

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../app
      ../ui
      ../share
      ../tests
      ../packaging
      ../Cargo.toml
      ../Cargo.lock
      ../build.rs
      ../CHANGELOG.md
      ../README.md
      ../LICENSE
    ];
  };

  cargoLock.lockFile = ../Cargo.lock;
  nativeBuildInputs = [ makeWrapper patchelf pkg-config ];
  buildInputs = [ fontconfig ];

  # The tests find controls by name, which only debug builds include.
  checkType = "debug";
  preCheck = ''
    export HOME="$TMPDIR"
  '';

  postInstall = ''
    bash packaging/install-extra.sh "" "$out"

    # The NixOS module installs the same text the app would write to /etc.
    install -Dm644 share/fixes/99-magic-trackpad.rules -t "$out/lib/udev/rules.d"
    install -Dm644 share/fixes/local-overrides.quirks -t "$out/share/magic-trackpad"
    echo "# magic-trackpad-managed-end" >> "$out/share/magic-trackpad/local-overrides.quirks"
  '';

  # The window system libraries are opened at run time, so nothing links them.
  # polkit is left out on purpose: pkexec only works through the setuid copy.
  postFixup = ''
    patchelf --add-rpath ${lib.makeLibraryPath [
      fontconfig libxkbcommon wayland libx11 libxcursor libxi libxcb
    ]} "$out/bin/magic-trackpad"
    wrapProgram "$out/bin/magic-trackpad" \
      --prefix PATH : ${lib.makeBinPath [ xinput libinput glib systemd ]}
  '';

  meta = {
    description = "Set up and configure an Apple Magic Trackpad on Linux";
    homepage = "https://github.com/SHAHEII/magic-trackpad-linux";
    license = lib.licenses.gpl3Plus;
    platforms = lib.platforms.linux;
    mainProgram = "magic-trackpad";
  };
}
