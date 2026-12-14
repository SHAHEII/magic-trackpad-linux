#!/bin/bash
# Copy the inputs a package build needs into DEST.
#
# makepkg's $srcdir is packaging/arch/src when the build is started from
# packaging/arch, which is inside the packaging directory. Copying that
# directory with cp -a tries to copy a directory into itself. This script
# copies only the files the build reads, so leftover src/, pkg/, dist/, and
# *.pkg.tar.* trees are never included.
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: copy-source.sh SOURCE_ROOT DEST" >&2
  exit 2
fi

src="$(cd "$1" && pwd)"
mkdir -p "$2"
dest="$(cd "$2" && pwd)"

if [[ "$dest" == "$src" ]]; then
  echo "copy-source: refusing to copy ${src} onto itself" >&2
  exit 1
fi

rm -rf "$dest"
mkdir -p "$dest/magic_trackpad" "$dest/share" "$dest/packaging"

cp -a "$src/pyproject.toml" "$src/README.md" "$src/LICENSE" "$dest/"
tar -C "$src/magic_trackpad" \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  -cf - . | tar -C "$dest/magic_trackpad" -xf -
tar -C "$src/share" \
  --exclude='__pycache__' \
  -cf - . | tar -C "$dest/share" -xf -
cp -a "$src/packaging/install-extra.sh" "$dest/packaging/install-extra.sh"
chmod 755 "$dest/packaging/install-extra.sh"
