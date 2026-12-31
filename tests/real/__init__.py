"""Tests against the real software TunesBack reads from, instead of stand-ins for it.

The other tests check TunesBack against stand-ins written from documentation and source code
(tests/fakes.py, tests/players.py). A misunderstanding there passes on both sides, so these run
the real thing and compare what TunesBack reads with what was actually played:

- rockbox: Rockbox's own simulator, built from its source, playing songs on a pretend iPod.
- listenbrainz: a release of ListenBrainz's server, in Docker, sent a history as scrobblers do.
- plex: the official Plex Media Server, in Docker, playing music and a film.
- shares: a network share on a Samba server, which most NASes run.
- plex.tv: the real plex.tv, asked for a code to sign in with.
- lastfm: the real Last.fm, reading a public history (with an API key; see test_lastfm.py).
- strawberry, clementine, rhythmbox, kodi, elisa: the apps, from Ubuntu's packages, on a screen that
  isn't there; navidrome and jellyfin in Docker. Each plays a few songs, then its file is read.

They need more than `pip install` and take a while, so each one is skipped unless it's asked for
by name: TUNESBACK_REAL=rockbox pytest tests/real (several: rockbox,plex). The "Real services"
workflow runs them all every night and before a release.
"""
import os

ASKED_FOR = {name.strip() for name in os.environ.get("TUNESBACK_REAL", "").split(",")} - {""}


def asked_for(name: str) -> bool:
    return name in ASKED_FOR or "all" in ASKED_FOR
