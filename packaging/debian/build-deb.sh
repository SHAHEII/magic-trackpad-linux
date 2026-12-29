#!/bin/bash
# Build an architecture-independent .deb from the repo root.
# Runtime dependencies are declared in packaging/debian/control.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
version="1.1.0-1"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

# The stage is a temp directory outside the source tree. Payload is the Python
# package plus the data files install-extra.sh reads from share/. packaging/
# is not copied: packaging/arch/src and packaging/arch/pkg appear when makepkg
# is run from this repo, and copying them would nest the build tree.
case "$stage" in
  "$root"|"$root"/*)
    echo "refusing to stage the .deb inside the source tree ($stage)" >&2
    exit 1
    ;;
esac

mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/lib/python3/dist-packages/magic_trackpad" "$stage/usr/share/doc/magic-trackpad"

tar -C "$root/magic_trackpad" \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  -cf - . | tar -C "$stage/usr/lib/python3/dist-packages/magic_trackpad" -xf -

cat >"$stage/usr/bin/magic-trackpad" <<'EOF'
#!/usr/bin/python3
import sys
from magic_trackpad.__main__ import main
if __name__ == "__main__":
    sys.exit(main())
EOF
chmod 755 "$stage/usr/bin/magic-trackpad"

bash "$root/packaging/install-extra.sh" "$stage" /usr

cp "$root/LICENSE" "$stage/usr/share/doc/magic-trackpad/copyright"
cat >"$stage/usr/share/doc/magic-trackpad/changelog" <<EOF
magic-trackpad (${version}) unstable; urgency=medium

  * New interface with a colour of your choice, and a NixOS module.
  * Keep Hyprland settings when applying without the trackpad connected.
  * Keep and restore configuration files the user already had.
  * Depend on python3-pyside6.qtnetwork, without which the app did not start.
  * Fix false driver and libinput failures in Diagnostics.

 -- SHAHEII <shaheii@users.noreply.github.com>  Tue, 29 Dec 2026 12:00:00 +0000
EOF
gzip -n9 "$stage/usr/share/doc/magic-trackpad/changelog"

cp "$root/packaging/debian/control" "$stage/DEBIAN/control"
size="$(du -sk "$stage" | cut -f1)"
if ! grep -q '^Installed-Size:' "$stage/DEBIAN/control"; then
  printf 'Installed-Size: %s\n' "$size" >>"$stage/DEBIAN/control"
fi

out="$root/dist"
mkdir -p "$out"
dpkg-deb --root-owner-group -Zxz --build "$stage" "$out/magic-trackpad_${version}_all.deb"
echo "Wrote $out/magic-trackpad_${version}_all.deb"
