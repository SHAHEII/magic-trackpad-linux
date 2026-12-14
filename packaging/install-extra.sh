#!/bin/bash
# Install desktop, icon, systemd user unit, polkit policy, and the pkexec helper.
# Usage: install-extra.sh DESTDIR RUNTIME_PREFIX
# DESTDIR is the staging root (empty files are written under it).
# RUNTIME_PREFIX is where the files live on the system (/usr, or a Nix $out).
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: install-extra.sh DESTDIR RUNTIME_PREFIX" >&2
  exit 2
fi

dest=$1
runtime=$2
root="$(cd "$(dirname "$0")/.." && pwd)"
helper_dest="${dest}${runtime}/libexec/magic-trackpad/magic-trackpad-root"
helper_runtime="${runtime}/libexec/magic-trackpad/magic-trackpad-root"

install -d "$(dirname "$helper_dest")"
cat >"$helper_dest" <<EOF
#!/bin/sh
exec ${runtime}/bin/magic-trackpad --root-helper "\$@"
EOF
chmod 755 "$helper_dest"

install -Dm644 "$root/share/applications/io.github.shaheii.MagicTrackpad.desktop" \
  "${dest}${runtime}/share/applications/io.github.shaheii.MagicTrackpad.desktop"
install -Dm644 "$root/share/icons/hicolor/scalable/apps/io.github.shaheii.MagicTrackpad.svg" \
  "${dest}${runtime}/share/icons/hicolor/scalable/apps/io.github.shaheii.MagicTrackpad.svg"
unit_dest="${dest}${runtime}/lib/systemd/user/magic-trackpad.service"
install -d "$(dirname "$unit_dest")"
sed "s|/usr/bin/magic-trackpad|${runtime}/bin/magic-trackpad|" \
  "$root/share/systemd/user/magic-trackpad.service" >"$unit_dest"
chmod 644 "$unit_dest"

policy_dest="${dest}${runtime}/share/polkit-1/actions/io.github.shaheii.MagicTrackpad.policy"
install -d "$(dirname "$policy_dest")"
sed "s|@HELPER@|${helper_runtime}|" \
  "$root/share/polkit/io.github.shaheii.MagicTrackpad.policy" >"$policy_dest"
chmod 644 "$policy_dest"
