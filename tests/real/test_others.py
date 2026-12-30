"""TunesBack reading the files of real music apps that someone listened with (see tests/real/apps.py).
tests/test_others.py has the same apps' tables written by hand, and every way a file can be wrong."""
import hashlib
from pathlib import Path
from urllib.parse import unquote

import pytest

from tests.real import asked_for
from tunesback.library import LibraryStore
from tunesback.sources import others

DESKTOP, SERVERS = ["strawberry", "clementine", "rhythmbox", "kodi", "elisa"], ["navidrome", "jellyfin"]
if any(map(asked_for, DESKTOP + SERVERS)):
    from tests.real.apps import TONES, listen


@pytest.fixture(scope="module", params=DESKTOP + SERVERS)
def heard(request, tmp_path_factory):
    app = request.param
    if not asked_for(app):
        pytest.skip(f"asked for with TUNESBACK_REAL={app}")
    return app, listen(app, tmp_path_factory.mktemp(app), display=80 + (DESKTOP + SERVERS).index(app))


def test_every_song_with_its_plays(heard):
    app, listened = heard
    contents = others.read(str(listened.file))
    assert contents.layout.app == (app if app in others.APPS else "other") and contents.layout.sure == (app in others.APPS)
    tracks = {t.name: t for t in contents.snapshot.tracks}
    assert {name: t.play_count for name, t in tracks.items()} == {t.title: listened.plays.get(t.title, 0) for t in TONES}
    for tone in TONES:
        track = tracks[tone.title]
        assert (track.artist, track.album, track.genre, track.year) == (tone.artist, tone.album, tone.genre, tone.year)
        assert track.album_artist == (tone.album_artist or tone.artist)
        assert abs(track.duration_ms - tone.seconds * 1000) < 100
        assert unquote(track.location) == f"file://{listened.songs_at}/{tone.path}"
    assert sorted((p.name, p.played_at) for p in contents.plays) == sorted(listened.log)


def test_reading_changes_nothing(heard, tmp_path):
    app, listened = heard
    folder = lambda: {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                      for p in sorted(Path(listened.file).parent.iterdir()) if p.is_file()}
    before = folder()
    store = LibraryStore(tmp_path / "library.sqlite")
    source = store.add_source(app if app in others.APPS else "other", "database", str(listened.file), "local")["id"]
    results = store.read_database(source)
    assert not any(r.error for r in results) and [r.status for r in store.read_database(source)] == ["unchanged"]
    assert len(store.plays([source])) == len(listened.log)
    store.close()
    assert folder() == before
