#!/usr/bin/env bash
# Installs the snap as the store would and checks what its sandbox lets TunesBack do. Needs snapd,
# and what packaging/smoke/linux.sh needs.
#
# usage: packaging/smoke/snap.sh FILE.snap [true|false]   (true: print screenshots)
set -uo pipefail
HERE=$(dirname "$(realpath "$0")")
FAILED=0
check() { if eval "$2"; then echo "ok    $1"; else echo "::error::snap: $1"; FAILED=1; fi; }
ask() {
  curl -s -X POST -H "Content-Type: application/json" -H "X-TunesBack-Token: $TOKEN" -d "${2:-{\}}" "http://127.0.0.1:8123/api/$1"
}
start() {
  tunesback --browser --no-open --port 8123 > serve.log 2>&1 &
  TOKEN=""
  for _ in $(seq 60); do
    TOKEN=$(curl -s http://127.0.0.1:8123/ | grep -oP 'tunesback-token"\s+content="\K[^"]+') && break
    sleep 1
  done
}
stop() { pkill -f "TunesBack/tunesback --browser"; sleep 1; }

sudo snap install --dangerous "$1" || exit 1
snap list tunesback; snap connections tunesback
# What the store connects by itself. A snap from a file may not get all of it.
for plug in home network network-bind browser-support desktop wayland x11 opengl; do
  snap connections tunesback | grep "tunesback:$plug " | grep -qv " - *-\? *$" || echo "not connected: $plug"
done

mkdir -p ~/Music/iTunes
cat > "$HOME/Music/iTunes/iTunes Music Library.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple Computer//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Major Version</key><integer>1</integer><key>Tracks</key><dict><key>1</key><dict>
<key>Track ID</key><integer>1</integer><key>Name</key><string>Airbag</string><key>Artist</key><string>Radiohead</string>
<key>Play Count</key><integer>3</integer></dict></dict></dict></plist>
XML
PLAYER=/media/$USER/IPOD
sudo mkdir -p "$PLAYER/.rockbox" && sudo chown -R "$USER" "/media/$USER"
echo "Target: ipodvideo" > "$PLAYER/.rockbox/rockbox-info.txt"

check "it starts" 'tunesback --version'
tunesback --selftest "$HOME/snap-cards.jpg"
check "it draws cards" '[ -s "$HOME/snap-cards.jpg" ]'

start
check "it answers" '[ -n "$TOKEN" ]'
STATE=$(ask state)
check "it knows that a store updates it" 'jq -e .from_store <<< "$STATE" > /dev/null'
check "it finds the music library in the real home folder" 'ask discover | tee /dev/stderr | grep -q "$HOME/Music/iTunes"'
check "its own files are in the snap's folders" 'ask dev_info | jq -r ".paths[]" | tee /dev/stderr | grep -v "^$HOME/snap/tunesback/" | wc -l | grep -qx 0'
check "a player is out of reach until it's allowed" '! ask discover "{\"kind\": \"rockbox\"}" | tee /dev/stderr | grep -q IPOD'
sudo snap connect tunesback:removable-media
check "then it finds the player" 'ask discover "{\"kind\": \"rockbox\"}" | tee /dev/stderr | grep -q IPOD'
stop

check "its window opens" 'bash "$HERE/linux.sh" /snap/bin/tunesback "${2:-false}"'
echo "--- what the sandbox refused ---"
sudo journalctl -k --since "-10 min" --no-pager | grep 'apparmor="DENIED"' | grep -oP 'operation=.*' | grep tunesback \
  | sed -E 's/ (pid|fsuid|ouid|peer_pid)=[0-9]+//g' | sort | uniq -c | sort -rn | head -40
exit $FAILED
