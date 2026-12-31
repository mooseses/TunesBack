"""Music players and services shown during set-up.

`flow` says how set-up connects one: "library" (find a library file on this
computer or a network drive), "account" (an online profile), "server" (signing
in to someone's own server), "export" (a downloaded or exported file), "device"
(a music player's drive) or "file" (any other app's own file, see others.py).
"""
from __future__ import annotations

CATALOG = [
    {"id": "itunes", "name": "iTunes / Apple Music", "blurb": "Your library on this computer", "flow": "library"},
    {"id": "lastfm", "name": "Last.fm", "blurb": "Every scrobble, with dates", "flow": "account"},
    {"id": "listenbrainz", "name": "ListenBrainz", "blurb": "Every listen, with dates", "flow": "account"},
    {"id": "plex", "name": "Plex", "blurb": "Your own server, and Plexamp", "flow": "server"},
    {"id": "spotify", "name": "Spotify", "blurb": "Your downloaded listening history", "flow": "export"},
    {"id": "foobar2000", "name": "foobar2000", "blurb": "Its playback statistics", "flow": "export"},
    {"id": "rockbox", "name": "Rockbox", "blurb": "On your music player", "flow": "device"},
    {"id": "others", "name": "Others", "blurb": "MusicBee, Strawberry, Jellyfin…", "flow": "file"},
]
