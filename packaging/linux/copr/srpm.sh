#!/usr/bin/env bash
# Makes the source package for Fedora's Copr out of the newest stable release's .rpm, or the given one.
#
# usage: packaging/linux/copr/srpm.sh OUTPUT_DIR [FILE.rpm]
set -euo pipefail
HERE=$(dirname "$(realpath "$0")")
OUT=$(realpath "$1")
RELEASES=https://github.com/mooseses/TunesBack/releases
TMP=$(mktemp -d)

if [ -n "${2:-}" ]; then
  cp "$2" "$TMP/"
else
  TAG=$(curl -fsS -o /dev/null -w '%{redirect_url}' "$RELEASES/latest" | sed 's|.*/tag/||')
  curl -fL -o "$TMP/TunesBack-Linux-$TAG-x86_64.rpm" "$RELEASES/download/$TAG/TunesBack-Linux-$TAG-x86_64.rpm"
fi
RPM=$(ls "$TMP"/*.rpm)

# The version and what it needs come from the .rpm, so they're only kept in one place (packages.sh).
sed "s|@VERSION@|$(rpm -qp --qf '%{VERSION}' "$RPM")|; s|@RPM@|$(basename "$RPM")|" "$HERE/tunesback.spec.in" > "$TMP/tunesback.spec"
rpm -qp --requires "$RPM" | grep -v -E '^(rpmlib\(|/bin/sh)' | sed 's/^/Requires: /' > "$TMP/requires"
sed -i -e "/^@REQUIRES@$/{r $TMP/requires" -e 'd}' "$TMP/tunesback.spec"
rpmbuild -bs --define "_sourcedir $TMP" --define "_srcrpmdir $OUT" "$TMP/tunesback.spec"
