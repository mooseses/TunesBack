#!/usr/bin/env bash
# Checks that update tools (AppImageUpdate and others) can update an AppImage: it names the
# releases to look at, and the .zsync file next to it belongs to it and has the name they look for.
#
# usage: packaging/smoke/appimage.sh FILE.AppImage
set -euo pipefail
FILE=$(realpath "$1")
NAME=$(basename "$FILE")
fail() { echo "::error::$NAME: $1"; exit 1; }

# The AppImage answers this itself, unless it's told to run without FUSE.
INFO=$(env -u APPIMAGE_EXTRACT_AND_RUN "$FILE" --appimage-updateinformation)
echo "Update information: ${INFO:-none}"
IFS='|' read -r TRANSPORT OWNER REPO RELEASE PATTERN <<< "$INFO"
[ "$TRANSPORT|$OWNER|$REPO" = "gh-releases-zsync|mooseses|TunesBack" ] || fail "it doesn't point to TunesBack's releases"
eval "$(python3 -m tunesback.version --shell)"
[ "$RELEASE" = "$([ "$V_PRERELEASE" = "true" ] && echo latest-all || echo latest)" ] || fail "it looks for the wrong kind of release: $RELEASE"
# shellcheck disable=SC2053  # the right side is a pattern
[[ "$NAME.zsync" == $PATTERN ]] || fail "update tools look for $PATTERN, which doesn't match $NAME.zsync"

[ -f "$FILE.zsync" ] || fail "its .zsync file is missing"
header() { sed -n "/^\$/q; s/^$1: //p" "$FILE.zsync"; }
[ "$(header URL)" = "$NAME" ] || fail "the .zsync file is for another download: $(header URL)"
[ "$(header SHA-1)" = "$(sha1sum "$FILE" | cut -d ' ' -f 1)" ] || fail "the .zsync file's checksum is of another file"
echo "$NAME can be updated"
