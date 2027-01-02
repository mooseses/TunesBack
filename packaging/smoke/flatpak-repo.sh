#!/usr/bin/env bash
# Tries the website's Flatpak repository (packaging/linux/flatpak-repo.sh) on this computer, signed with a
# key made for the test: installs from it, and gets an update both there and for a downloaded .flatpak.
#
# usage: packaging/smoke/flatpak-repo.sh FILE.flatpak [--user|--system]
set -uo pipefail
HERE=$(dirname "$(realpath "$0")")
MAKE=$HERE/../linux/flatpak-repo.sh
ID=io.github.mooseses.tunesback
BUNDLE=$(realpath "$1")
WHERE=${2:---user}
WORK=$(mktemp -d)
FAILED=0
check() { if eval "$2"; then echo "ok    $1"; else echo "::error::Flatpak repository: $1"; FAILED=1; fi; }
commit() { flatpak info "$WHERE" --show-commit $ID; }
offered() { ostree rev-parse --repo="$WORK/site/flatpak" "app/$ID/x86_64/$BRANCH"; }
remove() { flatpak uninstall "$WHERE" -y --noninteractive $ID > /dev/null; }

KEYS=$(mktemp -d); chmod 700 "$KEYS"
gpg --homedir "$KEYS" --batch --quiet --passphrase '' --quick-gen-key "TunesBack test" ed25519 sign never
FLATPAK_GPG_KEY=$(gpg --homedir "$KEYS" --batch --armor --export-secret-keys)
export FLATPAK_GPG_KEY SITE=http://127.0.0.1:8124
flatpak remote-add "$WHERE" --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo

"$MAKE" link "$BUNDLE" "$WORK/linked.flatpak" &  # takes minutes
"$MAKE" "$BUNDLE" "$WORK/site" || exit 1
BRANCH=$(sed -n 's/^Branch=//p' "$WORK/site/tunesback.flatpakref")
(cd "$WORK/site" && exec python3 -m http.server 8124 > "$WORK/server.log" 2>&1) &
SERVER=$!
trap 'kill $SERVER' EXIT
sleep 1
echo "$(du -sm "$WORK/site" | cut -f1) MB, $(find "$WORK/site" -type f | wc -l) files, the largest $(find "$WORK/site" -type f -printf '%s\n' | sort -n | tail -1 | numfmt --to=si)"

check "it installs from the repository" 'flatpak install "$WHERE" -y --noninteractive --from "$SITE/tunesback.flatpakref"'
check "it's the version on offer" '[ "$(commit)" = "$(offered)" ]'
check "it runs" 'flatpak run "$WHERE" $ID --version'
remove
wait %1
check "the download installs" 'flatpak install "$WHERE" -y --noninteractive --bundle "$WORK/linked.flatpak"'
flatpak remotes "$WHERE" --show-disabled --columns=name,url,options

# A newer one: the same program, packed a minute later.
OLD=$(offered)
SIGN=(--gpg-sign="$(gpg --homedir "$KEYS" --with-colons --list-keys | awk -F: '$1 == "fpr" {print $10; exit}')" --gpg-homedir="$KEYS")
flatpak build-commit-from "${SIGN[@]}" --src-ref="app/$ID/x86_64/$BRANCH" --force --subject=newer \
  --timestamp="$(date -u -d '+1 minute' +%FT%TZ)" "$WORK/site/flatpak" "app/$ID/x86_64/$BRANCH"
check "the newer one is another one" '[ "$(offered)" != "$OLD" ]'
check "a downloaded one updates itself" 'flatpak update "$WHERE" -y --noninteractive $ID && [ "$(commit)" = "$(offered)" ]'
check "the newer one runs" 'flatpak run "$WHERE" $ID --version'
remove
exit $FAILED
