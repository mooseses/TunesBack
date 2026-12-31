"""TunesBack importing from ListenBrainz's own server (see tests/real/listenbrainz.py)."""
import time

import pytest

from tests.real import asked_for
from tunesback.library import LibraryStore
from tunesback.sources.listenbrainz import ListenBrainz
from tunesback.sources.plays import SourceError, Stopped, sync_history

pytestmark = pytest.mark.skipif(not asked_for("listenbrainz"), reason="asked for with TUNESBACK_REAL=listenbrainz")
if asked_for("listenbrainz"):
    from tests.real.listenbrainz import Server

NOW = int(time.time()) - 3600
USER = "Test User"


def listen(at, name, artist="Test Artist", album="First Album", **info):
    meta = {"track_name": name, "artist_name": artist, "additional_info": info}
    return {"listened_at": at, "track_metadata": {**meta, **({"release_name": album} if album else {})}}


def history() -> list[dict]:
    """2,600 listens over some years: more than two pages of 1,000. Around where the pages end are
    several in the same second, as people get when they import from elsewhere."""
    listens = []
    for n in range(2600):
        at = NOW - n * 7200
        if 995 <= n < 1005 or 1595 <= n < 1605:  # the 1,000th from the newest, and from the oldest
            at = NOW - (n + 5) // 10 * 72000
        listens.append(listen(at, f"Song {n}", duration_ms=180_000 + n))
    listens[1] = listen(NOW - 7200, "Jóga / 夜に駆ける <b>&", "Björk", None, duration=305)
    listens[2] = listen(NOW - 14400, "No length", album=None)
    return listens


@pytest.fixture(scope="module")
def server():
    server = Server()
    print("ListenBrainz", server.version)
    server.start()
    yield server
    server.stop()


@pytest.fixture(scope="module")
def user(server):
    """Someone with a history. Returns (their token, the listens they sent)."""
    token = server.sign_up(USER)
    sent = history()
    server.submit(token, sent)
    server.wait_for(len(sent))
    return token, sent


@pytest.fixture
def account(server, tmp_path):
    store = LibraryStore(tmp_path / "library.sqlite")
    source = store.add_source("listenbrainz", "account", USER, USER)["id"]
    yield store, source
    store.close()


def service(server, name=USER, **options):
    return ListenBrainz(name, base_url=server.api, **options)


def sync(server, store, source, **options):
    lb = service(server)
    return sync_history(store, source, lb.newer, lb.older, **options)


def expected(sent):
    return sorted((x["listened_at"], x["track_metadata"]["track_name"], x["track_metadata"]["artist_name"],
                   x["track_metadata"].get("release_name") or "") for x in sent)


def stored(store, source):
    return sorted((r["played_at"], r["name"], r["artist"], r["album"]) for r in store.plays([source]))


def test_checking_an_account(server, user):
    assert service(server).check() == {"name": USER, "plays": len(user[1]), "registered": None}
    with pytest.raises(SourceError, match="no ListenBrainz user called “nobody here”"):
        service(server, "nobody here").check()


def test_the_whole_history_arrives(server, user, account):
    store, source = account
    assert sync(server, store, source) == len(user[1])
    assert stored(store, source) == expected(user[1])
    lengths = {r["name"]: r["duration_ms"] for r in store.plays([source])}
    assert (lengths["Song 0"], lengths["Jóga / 夜に駆ける <b>&"], lengths["No length"]) == (180_000, 305_000, None)
    assert sync(server, store, source) == 0


def test_an_import_stopped_half_way_carries_on(server, user, account):
    store, source = account
    batches = iter([False, True])
    with pytest.raises(Stopped):
        sync(server, store, source, stop=lambda: next(batches, True))
    assert 0 < len(stored(store, source)) < len(user[1])
    sync(server, store, source)
    assert stored(store, source) == expected(user[1])


def test_walking_forward_misses_nothing(server, user):
    """Later syncs go forward from a time; someone may not have synced for years."""
    first = min(x["listened_at"] for x in user[1])
    plays = [p for batch in service(server).newer(first - 1) for p in batch]
    assert sorted({(p.played_at, p.name) for p in plays}) == [(at, name) for at, name, _, _ in expected(user[1])]


def test_new_listens_and_ones_sent_late(server, user, account):
    """Last, as it adds to the history."""
    store, source = account
    token, sent = user
    sync(server, store, source)
    late = [listen(NOW + 60, "New"), listen(NOW - 3 * 86400 + 5, "Scrobbled on a train")]
    server.submit(token, late)
    server.wait_for(len(sent) + 2)
    assert sync(server, store, source) == 2
    assert stored(store, source) == expected(sent + late)
