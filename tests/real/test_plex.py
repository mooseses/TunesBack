"""TunesBack reading from the official Plex Media Server (see tests/real/plex.py), and asking the
real plex.tv for a code to sign in with. Approving one takes a person, so the server is given to
TunesBack the way plex.tv would have."""
import subprocess
import time
import urllib.request

import pytest

from tests.real import asked_for
from tunesback.library import LibraryStore
from tunesback.sources import plex
from tunesback.sources.plays import sync_history

if asked_for("plex"):
    from tests.real.plex import Server
    from tests.real.songs import Tone, write_tones

wants_server = pytest.mark.skipif(not asked_for("plex"), reason="asked for with TUNESBACK_REAL=plex")


@pytest.mark.skipif(not asked_for("plex.tv"), reason="asked for with TUNESBACK_REAL=plex.tv")
def test_plex_tv_hands_out_a_code_and_waits_for_the_person():
    account = plex.Account("tunesback-tests")
    code, page = account.new_code()
    assert page.startswith("https://app.plex.tv/auth#?")
    assert account.token(code) is None


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    media = tmp_path_factory.mktemp("media")
    write_tones(media / "music", [
        Tone("In Full", number=1, seconds=20), Tone("Half", number=2, seconds=60), Tone("Skipped", number=3, seconds=60),
        Tone("Only Counted", number=4, seconds=60), Tone("Renamed", number=5, seconds=60), Tone("Gone", number=6, seconds=60),
        Tone("Duet", "A feat. B", "Compilation", 1, 60, "Pop", 2001, "Various Artists")])
    (media / "films").mkdir()
    for picture, file in [("testsrc=duration=60:size=320x180:rate=5", media / "films" / "Test Film (2001).mp4"),
                          ("color=red:size=700x700", media / "music" / "Test Artist" / "First Album" / "cover.jpg")]:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", picture,
                        *(["-frames:v", "1"] if file.suffix == ".jpg" else []), str(file)], check=True)
    server = Server()
    server.start(media)
    yield server
    server.stop()


@pytest.fixture(scope="module")
def played(server, tmp_path_factory):
    """An evening of music, and a film. Returns the listens there should be: title -> when it started."""
    music, films = server.add_library("Music", "music"), server.add_library("Films", "films", films=True)
    songs = server.wait_for(music, 7)
    started = {}
    started["In Full"], _ = server.play(songs["In Full"], steps=5, pause=5)  # as long as it takes
    for title in ("Half", "Duet", "Renamed", "Gone"):
        _, until = server.play(songs[title], until=0.55, pause=1)  # its middle is right at the end
        started[title] = until - 1 - 30
    server.play(songs["Skipped"], until=0.1, steps=2)
    server.play(next(iter(server.wait_for(films, 1, films=True).values())))
    history = server.get("/status/sessions/history/all")["MediaContainer"]["Metadata"]
    assert sorted(e["type"] for e in history) == ["movie", *["track"] * 5]
    server.mark_played(songs["Only Counted"])
    server.mark_played(songs["Only Counted"])
    server.mark_played(songs["Half"])
    server.rename(music, songs["Renamed"], "Renamed Since")
    for _ in range(30):
        if "Renamed Since" in server.items(music):
            break
        time.sleep(1)
    return started


def connection(server):
    identity = server.get("/identity")["MediaContainer"]["machineIdentifier"]
    device = {"clientIdentifier": identity, "name": "Test server", "accessToken": "not-needed-here", "connections": [
        {"address": "127.0.0.1", "port": int(server.url.rsplit(":", 1)[1]), "uri": "", "local": True}]}
    return plex.connect(plex.Server.from_plex(device), "tunesback-tests", "not-needed-here")


@pytest.fixture
def synced(server, played, tmp_path):
    store = LibraryStore(tmp_path / "library.sqlite")
    source = store.add_source("plex", "account", "server", "online")["id"]
    service = plex.Plex(connection(server))
    new = sync_history(store, source, service.newer, service.older)
    yield store, source, service, new
    store.close()


@wants_server
def test_every_listen_with_the_time_it_started(synced, played):
    store, source, _, new = synced
    rows = {r["name"]: r["played_at"] for r in store.plays([source])}
    expected = {("Renamed Since" if title == "Renamed" else title): at for title, at in played.items()}
    assert rows.keys() == expected.keys() and new == len(expected)
    assert {title: at for title, at in rows.items() if abs(at - expected[title]) > 3} == {}, expected


@wants_server
def test_what_the_library_knows(synced):
    store, source, _, _ = synced
    rows = {r["name"]: r for r in store.plays([source])}
    song, duet = rows["In Full"], rows["Duet"]
    assert (song["artist"], song["album"], song["genre"], song["year"]) == ("Test Artist", "First Album", "Rock", 2010)
    assert abs(song["duration_ms"] - 20_000) < 200
    assert (duet["artist"], duet["album_artist"], duet["album"]) == ("A feat. B", "Various Artists", "Compilation")


@wants_server
def test_covers(server, synced):
    rows = {r["name"]: r for r in synced[0].plays([synced[1]])}
    url, headers = plex.cover_request(connection(server), rows["Half"]["art_url"])
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
        assert r.headers.get_content_type() == "image/jpeg" and len(r.read()) > 500


@wants_server
def test_plays_plex_only_counted(synced):
    assert synced[2].undated == 3


@wants_server
def test_reading_changes_nothing_on_the_server(server, synced):
    counts = lambda: {t["title"]: (t.get("viewCount"), t.get("lastViewedAt")) for t in server.items("1").values()}
    before = counts()
    store, source, _, _ = synced
    service = plex.Plex(connection(server))
    assert sync_history(store, source, service.newer, service.older) == 0
    assert counts() == before


@wants_server
def test_small_pages(server, synced, monkeypatch):
    monkeypatch.setattr(plex, "PAGE_SIZE", 2)
    store, source, _, new = synced
    before = {tuple(r) for r in store.plays([source])}
    service = plex.Plex(connection(server))
    assert sync_history(store, source, service.newer, service.older) == 0
    assert {tuple(r) for r in store.plays([source])} == before and service.undated == 3


@wants_server
def test_a_deleted_song_keeps_its_listen(server, synced):
    """Near the end, as the song is gone after it. Plex no longer says how long it was, so the listen
    moves to the middle of the song; what TunesBack knew about it stays."""
    store, source, _, _ = synced
    known = lambda: {r["name"]: (r["artist"], r["album"], r["duration_ms"], r["genre"]) for r in store.plays([source])}
    before = known()
    gone = next(server.media.glob("music/**/*Gone*"))
    gone.unlink()
    server.forget_deleted("1", 6)
    service = plex.Plex(connection(server))
    assert sync_history(store, source, service.newer, service.older) == 0
    assert len(store.plays([source])) == 5 and known() == before


@wants_server
def test_a_library_made_again(server, played, tmp_path):
    """The very last, for the same reason. The history stays, but doesn't say anymore which song it was."""
    server.remove_library("1")
    server.wait_for(server.add_library("Music again", "music"), 6)
    history = server.get("/status/sessions/history/all")["MediaContainer"]["Metadata"]
    assert [e["title"] for e in history if e["type"] == "track" and e.get("ratingKey")] == []
    store = LibraryStore(tmp_path / "library.sqlite")
    source = store.add_source("plex", "account", "server", "online")["id"]
    service = plex.Plex(connection(server))
    assert sync_history(store, source, service.newer, service.older) == 5
    rows = {r["name"]: r for r in store.plays([source])}
    assert rows.keys() == played.keys()
    found = rows.keys() - {"Gone"}
    assert {title: rows[title]["played_at"] - played[title] for title in found
            if abs(rows[title]["played_at"] - played[title]) > 3} == {}
    assert (rows["Half"]["genre"], rows["Half"]["year"]) == ("Rock", 2010)
    assert rows["Duet"]["artist"] == "A feat. B"
    url, headers = plex.cover_request(connection(server), rows["Half"]["art_url"])
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
        assert r.headers.get_content_type() == "image/jpeg"
    assert service.undated <= 3  # the ones it only counted, if it still knows them
    store.close()
