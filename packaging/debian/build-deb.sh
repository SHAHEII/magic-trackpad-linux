#!/bin/bash
# Build an architecture-independent .deb from the repo root.
# Runtime dependencies are declared in packaging/debian/control.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
version="1.0.0-1"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/lib/python3/dist-packages" "$stage/usr/share/doc/magic-trackpad"

cp -a "$root/magic_trackpad" "$stage/usr/lib/python3/dist-packages/"
find "$stage/usr/lib/python3/dist-packages" -type d -name '__pycache__' -print0 | xargs -0r rm -rf
find "$stage/usr/lib/python3/dist-packages" -name '*.pyc' -delete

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

  * Initial release.

 -- SHAHEII <shaheii@users.noreply.github.com>  Mon, 14 Dec 2026 16:00:00 +0000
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
