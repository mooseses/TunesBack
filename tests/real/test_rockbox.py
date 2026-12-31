"""TunesBack reading a player that real Rockbox wrote (see tests/real/rockbox.py)."""
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest

from tests.real import asked_for
from tunesback.library import LibraryStore

pytestmark = pytest.mark.skipif(not asked_for("rockbox"), reason="asked for with TUNESBACK_REAL=rockbox")
if asked_for("rockbox"):
    from tests.real.rockbox import Player, build
    from tests.real.songs import Tone, write_tones

SECONDS = 8


@pytest.fixture(scope="module")
def screen():
    server = subprocess.Popen(["Xvfb", ":78", "-screen", "0", "400x300x24"], stderr=subprocess.DEVNULL)
    before = {k: os.environ.get(k) for k in ("DISPLAY", "TZ")}
    os.environ.update(DISPLAY=":78", TZ="UTC")
    time.tzset()
    time.sleep(1)
    yield
    for key, value in before.items():
        os.environ.pop(key, None) if value is None else os.environ.update({key: value})
    time.tzset()
    server.terminate()


@pytest.fixture(scope="module")
def played(screen, tmp_path_factory):
    """A player someone listened to: song 1 to its end, song 2 skipped early, song 3 to its end.
    Then switched off, and on again for song 2, to its end, and off as song 3 begins. Returns (player, when each one started)."""
    source = Path(os.environ["ROCKBOX_SOURCE"])
    builds = build(source, Path(os.environ.get("ROCKBOX_BUILD") or tmp_path_factory.mktemp("rockbox")))
    player = Player(builds, tmp_path_factory.mktemp("ipod"))
    tones = [Tone(f"Song {n}", number=n, seconds=SECONDS) for n in (1, 2, 3)]
    write_tones(player.root / "Music", tones)
    player.scan_music()
    folder = "/Music/Test Artist/First Album/"
    player.switch_on(folder)
    first = player.select("01 Song 1.mp3")
    second = player.wait_until_logged("01 Song 1.mp3")
    time.sleep(1)
    player.press("Right")
    third = player.wait_until_logged("02 Song 2.mp3")
    player.wait_until_logged("03 Song 3.mp3")
    player.switch_off()
    once = {p: p.read_bytes() for p in player.root.rglob("*") if p.is_file()}
    store = LibraryStore(tmp_path_factory.mktemp("store") / "library.sqlite")
    source_id = store.add_source("rockbox", "device", str(player.root), "device")["id"]
    store.read_device(source_id)
    unchanged = {p: p.read_bytes() for p in player.root.rglob("*") if p.is_file()} == once
    player.switch_on(folder)
    again = player.select("02 Song 2.mp3")
    last = player.wait_until_logged("02 Song 2.mp3")
    time.sleep(0.8)  # song 3 has just begun when it's switched off
    player.switch_off()
    store.read_device(source_id)
    yield {"player": player, "store": store, "source": source_id, "unchanged": unchanged,
           "started": [("Song 1", first, False), ("Song 2", second, True), ("Song 3", third, False),
                       ("Song 2", again, False), ("Song 3", last, True)]}
    store.close()


def test_every_listen_is_read_once_with_its_song(played):
    rows = played["store"].plays([played["source"]])
    assert [(r["name"], bool(r["skipped"])) for r in rows] == [(name, skipped) for name, _, skipped in played["started"]]
    assert {(r["artist"], r["album"], r["genre"], r["year"]) for r in rows} == {("Test Artist", "First Album", "Rock", 2010)}
    assert {round(r["duration_ms"] / 1000) for r in rows} == {SECONDS}


def test_listens_are_dated_when_the_song_started(played):
    rows = played["store"].plays([played["source"]])
    off = [round(r["played_at"] - started) for r, (_, started, _) in zip(rows, played["started"])]
    assert all(-1 <= seconds <= 4 for seconds in off), off  # choosing a song takes the player a moment


def test_the_players_own_play_counts_are_read(played):
    store = played["store"]
    readings = [r for r in store.readings() if r["source_id"] == played["source"]]
    assert readings
    counts = {t.name: t.play_count for t in store.load(readings[-1]["id"]).tracks}
    assert counts == {"Song 1": 1, "Song 2": 1, "Song 3": 2}
    assert datetime.fromisoformat(readings[-1]["date"]).year >= 2026


def test_reading_changes_nothing_on_the_player(played):
    assert played["unchanged"]



def test_rockboxs_own_scrobbler_plugin_counts_nothing_again(played):
    """Last, as it empties the player's log: the listens are in its Last.fm log and its old log now."""
    player, store, source = played["player"], played["store"], played["source"]
    before = [dict(r) for r in store.plays([source])]
    player.run_scrobbler()
    exported = (player.root / ".scrobbler.log").read_text()
    assert exported.startswith("#AUDIOSCROBBLER/1.1") and "\tSong 1\t" in exported, exported
    store.read_device(source)
    assert [dict(r) for r in store.plays([source])] == before

    from tunesback.sources import rockbox
    (player.root / ".rockbox" / "playback_old.log").unlink()  # only what the plugin wrote for Last.fm
    names = [p.name for p in rockbox.read_device(str(player.root)).plays]
    assert set(names) <= {r["name"] for r in before} and "Song 1" in names
    store.read_device(source)
    assert [dict(r) for r in store.plays([source])] == before
