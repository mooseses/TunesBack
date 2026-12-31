"""How much of a period each source has: what the Library page and the calendar button warn about."""
from datetime import datetime, timedelta

import pytest

from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.library import LibraryStore
from tunesback.model import Snapshot, Track
from tunesback.recap import build_recap, coverage
from tunesback.sources.plays import Play

from .conftest import track, write_library

NOW = datetime(2026, 12, 31, 12)
YEAR_2025 = (datetime(2025, 1, 1), datetime(2026, 1, 1))
YEAR_2026 = (datetime(2026, 1, 1), datetime(2027, 1, 1))


@pytest.fixture
def store(tmp_path):
    s = LibraryStore(tmp_path / "library.sqlite")
    yield s
    s.close()


@pytest.fixture
def read_on(store, tmp_path):
    """An iTunes library read on each of these days, with 10 more plays each time."""
    def make(*days):
        folder = tmp_path / "exports"
        folder.mkdir()
        for i, day in enumerate(days):
            write_library(folder / f"{i}.xml", [track(1, "Lib Song", plays=10 * (i + 1))], day)
        source = store.add_source("itunes", "folder", str(folder), "local")
        store.refresh(source["id"])
        return next(s for s in store.sources() if s["id"] == source["id"])
    return make


@pytest.fixture
def listened(store):
    """A source with a listen on each of these days."""
    def make(kind, mode, *days):
        source = store.add_source(kind, mode, f"/{kind}", "online")
        store.add_plays(source["id"], [Play.make("Song", "Artist", "Album", int(d.timestamp()), clock=int(d.timestamp()))
                                       for d in days])
        return next(s for s in store.sources() if s["id"] == source["id"])
    return make


def counted(plays):
    return Track("PID", "Counted", "Artist", "Artist", "Album", None, None, 180_000, plays, 0, None, None)


def about(result):
    return result["state"], (result["start"] or "")[:10], (result["end"] or "")[:10]


# ---------- libraries: play counts at points in time ----------

def test_readings_at_both_ends_have_the_whole_period(store, read_on):
    source = read_on(datetime(2024, 12, 28), datetime(2025, 6, 1), datetime(2026, 1, 4))
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("full", "2024-12-28", "2026-01-04")


def test_a_period_still_going_on_is_covered_up_to_today(store, read_on):
    source = read_on(datetime(2026, 1, 2), datetime(2026, 5, 1))
    assert about(coverage(store, source, *YEAR_2026, datetime(2026, 5, 3))) == ("full", "2026-01-02", "2026-05-01")
    assert about(coverage(store, source, *YEAR_2026, NOW)) == ("part", "2026-01-02", "2026-05-01")


def test_a_library_first_read_during_the_period(store, read_on):
    source = read_on(datetime(2026, 3, 3), datetime(2026, 12, 30))
    assert about(coverage(store, source, *YEAR_2026, NOW)) == ("part", "2026-03-03", "2026-12-30")


def test_readings_far_outside_the_period_count_too_much(store, read_on):
    source = read_on(datetime(2024, 6, 1), datetime(2026, 1, 2))
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("wide", "2024-06-01", "2026-01-02")


@pytest.mark.parametrize("days", [
    (datetime(2026, 3, 3), datetime(2026, 12, 30)),  # read for the first time after it
    (datetime(2023, 3, 3), datetime(2024, 11, 30)),  # and not since before it
])
def test_a_library_that_doesnt_reach_the_period(store, read_on, days):
    source = read_on(*days)
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("none", *(d.date().isoformat() for d in days))


def test_one_reading_says_nothing_about_a_period(store, read_on):
    source = read_on(datetime(2025, 7, 1))
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("none", "2025-07-01", "2025-07-01")
    assert about(coverage(store, source, None, None, datetime(2025, 7, 2))) == ("full", "", "2025-07-01")


def test_all_time_ends_at_the_last_reading(store, read_on):
    source = read_on(datetime(2025, 1, 1), datetime(2025, 7, 1))
    assert about(coverage(store, source, None, None, NOW)) == ("part", "", "2025-07-01")


def test_a_short_period_is_held_to_a_stricter_standard(store, read_on):
    source = read_on(datetime(2025, 6, 10), datetime(2025, 7, 1))
    june = (datetime(2025, 6, 1), datetime(2025, 7, 1))
    assert coverage(store, source, *june, NOW)["state"] == "part"
    assert coverage(store, source, datetime(2025, 6, 8), datetime(2025, 7, 1), NOW)["state"] == "full"


def test_a_library_that_doesnt_reach_the_period_stays_out_of_the_recap(store, read_on, listened):
    """Its closest readings are from another year: what was played between them isn't this year's."""
    read_on(datetime(2023, 3, 3), datetime(2024, 11, 30))
    listened("lastfm", "account", datetime(2025, 5, 1), datetime(2025, 5, 2))
    recap = build_recap(store, store.sources(), *YEAR_2025, "separate")
    assert recap.total_plays == 2
    assert {s["kind"]: s["coverage"]["state"] for s in recap.sources}["itunes"] == "none"


# ---------- sources with every listen ----------

def test_a_download_covers_up_to_its_last_listen(store, listened):
    source = listened("spotify", "export", datetime(2023, 1, 1), datetime(2025, 6, 1))
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("part", "2023-01-01", "2025-06-01")
    assert about(coverage(store, source, *YEAR_2026, NOW)) == ("none", "2023-01-01", "2025-06-01")
    assert coverage(store, source, datetime(2024, 1, 1), datetime(2025, 1, 1), NOW)["state"] == "full"


def test_an_account_is_kept_up_to_date_by_itself(store, listened):
    source = listened("lastfm", "account", datetime(2024, 1, 1), datetime(2026, 6, 1))
    assert about(coverage(store, source, *YEAR_2026, NOW)) == ("full", "2024-01-01", "2026-12-31")
    assert about(coverage(store, source, datetime(2023, 7, 1), datetime(2024, 7, 1), NOW))[0] == "part"
    assert about(coverage(store, source, datetime(2023, 1, 1), datetime(2024, 1, 1), NOW))[0] == "none"


def test_a_player_covers_up_to_when_it_was_last_connected(store, listened):
    source = listened("rockbox", "device", datetime(2025, 1, 5), datetime(2025, 3, 1))
    source["options"] = {"player": {"read_at": "2025-12-30T10:00:00"}}
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("full", "2025-01-05", "2025-12-30")


def test_a_player_that_counted_before_its_logs_began(store, listened):
    source = listened("rockbox", "device", datetime(2025, 7, 5), datetime(2025, 12, 1))
    for day, plays in ((datetime(2024, 12, 30), 5), (datetime(2025, 7, 1), 25)):
        snapshot = Snapshot(path="/player", date=day, tracks=[counted(plays)])
        store._store(source["id"], snapshot, "automatic", "/player", [0, plays])
    source = {**next(s for s in store.sources() if s["id"] == source["id"]),
              "options": {"player": {"read_at": "2025-12-30T10:00:00"}}}
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("full", "2024-12-30", "2025-12-30")
    assert build_recap(store, [source], *YEAR_2025).total_plays == 22


def test_an_app_file_is_read_every_time(store, listened):
    source = listened("strawberry", "database", datetime(2025, 1, 5), datetime(2025, 3, 1))
    assert coverage(store, source, *YEAR_2025, NOW)["state"] == "full"


def test_a_source_with_nothing_in_it_yet(store):
    source = store.add_source("lastfm", "account", "rj", "online")
    source = next(s for s in store.sources() if s["id"] == source["id"])
    assert about(coverage(store, source, *YEAR_2025, NOW)) == ("none", "", "")


# ---------- in the app ----------

def test_the_app_asks_about_every_source_at_once(tmp_path):
    api = Api(Settings(tmp_path / "settings.json"), thumbnail_dir=tmp_path / "thumbs", store_path=tmp_path / "lib.sqlite")
    try:
        first, second = (api.store.add_source(kind, "export", f"/{kind}", "local")["id"] for kind in ("spotify", "lastfm"))
        api.store.add_plays(first, [Play.make("Song", "Artist", "", int((datetime(2025, 1, 1) + timedelta(days=30 * i)).timestamp()))
                                    for i in range(6)])
        result = api.call("coverage", {"period": {"start": "2025-01-01", "end": "2025-12-31"}})["sources"]
        assert {k: v["state"] for k, v in result.items()} == {str(first): "part", str(second): "none"}
        assert "after its end" in api.call("coverage", {"period": {"start": "2025-02-01", "end": "2025-01-01"}})["error"]
        assert "dates" in api.call("coverage", {"period": {"start": "yesterday"}})["error"]
        # Half-way through typing a year. Windows can't turn dates that old into a time.
        assert api._dates({"start": "0002-02-01"})[0] == datetime(1971, 1, 1)
        report = api.call("analyze", {"sources": [first], "period": {"start": "2025-01-01", "end": "2025-12-31"}})["report"]
        assert report["sources"][0]["coverage"] == result[str(first)]
    finally:
        api.store.close()
