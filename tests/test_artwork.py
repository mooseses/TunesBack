import base64
import http.client
import struct
import urllib.parse
from datetime import datetime
from io import BytesIO

import mutagen
import pytest
from mutagen.flac import Picture
from mutagen.ogg import OggPage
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
    assert next(locations._windows_candidates(parse_file_uri("file://nas/share/x/a.mp3"))) == "\\\\nas\\share\\x\\a.mp3"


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


NO_TAGS = struct.pack("<2I", 0, 0)  # a Vorbis comment without a vendor or any fields
OGG_HEADERS = {
    "ogg": (b"\x01vorbis" + struct.pack("<IBI3iBB", 0, 2, 44100, 0, 128000, 0, 0xB8, 1),
            b"\x03vorbis" + NO_TAGS + b"\x01"),
    "opus": (b"OpusHead" + struct.pack("<BBHIhB", 1, 2, 312, 48000, 0, 0), b"OpusTags" + NO_TAGS),
}


def write_ogg(path, *pictures):
    """A tiny Ogg Vorbis or Opus file that mutagen can read: its headers, with these cover values in its tags."""
    pages = []
    for i, packet in enumerate(OGG_HEADERS[path.suffix[1:]]):
        page = OggPage()
        page.packets, page.sequence, page.first, page.last = [packet], i, i == 0, i == 1
        pages.append(page.write())
    path.write_bytes(b"".join(pages))
    audio = mutagen.File(path)
    audio["metadata_block_picture"] = list(pictures)
    audio.save()


def picture_block(image: bytes) -> bytes:
    picture = Picture()
    picture.type, picture.mime, picture.data = 3, "image/png", image
    return picture.write()


def png(color) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (300, 300), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize("extension", ["ogg", "opus"])
def test_cover_embedded_in_ogg_files(tmp_path, extension):
    song, cover = tmp_path / f"track.{extension}", png("red")
    write_ogg(song, base64.b64encode(picture_block(cover)).decode())
    Image.new("RGB", (50, 50), "blue").save(tmp_path / "cover.jpg")
    assert artwork._embedded_art(str(song)) == cover
    assert load_artwork(song.as_uri()).size == (300, 300)  # before the folder's image, as for other formats


@pytest.mark.parametrize("damaged", [
    "",
    "abcde",  # not a whole number of base64 groups
    "été",
    base64.b64encode(b"not a picture block").decode(),
    base64.b64encode(picture_block(png("red"))[:-20]).decode(),  # cut off
])
def test_damaged_cover_in_an_ogg_file_is_no_cover(tmp_path, damaged):
    song, cover = tmp_path / "track.ogg", png("red")
    write_ogg(song, damaged)
    assert artwork._embedded_art(str(song)) is None
    Image.new("RGB", (50, 50), "blue").save(tmp_path / "cover.jpg")
    assert load_artwork(song.as_uri()).size == (50, 50)

    write_ogg(song, damaged, base64.b64encode(picture_block(cover)).decode())
    assert artwork._embedded_art(str(song)) == cover  # the next one is still good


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
