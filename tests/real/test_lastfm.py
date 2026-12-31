"""TunesBack reading from the real Last.fm. There's no server of it to run, so this reads a history
that's public: of the user in Last.fm's own examples, unless TUNESBACK_LASTFM_USER names another.
It takes an API key (TUNESBACK_LASTFM_API_KEY); without one, only a wrong key can be tried.

Failures show counts and times, never what someone listened to."""
import os
import uuid
from itertools import islice

import pytest

from tests.real import asked_for
from tunesback.sources import lastfm
from tunesback.sources.plays import SourceError

pytestmark = pytest.mark.skipif(not asked_for("lastfm"), reason="asked for with TUNESBACK_REAL=lastfm")
KEY, USER = os.environ.get("TUNESBACK_LASTFM_API_KEY"), os.environ.get("TUNESBACK_LASTFM_USER") or "rj"
needs_key = pytest.mark.skipif(not KEY, reason="needs an API key in TUNESBACK_LASTFM_API_KEY")


def test_a_wrong_key():
    with pytest.raises(SourceError, match="didn't accept that API key"):
        lastfm.LastFm(USER, "0" * 32).check()


@needs_key
def test_a_user_who_isnt_there():
    with pytest.raises(SourceError, match="There's no Last.fm user"):
        lastfm.LastFm(uuid.uuid4().hex, KEY).check()


@needs_key
def test_a_public_history():
    service = lastfm.LastFm(USER, KEY)
    account = service.check()
    assert account["name"].lower() == USER.lower() and account["plays"] > 0 and account["registered"]

    pages = list(islice(service.older(None), 3))
    times = [p.played_at for page in pages for p in page]
    assert times == sorted(times, reverse=True) and times[-1] >= account["registered"] - 86_400
    assert len(times) == min(account["plays"], 3 * lastfm.PAGE_SIZE)  # none lost between the pages
    listens = {(p.played_at, p.name, p.artist) for page in pages for p in page}

    # Asking for what's older or newer than a listen, as a sync does, neither skips nor repeats one.
    middle = times[len(times) // 2]
    older = {(p.played_at, p.name, p.artist) for p in next(service.older(middle))}
    newer = {(p.played_at, p.name, p.artist) for page in service.newer(middle) for p in page}
    missing = {l for l in listens if l[0] < middle and l[0] >= min(o[0] for o in older)} - older
    assert not len(missing) and max(o[0] for o in older) <= middle
    assert not len({l for l in listens if l[0] > middle} - newer) and min(n[0] for n in newer) > middle
