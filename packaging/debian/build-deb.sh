#!/bin/bash
# Build a .deb for this machine's architecture from the repo root.
# Build it on the oldest Debian it should run on: it needs that glibc or newer.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
version="2.0.0-1"
arch="$(dpkg --print-architecture)"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

cd "$root"
cargo build --release --locked
program="${CARGO_TARGET_DIR:-target}/release/magic-trackpad"

install -Dm755 "$program" "$stage/usr/bin/magic-trackpad"
bash packaging/install-extra.sh "$stage" /usr
install -Dm644 LICENSE "$stage/usr/share/doc/magic-trackpad/copyright"
cat >"$stage/usr/share/doc/magic-trackpad/changelog.Debian" <<EOF
magic-trackpad (${version}) unstable; urgency=medium

  * Rewritten in Rust. Python and Qt are no longer needed.

 -- SHAHEII <shaheii@users.noreply.github.com>  Thu, 31 Dec 2026 12:00:00 +0000
EOF
gzip -n9 "$stage/usr/share/doc/magic-trackpad/changelog.Debian"

mkdir -p "$stage/DEBIAN" dist
size="$(du -sk "$stage/usr" | cut -f1)"
sed "s/@ARCH@/$arch/; s/@SIZE@/$size/" packaging/debian/control >"$stage/DEBIAN/control"
out="dist/magic-trackpad_${version}_${arch}.deb"
dpkg-deb --root-owner-group -Zxz --build "$stage" "$out"
echo "Wrote $out"
