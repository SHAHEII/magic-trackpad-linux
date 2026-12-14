#!/bin/bash
# Run inside an Arch container with the repo mounted at /src.
# Builds from packaging/arch and from the repo root, twice each, so a
# leftover src/, pkg/, or package file cannot bring the copy bug back.
set -euo pipefail

if [[ ! -f /src/pyproject.toml ]]; then
  echo "expected the repository at /src" >&2
  exit 1
fi

pacman -Syu --noconfirm --needed archlinux-keyring python python-build python-installer python-setuptools python-wheel sudo
useradd -m builder
echo "builder ALL=(ALL) NOPASSWD: ALL" >/etc/sudoers.d/builder
chmod 440 /etc/sudoers.d/builder
chown -R builder:builder /src

su builder -s /bin/bash -c 'cd /src/packaging/arch && makepkg -f --noconfirm --nodeps && makepkg -f --noconfirm --nodeps'
su builder -s /bin/bash -c 'cd /src && makepkg -f --noconfirm --nodeps && makepkg -f --noconfirm --nodeps'

su builder -s /bin/bash <<'EOF'
set -euo pipefail
ls /src/packaging/arch/magic-trackpad-1.0.1-1-any.pkg.tar.*
ls /src/magic-trackpad-1.0.1-1-any.pkg.tar.*
archive=$(echo /src/packaging/arch/magic-trackpad-1.0.1-1-any.pkg.tar.*)
if tar -tf "$archive" | grep -E 'packaging/arch/(src|pkg)/'; then
  echo "built package contains makepkg leftovers" >&2
  exit 1
fi
EOF
