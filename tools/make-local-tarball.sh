#!/bin/sh
# Packs this source tree the way GitHub packs a tag (one top folder PlunderGear-<version>/), next to the
# PKGBUILD: `makepkg -si` then builds THIS tree - also before a version is on GitHub.
set -eu
cd "$(dirname "$0")/.."
V=$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' plundergear/constants.py)
OUT="plundergear-$V.tar.gz"
# written outside the tree first: an archive growing inside what tar reads fails ("file changed as we read it")
TMP=$(mktemp "${TMPDIR:-/tmp}/plundergear-tarball.XXXXXX")
trap 'rm -f "$TMP"' EXIT
tar --exclude=.git --exclude=__pycache__ --exclude='*.pyc' --exclude='*.tar.gz' --exclude='*.pkg.tar.*' \
    --exclude=./src --exclude=./pkg --transform "s,^\.,PlunderGear-$V," -czf "$TMP" .
mv "$TMP" "$OUT"
trap - EXIT
echo "$OUT"
