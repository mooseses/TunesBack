"""Play sources: Spotify downloads, and Last.fm / ListenBrainz against fake servers."""
import json
import ssl
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tunesback.cards import selftest
from tunesback.library import LibraryStore
from tunesback.sources import http, listenbrainz, spotify
from tunesback.sources.catalog import CATALOG
from tunesback.sources.lastfm import LastFm
from tunesback.sources.listenbrainz import ListenBrainz
from tunesback.sources.plays import SourceError, Stopped, sync_history

from .fakes import Listen, fake_lastfm, fake_listenbrainz


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    def wait(self, seconds):
        if self.stop():
            raise Stopped
    monkeypatch.setattr(http.Client, "_wait", wait)


@pytest.fixture
def store(tmp_path):
    s = LibraryStore(tmp_path / "library.sqlite")
    yield s
    s.close()


# ---------- Spotify ----------

def test_spotify_extended_history_zip(tmp_path):
    entries = [
        {"ts": "2025-03-01T12:03:30Z", "ms_played": 210000, "master_metadata_track_name": "Song A",
         "master_metadata_album_artist_name": "Artist", "master_metadata_album_album_name": "Album", "skipped": False},
        {"ts": "2025-03-01T12:04:00Z", "ms_played": 5000, "master_metadata_track_name": "Song B",
         "master_metadata_album_artist_name": "Artist", "master_metadata_album_album_name": "Album", "skipped": True},
        {"ts": "2025-03-01T13:00:00Z", "ms_played": 1800000, "master_metadata_track_name": None,
         "episode_name": "A podcast", "episode_show_name": "Show"},
    ]
    archive = tmp_path / "my_spotify_data.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("Spotify Extended Streaming History/Streaming_History_Audio_2025.json", json.dumps(entries))
        z.writestr("Spotify Extended Streaming History/Streaming_History_Video_2025.json", "[]")
        z.writestr("Spotify Extended Streaming History/ReadMeFirst.pdf", "x")
    plays = spotify.read_export(str(archive))
    assert [(p.name, p.skipped, p.ms_played) for p in plays] == [("Song A", False, 210000), ("Song B", True, 5000)]
    assert plays[0].played_at == 1740830610 - 210  # the start: end time minus the time played


def test_spotify_account_data_folder(tmp_path):
    folder = tmp_path / "MyData"
    folder.mkdir()
    (folder / "StreamingHistory_music_0.json").write_text(json.dumps([
        {"endTime": "2024-12-31 23:59", "artistName": "Artist", "trackName": "Song", "msPlayed": 200000}]))
    (folder / "StreamingHistory_podcast_0.json").write_text(json.dumps([
        {"endTime": "2024-12-31 22:00", "podcastName": "Pod", "episodeName": "Ep", "msPlayed": 9}]))
    [play] = spotify.read_export(str(folder))
    assert (play.name, play.album, play.ms_played) == ("Song", "", 200000)

    with pytest.raises(SourceError, match="no music listens"):
        spotify.read_export(str(tmp_path / "MyData" / "StreamingHistory_podcast_0.json"))
    (tmp_path / "empty").mkdir()
    with pytest.raises(SourceError, match="no Spotify listening history"):
        spotify.read_export(str(tmp_path / "empty"))


# ---------- Last.fm ----------

def test_lastfm_full_sync_then_catch_up(store):
    times = [1_700_000_000 + i * 600 for i in range(450)]
    service = fake_lastfm(times)
    try:
        source = store.add_source("lastfm", "account", "rj", "online")
        api = LastFm("rj", "KEY", base_url=service.url)
        assert api.check()["plays"] == 450
        assert sync_history(store, source["id"], api.newer, api.older) == 450
        assert store.source(source["id"])["options"]["sync"] == {"oldest": times[0], "newest": times[-1], "complete": True}
        assert store.sources()[0]["play_count"] == 450

        times.extend([times[-1] + 600, times[-1] + 1200])
        assert sync_history(store, source["id"], api.newer, api.older) == 2
        assert sync_history(store, source["id"], api.newer, api.older) == 0
        row = store.plays([source["id"]])[-1]
        assert row["art_url"] == f"http://x/{times[-1]}.jpg" and row["artist"] == "Artist " + str(times[-1] % 3)
    finally:
        service.close()


def test_lastfm_interrupted_import_resumes(store):
    times = [1_700_000_000 + i * 600 for i in range(450)]
    service = fake_lastfm(times)
    try:
        source = store.add_source("lastfm", "account", "rj", "online")
        api = LastFm("rj", "KEY", base_url=service.url)
        batches = {"n": 0}

        def stop():
            return batches["n"] >= 1

        def progress(text):
            batches["n"] += 1

        with pytest.raises(Stopped):
            sync_history(store, source["id"], api.newer, api.older, progress, stop)
        assert store.sources()[0]["play_count"] == 200
        assert sync_history(store, source["id"], api.newer, api.older) == 250
        assert store.sources()[0]["play_count"] == 450
    finally:
        service.close()


def test_lastfm_errors_and_retries(store):
    service = fake_lastfm([1_700_000_000], fail_once=True)
    try:
        assert LastFm("rj", "KEY", base_url=service.url).check()["plays"] == 1  # retried after the 500
        with pytest.raises(SourceError, match="no Last.fm user"):
            LastFm("nobody", "KEY", base_url=service.url).check()
        with pytest.raises(SourceError, match="private"):
            LastFm("private", "KEY", base_url=service.url).check()
        with pytest.raises(SourceError, match="API key"):
            LastFm("rj", "WRONG", base_url=service.url).check()
    finally:
        service.close()
    with pytest.raises(SourceError, match="Couldn't reach Last.fm"):
        LastFm("rj", "KEY", base_url=service.url).check()  # the server is gone


def test_an_answer_cut_off_half_way_is_asked_for_again():
    """A connection that drops in the middle of an answer is a hiccup, not the end of the sync."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            asked.append(self.path)
            body = b'{"plays": 1}'
            self.send_response(503 if len(asked) == 2 else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:5] if len(asked) < 3 else body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = http.Client(f"http://127.0.0.1:{server.server_port}", "Test", min_interval=0)
        assert client.get("/x") == (200, {"plays": 1}) and len(asked) == 3
    finally:
        server.shutdown()
        server.server_close()


# ---------- ListenBrainz ----------

def test_listenbrainz_page_with_an_unreadable_listen_ending_mid_second(store, monkeypatch):
    monkeypatch.setattr(listenbrainz, "PAGE_SIZE", 4)
    t = 1_600_000_000
    listens = [Listen(t + s, name, "Artist", "Album", 200_000)
               for s, name in [(0, "A"), (1, ""), (2, "B"), (3, "C"), (3, "D")]]
    service = fake_listenbrainz(listens)
    try:
        api = ListenBrainz("rob", base_url=service.url)
        for walk in (api.newer(t - 1), api.older(None)):
            assert {p.name for batch in walk for p in batch} == {"A", "B", "C", "D"}
    finally:
        service.close()


def test_listenbrainz_sync(store):
    times = [1_600_000_000 + i * 300 for i in range(2500)]
    service = fake_listenbrainz(times)
    try:
        source = store.add_source("listenbrainz", "account", "rob", "online")
        api = ListenBrainz("rob", base_url=service.url)
        assert api.check()["plays"] == 2500
        assert sync_history(store, source["id"], api.newer, api.older) == 2500
        times.extend(times[-1] + 300 * i for i in range(1, 1500))
        assert sync_history(store, source["id"], api.newer, api.older) == 1499
        rows = store.plays([source["id"]])
        assert len(rows) == 3999 and rows[0]["duration_ms"] == 200000
        assert rows[0]["art_url"] == "https://coverartarchive.org/release/rel/42-250.jpg"
        with pytest.raises(SourceError, match="no ListenBrainz user"):
            ListenBrainz("nope", base_url=service.url).check()
    finally:
        service.close()


def test_secure_connections_work_wherever_the_system_keeps_its_certificates(monkeypatch, tmp_path):
    """The Linux and macOS downloads bring an OpenSSL that looks where the build machine keeps them.
    On other systems that finds none, and every request fails."""
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "none.pem"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    assert http.ssl_context().cert_store_stats()["x509_ca"] > 50


def test_the_self_test_notices_missing_certificates(monkeypatch, tmp_path):
    """CI runs it in the packaged app, on systems other than the one it was built on."""
    assert selftest.run(str(tmp_path / "cards.jpg")) == 0
    monkeypatch.setattr(http, "ssl_context", lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    assert selftest.run(str(tmp_path / "cards.jpg")) == 1


def test_the_apps_you_can_connect_come_first():
    available = [app["available"] for app in CATALOG]
    assert available == sorted(available, reverse=True) and True in available and False in available
