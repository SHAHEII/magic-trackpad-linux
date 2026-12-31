#!/bin/bash
# Run inside a Debian 13 container with the repo mounted read-only at /src and
# an output directory at /out. Building there ties the package to Debian 13's
# glibc. Then the package is installed and its window opened on a virtual display.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  build-essential ca-certificates curl dpkg-dev libfontconfig-dev pkg-config >/dev/null
curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal >/dev/null 2>&1
export PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=/tmp/target

mkdir /tmp/build
tar -C /src --exclude=./target --exclude=./.git --exclude=./dist -cf - . | tar -C /tmp/build -xf -
cd /tmp/build
bash packaging/debian/build-deb.sh
cp dist/*.deb /out/

apt-get install -y -qq --no-install-recommends /out/magic-trackpad_*.deb xvfb xauth fonts-dejavu-core >/dev/null
magic-trackpad --version
magic-trackpad --quit-after-start
xvfb-run -a magic-trackpad --quit-after-start
magic-trackpad --diagnose | tail -1
objdump -T /usr/bin/magic-trackpad | grep -o 'GLIBC_[0-9.]*' | sort -Vu | tail -1
