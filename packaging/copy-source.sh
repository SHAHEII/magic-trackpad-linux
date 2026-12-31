#!/bin/bash
# Copy the inputs a package build needs into DEST.
#
# makepkg's $srcdir is packaging/arch/src when the build is started from
# packaging/arch, which is inside the packaging directory. This script copies
# only the files the build reads, so leftover src/, pkg/, dist/, target/, and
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

# Keep target/ so that a second build is quick.
find "$dest" -mindepth 1 -maxdepth 1 ! -name target -exec rm -rf {} +
mkdir -p "$dest/packaging"
cp -a "$src"/{Cargo.toml,Cargo.lock,build.rs,README.md,LICENSE,app,ui,share} "$dest/"
install -m755 "$src/packaging/install-extra.sh" "$dest/packaging/install-extra.sh"
