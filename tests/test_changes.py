"""What happens when things change after they were stored: the same song spelled differently by
two services, a library rebuilt or retagged, covers that move or break, a write that fails.

Known gaps would be marked xfail(strict=True): when one starts passing, pytest says so.
"""
from datetime import datetime

import pytest

from tunesback.art import artwork
from tunesback.library import LibraryStore
from tunesback.model import artist_key, title_key
from tunesback.sources.plays import Play
from tunesback.stats.period import period_activity
from tunesback.stats.plays import Enricher, activity_from_plays, merge
from tunesback.stats.report import report_from_activity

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


@pytest.mark.parametrize("spellings", [
    [("Don't Stop", "Artist"), ("Don’t Stop", "Artist")],
    [("Song (feat. Guest)", "Artist"), ("Song", "Artist feat. Guest")],
    [("Song (with Guest)", "Artist"), ("Song", "Artist")],
    [("Song [Explicit]", "Artist"), ("Song", "Artist")],
    [("Song - Explicit Version", "Artist"), ("Song", "Artist")],
    [("Song", "Artist & Other"), ("Song", "Artist, Other")],
    [("Song", "Florence + the Machine"), ("Song", "Florence and the Machine")],
])
def test_the_same_song_spelled_differently_by_another_service_counts_once(store, spellings):
    assert sum(merged_plays(store, spellings).values()) == 3


@pytest.mark.parametrize("spellings", [
    [("Song", "Artist"), ("Song (Remastered 2011)", "Artist")],
    [("Song", "Artist"), ("Song - 2011 Remaster", "Artist")],
    [("Song", "Artist"), ("Song [Remastered]", "Artist")],
    [("Song", "Artist"), ("Song (Explicit Remastered)", "Artist")],
    [("Song (Remastered 2011)", "Artist"), ("Song (Remastered 2023)", "Artist")],
    [("Song", "Artist"), ("Song (Live)", "Artist")],
    [("Song", "Artist"), ("Song - Live at Wembley", "Artist")],
    [("Song", "Artist"), ("Song (Remix)", "Artist")],
    [("Song", "Artist"), ("Song", "Other Artist")],
    [("Song", "Brandy"), ("Song", "Sandy")],
])
def test_different_recordings_stay_apart(store, spellings):
    """Same listens, different songs: counted once each, so 3 + 3."""
    assert sorted(merged_plays(store, spellings).values()) == [3, 3]


def test_the_matching_keys():
    assert title_key("Remastered") == "remastered"  # a song called that keeps its name
    assert title_key("(I Can’t Get No) Satisfaction") == "(i can't get no) satisfaction"
    assert title_key("Song feat. X & Y") == "song"
    assert title_key("Song (2011 Remaster) [Explicit]") == "song (2011 remaster)"
    assert artist_key("Earth, Wind & Fire") == artist_key("Earth, Wind and Fire") == "earth|wind|fire"
    assert artist_key("Simon & Garfunkel") == artist_key("Simon and Garfunkel")
    assert artist_key("Brandy") == "brandy"  # "and" only between words


def test_an_album_changed_on_one_service_keeps_the_song_together(store):
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T, album="Album")])
    store.add_plays(sid, [play("Song", "Artist", T + 600, album="Album (Deluxe)")])
    activity, *_ = activity_from_plays(store.plays([sid]), Enricher())
    other, *_ = activity_from_plays([], Enricher())
    assert {e.title: e.plays for e in report_from_activity(merge([activity, other]), None, datetime.now()).songs} == {"Song": 2}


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


def test_a_rebuilt_and_retagged_library_keeps_counts(tmp_path, store):
    """New persistent IDs and a featured artist moved into the title: matched without it."""
    before = track(1, "Song", plays=400, **ADDED)
    after = {**track(2, "Song (feat. Guest)", plays=402, **ADDED), "Persistent ID": "REBUILT"}
    assert library_period(tmp_path, store, before, after) == [("Song (feat. Guest)", 2)]


def test_a_rebuilt_library_never_matches_a_remaster_to_the_original(tmp_path, store):
    """A remaster is another recording: an unknown old one isn't taken for the original."""
    before = track(1, "Song", plays=400, **ADDED)
    after = {**track(2, "Song (Remastered)", plays=402, **ADDED), "Persistent ID": "REBUILT"}
    assert library_period(tmp_path, store, before, after) == []


def test_a_rebuilt_library_track_that_cant_be_matched_doesnt_flood_the_period(tmp_path, store):
    """New persistent IDs and a new title: its plays in the period can't be known, and counting
    its whole history (402 plays) would be far more wrong than leaving it out."""
    before = track(1, "Sogn", plays=400, **ADDED)
    after = {**track(2, "Song", plays=402, **ADDED), "Persistent ID": "REBUILT"}
    assert library_period(tmp_path, store, before, after) == []


def library_periods(tmp_path, store, before: list, after: list) -> dict:
    sid = store.add_source("itunes", "folder", str(tmp_path), "local")["id"]
    first = write_library(tmp_path / "a.xml", before, datetime(2025, 1, 1))
    second = write_library(tmp_path / "b.xml", after, datetime(2025, 2, 1))
    a = store.read_file(sid, str(first), "imported", datetime(2025, 1, 1)).reading["id"]
    b = store.read_file(sid, str(second), "imported", datetime(2025, 2, 1)).reading["id"]
    return {x.track.name: (x.plays, x.is_new) for x in period_activity(store.load(b), store.load(a))}


def test_a_remaster_added_during_the_period_counts_its_own_plays(tmp_path, store):
    """It matches the original without its tag, but the original is still there (same ID)."""
    before = [track(1, "Song", plays=400, **ADDED)]
    after = [track(1, "Song", plays=401, **ADDED),
             track(2, "Song (Remastered)", plays=5, **{"Date Added": datetime(2025, 1, 15)})]
    assert library_periods(tmp_path, store, before, after) == {"Song": (1, False), "Song (Remastered)": (5, True)}


def test_a_loose_match_never_takes_a_track_still_in_the_library(tmp_path, store):
    """"Song" is still there under its own ID, so an unknown old "Song (feat. Guest)" can't be it:
    subtracting Song's 400 plays from its 500 would make up 100 plays."""
    before = [track(1, "Song", plays=400, **ADDED)]
    after = [track(1, "Song", plays=401, **ADDED),
             {**track(2, "Song (feat. Guest)", plays=500, **ADDED), "Persistent ID": "OTHER"}]
    assert library_periods(tmp_path, store, before, after) == {"Song": (1, False)}


def test_a_track_without_a_date_added_still_counts(tmp_path, store):
    """Libraries that don't say when a track was added: an unmatched track counts as new."""
    before = [track(1, "Sogn", plays=400)]
    after = [{**track(2, "Song", plays=3), "Persistent ID": "REBUILT"}]
    assert library_periods(tmp_path, store, before, after) == {"Song": (3, True)}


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


def test_an_error_page_isnt_kept_as_the_cover(covers):
    url = covers.url + "art/a.png"
    covers.answers["/art/a.png"] = (200, "<html>Service unavailable</html>")
    assert artwork.load_artwork(url) is None
    del covers.answers["/art/a.png"]
    assert artwork.load_artwork(url) is not None


def test_an_error_page_cached_by_an_older_version_is_replaced(covers):
    url = covers.url + "art/a.png"
    assert artwork.load_artwork(url) is not None
    [kept] = list(artwork.REMOTE_CACHE.iterdir())
    kept.write_text("<html>Service unavailable</html>")
    assert artwork.load_artwork(url) is not None
    assert len(covers.requests) == 2 and artwork._is_image(kept.read_bytes())


def test_a_service_offering_a_new_cover_url_replaces_the_old(store):
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    store.add_plays(sid, [play("Song", "Artist", T, art_url="https://old/cover.jpg")])
    store.add_plays(sid, [play("Song", "Artist", T + 600)])  # no art this time: keep the old one
    assert store.plays([sid])[0]["art_url"] == "https://old/cover.jpg"
    store.add_plays(sid, [play("Song", "Artist", T + 1200, art_url="https://new/cover.jpg")])
    assert store.plays([sid])[0]["art_url"] == "https://new/cover.jpg"


def test_the_services_cover_is_used_when_the_librarys_file_is_gone(store, covers):
    """A library copied from another computer: its files aren't here."""
    sid = store.add_source("lastfm", "account", "demo", "online")["id"]
    service_cover = covers.url + "art/service.png"
    store.add_plays(sid, [play("Song", "Artist", T, art_url=service_cover)])
    library = Enricher([{"name": "Song", "artist": "Artist", "album": "Album", "genre": "Pop", "year": 2001,
                         "duration_ms": 200_000, "location": "file:///Volumes/Old%20Mac/Music/Song.m4a"}])
    [activity] = activity_from_plays(store.plays([sid]), library)[0]
    assert artwork.places(activity.track.location) == ["file:///Volumes/Old%20Mac/Music/Song.m4a", service_cover]
    expected = artwork.load_artwork(service_cover).tobytes()
    assert artwork.load_artwork(activity.track.location).tobytes() == expected
    thumbs = artwork.ThumbnailCache(size=40)
    assert thumbs.get(activity.track.location) is not None


def test_the_librarys_file_comes_first(tmp_path, covers):
    """When the file is there and has artwork, the service's cover isn't even fetched."""
    from PIL import Image
    folder = tmp_path / "Music"
    folder.mkdir()
    (folder / "Song.mp3").write_bytes(b"not really audio")
    Image.new("RGB", (64, 64), (10, 200, 30)).save(folder / "cover.jpg")
    location = artwork.LOCATION_SEPARATOR.join([(folder / "Song.mp3").as_uri(), covers.url + "art/service.png"])
    image = artwork.load_artwork(location)
    assert image is not None and image.getpixel((5, 5))[1] > 150
    assert covers.requests == []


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
