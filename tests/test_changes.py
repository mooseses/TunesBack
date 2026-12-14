"""What happens when things change after they were stored: the same song spelled differently by
two services, a library rebuilt or retagged, covers that move or break, a write that fails.

Known gaps are marked xfail(strict=True): when one starts passing, pytest says so.
"""
import hashlib
from datetime import datetime
from pathlib import Path

import pytest

from tunesback.art import artwork
from tunesback.library import LibraryStore
from tunesback.sources.plays import Play
from tunesback.stats.period import period_activity
from tunesback.stats.plays import Enricher, activity_from_plays, merge

from .conftest import track, write_library
from .fakes import FakeService, cover

T = 1_700_000_000


@pytest.fixture
def store(tmp_path):
    s = LibraryStore(tmp_path / "library.sqlite")
    yield s
    s.close()


def play(name, artist, at, album="Album", **kw) -> Play:
    return Play.make(name, artist, album, at, **kw)


# ---------- one song, two services ----------

def merged_plays(store, spellings: list[tuple[str, str]], count=3) -> dict:
    """Store `count` listens of the same song from each source, at the same times (iTunes
    scrobbling to both, say), spelled the way that source spells it; count them as the
    Overview does."""
    activities = []
    for i, (name, artist) in enumerate(spellings):
        sid = store.add_source(f"source{i}", "account", "demo", "online")["id"]
        store.add_plays(sid, [play(name, artist, T + n * 600) for n in range(count)])
        activities.append(activity_from_plays(store.plays([sid]), Enricher())[0])
    return {(a.track.name, a.track.artist): a.plays for a in merge(activities, "same")}


@pytest.mark.parametrize("spellings", [
    [("Song", "Artist"), ("song", "ARTIST")],
    [("Café", "Beyoncé"), ("Cafe", "Beyonce")],
    [("Song", "Artist"), ("Song", "Artist feat. Guest")],
])
def test_the_same_song_spelled_differently_counts_once(store, spellings):
    assert sum(merged_plays(store, spellings).values()) == 3


@pytest.mark.xfail(strict=True, reason="Songs are matched across sources by exact title and main artist: "
                                       "these spellings don't match, so in 'same listening' mode the song "
                                       "is counted twice")
@pytest.mark.parametrize("spellings", [
    [("Song (Remastered 2011)", "Artist"), ("Song - Remastered 2011", "Artist")],
    [("Don't Stop", "Artist"), ("Don’t Stop", "Artist")],
    [("Song (feat. Guest)", "Artist"), ("Song", "Artist feat. Guest")],
    [("Song", "Artist & Other"), ("Song", "Artist, Other")],
])
def test_the_same_song_spelled_differently_by_another_service_counts_once(store, spellings):
    assert sum(merged_plays(store, spellings).values()) == 3


def test_an_album_changed_on_one_service_keeps_the_song_together(store):
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T, album="Album")])
    store.add_plays(sid, [play("Song", "Artist", T + 600, album="Album (Deluxe)")])
    activity = merge([activity_from_plays(store.plays([sid]), Enricher())[0]])
    assert [a.plays for a in merge([activity, []], "same")] == [2]


# ---------- the iTunes library changing ----------

def library_period(tmp_path, store, before: dict, after: dict) -> list:
    """Plays between two readings of a library with one track: `before`, then `after`."""
    sid = store.add_source("itunes", "folder", str(tmp_path), "local")["id"]
    first = write_library(tmp_path / "a.xml", [before], datetime(2025, 1, 1))
    second = write_library(tmp_path / "b.xml", [after], datetime(2025, 2, 1))
    a = store.read_file(sid, str(first), "imported", datetime(2025, 1, 1)).reading["id"]
    b = store.read_file(sid, str(second), "imported", datetime(2025, 2, 1)).reading["id"]
    return [(x.track.name, x.plays) for x in period_activity(store.load(b), store.load(a))]


ADDED = {"Date Added": datetime(2020, 1, 1)}


def test_a_track_renamed_in_itunes_keeps_its_count(tmp_path, store):
    before = track(1, "Song", plays=400, **ADDED)
    after = track(1, "Song (Remastered)", plays=402, **ADDED)
    assert library_period(tmp_path, store, before, after) == [("Song (Remastered)", 2)]


def test_a_rebuilt_library_keeps_counts(tmp_path, store):
    before = track(1, "Song", plays=400, **ADDED)
    after = {**track(2, "Song", plays=402, **ADDED), "Persistent ID": "REBUILT"}
    assert library_period(tmp_path, store, before, after) == [("Song", 2)]


@pytest.mark.xfail(strict=True, reason="A track that can't be matched (new persistent ID and new name) "
                                       "brings its whole play count into the period, even though the "
                                       "library says it was added years before")
def test_a_rebuilt_and_retagged_library_doesnt_flood_the_period(tmp_path, store):
    before = track(1, "Song", plays=400, **ADDED)
    after = {**track(2, "Song (Remastered)", plays=402, **ADDED), "Persistent ID": "REBUILT"}
    plays = dict(library_period(tmp_path, store, before, after))
    assert plays.get("Song (Remastered)", 0) < 400


def test_a_reset_play_count_doesnt_go_negative(tmp_path, store):
    before = track(1, "Song", plays=400, **ADDED)
    after = track(1, "Song", plays=3, **ADDED)
    assert library_period(tmp_path, store, before, after) == [("Song", 0)] or \
        library_period(tmp_path, store, before, after) == []


# ---------- covers ----------

@pytest.fixture
def covers(tmp_path, monkeypatch):
    """A cover server whose answers tests can change, and an empty cover cache."""
    answers: dict[str, tuple] = {}
    service = FakeService(lambda path, query: answers.get(path) or (200, cover(path)))
    service.answers = answers
    monkeypatch.setattr(artwork, "REMOTE_CACHE", tmp_path / "covers")
    yield service
    service.close()
    assert service.writes == []


def test_a_cover_is_downloaded_once(covers):
    url = covers.url + "art/a.png"
    assert artwork.load_artwork(url) is not None
    assert artwork.load_artwork(url) is not None
    assert len(covers.requests) == 1


def test_a_missing_cover_is_tried_again_later(covers):
    url = covers.url + "art/a.png"
    covers.answers["/art/a.png"] = (404, {"error": "not found"})
    assert artwork.load_artwork(url) is None
    del covers.answers["/art/a.png"]
    assert artwork.load_artwork(url) is not None


@pytest.mark.xfail(strict=True, reason="Whatever a cover URL answers is cached, an error page included, "
                                       "and that copy is used from then on")
def test_an_error_page_isnt_kept_as_the_cover(covers):
    url = covers.url + "art/a.png"
    covers.answers["/art/a.png"] = (200, "<html>Service unavailable</html>")
    assert artwork.load_artwork(url) is None
    del covers.answers["/art/a.png"]
    assert artwork.load_artwork(url) is not None


def test_a_service_offering_a_new_cover_url_replaces_the_old(store):
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T, art_url="https://old/cover.jpg")])
    store.add_plays(sid, [play("Song", "Artist", T + 600)])  # no art this time: keep the old one
    assert store.plays([sid])[0]["art_url"] == "https://old/cover.jpg"
    store.add_plays(sid, [play("Song", "Artist", T + 1200, art_url="https://new/cover.jpg")])
    assert store.plays([sid])[0]["art_url"] == "https://new/cover.jpg"


@pytest.mark.xfail(strict=True, reason="The library's file is used for the cover without checking it "
                                       "exists, so a library copied from another computer hides the "
                                       "service's cover")
def test_the_services_cover_is_used_when_the_librarys_file_is_gone(store):
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T, art_url="https://service/cover.jpg")])
    library = Enricher([{"name": "Song", "artist": "Artist", "album": "Album", "genre": "Pop", "year": 2001,
                         "duration_ms": 200_000, "location": "/Volumes/Old Mac/Music/Song.m4a"}])
    [activity] = activity_from_plays(store.plays([sid]), library)[0]
    assert activity.track.location == "https://service/cover.jpg"


# ---------- the database ----------

def test_a_failed_write_leaves_nothing_behind(store):
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T)])
    before = store.stats()["rows"]
    broken = Play("New song", "New artist", "Album", object())  # a time sqlite can't store
    with pytest.raises(Exception):
        store.add_plays(sid, [play("Other", "Artist", T + 60), broken])
    assert store.stats()["rows"] == before


def test_a_store_survives_being_reopened(tmp_path):
    path = tmp_path / "library.sqlite"
    store = LibraryStore(path)
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T + n) for n in range(5)])
    store.set_options(sid, sync={"newest": T + 4, "oldest": T, "complete": True})
    store.close()
    again = LibraryStore(path)
    assert len(again.plays([sid])) == 5
    assert again.source(sid)["options"]["sync"] == {"newest": T + 4, "oldest": T, "complete": True}
    again.close()
