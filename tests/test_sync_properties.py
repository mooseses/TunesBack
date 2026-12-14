"""Syncing online accounts, checked against many made-up histories (with Hypothesis).

Each test runs against the fake Last.fm and the fake ListenBrainz (tests/fakes.py), with pages of
five listens so that paging, stopping and resuming are exercised by small histories. The rules:

- A sync stores exactly the account's history, and syncing again changes nothing.
- Stopping a sync anywhere, then syncing again, ends with the same listens as one whole sync.
- Listens added after a sync arrive with the next one.
- A sync that fails part way loses nothing: the next one completes it.

Known gaps are tests marked xfail(strict=True): when one starts passing, pytest says so, and the
mark comes off.
"""
import itertools
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from tunesback.library import LibraryStore
from tunesback.sources import http, lastfm, listenbrainz
from tunesback.sources.lastfm import LastFm
from tunesback.sources.listenbrainz import ListenBrainz
from tunesback.sources.plays import SourceError, Stopped, sync_history

from .fakes import LASTFM_KEY, Listen, delete, edit, fake_lastfm, fake_listenbrainz

SONGS = [("Song A", "Artist 1", "Album X"), ("Song B", "Artist 1", "Album X"), ("Song C", "Artist 2", "Album Y"),
         ("Sóng D", "Artist 2", "Album Y"), ("Song E", "Artist 3", ""), ("Song F", "Artist 3", "Album Z")]
START = 1_600_000_000

# Histories of up to 30 listens, each at a second of its own, over about a day.
histories = st.lists(st.tuples(st.integers(START, START + 100_000), st.integers(0, len(SONGS) - 1)),
                     unique_by=lambda t: t[0], max_size=30).map(
    lambda xs: [Listen(ts, *SONGS[i], 200_000) for ts, i in sorted(xs)])

PROPERTY = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


@pytest.fixture(autouse=True)
def small_pages(monkeypatch):
    monkeypatch.setattr(lastfm, "PAGE_SIZE", 5)
    monkeypatch.setattr(listenbrainz, "PAGE_SIZE", 5)

    def wait(self, seconds):  # no pauses between requests or retries
        if self.stop():
            raise Stopped
    monkeypatch.setattr(http.Client, "_wait", wait)


class Account:
    """A fake account (its listens can be changed between syncs) and a client for it."""

    def __init__(self, kind: str):
        self.kind = kind
        self.listens: list[Listen] = []
        if kind == "lastfm":
            self.service = fake_lastfm(self.listens)
            self.client = LastFm("demo", LASTFM_KEY, base_url=self.service.url)
        else:
            self.service = fake_listenbrainz(self.listens, user="demo")
            self.client = ListenBrainz("demo", base_url=self.service.url)

    def reset(self, listens: list[Listen]) -> None:
        self.listens[:] = listens
        self.service.faults.clear()


@pytest.fixture(params=["lastfm", "listenbrainz"])
def account(request):
    a = Account(request.param)
    yield a
    a.service.close()
    assert a.service.writes == [], "TunesBack tried to write to the service"


def new_store() -> tuple[LibraryStore, int]:
    store = LibraryStore(Path(":memory:"))
    return store, store.add_source("lastfm", "account", "demo", "online")["id"]


def sync(store, source_id, account, stop_after=None) -> int:
    """Sync; with stop_after, Stop is pressed before that many batches have been stored."""
    calls = itertools.count()
    return sync_history(store, source_id, account.client.newer, account.client.older,
                        stop=lambda: stop_after is not None and next(calls) >= stop_after)


def stored(store, source_id) -> list[tuple]:
    return sorted((r["played_at"], r["name"], r["artist"], r["album"]) for r in store.plays([source_id]))


def expected(listens) -> list[tuple]:
    return sorted((l.ts, l.name, l.artist, l.album) for l in listens)


# ---------- the rules ----------

@PROPERTY
@given(history=histories)
def test_a_sync_stores_the_history_and_a_second_changes_nothing(account, history):
    account.reset(history)
    store, sid = new_store()
    assert sync(store, sid, account) == len(history)
    assert stored(store, sid) == expected(history)
    assert sync(store, sid, account) == 0
    assert stored(store, sid) == expected(history)
    assert store.source(sid)["options"]["sync"].get("complete")


@PROPERTY
@given(history=histories, stops=st.lists(st.integers(0, 6), max_size=3))
def test_stopping_anywhere_then_syncing_again_gets_everything(account, history, stops):
    account.reset(history)
    store, sid = new_store()
    new = 0
    for stop_after in stops:
        try:
            new += sync(store, sid, account, stop_after)
        except Stopped:
            new = len(stored(store, sid))
    new = len(stored(store, sid)) + sync(store, sid, account)
    assert stored(store, sid) == expected(history)
    assert new == len(history)


@PROPERTY
@given(history=histories, later=st.lists(st.integers(1, 5_000), unique=True, max_size=12),
       stop_after=st.one_of(st.none(), st.integers(0, 4)))
def test_listens_after_a_sync_come_with_the_next(account, history, later, stop_after):
    account.reset(history)
    store, sid = new_store()
    sync(store, sid, account)
    newest = max((l.ts for l in history), default=START)
    account.listens.extend(Listen(newest + d, *SONGS[d % len(SONGS)], 200_000) for d in sorted(later))
    try:
        sync(store, sid, account, stop_after)  # possibly stopped part way...
    except Stopped:
        pass
    sync(store, sid, account)  # ...and then finished
    assert stored(store, sid) == expected(account.listens)


@pytest.mark.parametrize("failing_request", range(1, 8))
def test_a_sync_that_fails_part_way_loses_nothing(account, failing_request):
    account.reset([Listen(START + i * 60, *SONGS[i % len(SONGS)], 200_000) for i in range(23)])
    store, sid = new_store()
    seen = itertools.count(1)
    # From that request on the service is down: more failures than the client retries.
    account.service.fail(503, times=20, when=lambda path, query: next(seen) >= failing_request)
    try:
        sync(store, sid, account)
    except SourceError:
        pass
    account.service.faults.clear()
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


def test_an_account_empty_at_first_then_stopped_during_its_first_import_gets_everything(account):
    """Found by test_listens_after_a_sync_come_with_the_next: the empty first sync marked the history
    complete, so a stop during the real first import lost everything older than where it stopped."""
    store, sid = new_store()
    sync(store, sid, account)  # nothing there yet
    account.listens.extend(Listen(START + i, *SONGS[i % len(SONGS)], 200_000) for i in range(1, 7))
    with pytest.raises(Stopped):
        sync(store, sid, account, stop_after=1)
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


# ---------- known gaps ----------

def synced(account, count=12) -> tuple[LibraryStore, int]:
    account.reset([Listen(START + i * 60, *SONGS[i % len(SONGS)], 200_000) for i in range(count)])
    store, sid = new_store()
    sync(store, sid, account)
    return store, sid


@pytest.mark.xfail(strict=True, reason="Syncs only ask for listens newer than the newest one stored, so a "
                                       "listen scrobbled late (an iPod's, say) with an earlier time never arrives")
def test_a_listen_scrobbled_late_arrives(account):
    store, sid = synced(account)
    account.listens.insert(3, Listen(START + 3 * 60 + 30, *SONGS[0], 200_000))
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


@pytest.mark.xfail(strict=True, reason="Listens already stored are never fetched again, so corrections "
                                       "made on the service don't reach TunesBack")
def test_a_title_corrected_on_the_service_is_corrected_here(account):
    store, sid = synced(account)
    edit(account.listens, START + 60, name="Song B (Remastered)")
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


@pytest.mark.xfail(strict=True, reason="Listens deleted on the service stay in TunesBack")
def test_a_listen_deleted_on_the_service_goes(account):
    store, sid = synced(account)
    delete(account.listens, START + 60)
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


@pytest.mark.xfail(strict=True, reason="A stopped import fetches the listen it stopped at again; renamed "
                                       "in between, it's a new track, so the same listen is stored twice")
def test_a_listen_renamed_during_a_stopped_import_is_stored_once(account):
    account.reset([Listen(START + i * 60, *SONGS[i % len(SONGS)], 200_000) for i in range(12)])
    store, sid = new_store()
    with pytest.raises(Stopped):
        sync(store, sid, account, stop_after=1)
    oldest = store.source(sid)["options"]["sync"]["oldest"]
    edit(account.listens, oldest, name="Renamed")
    sync(store, sid, account)
    assert len(stored(store, sid)) == len(account.listens)
