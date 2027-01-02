#!/usr/bin/env bash
# Makes the Flatpak repository for the website out of a release's .flatpak: OUT/flatpak, and the
# OUT/tunesback.flatpakref that people install from. FLATPAK_GPG_KEY is the private key it's signed with.
# With "link", instead writes a copy of the .flatpak that gets its updates from that repository.
#
# usage: packaging/linux/flatpak-repo.sh [link] FILE.flatpak OUT
set -euo pipefail
ID=io.github.mooseses.tunesback
SITE=${SITE:-https://mooseses.github.io/TunesBack}
LINK=""
[ "$1" = "link" ] && { LINK=1; shift; }
BUNDLE=$1
OUT=$2

GNUPGHOME=$(mktemp -d)
export GNUPGHOME
trap 'rm -rf "$GNUPGHOME"' EXIT
gpg --batch --quiet --import <<< "$FLATPAK_GPG_KEY"
KEY=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1 == "fpr" {print $10; exit}')
SIGN=(--gpg-sign="$KEY" --gpg-homedir="$GNUPGHOME")
REPO=$([ -n "$LINK" ] && echo "$GNUPGHOME/repo" || echo "$OUT/flatpak")

mkdir -p "$REPO"
ostree init --repo="$REPO" --mode=archive-z2
flatpak build-import-bundle "${SIGN[@]}" "$REPO" "$BUNDLE"
BRANCH=$(ostree refs --repo="$REPO" | sed -n "s|^app/$ID/x86_64/||p")

if [ -n "$LINK" ]; then
  gpg --batch --export "$KEY" > "$GNUPGHOME/public.gpg"
  flatpak build-bundle "$REPO" "$OUT" "$ID" "$BRANCH" --gpg-keys="$GNUPGHOME/public.gpg" \
    --repo-url="$SITE/flatpak/" --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
  exit
fi

flatpak build-update-repo "${SIGN[@]}" --title=TunesBack --homepage="$SITE/" --generate-static-deltas --prune "$REPO"
cat > "$OUT/tunesback.flatpakref" <<REF
[Flatpak Ref]
Title=TunesBack
Name=$ID
Branch=$BRANCH
Url=$SITE/flatpak/
SuggestRemoteName=tunesback
Homepage=$SITE/
RuntimeRepo=https://dl.flathub.org/repo/flathub.flatpakrepo
IsRuntime=false
GPGKey=$(gpg --batch --export "$KEY" | base64 -w 0)
REF
