#!/usr/bin/env bash
# Smoke-test a published Linux package in a throwaway container (colima or any
# Docker). Only $HOME is shared with colima, so the package is unpacked under
# this repository.
#
#   linux-smoke/run.sh <tag> [linux-arm64|linux-x86_64]
set -euo pipefail
tag=${1:?usage: run.sh <tag> [platform]}
plat=${2:-linux-arm64}
arch=${plat#linux-}; [ "$arch" = x86_64 ] && arch=amd64
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(dirname "$here")
work="$here/.work/$tag-$plat"
rm -rf "$work" && mkdir -p "$work/pkg"
gh release download "$tag" -R RiklloD/zlo-cua-driver -p "zlo-cua-driver-*-$plat.zip" -D "$work"
(cd "$work" && sha256sum ./*.zip 2>/dev/null || shasum -a 256 ./*.zip)
unzip -q "$work"/*.zip -d "$work/pkg"
docker build -q --platform "linux/$arch" -t "zlo-cua-linux-smoke:$arch" "$here"
docker run --rm --platform "linux/$arch" \
  -v "$repo:/smoke:ro" -v "$work/pkg:/pkg:ro" "zlo-cua-linux-smoke:$arch" \
  dbus-run-session -- /smoke/linux-smoke/session.sh
