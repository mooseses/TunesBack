"""Rockbox players and foobar2000 statistics: reading them, and everything that happens to them
afterwards (logs rotated, set aside by the scrobbler plugin, uploaded and deleted, tags
changed, exports saved again), so each listen and each play counts once."""
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.library import LibraryStore
from tunesback.sources import foobar2000, rockbox
from tunesback.sources.tags import guess_from_path

from .players import (RockboxPlayer, Song, Statistic, filetime, later, touch, wall_clock, write_foobar_export,
                      write_mp3, write_tagcache)

UTC = timezone.utc


@pytest.fixture(autouse=True)
def new_york(monkeypatch):
    """Players' clocks have no time zone: run as if this computer were in New York."""
    if not hasattr(time, "tzset"):
        pytest.skip("needs time.tzset")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def unix(local: datetime) -> int:
    """Unix time of a New York wall time."""
    return int(local.timestamp())


SONGS = [
    Song("/Music/Radiohead/OK Computer/01 - Airbag.mp3", "Airbag", "Radiohead", "OK Computer", genre="Rock", year=1997),
    Song("/Music/Radiohead/OK Computer/02 - Paranoid Android.mp3", "Paranoid Android", "Radiohead", "OK Computer",
         genre="Rock", year=1997, length_ms=383_000),
    Song("/Music/Björk/Homogenic/03 - Jóga.flac", "Jóga", "Björk", "Homogenic", genre="Electronic", year=1997),
    Song("/Music/Unknown/track07.mp3", None, None, None),
]


def fresh(songs=SONGS):
    return [Song(**{**s.__dict__}) for s in songs]


@pytest.fixture
def player(tmp_path):
    p = RockboxPlayer(tmp_path / "IPOD")
    p.add_files(fresh())
    return p


@pytest.fixture
def store(tmp_path):
    s = LibraryStore(tmp_path / "home" / "library.sqlite")
    yield s
    s.close()


def device(store, player):
    return store.add_source("rockbox", "device", str(player.root), "device")["id"]


def stored(store, source_id):
    return [(r["played_at"], r["name"], r["artist"], r["skipped"]) for r in store.plays([source_id])]


# --- the logs, line by line ---

def test_the_playback_log(tmp_path):
    log = tmp_path / "playback.log"
    log.write_text("# Started Ver. 4.0 Time 20250101 120000\n"
                   "1735732800:200000:200000:/Music/A/B/01 - One.mp3\n"
                   "1735733000:30000:200000:/Music/A/B/02 - Two: Live.mp3\n"  # a colon in the name
                   "not a line\n"
                   "1735733100:9000:0:/stream\n"  # no length: a stream
                   "1735733200:300000:200000:/Music/bad.mp3\n")  # elapsed past the end: damaged
    entries = rockbox.read_playback_log(str(log))
    assert [(e.at, e.path, e.skipped) for e in entries] == [
        (1735732800, "/Music/A/B/01 - One.mp3", False), (1735733000, "/Music/A/B/02 - Two: Live.mp3", True)]


def test_the_scrobbler_plugins_marks(tmp_path):
    log = tmp_path / "playback_old.log"
    log.write_text("#Parsed Playback log tags: '#' comment, '!' too short, '@' duplicate\n"
                   " 1735732800:200000:200000:/Music/a.mp3\n"
                   "!1735732900:400:200000:/Music/b.mp3\n"
                   "@1735733000:100000:200000:/Music/c.mp3\n")
    entries = rockbox.read_playback_log(str(log))
    assert [(e.path, e.skipped) for e in entries] == [("/Music/a.mp3", False), ("/Music/b.mp3", True)]


def test_the_scrobbler_log(tmp_path):
    log = tmp_path / ".scrobbler.log"
    log.write_text("#AUDIOSCROBBLER/1.1\n#TZ/UNKNOWN\n#CLIENT/Rockbox ipodvideo 4.0\n"
                   "#ARTIST #ALBUM #TITLE #TRACKNUM #LENGTH #RATING #TIMESTAMP #MUSICBRAINZ_TRACKID\n"
                   "Radiohead\tOK Computer\tAirbag\t1\t284\tL\t1735732800\t\n"
                   "Björk\t\tJóga\t-1\t305\tS\t1735733000\tabc-123\n"
                   "<UNTAGGED>\t\ttrack07.mp3\t-1\t200\tL\t1735733400\t\n"
                   "short\tline\n")
    entries = rockbox.read_scrobbler_log(str(log))
    assert [(e.artist, e.title, e.album, e.skipped, e.utc, e.path) for e in entries] == [
        ("Radiohead", "Airbag", "OK Computer", False, False, None),
        ("Björk", "Jóga", None, True, False, None),
        (None, None, None, False, False, "track07.mp3")]
    log.write_text("#AUDIOSCROBBLER/1.1\n#TZ/UTC\nA\tB\tC\t1\t200\tL\t1735732800\t\n")
    assert rockbox.read_scrobbler_log(str(log))[0].utc


def test_the_players_clock_is_this_computers_time_zone():
    winter, summer = datetime(2025, 1, 15, 21, 30), datetime(2025, 7, 4, 9, 0)
    assert rockbox.from_player_clock(wall_clock(winter)) == int(datetime(2025, 1, 16, 2, 30, tzinfo=UTC).timestamp())
    assert rockbox.from_player_clock(wall_clock(summer)) == int(datetime(2025, 7, 4, 13, 0, tzinfo=UTC).timestamp())
    assert rockbox.from_player_clock(1735732800, utc=True) == 1735732800


def test_a_track_carried_on_after_a_stop_is_one_listen():
    a, b = "/Music/a.mp3", "/Music/b.mp3"
    entries = [rockbox.Entry(100, elapsed_ms=50_000, length_ms=200_000, path=a),
               rockbox.Entry(9100, elapsed_ms=10_000, length_ms=200_000, path=a),  # logs out of order
               rockbox.Entry(5000, elapsed_ms=200_000, length_ms=200_000, path=a),  # resumed and finished
               rockbox.Entry(5200, elapsed_ms=200_000, length_ms=200_000, path=a),  # on repeat: a new listen
               rockbox.Entry(5400, elapsed_ms=20_000, length_ms=200_000, path=b),
               rockbox.Entry(5500, elapsed_ms=20_000, length_ms=200_000, path=a),
               rockbox.Entry(9000, elapsed_ms=60_000, length_ms=200_000, path=b)]  # not adjacent: its own
    kept, merged = rockbox.merge_resumes(entries)
    assert [e.at for e in kept] == [5000, 5200, 5400, 5500, 9000, 9100]
    assert merged == {100}
    # Too soon after the stop to have played the rest: two listens.
    kept, merged = rockbox.merge_resumes([rockbox.Entry(100, elapsed_ms=30_000, length_ms=200_000, path=a),
                                          rockbox.Entry(220, elapsed_ms=200_000, length_ms=200_000, path=a)])
    assert len(kept) == 2 and not merged


# --- the database ---

@pytest.mark.parametrize("tags", [20, 22, 23])
@pytest.mark.parametrize("order", ["<", ">"])
def test_the_database_in_every_version_and_byte_order(tmp_path, tags, order):
    songs = fresh()
    songs[0].play_count, songs[1].play_count = 7, 2
    songs.append(Song("/Music/Gone/gone.mp3", "Gone", "Nobody", play_count=50, deleted=True))
    write_tagcache(tmp_path, songs, tags, order)
    db = rockbox.read_database(str(tmp_path))
    assert [(t.path, t.title, t.artist, t.album, t.genre, t.year, t.length_ms, t.play_count) for t in db.tracks] == [
        (s.path, s.title, s.artist, s.album, s.genre, s.year or None, s.length_ms, s.play_count) for s in songs[:4]]
    assert db.gathers_counts


def test_a_database_in_an_unknown_format(tmp_path):
    (tmp_path / "database_idx.tcd").write_bytes(b"\x10HCT" + b"\0" * 20)
    assert rockbox.read_database(str(tmp_path)).tracks == []  # no tracks yet
    (tmp_path / "database_idx.tcd").write_bytes(b"NOPE" * 10)
    with pytest.raises(ValueError):
        rockbox.read_database(str(tmp_path))
    write_tagcache(tmp_path, fresh(), 23)  # four tracks of 24 numbers each
    data = bytearray((tmp_path / "database_idx.tcd").read_bytes())
    data[4:8] = (4 * 27 * 4).to_bytes(4, "little")  # 27 numbers an entry: a layout TunesBack doesn't know
    (tmp_path / "database_idx.tcd").write_bytes(bytes(data) + b"\0" * 48)
    with pytest.raises(ValueError):
        rockbox.read_database(str(tmp_path))
    assert rockbox.read_database(str(tmp_path / "nowhere")) is None


# --- reading a player ---

def test_listens_get_their_tags_from_the_database(player):
    player.update_database()
    player.play(player.songs[0], datetime(2025, 3, 1, 20, 0))
    player.play(player.songs[1], datetime(2025, 3, 1, 20, 7), elapsed_ms=60_000)  # skipped
    reading = rockbox.read_device(str(player.root))
    assert [(p.played_at, p.name, p.artist, p.album, p.genre, p.year, p.skipped, p.ms_played) for p in reading.plays] == [
        (unix(datetime(2025, 3, 1, 19, 56, 40)), "Airbag", "Radiohead", "OK Computer", "Rock", 1997, False, 200_000),
        (unix(datetime(2025, 3, 1, 20, 6)), "Paranoid Android", "Radiohead", "OK Computer", "Rock", 1997, True, 60_000)]
    assert reading.plays[0].location == (player.root / "Music/Radiohead/OK Computer/01 - Airbag.mp3").as_uri()


def test_without_a_database_tags_come_from_the_files_then_their_names(tmp_path):
    player = RockboxPlayer(tmp_path / "IPOD")
    player.add_files(fresh()[:1], write_files=True)  # a real file with tags
    player.add_files([Song("/Music/Portishead/Dummy/04 - Glory Box.mp3", "x", "y")])  # not on the drive
    player.add_files([Song("/<MMC1>/Music/Air - La Femme d'Argent.mp3", "x", "y")])  # on the card: unseen
    for i, song in enumerate(player.songs):
        player.play(song, datetime(2025, 3, 1, 20, i * 5))
    plays = rockbox.read_device(str(player.root)).plays
    assert [(p.name, p.artist, p.album) for p in plays] == [
        ("Airbag", "Radiohead", "OK Computer"), ("Glory Box", "Portishead", "Dummy"),
        ("La Femme d'Argent", "Air", "")]
    assert plays[2].location is None


def test_a_player_without_a_clock(player):
    # Rockbox writes milliseconds since it was switched on instead of a time.
    player.playback_log.write_text("123456:200000:200000:/Music/Radiohead/OK Computer/01 - Airbag.mp3\n")
    player.scrobbler_log.write_text("#AUDIOSCROBBLER/1.1\n#TZ/UNKNOWN\nA\tB\tC\t1\t200\tL\t0\t\n")
    reading = rockbox.read_device(str(player.root))
    assert reading.plays == [] and reading.undated == 2


def test_a_listen_is_dated_when_the_song_started(player):
    """Rockbox logs a track when it ends, at that time (seen in its simulator: tests/real)."""
    airbag, android = player.songs[:2]
    player.play(airbag, datetime(2025, 1, 1, 0, 1, 20))  # 3:20 long: it was New Year's Eve when it began
    player.play(android, datetime(2025, 1, 1, 0, 2, 0), elapsed_ms=30_500)
    player.scrobbler_log.write_text("#AUDIOSCROBBLER/1.1\n#TZ/UNKNOWN\n"
                                    f"A\tB\tC\t1\t200\tL\t{wall_clock(datetime(2025, 1, 1, 9))}\t\n")
    plays, _ = rockbox.read_logs(str(player.root))
    assert [p.played_at for p in plays] == [
        unix(datetime(2024, 12, 31, 23, 58)), unix(datetime(2025, 1, 1, 0, 1, 30)),
        unix(datetime(2025, 1, 1, 9))]  # the scrobbler log alone: the time it has is the song's start
    assert [p.clock for p in plays][0] == wall_clock(datetime(2025, 1, 1, 0, 1, 20))


@pytest.mark.parametrize("scrobbler", [False, True])
def test_two_tracks_logged_in_the_same_second(store, player, scrobbler):
    """A song ends and the next is skipped (or the player switched off) at once."""
    airbag, android = player.songs[:2]
    end = datetime(2025, 5, 1, 12, 3, 20)
    source = device(store, player)
    player.play(airbag, end)
    store.read_device(source)
    player.play(android, end, elapsed_ms=600)
    for _ in range(2):
        store.read_device(source)
        assert [(name, skipped) for _, name, _, skipped in stored(store, source)] == [("Airbag", 0), ("Paranoid Android", 1)]
        if scrobbler:
            player.run_scrobbler_plugin()


def test_listens_stored_by_beta_3_get_the_time_the_song_started(tmp_path, player):
    """Betas 2 and 3 kept the time a song ended. Correcting it happens once, and counts nothing again."""
    path = tmp_path / "home" / "library.sqlite"
    airbag, android = player.songs[:2]
    end = datetime(2025, 5, 1, 12, 3, 20)
    player.play(airbag, end)
    player.play(android, datetime(2025, 5, 1, 12, 20), elapsed_ms=383_000)
    store = LibraryStore(path)
    source = device(store, player)
    store.read_device(source)
    right = stored(store, source)
    with store._db:
        store._db.execute("UPDATE plays SET played_at = played_at + ms_played / 1000")
        store._db.execute("UPDATE plays SET clock = NULL WHERE id = 1")  # as Beta 2 stored it
        store._db.execute("DELETE FROM meta WHERE key = 'listens_dated_at_start'")
    assert stored(store, source) != right
    for _ in range(2):
        store.close()
        store = LibraryStore(path)
        assert stored(store, source) == right
        store.read_device(source)
        assert stored(store, source) == right
        with store._db:  # an older TunesBack opened it in between, and wrote its version number
            store._db.execute("PRAGMA user_version = 3")
    store.close()


def test_the_same_listen_in_both_logs_counts_once(player):
    player.update_database()
    for i in range(3):
        player.play(player.songs[i], datetime(2025, 3, 1, 20, i * 8))
    player.run_scrobbler_plugin(delete_log=False)  # playback.log kept, as the plugin can be set to
    plays = rockbox.read_device(str(player.root)).plays
    assert len(plays) == 3 and [p.location is not None for p in plays] == [True] * 3


def test_reading_changes_nothing_on_the_player(player):
    player.update_database()
    player.play(player.songs[0], datetime(2025, 3, 1, 20, 0))
    player.run_scrobbler_plugin()
    player.play(player.songs[1], datetime(2025, 3, 2, 20, 0))
    before = player.files()
    rockbox.read_device(str(player.root))
    assert player.files() == before


def test_finding_players(tmp_path, player):
    (tmp_path / "USB").mkdir()
    player.update_database()
    found = rockbox.discover([str(tmp_path / "USB"), str(player.root), str(player.dir)])
    assert [(p.path, p.target, p.version, p.logs) for p in found] == [
        (str(player.root), "ipodvideo", "4.0", ("database",))]
    assert rockbox.find_root(str(player.dir)) == str(player.root)
    assert rockbox.find_root(str(tmp_path / "USB")) is None


# --- a player over time ---

def test_every_listen_once_whatever_happens_to_the_logs(store, player):
    source = device(store, player)
    player.update_database()
    day = datetime(2025, 3, 1, 18, 0)
    for i in range(4):
        player.play(player.songs[i % 4], later(day, minutes=10 * i))
    assert store.refresh(source)[0].plays == 4
    assert store.refresh(source)[0].plays == 0  # read again: nothing new

    player.rotate()  # the log grew past 512 KB
    player.play(player.songs[1], later(day, hours=5))
    assert store.refresh(source)[0].plays == 1

    player.run_scrobbler_plugin()  # logs moved into playback_old.log and .scrobbler.log
    player.play(player.songs[2], later(day, hours=6))
    assert store.refresh(source)[0].plays == 1

    player.upload_scrobbles()  # .scrobbler.log sent to Last.fm and deleted
    player.run_scrobbler_plugin()  # playback_old.log now only has the last one
    assert store.refresh(source)[0].plays == 0
    assert len(stored(store, source)) == 6 == len(player.played)

    # Retagged on the computer and the database rebuilt: the same listens, named differently.
    player.songs[0].title = "Airbag (Remastered)"
    player.update_database()
    player.playback_log.write_text("".join(l.playback_line() for l in player.played[:2]))
    assert store.refresh(source)[0].plays == 0
    assert len(stored(store, source)) == 6


def test_a_listen_from_before_any_reading_still_counts(store, player):
    source = device(store, player)
    player.play(player.songs[0], datetime(2024, 12, 31, 23, 50))
    player.run_scrobbler_plugin()
    player.upload_scrobbles()  # gone before TunesBack ever saw it... except playback_old.log keeps it
    assert store.refresh(source)[0].plays == 1


def move_to(monkeypatch, zone):
    """This computer is now set to another time zone."""
    monkeypatch.setenv("TZ", zone)
    time.tzset()


def test_a_new_time_zone_doesnt_count_listens_again(store, player, monkeypatch):
    source = device(store, player)
    player.update_database()
    for i in range(5):
        player.play(player.songs[i % 4], datetime(2025, 3, 1, 20, 10 * i))
    assert store.refresh(source)[0].plays == 5
    before = stored(store, source)

    move_to(monkeypatch, "Asia/Tokyo")
    assert store.refresh(source)[0].plays == 0
    assert stored(store, source) == before  # and those already there keep their times
    player.play(player.songs[0], datetime(2025, 3, 5, 20, 0))
    assert store.refresh(source)[0].plays == 1
    move_to(monkeypatch, "America/New_York")
    assert store.refresh(source)[0].plays == 0
    assert len(stored(store, source)) == 6


def test_a_scrobbler_log_in_utc_and_the_playback_log_agree(store, player):
    """The scrobbler log can say its times are UTC; the playback log, read on its own once that
    one is gone, can't. The same lines are the same listens."""
    source = device(store, player)
    player.play(player.songs[0], datetime(2025, 3, 1, 20, 0))
    player.run_scrobbler_plugin(delete_log=False)
    player.scrobbler_log.write_text(player.scrobbler_log.read_text().replace("#TZ/UNKNOWN", "#TZ/UTC"))
    assert store.refresh(source)[0].plays == 1
    player.upload_scrobbles()
    assert store.refresh(source)[0].plays == 0


def as_beta_2(path, forget_clock=True):
    """Turn a library into one written by Beta 2 (schema 2), or by Beta 3 and opened by Beta 2 since.
    Both dated a player's listens when the song ended."""
    db = sqlite3.connect(path)
    db.execute("UPDATE plays SET played_at = played_at + ms_played / 1000")
    db.execute("DELETE FROM meta WHERE key = 'listens_dated_at_start'")
    if forget_clock:
        db.executescript("ALTER TABLE plays DROP COLUMN clock; DROP TABLE IF EXISTS meta;")
    db.execute("PRAGMA user_version = 2")
    db.commit()
    db.close()


@pytest.mark.parametrize("forget_clock", [True, False])
def test_a_player_read_by_beta_2_then_a_new_time_zone(tmp_path, player, monkeypatch, forget_clock):
    path = tmp_path / "library.sqlite"
    store = LibraryStore(path)
    source = device(store, player)
    for i in range(5):
        player.play(player.songs[i % 4], datetime(2025, 3, 1, 20, 10 * i))
    store.refresh(source)
    store.close()
    as_beta_2(path, forget_clock)
    store = LibraryStore(path)
    try:
        assert store.refresh(source)[0].plays == 0  # read once in the same time zone
        move_to(monkeypatch, "Asia/Tokyo")
        assert store.refresh(source)[0].plays == 0
        assert len(stored(store, source)) == 5
    finally:
        store.close()


def test_untagged_files_in_the_scrobbler_log(store, player):
    source = device(store, player)
    player.play(player.songs[3], datetime(2025, 3, 1, 20, 0))  # no tags at all
    player.run_scrobbler_plugin()
    store.refresh(source)
    assert [(name, artist) for _, name, artist, _ in stored(store, source)] == [("track07", "Unknown Artist")]


@st.composite
def histories(draw):
    """Listens on a player, with what happens to its logs between them."""
    steps = draw(st.lists(st.tuples(
        st.integers(1, 3),  # which song: another one than the last (the same one again could be a resume)
        st.integers(1, 600),  # minutes since the last listen
        st.booleans(),  # played through, or stopped part way
        st.sampled_from(["", "", "read", "rotate", "plugin", "upload", "plugin+upload"])), min_size=1, max_size=25))
    song, out = 0, []
    for step, *rest in steps:
        song = (song + step) % 4
        out.append((song, *rest))
    return out


@settings(max_examples=int(__import__("os").environ.get("HYP_N", 60)), deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(steps=histories())
def test_any_history_counts_every_listen_exactly_once(tmp_path_factory, steps):
    home = tmp_path_factory.mktemp("history")
    player = RockboxPlayer(home / "IPOD")
    player.add_files(fresh())
    player.update_database()
    store = LibraryStore(home / "library.sqlite")
    try:
        source = device(store, player)
        when = datetime(2025, 1, 1, 9, 0)
        seen = set()
        for song, gap, through, then in steps:
            when = later(when, minutes=gap)
            listen = player.play(player.songs[song], when, None if through else 30_000)
            if then == "rotate":
                player.rotate()
            if "plugin" in then:
                player.run_scrobbler_plugin()
            if "upload" in then:
                player.upload_scrobbles()
            if then == "read":
                store.refresh(source)
            seen.add(listen.at)
        store.refresh(source)
        stored_times = sorted(r[0] for r in store._db.execute("SELECT clock FROM plays WHERE source_id = ?", (source,)))
        # Every listen is there once at most (one deleted before TunesBack saw it can't be); none
        # is made up; and every one still on the player is there.
        assert len(stored_times) == len(set(stored_times))
        assert set(stored_times) <= seen
        on_player = set()
        for log in [player.dir / "playback_old.log", player.playback_log, *player.dir.glob("playback_0*.log")]:
            if log.exists():
                on_player |= {e.at for e in rockbox.read_playback_log(str(log))}
        if player.scrobbler_log.exists():
            on_player |= {e.at for e in rockbox.read_scrobbler_log(str(player.scrobbler_log))}
        assert on_player <= set(stored_times)
    finally:
        store.close()


def test_the_databases_play_counts_become_readings(store, player):
    source = device(store, player)
    player.songs[0].play_count = 3
    player.update_database()
    touch(player.dir / "database_idx.tcd", datetime(2025, 1, 1, 12))
    results = store.refresh(source)
    assert [r.status for r in results] == ["listens", "new"]
    assert results[1].reading["total_plays"] == 3 and results[1].reading["date"] == "2025-01-01T12:00:00"
    assert [r.status for r in store.refresh(source)] == ["listens", "unchanged"]
    player.songs[0].play_count, player.songs[2].play_count = 5, 4
    player.update_database()
    touch(player.dir / "database_idx.tcd", datetime(2025, 6, 1, 12))
    assert store.refresh(source)[1].reading["total_plays"] == 9


def test_no_counts_without_gather_runtime_data(store, player):
    source = device(store, player)
    player.update_database()  # every count zero: the setting is off
    assert [r.status for r in store.refresh(source)] == ["listens"]


def test_an_unplugged_player_is_no_problem(tmp_path, store, player):
    source = device(store, player)
    player.root.rename(tmp_path / "elsewhere")
    assert store.refresh(source) == []


def test_a_player_back_at_another_mount_point(tmp_path, store, player, monkeypatch):
    source = device(store, player)
    player.play(player.songs[0], datetime(2025, 3, 1, 20, 0))
    store.refresh(source)
    moved = tmp_path / "IPOD 1"
    player.root.rename(moved)
    player.root = moved
    player.play(player.songs[1], datetime(2025, 3, 2, 20, 0))
    monkeypatch.setattr(rockbox, "_mount_points", lambda: [str(tmp_path / "USB"), str(moved)])
    assert store.refresh(source)[0].plays == 1
    assert store.source(source)["path"] == str(moved)


# --- through the app ---

@pytest.fixture
def api(tmp_path):
    a = Api(Settings(tmp_path / "settings.json"), thumbnail_dir=tmp_path / "thumbs", store_path=tmp_path / "lib.sqlite")
    yield a
    a.store.close()


def test_adding_a_player_and_recapping_it(api, player):
    player.update_database()
    for i in range(6):
        player.play(player.songs[i % 2], datetime(2025, 3, 1 + i, 20, 0))
    result = api.call("add_library", {"path": str(player.dir), "kind": "rockbox"})
    assert result["listens"] == 6 and result["source"]["play_count"] == 6 and not result["source"]["counter"]
    assert result["source"]["player"]["target"] == "ipodvideo"
    report = api.call("analyze", {"period": {"start": "2025-01-01", "end": "2025-12-31"}})["report"]
    assert report["total_plays"] == 6
    player.play(player.songs[2], datetime(2025, 4, 1, 20, 0))
    assert api.call("refresh_readings", {})["listens"] == 1


def test_a_player_that_records_nothing(api, player, tmp_path):
    assert "nothing on it records" in api.call("add_library", {"path": str(player.root), "kind": "rockbox"})["error"]
    assert api.call("library", {})["sources"] == []
    (tmp_path / "stick").mkdir()
    assert "isn't a Rockbox player" in api.call("add_library", {"path": str(tmp_path / "stick"), "kind": "rockbox"})["error"]


def test_a_player_with_only_its_database(api, player):
    player.songs[0].play_count = 4
    player.update_database()
    result = api.call("add_library", {"path": str(player.root), "kind": "rockbox"})
    assert result["source"]["counter"] and result["tracks"] == 4 and result["plays"] == 4


def recap(api, start=None, end=None):
    result = api.call("analyze", {"period": {"start": start, "end": end}})
    return result.get("report") or result


def plays_of(report, title):
    return next((s["plays"] for s in report["songs"] if s["title"] == title), 0)


def test_turning_on_logging_keeps_the_counts_from_before(api, player):
    airbag, paranoid, joga = player.songs[:3]
    airbag.play_count, joga.play_count = 2000, 7
    player.update_database()
    touch(player.dir / "database_idx.tcd", datetime(2024, 1, 1, 12))
    api.call("add_library", {"path": str(player.root), "kind": "rockbox"})
    assert recap(api)["total_plays"] == 2007

    airbag.play_count += 40  # played in 2024, still without logs
    for i, song in enumerate((airbag, airbag, paranoid)):  # logging turned on
        player.play(song, datetime(2025, 3, 1, 20, 10 * i))
    player.update_database()
    touch(player.dir / "database_idx.tcd", datetime(2025, 3, 2, 12))
    api.call("refresh_readings", {})

    everything = recap(api)
    assert everything["total_plays"] == 2050
    assert plays_of(everything, "Airbag") == 2042 and plays_of(everything, "Paranoid Android") == 1
    assert everything["timeline"]["total"] == 3  # only the logs say when

    # Since the first reading: the 40 counted before the logs, and the 3 in them.
    since = recap(api, "2024-01-02", "2025-12-31")
    assert since["total_plays"] == 43
    assert [s["title"] for s in since["new_finds"]] == ["Paranoid Android"]  # Airbag had 2,000 plays already
    # The 40 were played some time in the 14 months between the readings: mostly 2024.
    assert recap(api, "2024-01-01", "2024-12-31")["total_plays"] == 40
    assert recap(api, "2025-01-01", "2025-12-31")["total_plays"] == 3
    # From the logs on: just the listens.
    logged = recap(api, "2025-03-02", "2025-12-31")
    assert "no plays" in logged["error"]
    player.play(joga, datetime(2025, 4, 1, 20, 0))
    player.play(paranoid, datetime(2025, 4, 1, 20, 10))
    api.call("refresh_readings", {})
    logged = recap(api, "2025-03-02", "2025-12-31")
    assert logged["total_plays"] == 2 and logged["new_finds"] == []  # Jóga was counted before the logs began


def test_counts_and_logs_first_read_together(api, player):
    """The player already had both when it was added: its counts include its logged listens."""
    player.songs[0].play_count = 100
    for i in range(4):
        player.play(player.songs[i % 2], datetime(2025, 3, 1, 20, 10 * i))
    player.update_database()
    touch(player.dir / "database_idx.tcd", datetime(2025, 3, 1, 22))
    api.call("add_library", {"path": str(player.root), "kind": "rockbox"})
    assert recap(api)["total_plays"] == 104
    # Nothing says when the older ones were played: a period only has the logged ones.
    assert recap(api, "2025-01-01", "2025-12-31")["total_plays"] == 4


def test_logs_without_counts_are_unchanged(api, player):
    player.update_database()
    for song in player.songs:
        song.play_count = 0
    player.play(player.songs[0], datetime(2025, 3, 1, 20, 0))
    api.call("add_library", {"path": str(player.root), "kind": "rockbox"})
    assert recap(api)["total_plays"] == 1


def test_adding_a_player_again_never_loses_its_history(api, player):
    player.songs[0].play_count = 4
    player.update_database()
    api.call("add_library", {"path": str(player.root), "kind": "rockbox"})
    (player.dir / "database_idx.tcd").write_bytes(b"damaged")
    assert "nothing on it records" in api.call("add_library", {"path": str(player.root), "kind": "rockbox"})["error"]
    after = api.call("library", {})
    assert len(after["sources"]) == 1 and len(after["readings"]) == 1


# --- foobar2000 ---

JAN, JUN = datetime(2025, 1, 2, 10, 0), datetime(2025, 6, 2, 10, 0)


def music(tmp_path, songs=SONGS[:3]):
    files = []
    for s in songs:
        file = tmp_path / "Music" / s.path.lstrip("/")
        file.parent.mkdir(parents=True, exist_ok=True)
        write_mp3(file, s)
        files.append(str(file))
    return files


def test_reading_a_statistics_export(tmp_path):
    files = music(tmp_path)
    export = write_foobar_export(tmp_path / "stats.xml", [
        Statistic("a1", [files[0]], 12, first=datetime(2024, 1, 1), last=datetime(2025, 1, 1, 9), added=datetime(2023, 5, 1)),
        Statistic("b2", ["C:\\Music\\Portishead\\Dummy\\04 - Glory Box.flac"], 3),  # from another computer
        Statistic("c3", [files[2], files[2] + ".copy"], 1),  # one song, two files
    ])
    snapshot = foobar2000.load_snapshot(str(export))
    assert [(t.name, t.artist, t.album, t.play_count, t.date_added) for t in snapshot.tracks] == [
        ("Airbag", "Radiohead", "OK Computer", 12, datetime(2023, 5, 1)),
        ("Glory Box", "Portishead", "Dummy", 3, None),
        ("Jóga", "Björk", "Homogenic", 1, None)]
    assert snapshot.tracks[0].location == Path(files[0]).as_uri()
    assert snapshot.tracks[1].location == "file:///C:/Music/Portishead/Dummy/04%20-%20Glory%20Box.flac"


def test_any_root_and_spelling_and_friendly_dates(tmp_path):
    export = tmp_path / "stats.xml"
    export.write_text('<?xml version="1.0"?><foo:Stats xmlns:foo="urn:x">'
                      '<ENTRY id="z" COUNT="4" lastplayedfriendly="2030-01-01 00:00:00">'
                      '<item PATH="/music/Air/Moon Safari/01 - La Femme d&apos;Argent.mp3"/></ENTRY></foo:Stats>')
    touch(export, datetime(2025, 1, 1))
    snapshot = foobar2000.load_snapshot(str(export))
    assert [(t.name, t.artist, t.play_count) for t in snapshot.tracks] == [("La Femme d'Argent", "Air", 4)]
    assert snapshot.date == datetime(2030, 1, 1)  # the export can't be older than its last play


def test_filetime():
    assert foobar2000.parse_time({"lastplayed": str(filetime(datetime(2025, 3, 1, 12)))}, "LastPlayed") == datetime(2025, 3, 1, 12)


def test_what_isnt_an_export(tmp_path):
    (tmp_path / "x.xml").write_text("<plist><dict/></plist>")
    with pytest.raises(ValueError):
        foobar2000.load_snapshot(str(tmp_path / "x.xml"))
    (tmp_path / "y.xml").write_text("<Entries><Entry Count='1'><Item Path='a'/>")
    with pytest.raises(ValueError):
        foobar2000.load_snapshot(str(tmp_path / "y.xml"))
    assert not foobar2000.is_statistics_export(b"<plist><key>Tracks</key>")


def test_tags_are_read_once(tmp_path, monkeypatch, store):
    files = music(tmp_path)
    stats = [Statistic(f"id{i}", [f], i + 1) for i, f in enumerate(files)]
    folder = tmp_path / "exports"
    touch(write_foobar_export(folder / "2025-01.xml", stats), JAN)
    source = store.add_source("foobar2000", "folder", str(folder), "local")["id"]
    assert [r.status for r in store.refresh(source)] == ["new"]
    reads = []
    real = foobar2000.read_tags
    monkeypatch.setattr(foobar2000, "read_tags", lambda p: reads.append(p) or real(p))
    stats[0].count = 9
    stats.append(Statistic("new", [files[0] + ".new"], 1))
    touch(write_foobar_export(folder / "2025-06.xml", stats), JUN)
    assert [r.status for r in store.refresh(source)] == ["unchanged", "new"]
    # Known songs are reused, but the "FLAC" that couldn't be read is tried again; the new file isn't
    # on disk, so its name is used.
    assert reads == [files[2]]
    readings = [r for r in store.readings() if r["source_id"] == source]
    assert [r["total_plays"] for r in readings] == [6, 15]


def test_names_guessed_while_the_files_were_away_are_corrected(tmp_path, store):
    """An export added while the music's drive isn't connected: names come from the paths until it is."""
    drive = tmp_path / "Drive"
    drive.mkdir()
    file = drive / "track_0001.mp3"
    write_mp3(file, SONGS[0])
    folder = tmp_path / "exports"
    away = tmp_path / "Unplugged"
    drive.rename(away)
    touch(write_foobar_export(folder / "2025-01.xml", [Statistic("a", [str(file)], 1)]), JAN)
    source = store.add_source("foobar2000", "folder", str(folder), "local")["id"]
    [result] = store.refresh(source)
    [guessed] = store.load(result.reading["id"]).tracks
    assert guessed.artist != "Radiohead"

    away.rename(drive)
    touch(write_foobar_export(folder / "2025-06.xml", [Statistic("a", [str(file)], 5)]), JUN)
    result = store.refresh(source)[1]
    [song] = store.load(result.reading["id"]).tracks
    assert (song.name, song.artist, song.album) == ("Airbag", "Radiohead", "OK Computer")

    # And tags once read outlast the files.
    drive.rename(away)
    touch(write_foobar_export(folder / "2025-07.xml", [Statistic("a", [str(file)], 6)]), datetime(2025, 7, 1))
    [song] = store.load(store.refresh(source)[2].reading["id"]).tracks
    assert (song.name, song.artist, song.album) == ("Airbag", "Radiohead", "OK Computer")


def test_foobar2000_through_the_app(api, tmp_path):
    files = music(tmp_path)
    export = tmp_path / "Music" / "playback statistics.xml"
    touch(write_foobar_export(export, [Statistic("a", [files[0]], 2), Statistic("b", [files[1]], 1)]), JAN)
    result = api.call("add_library", {"path": str(export), "kind": "foobar2000"})
    assert result["tracks"] == 2 and result["plays"] == 3 and result["source"]["counter"]
    assert result["source"]["name"] == "foobar2000"
    touch(write_foobar_export(export, [Statistic("a", [files[0]], 7), Statistic("b", [files[1]], 1)]), JUN)
    assert api.call("refresh_readings", {})["new"] == 1
    readings = api.call("library", {})["readings"]
    report = api.call("analyze", {"end": readings[1]["id"], "start": readings[0]["id"]})["report"]
    assert report["total_plays"] == 5
    not_one = tmp_path / "other.xml"
    not_one.write_text("<plist/>")
    assert "isn't a foobar2000 statistics export" in api.call("add_library", {"path": str(not_one), "kind": "foobar2000"})["error"]


def test_older_foobar2000_exports_go_to_foobar2000(api, tmp_path):
    from .conftest import track, write_library
    library = write_library(tmp_path / "iTunes.xml", [track(1, "Song", plays=1)])
    api.call("add_library", {"path": str(library)})
    files = music(tmp_path)
    export = touch_export(tmp_path / "fb" / "now.xml", files, JUN)
    api.call("add_library", {"path": str(export), "kind": "foobar2000"})
    touch_export(tmp_path / "old" / "then.xml", files, JAN)
    assert api.call("import_exports", {"folder": str(tmp_path / "old")})["imported"] == 1
    kinds = {s["id"]: s["kind"] for s in api.call("library", {})["sources"]}
    assert sorted(kinds[r["source_id"]] for r in api.call("library", {})["readings"]) == ["foobar2000", "foobar2000", "itunes"]
    # Two libraries at once are recapped by dates, each from its own readings.
    report = api.call("analyze", {"period": {"start": None, "end": None}, "combine": "separate"})["report"]
    assert report["total_plays"] == 1 + 3


def touch_export(path, files, when):
    write_foobar_export(path, [Statistic("a", [files[0]], 2), Statistic("b", [files[1]], 1)])
    touch(path, when)
    return path


# --- names and folders ---

@pytest.mark.parametrize("path, expected", [
    ("/Music/Radiohead/OK Computer/01 - Airbag.mp3", ("Airbag", "Radiohead", "OK Computer")),
    ("/Music/Radiohead/OK Computer/01. Airbag.mp3", ("Airbag", "Radiohead", "OK Computer")),
    ("/Music/Radiohead/OK Computer/01 Airbag.mp3", ("Airbag", "Radiohead", "OK Computer")),
    ("/Music/Jay-Z/The Black Album/1-03 99 Problems.mp3", ("99 Problems", "Jay-Z", "The Black Album")),
    ("/Music/Jay-Z/The Black Album/99 Problems.mp3", ("99 Problems", "Jay-Z", "The Black Album")),
    ("/Music/Prince/1999/1999 - Live.mp3", ("1999 - Live", "Prince", "1999")),
    ("/Music/Air - La Femme d'Argent.mp3", ("La Femme d'Argent", "Air", None)),
    ("C:\\Users\\me\\Music\\Daft Punk\\Discovery\\A1 One More Time.flac", ("One More Time", "Daft Punk", "Discovery")),
    ("track07.mp3", ("track07", None, None)),
])
def test_guessing_from_a_path(path, expected):
    tags = guess_from_path(path)
    assert (tags.title, tags.artist, tags.album) == expected


def test_removing_listens_keeps_a_players_readings(store, player):
    source = device(store, player)
    player.songs[0].play_count = 2
    player.update_database()
    player.play(player.songs[1], datetime(2025, 3, 1, 20, 0))
    reading = store.refresh(source)[1].reading
    [play] = store.plays([source])
    key = "k:" + "\x1f".join(x.casefold() for x in (play["name"], play["artist"], play["album"]))
    assert store.remove_plays(source, [(play["played_at"], key)]) == 1
    assert len(store.load(reading["id"]).tracks) == len(player.songs)
