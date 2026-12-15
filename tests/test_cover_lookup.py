"""Covers looked up online by album name: the last resort when a song's file can't be reached
(a library on a NAS that isn't mounted, say). Apple's iTunes Search is faked here."""
import io
import json
import urllib.error

import pytest
from PIL import Image

from tunesback.art import artwork
from tunesback.art.artwork import ThumbnailCache, load_artwork, lookup_cover
from tunesback.model import Track, artwork_locations, lookup_place
from tunesback.stats.report import Entry
from tunesback.stats.period import TrackActivity

SEARCH = artwork._search_itunes  # the real one (conftest swaps it out for every other test)
COVER = "https://is1-ssl.mzstatic.com/image/thumb/Music/x/100x100bb.jpg"
BIG = COVER.replace("100x100bb", "600x600bb")


def album(name, artist, art=COVER):
    return {"collectionName": name, "artistName": artist, "artworkUrl100": art}


class FakeApple:
    """Answers searches from a table, and counts them."""

    def __init__(self, results=None, fail=None):
        self.results = results or []
        self.fail = fail
        self.asked = []

    def urlopen(self, request, timeout=None, context=None):
        url = request.full_url
        if "itunes.apple.com" in url:
            self.asked.append(url)
            if self.fail:
                raise self.fail
            return io.BytesIO(json.dumps({"results": self.results}).encode())
        assert url == BIG, url
        buf = io.BytesIO()
        Image.new("RGB", (600, 600), (200, 30, 60)).save(buf, "JPEG")
        return io.BytesIO(buf.getvalue())


@pytest.fixture
def apple(monkeypatch, tmp_path):
    fake = FakeApple()
    monkeypatch.setattr(artwork, "_search_itunes", SEARCH)
    monkeypatch.setattr(artwork.urllib.request, "urlopen", fake.urlopen)
    monkeypatch.setattr(artwork, "REMOTE_CACHE", tmp_path / "covers")
    monkeypatch.setattr(artwork, "LOOKUP_ONLINE", True)
    monkeypatch.setattr(artwork, "_LOOKUP_INTERVAL", 0)
    monkeypatch.setattr(artwork, "_lookup_paused_until", 0.0)
    monkeypatch.setattr(artwork, "_lookup_memory", {})
    return fake


def test_a_place_needs_a_real_artist_and_album():
    assert lookup_place("Nina Simone", "Pastel Blues").startswith("lookup:")
    for artist, album_name in [("", "LP"), ("Nina Simone", ""), ("Unknown Artist", "LP"), ("Nina Simone", "Unknown Album"),
                               ("Various Artists", "Hits"), (None, None)]:
        assert lookup_place(artist, album_name) is None


def test_finds_the_album_and_asks_once(apple):
    apple.results = [album("Pastel Blues (Remastered)", "Nina Simone")]  # not this album
    apple.results.append(album("Pastel Blues", "Nina Simone"))
    place = lookup_place("Nina Simone", "Pastel Blues")
    assert lookup_cover(place) == BIG
    assert lookup_cover(place) == BIG
    assert len(apple.asked) == 1
    artwork._lookup_memory.clear()  # a new start: the answer was kept on disk
    assert lookup_cover(place) == BIG and len(apple.asked) == 1


def test_never_a_wrong_cover(apple):
    apple.results = [album("Pastel Blues", "Someone Else"), album("Greatest Hits", "Nina Simone"),
                     album("Pastel Blues (Live)", "Nina Simone")]
    place = lookup_place("Nina Simone", "Pastel Blues")
    assert lookup_cover(place) is None
    assert lookup_cover(place) is None and len(apple.asked) == 1  # "none" is kept too


def test_artist_credits_match_like_elsewhere(apple):
    apple.results = [album("Under Pressure", "Queen & David Bowie")]
    assert lookup_cover(lookup_place("Queen and David Bowie", "Under Pressure")) == BIG


@pytest.mark.parametrize("error", [urllib.error.HTTPError("u", 429, "Too Many", {}, None), OSError("offline")])
def test_a_failed_search_is_tried_again_later(apple, error):
    apple.fail = error
    place = lookup_place("Nina Simone", "Pastel Blues")
    assert lookup_cover(place) is None
    apple.fail, apple.results = None, [album("Pastel Blues", "Nina Simone")]
    artwork._lookup_paused_until = 0.0
    assert lookup_cover(place) == BIG


def test_too_many_requests_pauses_lookups(apple):
    apple.fail = urllib.error.HTTPError("u", 429, "Too Many", {}, None)
    lookup_cover(lookup_place("A", "One"))
    lookup_cover(lookup_place("B", "Two"))
    assert len(apple.asked) == 1


def test_off_means_nothing_is_sent(apple, monkeypatch):
    monkeypatch.setattr(artwork, "LOOKUP_ONLINE", False)
    assert lookup_cover(lookup_place("Nina Simone", "Pastel Blues")) is None
    assert apple.asked == []


def test_a_file_out_of_reach_gets_the_cover_from_its_album(apple, tmp_path):
    """The case that started it: a Windows library whose files are on a NAS this computer can't see."""
    apple.results = [album("Pastel Blues", "Nina Simone")]
    location = artwork_locations("file://localhost//DXP4800S/Media%20Library/Music/x.m4a",
                                 lookup_place("Nina Simone", "Pastel Blues"))
    thumbs = ThumbnailCache(cache_dir=tmp_path / "thumbs")
    assert thumbs.get(location).startswith("data:image/jpeg;base64,")
    assert load_artwork(location).size == (600, 600)


def test_a_reachable_file_is_never_looked_up(apple, tmp_path):
    song = tmp_path / "song.mp3"
    song.write_bytes(b"")
    cover = tmp_path / "cover.jpg"
    Image.new("RGB", (50, 50)).save(cover)
    location = artwork_locations(song.as_uri(), lookup_place("Nina Simone", "Pastel Blues"))
    assert ThumbnailCache(cache_dir=tmp_path / "thumbs").get(location)
    assert apple.asked == []


def test_entries_end_with_their_album():
    song = Track(persistent_id="1", name="Be My Husband", artist="Nina Simone", album_artist="", album="Pastel Blues",
                 genre=None, year=1965, duration_ms=1000, play_count=3, skip_count=0, date_added=None, location=None)
    entry = Entry(title="Pastel Blues")
    entry.add(TrackActivity(track=song, plays=3, skips=0, is_new=False))
    assert entry.art == lookup_place("Nina Simone", "Pastel Blues")
