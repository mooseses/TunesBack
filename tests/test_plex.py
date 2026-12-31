"""Plex: signing in, finding the server and reading its history, against a fake one
(tests/fake_plex.py). tests/real/test_plex.py reads from the official server."""
import os

import pytest

from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.art import artwork
from tunesback.library import LibraryStore
from tunesback.sources import http, plex
from tunesback.sources.plays import SourceError, sync_history

from .fake_plex import ACCOUNT_TOKEN, SERVER_ID, SERVER_TOKEN, FakePlex
from .fakes import Listen

NOW = 1_760_000_000
AIRBAG = ("Airbag", "Radiohead", "OK Computer")
JOGA = ("Jóga", "Björk", "Homogenic")


def listen(ts, song=AIRBAG, duration_ms=200_000):
    return Listen(ts, *song, duration_ms)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(http.Client, "_wait", lambda self, seconds: None)


@pytest.fixture
def server(monkeypatch):
    fake = FakePlex([listen(NOW - i * 3600, (AIRBAG, JOGA)[i % 2]) for i in range(10)])
    monkeypatch.setattr(plex, "PLEX_TV", fake.tv.url)
    yield fake
    assert fake.server.writes == [] and fake.tv.writes == []
    fake.close()


@pytest.fixture
def store(tmp_path):
    s = LibraryStore(tmp_path / "library.sqlite")
    yield s
    s.close()


def signed_in(client="this-copy"):
    """Everything a connected Plex source keeps, after signing in and picking the first server."""
    account = plex.Account(client)
    code, _ = account.new_code()
    token = account.token(code)
    return plex.connect(plex.Account(client, token).servers()[0], client, token)


def sync(store, connection=None):
    connection = connection or signed_in()
    source = store.add_source("plex", "account", connection["id"], "online")
    service = plex.Plex(connection)
    return sync_history(store, source["id"], service.newer, service.older), service, source["id"]


def stored(store, source_id):
    return [(r["played_at"], r["name"], r["artist"], r["album"]) for r in store.plays([source_id])]


# ---------- signing in ----------

def test_signing_in_happens_on_plexs_own_page(server):
    server.approved = False
    account = plex.Account("this-copy")
    code, page = account.new_code()
    assert page.startswith("https://app.plex.tv/auth#?")
    assert "clientID=this-copy" in page and "code=longcode" in page and "context%5Bdevice%5D%5Bproduct%5D=TunesBack" in page
    assert account.token(code) is None  # not approved yet
    server.approved = True
    assert account.token(code) == ACCOUNT_TOKEN


def test_a_sign_in_code_that_ran_out(server):
    account = plex.Account("this-copy")
    code, _ = account.new_code()
    server.expired = True
    with pytest.raises(SourceError, match="took too long"):
        account.token(code)


def test_plex_tv_is_unreachable(monkeypatch):
    monkeypatch.setattr(plex, "PLEX_TV", "http://127.0.0.1:9/")
    with pytest.raises(SourceError, match="Couldn't reach plex.tv"):
        plex.Account("this-copy").new_code()


def test_only_the_persons_own_servers_are_offered(server):
    server.devices = [server.device(name="A friend's", clientIdentifier="theirs", owned=False),
                      server.device(name="Phone", clientIdentifier="phone", provides="client,player"),
                      server.device(), server.device(name="Cabin", clientIdentifier="cabin", presence=False)]
    servers = plex.Account("this-copy", ACCOUNT_TOKEN).servers()
    assert [(s.id, s.name, s.online) for s in servers] == [(SERVER_ID, "Attic", True), ("cabin", "Cabin", False)]


def test_a_sign_in_that_was_revoked(server):
    with pytest.raises(SourceError, match="sign in again"):
        plex.Account("this-copy", "revoked").servers()


# ---------- finding the server ----------

def addresses(*connections, **device):
    return plex.Server.from_plex({"clientIdentifier": "x", "name": "x", "accessToken": "x", "connections": [
        {"protocol": "https", "address": a, "port": 32400, "uri": f"https://{a.replace('.', '-')}.hash.plex.direct:32400",
         "local": local, "relay": relay} for a, local, relay in connections], **device}).addresses


def test_addresses_nearest_first():
    assert addresses(("203.0.113.9", False, True), ("198.51.100.7", False, False), ("192.168.1.5", True, False)) == [
        "https://192-168-1-5.hash.plex.direct:32400",
        "http://192.168.1.5:32400",  # for routers that refuse names pointing home; only ever inside the home
        "https://198-51-100-7.hash.plex.direct:32400",
        "https://203-0-113-9.hash.plex.direct:32400"]


def test_the_sign_in_never_crosses_the_internet_in_the_clear():
    # "local" is only Plex's word: a server with a public address calls that one local too.
    assert addresses(("198.51.100.7", True, False)) == ["https://198-51-100-7.hash.plex.direct:32400"]
    assert addresses(("192.168.1.5", True, False), httpsRequired=True) == ["https://192-168-1-5.hash.plex.direct:32400"]


def test_the_address_that_works_is_used_and_kept(server):
    device = server.device()
    dead = {**device["connections"][0], "port": 9, "uri": "http://127.0.0.1:9"}
    server.devices = [{**device, "connections": [dead, *device["connections"]]}]
    connection = signed_in()
    assert connection["address"] + "/" == server.server.url
    assert connection["name"] == "Attic" and connection["id"] == SERVER_ID


def test_another_server_at_the_address_never_sees_the_sign_in(server):
    """The address can belong to someone else by now (a home network with the same numbers)."""
    server.devices = [server.device(clientIdentifier="the-real-one")]
    with pytest.raises(SourceError, match="couldn't reach “Attic”"):
        signed_in()
    assert {path for path, _ in server.server.requests} == {"/identity"}


def test_a_server_that_moved_is_found_again(server, store):
    connection = {**signed_in(), "address": "http://127.0.0.1:9", "addresses": ["http://127.0.0.1:9"]}
    kept = []
    service = plex.Plex(connection, remember=kept.append)
    assert sum(len(batch) for batch in service.older(None)) == 10
    assert kept[-1]["address"] + "/" == server.server.url


def test_a_server_that_is_off(server):
    connection = signed_in()
    server.server.close()
    with pytest.raises(SourceError, match="Couldn't reach your Plex server “Attic”"):
        list(plex.Plex(connection).older(None))
    server.server = type(server.server)(server._server)  # for the fixture to close


def test_secrets_stay_out_of_addresses_and_logs(server, store, caplog):
    caplog.set_level("DEBUG")
    http.SIMULATE["log_http"] = True
    try:
        sync(store)
    finally:
        http.SIMULATE["log_http"] = False
    asked = repr(server.server.requests) + repr(server.tv.requests) + caplog.text
    assert "history" in asked
    for secret in (SERVER_TOKEN, ACCOUNT_TOKEN):
        assert secret not in asked


# ---------- reading ----------

def test_listens_have_the_time_they_started(server, store):
    new, _, source = sync(store)
    assert new == 10
    assert stored(store, source) == [(NOW - i * 3600, *(AIRBAG, JOGA)[i % 2]) for i in reversed(range(10))]


def test_only_the_owners_music(server, store):
    server.others = [listen(NOW - 60, JOGA)]
    server.videos = [NOW - 30, NOW - 40]
    new, _, source = sync(store)
    assert new == 10


def test_a_page_with_no_music_at_all(server, store, monkeypatch):
    monkeypatch.setattr(plex, "PAGE_SIZE", 3)
    server.videos = [NOW - 1800 - i for i in range(9)]  # three pages of films in a row
    new, _, source = sync(store)
    assert new == 10


def test_what_the_library_knows_about_a_song(server, store):
    server.compilations = {"Homogenic"}
    server.genres = {"Homogenic": "Electronic"}
    _, _, source = sync(store)
    row = next(r for r in store.plays([source]) if r["name"] == "Jóga")
    assert (row["artist"], row["album_artist"], row["genre"], row["year"], row["duration_ms"]) == (
        "Björk", "Various Artists", "Electronic", 1997, 200_000)
    assert row["art_url"].startswith(f"plex://{SERVER_ID}/library/metadata/") and SERVER_TOKEN not in row["art_url"]


def test_songs_deleted_from_the_library_keep_their_listens(server, store):
    server.deleted = {JOGA}
    new, _, source = sync(store)
    assert new == 10
    assert sum(name == "Jóga" for _, name, *_ in stored(store, source)) == 5


def test_a_song_marked_as_unplayed_keeps_its_listens(server, store):
    server.counted = {JOGA: -5}  # the library says it was never played; the history remembers
    new, service, source = sync(store)
    assert new == 10
    assert next(r["duration_ms"] for r in store.plays([source]) if r["name"] == "Jóga") == 200_000
    assert service.undated == 0


def test_plays_plex_only_counted_are_reported(server, store):
    server.counted = {AIRBAG: 7, JOGA: 2}
    _, service, source = sync(store)
    assert service.undated == 9
    assert len(stored(store, source)) == 10


def known(store, source_id):
    """What TunesBack knows about each song: {title: (length, genre, whether there's a cover)}."""
    return {r["name"]: (r["duration_ms"], r["genre"], bool(r["art_url"])) for r in store.plays([source_id])}


def test_a_library_that_was_made_again(server, store):
    """Removed from Plex and added anew: the history stays, but no longer says which song it was."""
    server.genres = {"OK Computer": "Rock", "Homogenic": "Electronic"}
    server.library_since = NOW - 4 * 3600
    server.counted = {AIRBAG: 7}
    new, service, source = sync(store)
    assert new == 10
    assert known(store, source) == {"Airbag": (200_000, "Rock", True), "Jóga": (200_000, "Electronic", True)}
    assert [at for at, *_ in stored(store, source)] == sorted(NOW - i * 3600 for i in range(10))
    assert service.undated == 7


def test_a_library_made_again_that_forgot_its_counts(server, store):
    server.genres = {"Homogenic": "Electronic"}
    server.library_since = NOW + 3600
    server.counted = {JOGA: -5}
    _, service, source = sync(store)
    assert known(store, source)["Jóga"] == (200_000, "Electronic", True)
    assert service.undated == 0


def test_listens_stored_without_their_song_get_it_later(server, store):
    server.deleted = {AIRBAG, JOGA}
    connection = signed_in()
    _, _, source = sync(store, connection)
    assert known(store, source) == {"Airbag": (None, None, False), "Jóga": (None, None, False)}
    server.deleted, server.library_since = set(), NOW + 3600
    assert sync(store, connection)[0] == 0
    assert known(store, source) == {"Airbag": (200_000, None, True), "Jóga": (200_000, None, True)}
    assert len(stored(store, source)) == 10


def test_a_remaster_doesnt_take_the_listens_of_the_original(server, store):
    remaster = (*AIRBAG[:2], "OK Computer OKNOTOK 1997 2017")
    server.others = [listen(NOW, remaster)]  # it's in the library
    server.deleted = {AIRBAG}
    _, _, source = sync(store)
    assert {album for *_, album in stored(store, source)} == {"OK Computer", "Homogenic"}
    assert known(store, source)["Airbag"] == (None, None, False)


def test_nothing_new_the_second_time(server, store):
    connection = signed_in()
    _, _, source = sync(store, connection)
    before = stored(store, source)
    assert sync(store, connection)[0] == 0
    server.listens.append(listen(NOW + 600))
    assert sync(store, connection)[0] == 1
    assert stored(store, source) == [*before, (NOW + 600, *AIRBAG)]


def test_a_song_renamed_in_plex_is_renamed_everywhere(server, store):
    """The history keeps the old title, however long ago the listen was; the library has the new one."""
    server.listens.append(listen(NOW - 400 * 24 * 3600))
    connection = signed_in()
    _, _, source = sync(store, connection)
    server.renamed = {AIRBAG: "Airbag (2017)"}
    assert sync(store, connection)[0] == 0
    assert {name for _, name, *_ in stored(store, source)} == {"Airbag (2017)", "Jóga"}
    assert len(stored(store, source)) == 11


def test_replaced_files_dont_count_their_listens_twice(server, store):
    """Another length moves the time TunesBack works out for the start of each listen."""
    server.listens[:] = [listen(NOW - i * 3600) for i in range(60)]
    connection = signed_in()
    _, _, source = sync(store, connection)
    server.durations = {AIRBAG: 203_000}
    sync(store, connection)
    assert len(stored(store, source)) == 60
    server.deleted = {AIRBAG}  # and with no length at all, it's the middle of the song
    sync(store, connection)
    assert len(stored(store, source)) == 60


def test_history_the_server_lost_is_kept(server, store):
    server.listens[:] = [listen(NOW - i * 24 * 3600) for i in range(100)]
    connection = signed_in()
    _, _, source = sync(store, connection)
    server.listens[:] = server.listens[:50]
    sync(store, connection)
    assert len(stored(store, source)) == 100


def test_a_revoked_server_token(server):
    connection = {**signed_in(), "token": "revoked"}
    with pytest.raises(SourceError, match="sign in again"):
        list(plex.Plex(connection).older(None))


# ---------- what is kept on this computer ----------

@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_only_the_owner_can_read_the_library_file(tmp_path):
    LibraryStore(tmp_path / "library.sqlite").close()
    assert (tmp_path / "library.sqlite").stat().st_mode & 0o077 == 0


def test_removing_the_source_removes_the_sign_in(tmp_path):
    store = LibraryStore(tmp_path / "library.sqlite")
    source = store.add_source("plex", "account", SERVER_ID, "online")
    store.set_options(source["id"], plex={"token": SERVER_TOKEN, "account_token": ACCOUNT_TOKEN})
    store.remove_source(source["id"])
    store.close()
    left = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert SERVER_TOKEN.encode() not in left and ACCOUNT_TOKEN.encode() not in left


# ---------- in the app ----------

@pytest.fixture
def api(server, tmp_path, monkeypatch):
    monkeypatch.setattr(artwork, "PRIVATE_COVER", None)
    monkeypatch.setattr(artwork, "_unreachable", {})
    api = Api(Settings(tmp_path / "settings.json"), thumbnail_dir=tmp_path / "cache" / "thumbnails",
              store_path=tmp_path / "library.sqlite")
    yield api
    api.store.close()


def connected(api):
    api.call("plex_sign_in", {})
    [found] = api.call("plex_servers", {})["servers"]
    return api.call("connect_plex", {"server": found["id"]})


def test_connecting_a_server(server, api):
    server.approved = False
    server.counted = {AIRBAG: 4}
    assert api.call("plex_sign_in", {})["url"].startswith("https://app.plex.tv/auth#?")
    assert api.call("plex_servers", {}) == {"waiting": True}
    server.approved = True
    assert api.call("plex_servers", {}) == {"servers": [{"id": SERVER_ID, "name": "Attic", "online": True}]}
    added = api.call("connect_plex", {"server": SERVER_ID})
    assert added["new"] == 10 and not added["problems"]
    source = added["source"]
    assert (source["kind"], source["mode"], source["name"], source["server"]) == ("plex", "account", "Plex (Attic)", "Attic")
    assert (source["play_count"], source["undated"], source["complete"]) == (10, 4, True)
    assert api.settings["setup_done"]


def test_the_sign_in_page_can_be_opened(api, monkeypatch):
    opened = []
    monkeypatch.setattr("tunesback.app.launch.open_url", opened.append)
    page = api.call("plex_sign_in", {})["url"]
    assert api.call("open_url", {"url": page}) == {"ok": True}
    assert opened == [page]


def test_nothing_the_interface_gets_has_the_sign_in(server, api):
    added = connected(api)
    shown = repr([added, *(api.call(action, {}) for action in ("state", "library", "catalog", "dev_info", "dev_log", "plex_servers"))])
    for secret in (SERVER_TOKEN, ACCOUNT_TOKEN):
        assert secret not in shown


def test_an_account_without_a_server(server, api):
    server.devices = [server.device(owned=False)]
    api.call("plex_sign_in", {})
    assert "has no server of its own" in api.call("plex_servers", {})["error"]


def test_a_server_that_cant_be_reached_adds_nothing(server, api):
    server.devices = [server.device(connections=[])]
    assert "couldn't reach “Attic”" in connected(api)["error"]
    assert api.store.sources() == []


def test_out_of_order(api):
    assert "Sign in" in api.call("plex_servers", {})["error"]
    assert "Sign in" in api.call("connect_plex", {"server": SERVER_ID})["error"]


def test_plex_syncs_with_the_other_accounts(server, api):
    source = connected(api)["source"]
    server.listens.append(listen(NOW + 600))
    server.counted = {JOGA: 1}
    assert api.call("sync_sources", {})["new"] == 1
    [now] = api.call("library", {})["sources"]
    assert (now["id"], now["play_count"], now["undated"]) == (source["id"], 11, 1)


def test_signing_in_again_mends_the_same_source(server, api):
    source = connected(api)["source"]
    connection = api.store.source(source["id"])["options"]["plex"]
    api.store.set_options(source["id"], plex={**connection, "token": "revoked", "account_token": "revoked"})
    assert "sign in again" in api.call("sync_sources", {})["problems"][0]["error"]
    again = connected(api)
    assert again["source"]["id"] == source["id"] and again["new"] == 0 and not again["problems"]
    # Plex lists TunesBack once, however often someone signs in.
    assert api.store.source(source["id"])["options"]["plex"]["client"] == connection["client"]


def test_a_dry_run_stores_nothing(server, api):
    source = connected(api)["source"]
    server.listens.append(listen(NOW + 600))
    report = api.call("dry_run_sync", {"source_id": source["id"]})
    assert (report["outcome"], report["new"], report["plays"]) == ("finished", 1, 11)
    assert api.store.sources()[0]["play_count"] == 10


def test_covers_come_from_the_server_once(server, api):
    source = connected(api)["source"]
    location = api.store.plays([source["id"]])[0]["art_url"]
    assert api.call("artwork", {"locations": [location]})["art"][location].startswith("data:image/jpeg")
    asked = [path for path, _ in server.server.requests].count("/photo/:/transcode")
    artwork.load_artwork(location)
    assert asked == 1 == [path for path, _ in server.server.requests].count("/photo/:/transcode")
    assert SERVER_TOKEN not in repr(server.server.requests)


def test_a_server_that_is_off_isnt_asked_for_every_cover(server, api, monkeypatch):
    source = connected(api)["source"]
    locations = {r["art_url"] for r in api.store.plays([source["id"]])}
    assert len(locations) == 2
    tried = []

    def no_answer(request, **kw):
        tried.append(request.full_url)
        raise TimeoutError("timed out")
    monkeypatch.setattr(artwork.urllib.request, "urlopen", no_answer)
    assert [artwork.load_artwork(place) for place in sorted(locations)] == [None, None]
    assert len(tried) == 1
    monkeypatch.undo()


def test_covers_of_a_server_that_was_removed(server, api):
    source = connected(api)["source"]
    location = api.store.plays([source["id"]])[0]["art_url"]
    api.call("remove_library", {"source_id": source["id"]})
    assert artwork.load_artwork(location) is None
