"""Sources put together: in a recap, and in the listening age, which is about everything there is."""
from datetime import datetime, timedelta

import pytest

from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.library import LibraryStore
from tunesback.recap import build_recap, listening_age
from tunesback.sources.plays import Play

from .conftest import track, write_library

YEAR = (datetime(2025, 1, 1), datetime(2026, 1, 1))
NOON = datetime(2025, 5, 1, 12)


@pytest.fixture
def store(tmp_path):
    s = LibraryStore(tmp_path / "library.sqlite")
    yield s
    s.close()


@pytest.fixture
def listened(store):
    """A source with listens: listened("plex", {"Airbag": [when, ...]}, year=1997)."""
    def add(kind, songs, artist="Radiohead", name="me", **details):
        mode = {"spotify": "export", "rockbox": "device", "navidrome": "database"}.get(kind, "account")
        source = store.add_source(kind, mode, name, "online")
        store.add_plays(source["id"], [Play.make(song, artist, "", int(at.timestamp()), **details)
                                       for song, times in songs.items() for at in times])
        return source
    return add


@pytest.fixture
def counted(store, tmp_path):
    """A library that counts: counted("itunes", {"Airbag": 10}, year=1997)."""
    def add(kind, plays, name="library", artist="Radiohead", **details):
        extra = {key.title(): value for key, value in details.items()}
        path = write_library(tmp_path / f"{kind}-{name}.xml", [track(i, song, artist=artist, plays=n, **extra)
                                                              for i, (song, n) in enumerate(plays.items(), 1)], datetime(2025, 12, 31))
        source = store.add_source(kind, "file", str(path), "local")
        store.refresh(source["id"])
        return source
    return add


def every(hours, times, start=NOON):
    return [start + timedelta(hours=hours * n) for n in range(times)]


def plays(store, combine="same", period=(None, None)):
    return {e.title: e.plays for e in build_recap(store, store.sources(), *period, combine).songs}


# ---------- what adds up, and what's the same play ----------

def test_players_add_up(store, counted, listened):
    """What's played in one app is never played in the other as well."""
    counted("itunes", {"Airbag": 10, "Lucky": 1})
    listened("plex", {"Airbag": every(24, 3)})
    listened("spotify", {"Airbag": every(24, 2, NOON + timedelta(hours=6)), "Karma Police": [NOON]})
    assert plays(store) == {"Airbag": 15, "Lucky": 1, "Karma Police": 1}


def test_a_play_that_was_also_scrobbled_counts_once(store, listened):
    listened("plex", {"Airbag": every(24, 3)}, duration_ms=284_000)
    # Scrobblers note the start of a song or its end, and spell it their own way.
    late = [at + timedelta(minutes=4) for at in every(24, 3)]
    listened("lastfm", {"Airbag": late + [NOON + timedelta(hours=5)], "Lucky": [NOON]}, artist="radiohead")
    recap = build_recap(store, store.sources(), *YEAR)
    assert {e.title: e.plays for e in recap.songs} == {"Airbag": 4, "Lucky": 1}
    assert recap.timeline["total"] == 5


def test_two_scrobblers_with_the_same_history(store, listened):
    listened("lastfm", {"Airbag": every(1, 5)})
    listened("listenbrainz", {"Airbag": every(1, 6)})
    assert plays(store) == {"Airbag": 6}


def test_a_song_on_repeat_keeps_every_play(store, listened):
    """Each play can only be the same as one other, however close together they are."""
    again = [NOON + timedelta(minutes=4 * n) for n in range(6)]
    listened("spotify", {"Airbag": again}, duration_ms=240_000)
    listened("lastfm", {"Airbag": [at + timedelta(seconds=50) for at in again]}, duration_ms=240_000)
    assert plays(store) == {"Airbag": 6}


def test_a_source_isnt_compared_with_itself(store, listened):
    listened("lastfm", {"Airbag": [NOON, NOON + timedelta(seconds=70)]})
    assert plays(store) == {"Airbag": 2}


def test_a_library_that_scrobbles(store, counted, listened):
    """iTunes doesn't say when: its plays are taken to be among the ones Last.fm has, unless told otherwise."""
    counted("itunes", {"Airbag": 10, "Lucky": 4})
    listened("spotify", {"Airbag": every(24, 5)})
    listened("lastfm", {"Airbag": every(24, 5) + every(24, 12, NOON + timedelta(hours=8)), "Karma Police": [NOON]})
    assert plays(store) == {"Airbag": 17, "Lucky": 4, "Karma Police": 1}  # 12 by Last.fm, and 5 on Spotify
    assert plays(store, "separate") == {"Airbag": 27, "Lucky": 4, "Karma Police": 1}


def test_a_library_taken_along_to_another_app_counts_once(store, counted):
    """MusicBee can start with iTunes' play counts."""
    songs = {f"Song {n}": 3 + n for n in range(20)}
    counted("itunes", songs)
    counted("musicbee", {**songs, "Song 1": 9, "Song 2": 8, "New": 6})
    assert plays(store) == {**songs, "Song 1": 9, "Song 2": 8, "New": 6}


def test_exports_of_a_library_thats_there_already(store, counted):
    counted("itunes", {"Airbag": 10})
    counted("itunes", {"Airbag": 7, "Lucky": 2}, name="old")
    assert plays(store) == {"Airbag": 10, "Lucky": 2}


def test_one_source_keeps_the_albums_a_song_is_on(store, listened):
    source = listened("spotify", {"Lucky": [NOON]})
    store.add_plays(source["id"], [Play.make("Airbag", "Radiohead", album, int(at.timestamp()))
                                   for album, at in zip(("OK Computer", "Airbag EP"), every(1, 2))])
    recap = build_recap(store, store.sources(), None, None)
    albums = {e.title for e in recap.albums}
    assert albums >= {"OK Computer", "Airbag EP"}


# ---------- listening age ----------

def test_the_age_is_about_everything(store, counted, listened):
    counted("itunes", {"Airbag": 10}, year=1997)
    assert listening_age(store, now=NOON).era_start == 1997
    listened("plex", {"One More Time": every(30, 4)}, artist="Daft Punk", year=2000)
    age = listening_age(store, now=NOON)
    assert age.years == {1997: 10, 2000: 4} and age.plays == 14
    listened("spotify", {"Midnight City": every(30, 20)}, artist="M83", year=2011)
    age = listening_age(store, now=NOON)
    assert age.years == {1997: 10, 2000: 4, 2011: 20}
    assert (age.era_start, age.era_end, age.age, age.reference_year) == (2007, 2011, 34, 2025)


def test_plays_without_a_release_year_are_counted_apart(store, counted, listened):
    counted("itunes", {"Airbag": 10}, year=1997)
    listened("lastfm", {"Airbag": every(24, 12), "Unknown": every(24, 3)})
    age = listening_age(store, now=NOON)
    assert age.years == {1997: 12} and age.plays == 15


def test_no_age_without_release_years(store, listened):
    assert listening_age(store) is None
    listened("lastfm", {"Airbag": [NOON]})
    assert listening_age(store) is None


@pytest.fixture
def api(tmp_path):
    a = Api(Settings(tmp_path / "settings.json"), thumbnail_dir=tmp_path / "thumbs", store_path=tmp_path / "library.sqlite")
    yield a
    a.store.close()


def test_a_recaps_period_and_sources_dont_change_the_age(api, tmp_path):
    path = write_library(tmp_path / "Library.xml", [track(1, "Airbag", plays=50, Year=1997)], datetime(2025, 12, 31))
    itunes = api.call("add_library", {"path": str(path)})["source"]
    spotify = api.store.add_source("spotify", "export", "/x.zip", "local")
    api.store.add_plays(spotify["id"], [Play.make("Midnight City", "M83", "", int(at.timestamp()), year=2011)
                                        for at in every(24, 8)])

    def age(**recap):
        report = api.call("analyze", recap)["report"]
        return {e["title"] for e in report["years"]}, report["listening_age"]

    may = {"start": "2025-05-01", "end": "2025-05-31"}
    years, first = age(period=may, sources=[spotify["id"]])
    assert years == {"2011"}
    assert first["era_start"] == 1997 and first["plays"] == 58 and first["sources"] == ["iTunes", "Spotify"]
    assert first["years"] == [{"year": 1997, "plays": 50}, {"year": 2011, "plays": 8}]
    assert first["reference_year"] == datetime.now().year
    assert age(period={"start": None, "end": None})[1] == first
    [reading] = api.call("library", {})["readings"]
    assert age(end=reading["id"])[1] == first

    api.store.add_plays(spotify["id"], [Play.make("Midnight City", "M83", "", int(at.timestamp()), year=2011)
                                        for at in every(24, 60, datetime(2024, 1, 1))])
    assert age(period=may, sources=[itunes["id"], spotify["id"]])[1]["era_end"] == 2011
    api.call("remove_library", {"source_id": spotify["id"]})
    assert age(period={"start": None, "end": None})[1]["era_start"] == 1997
