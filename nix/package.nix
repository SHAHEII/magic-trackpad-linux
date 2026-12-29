{ lib, python3Packages, qt6, xinput, libinput, glib, systemd }:

python3Packages.buildPythonApplication {
  pname = "magic-trackpad";
  version = (lib.importTOML ../pyproject.toml).project.version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../magic_trackpad
      ../share
      ../tests
      ../packaging
      ../pyproject.toml
      ../README.md
      ../LICENSE
    ];
  };

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.pyside6 ];
  nativeBuildInputs = [ qt6.wrapQtAppsHook ];
  buildInputs = [ qt6.qtbase qt6.qtwayland ];

  # One wrapper for both Python and Qt. polkit is left out on purpose: pkexec
  # only works through the system's setuid copy.
  dontWrapQtApps = true;
  preFixup = ''
    makeWrapperArgs+=(
      "''${qtWrapperArgs[@]}"
      --prefix PATH : ${lib.makeBinPath [ xinput libinput glib systemd ]}
    )
  '';

  postInstall = ''
    bash packaging/install-extra.sh "" "$out"

    # The NixOS module installs the same text the app would write to /etc.
    mkdir -p "$out/lib/udev/rules.d" "$out/share/magic-trackpad"
    python -c 'from magic_trackpad.fixes import UDEV_TEXT; print(UDEV_TEXT, end="")' \
      > "$out/lib/udev/rules.d/99-magic-trackpad.rules"
    python -c 'from magic_trackpad.fixes import merge_quirks; print(merge_quirks(""), end="")' \
      > "$out/share/magic-trackpad/local-overrides.quirks"
  '';

  nativeCheckInputs = [ python3Packages.pytestCheckHook ];
  preCheck = ''
    export HOME="$TMPDIR" QT_QPA_PLATFORM=offscreen
    export QT_PLUGIN_PATH="${qt6.qtbase}/${qt6.qtbase.qtPluginPrefix}"
  '';

  meta = {
    description = "Set up and configure an Apple Magic Trackpad on Linux";
    homepage = "https://github.com/SHAHEII/magic-trackpad-linux";
    license = lib.licenses.gpl3Plus;
    platforms = lib.platforms.linux;
    mainProgram = "magic-trackpad";
  };
}
