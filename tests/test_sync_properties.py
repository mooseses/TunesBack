"""Syncing online accounts, checked against many made-up histories (with Hypothesis).

Each test runs against the fake Last.fm, ListenBrainz and Plex (tests/fakes.py, fake_plex.py), with pages of
five listens so that paging, stopping and resuming are exercised by small histories. The rules:

- A sync stores exactly the account's history, and syncing again changes nothing.
- Stopping a sync anywhere, then syncing again, ends with the same listens as one whole sync.
- Listens added after a sync arrive with the next one.
- A sync that fails part way loses nothing: the next one completes it.
- Changes made on the service in the two weeks each sync re-checks (listens scrobbled late, titles
  corrected, listens deleted) are followed, and only after a fetch that finished.
- However few listens the service sends back, a sync never removes more than a few stored ones.

Known gaps would be tests marked xfail(strict=True): when one starts passing, pytest says so, and
the mark comes off.
"""
import itertools
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from tunesback.library import LibraryStore
from tunesback.sources import http, lastfm, listenbrainz, plex
from tunesback.sources.lastfm import LastFm
from tunesback.sources.listenbrainz import ListenBrainz
from tunesback.sources.plays import SourceError, Stopped, sync_history

from .fake_plex import SERVER_ID, SERVER_TOKEN, FakePlex
from .fakes import LASTFM_KEY, Listen, delete, edit, fake_lastfm, fake_listenbrainz

SONGS = [("Song A", "Artist 1", "Album X"), ("Song B", "Artist 1", "Album X"), ("Song C", "Artist 2", "Album Y"),
         ("Sóng D", "Artist 2", "Album Y"), ("Song E", "Artist 3", ""), ("Song F", "Artist 3", "Album Z")]
START = 1_600_000_000

# Histories of up to 30 listens over about a day, some with up to 3 in the same second.
histories = st.lists(st.tuples(st.integers(START, START + 100_000),
                               st.lists(st.integers(0, len(SONGS) - 1), min_size=1, max_size=3, unique=True)),
                     unique_by=lambda t: t[0], max_size=15).map(
    lambda xs: [Listen(ts, *SONGS[i], 200_000) for ts, songs in sorted(xs) for i in songs])

PROPERTY = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


@pytest.fixture(autouse=True)
def small_pages(monkeypatch):
    monkeypatch.setattr(lastfm, "PAGE_SIZE", 5)
    monkeypatch.setattr(listenbrainz, "PAGE_SIZE", 5)
    monkeypatch.setattr(plex, "PAGE_SIZE", 5)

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
        elif kind == "plex":
            self.fake = FakePlex(self.listens)
            self.fake.tv.close()  # plex.tv is only needed to sign in, or when the server moves
            self.service = self.fake.server
            address = self.service.url.rstrip("/")
            self.client = plex.Plex({"id": SERVER_ID, "name": "Attic", "client": "tests", "account_token": "", "token": SERVER_TOKEN,
                                     "addresses": [address], "address": address})
        else:
            self.service = fake_listenbrainz(self.listens, user="demo")
            self.client = ListenBrainz("demo", base_url=self.service.url)

    def reset(self, listens: list[Listen]) -> None:
        self.listens[:] = listens
        self.service.faults.clear()


@pytest.fixture(params=["lastfm", "listenbrainz", "plex"])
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


# ---------- changes on the service ----------

DAY = 24 * 3600


def synced(account, count=12) -> tuple[LibraryStore, int]:
    account.reset([Listen(START + i * 60, *SONGS[i % len(SONGS)], 200_000) for i in range(count)])
    store, sid = new_store()
    sync(store, sid, account)
    return store, sid


changes = st.lists(st.tuples(st.sampled_from(["late", "edit", "delete"]), st.integers(0, 10_000),
                             st.integers(0, len(SONGS) - 1)), max_size=8)


@PROPERTY
@given(history=histories, changes=changes, stop_after=st.one_of(st.none(), st.integers(0, 4)))
def test_changes_on_the_service_in_the_last_two_weeks_are_followed(account, history, changes, stop_after):
    account.reset(history)
    store, sid = new_store()
    sync(store, sid, account)
    for kind, n, song in changes:
        if kind == "late":
            at = START + n * 10 + 1
            if all(l.ts != at for l in account.listens):
                account.listens.append(Listen(at, *SONGS[song], 200_000))
        elif account.listens:
            at = account.listens[n % len(account.listens)].ts
            if kind == "edit":
                edit(account.listens, at, name=SONGS[song][0] + " (Remastered)")
            else:
                delete(account.listens, at)
    try:
        sync(store, sid, account, stop_after)
    except Stopped:
        pass
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


def test_a_listen_scrobbled_late_arrives(account):
    """Scrobblers can send listens with an earlier time (an iPod's, once it's plugged in)."""
    store, sid = synced(account)
    account.listens.insert(3, Listen(START + 3 * 60 + 30, *SONGS[0], 200_000))
    assert sync(store, sid, account) == 1
    assert stored(store, sid) == expected(account.listens)


def test_a_title_corrected_on_the_service_is_corrected_here(account):
    store, sid = synced(account)
    edit(account.listens, START + 60, name="Song B (Remastered)")
    assert sync(store, sid, account) == 0  # the same listen, renamed: not a new one
    assert stored(store, sid) == expected(account.listens)


def test_a_listen_deleted_on_the_service_goes(account):
    store, sid = synced(account)
    delete(account.listens, START + 60)
    assert sync(store, sid, account) == 0
    assert stored(store, sid) == expected(account.listens)


def test_a_listen_renamed_during_a_stopped_import_is_stored_once(account):
    """A stopped import fetches the listen it stopped at again when it carries on."""
    account.reset([Listen(START + i * 60, *SONGS[i % len(SONGS)], 200_000) for i in range(12)])
    store, sid = new_store()
    with pytest.raises(Stopped):
        sync(store, sid, account, stop_after=1)
    oldest = store.source(sid)["options"]["sync"]["oldest"]
    edit(account.listens, oldest, name="Renamed")
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


def test_changes_older_than_two_weeks_wait_for_a_full_sync(account):
    """Only the last two weeks are checked again on every sync. Resetting the sync (in the developer
    tools) fetches everything again, which picks up older corrections but not older deletions.
    (Plex's server is the person's own, and near: its whole history is read every time.)"""
    account.reset([Listen(START, *SONGS[0], 200_000), Listen(START + 30 * DAY, *SONGS[1], 200_000),
                   Listen(START + 30 * DAY + 60, *SONGS[2], 200_000)])
    store, sid = new_store()
    sync(store, sid, account)
    old = expected(account.listens)
    edit(account.listens, START, name="Song A (Remastered)")
    sync(store, sid, account)
    assert stored(store, sid) == (expected(account.listens) if account.kind == "plex" else old)
    store.set_options(sid, sync={})
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


# ---------- the safety rules ----------

def answers_nothing(account):
    """From now on the service sends empty pages for the re-checked weeks (a glitch)."""
    if account.kind == "lastfm":
        empty = {"recenttracks": {"track": [], "@attr": {"page": "1", "totalPages": "0", "total": "0"}}}
        account.service.faults.append(lambda path, q: (200, empty) if "from" in q else None)
    elif account.kind == "plex":
        empty = {"MediaContainer": {"size": 0, "totalSize": 0, "offset": 0}}
        account.service.faults.append(lambda path, q: (200, empty) if path.endswith("/history/all") else None)
    else:
        empty = {"payload": {"count": 0, "listens": [], "user_id": "demo"}}
        account.service.faults.append(lambda path, q: (200, empty) if "min_ts" in q else None)


def test_a_service_sending_nothing_removes_nothing(account, caplog):
    store, sid = synced(account, count=40)
    answers_nothing(account)
    assert sync(store, sid, account) == 0
    assert stored(store, sid) == expected(account.listens)
    assert "keeping them" in caplog.text


def test_many_listens_deleted_on_the_service_are_kept_here(account):
    """More than the limit at once looks like a glitch rather than someone tidying up."""
    store, sid = synced(account, count=40)
    before = stored(store, sid)
    for listen in list(account.listens[:30]):
        delete(account.listens, listen.ts)
    sync(store, sid, account)
    assert stored(store, sid) == before


def test_a_stopped_sync_removes_nothing(account):
    store, sid = synced(account)
    delete(account.listens, START + 60)
    with pytest.raises(Stopped):
        sync(store, sid, account, stop_after=1)
    assert len(stored(store, sid)) == 12
    sync(store, sid, account)
    assert stored(store, sid) == expected(account.listens)


def test_a_sync_that_fails_part_way_removes_nothing(account):
    store, sid = synced(account)
    delete(account.listens, START + 60)
    seen = itertools.count(1)
    account.service.fail(503, times=20, when=lambda path, query: next(seen) >= 2)
    with pytest.raises(SourceError):
        sync(store, sid, account)
    assert len(stored(store, sid)) == 12
