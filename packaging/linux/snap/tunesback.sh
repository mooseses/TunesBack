#!/bin/sh
# Starts TunesBack in the snap. Its home folder there is an empty one of its own, and the music is in
# the real one. What TunesBack saves stays in the snap's folders, which go when it's removed.
export XDG_CONFIG_HOME="$SNAP_USER_DATA/.config"
export HOME="$SNAP_REAL_HOME"
exec "$SNAP/TunesBack/tunesback" "$@"
