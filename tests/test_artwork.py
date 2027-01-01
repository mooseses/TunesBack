import http.client
import urllib.parse
from datetime import datetime

from PIL import Image

from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.art import artwork, locations
from tunesback.art.artwork import ThumbnailCache, load_artwork
from tunesback.art.locations import parse_file_uri, resolve_location

from .conftest import track


def test_parse_keeps_hash_and_question_mark():
    parsed = parse_file_uri("file:///Music/Song%20%231%3F.mp3")
    assert parsed.host is None and parsed.path == "/Music/Song #1?.mp3"


def test_parse_network_locations():
    assert parse_file_uri("file://nas/share/a.mp3") == locations.FileUri("nas", "/share/a.mp3")
    # iTunes for Windows writes UNC paths like this
    assert parse_file_uri("file://localhost//nas/share/a.mp3") == locations.FileUri("nas", "/share/a.mp3")
    assert parse_file_uri("file://localhost/C:/Music/a.mp3") == locations.FileUri(None, "/C:/Music/a.mp3")


def test_parse_rejects_other_schemes():
    assert parse_file_uri("http://example.com/a.mp3") is None
    assert parse_file_uri("") is None


def test_windows_paths(monkeypatch):
    monkeypatch.setattr(locations, "SYSTEM", "Windows")
    assert locations._local_path(parse_file_uri("file://localhost/C:/My%20Music/a.mp3")) == "C:\\My Music\\a.mp3"
    monkeypatch.setattr(locations, "_windows_drives", lambda: ["T:"])
    assert list(locations._windows_candidates(parse_file_uri("file://nas/share/x/a.mp3"))) == [
        "T:\\share\\x\\a.mp3", "T:\\x\\a.mp3", "\\\\nas\\share\\x\\a.mp3"]


def test_resolve_local_file_with_special_characters(tmp_path):
    song = tmp_path / "Album #1" / "Song?.mp3"
    song.parent.mkdir()
    song.write_bytes(b"")
    uri = "file://" + urllib.parse.quote(str(song))
    assert resolve_location(uri) == str(song)
    assert resolve_location(uri.replace("Song", "Missing")) is None


def test_folder_cover_is_used_when_tags_are_unreadable(tmp_path):
    song = tmp_path / "track.m4a"
    song.write_bytes(b"not really audio")
    Image.new("RGB", (300, 300), "red").save(tmp_path / "Cover.jpg")
    uri = "file://" + urllib.parse.quote(str(song))
    image = load_artwork(uri)
    assert image is not None and image.size == (300, 300)
    thumb = ThumbnailCache(size=64).get(uri)
    assert thumb.startswith("data:image/jpeg;base64,")


def test_missing_artwork_is_none(tmp_path):
    song = tmp_path / "track.mp3"
    song.write_bytes(b"")
    assert load_artwork("file://" + str(song)) is None
    assert load_artwork(None) is None


def test_thumbnail_disk_cache(tmp_path):
    song = tmp_path / "music" / "track.m4a"
    song.parent.mkdir()
    song.write_bytes(b"")
    Image.new("RGB", (1200, 1200), "blue").save(song.parent / "cover.jpg")
    uri = "file://" + urllib.parse.quote(str(song))

    first = ThumbnailCache(size=64, cache_dir=tmp_path / "thumbs").get_many([uri, "file:///missing.mp3"])
    assert first[uri].startswith("data:image/jpeg") and first["file:///missing.mp3"] is None
    assert len(list((tmp_path / "thumbs").glob("*.jpg"))) == 1

    (song.parent / "cover.jpg").unlink()  # a fresh cache must now read the stored thumbnail
    assert ThumbnailCache(size=64, cache_dir=tmp_path / "thumbs").get(uri) == first[uri]


def test_songs_out_of_reach_send_nothing_anywhere(library, tmp_path, monkeypatch):
    """Covers come from your files, or with the listens of an account you connected. A library on a
    drive that isn't connected just has none: its artists and albums are never looked up online."""
    asked = []

    def urlopen(request, *args, **kwargs):
        asked.append(request.full_url)
        raise OSError("offline")

    monkeypatch.setattr(artwork.urllib.request, "urlopen", urlopen)
    path = library("lib.xml", [track(1, "Sinnerman", "Nina Simone", "Pastel Blues", plays=3,
                                     Location="file://localhost//HomeNAS/My%20Music/Music/x.m4a")], datetime(2025, 1, 1))
    api = Api(Settings(tmp_path / "s.json"), thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")
    api.call("add_library", {"path": str(path)})
    report = api.call("analyze", {"end": api.store.readings()[0]["id"]})["report"]
    places = [entry["art"] for entry in (*report["songs"], *report["albums"], *report["artists"])]
    assert all(api.call("artwork", {"locations": places})["art"][place] is None for place in places)
    [api.card_image(c["type"], c["layout"], c["theme"], "story", "thumb") for c in api.call("cards", {})["cards"]]
    assert asked == []
    api.store.close()


def test_one_cover_cut_off_doesnt_cost_the_others(tmp_path, monkeypatch):
    def urlopen(*args, **kwargs):
        raise http.client.IncompleteRead(b"...", 100)

    monkeypatch.setattr(artwork.urllib.request, "urlopen", urlopen)
    (tmp_path / "song.mp3").write_bytes(b"")
    Image.new("RGB", (50, 50)).save(tmp_path / "cover.jpg")
    song, scrobble = (tmp_path / "song.mp3").as_uri(), "https://lastfm.freetls.fastly.net/i/u/300x300/x.jpg"
    art = ThumbnailCache().get_many([scrobble, song])
    assert art[song] and art[scrobble] is None
