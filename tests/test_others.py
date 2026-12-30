""""Others": reading whatever database another music app keeps, exactly for the apps TunesBack knows
and by working out its columns for the rest, without ever touching the app's own files."""
import itertools
import json
import os
import sqlite3
import time
from datetime import datetime, timezone

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.sources import others

from . import databases as kit
from .databases import LISTENS, ME, NOT_A_LIBRARY, NOW, SOMEONE, SONGS, Song
from .players import Statistic, write_foobar_export

KNOWN = {"strawberry": kit.strawberry, "clementine": kit.clementine, "rhythmbox": kit.rhythmbox, "kodi": kit.kodi,
         "navidrome": kit.navidrome, "jellyfin": kit.jellyfin, "mediamonkey": kit.mediamonkey}
UNKNOWN = {"elisa": kit.elisa, "lollypop": kit.lollypop, "banshee": kit.banshee, "json": kit.json_library,
           "csv": kit.spreadsheet, "tsv": lambda path, songs=SONGS: kit.spreadsheet(path, songs, "\t"),
           "semicolons": lambda path, songs=SONGS: kit.spreadsheet(path, songs, ";", "utf-8-sig"),
           "utf-16": lambda path, songs=SONGS: kit.spreadsheet(path, songs, "\t", "utf-16")}


@pytest.fixture(params=["America/New_York", "Asia/Tokyo"], autouse=True)
def somewhere(request, monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("needs time.tzset")
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()


def artist_in(app, song):
    return song.artist.replace(" feat. ", ", ") if app == "jellyfin" else song.artist


def counts(contents):
    return {(t.name, t.artist, t.album): t.play_count for t in contents.snapshot.tracks}


def listens(contents):
    return sorted((p.played_at, p.name, p.artist, p.album) for p in contents.plays)


# ---------- reading ----------

@pytest.mark.parametrize("app", KNOWN)
def test_a_known_apps_songs_and_counts(app, tmp_path):
    contents = others.read(str(KNOWN[app](tmp_path / "db")))
    assert contents.layout.app == app
    assert counts(contents) == {(s.title, artist_in(app, s), s.album): s.plays for s in SONGS}
    by_title = {t.name: t for t in contents.snapshot.tracks}
    for song in SONGS:
        found = by_title[song.title]
        assert (found.year, found.genre) == (song.year, song.genre)
        assert abs(found.duration_ms - song.seconds * 1000) < 1000
        assert found.album_artist == (song.album_artist or song.artist)
        if app not in ("rhythmbox", "kodi", "navidrome", "jellyfin"):  # the others don't count skips
            assert found.skip_count == song.skips
    where = by_title["Airbag"].location
    ends = "/Radiohead/OK%20Computer/Airbag.mp3"
    assert where.startswith("file:///") and where.endswith(ends) if app not in ("navidrome", "mediamonkey") else True


def test_only_a_layout_seen_from_the_real_app_goes_in_unasked(tmp_path):
    for app, write in {**KNOWN, **UNKNOWN}.items():
        sure = others.read(str(write(tmp_path / app))).layout.sure
        assert sure == (app in KNOWN and app != "mediamonkey"), app


@pytest.mark.parametrize("app", ["navidrome", "mediamonkey"])
def test_a_known_apps_own_log(app, tmp_path):
    contents = others.read(str(KNOWN[app](tmp_path / "db")))
    assert listens(contents) == sorted((at, s.title, s.artist, s.album) for s, at in LISTENS)


@pytest.mark.parametrize("app", UNKNOWN)
def test_an_app_it_has_never_heard_of(app, tmp_path):
    contents = others.read(str(UNKNOWN[app](tmp_path / "db")))
    assert contents.layout.app == "other"
    assert counts(contents) == {(s.title, s.artist, s.album): s.plays for s in SONGS}
    for found in contents.snapshot.tracks:
        song = next(s for s in SONGS if s.title == found.name)
        assert found.duration_ms == song.seconds * 1000
        if app != "json":
            assert found.year == song.year
        assert found.genre in (song.genre, None)
    assert not contents.plays


@pytest.mark.parametrize("write", [kit.scrobbles_csv, kit.history_db])
def test_a_history_it_has_never_heard_of(write, tmp_path):
    contents = others.read(str(write(tmp_path / "history")))
    assert listens(contents) == sorted((at, s.title, s.artist, s.album) for s, at in LISTENS)
    assert contents.snapshot is None and not contents.layout.sure


@pytest.mark.parametrize("value, zone", [
    (lambda at: at, None), (lambda at: at * 1000, None), (lambda at: at * 10**6, None), (lambda at: at * 10**9, None),
    (lambda at: at - 978_307_200, None),                       # Apple's: since 2001
    (lambda at: (at + 11_644_473_600) * 10**6, None),          # a browser's: microseconds since 1601
    (lambda at: (at + 11_644_473_600) * 10**7, None),          # Windows'
    (lambda at: (at + 62_135_596_800) * 10**7, None),          # .NET's
    (lambda at: at / 86_400 + 25_569, None),                   # Delphi's and Excel's: days
    (lambda at: at / 86_400 + 2_440_587.5, None),              # a Julian day
    (lambda at: kit._utc(at, "%Y-%m-%dT%H:%M:%S.123456+00:00"), None),
    (lambda at: kit._local(at), "local"), (lambda at: kit._local(at, "%d/%m/%Y %H:%M:%S"), "local"),
    (lambda at: kit._local(at, "%m/%d/%Y %I:%M:%S %p"), "local"), (lambda at: kit._local(at, "%d %b %Y %H:%M:%S"), "local"),
], ids=["s", "ms", "us", "ns", "apple", "webkit", "filetime", "ticks", "days", "julian", "iso", "sql", "dmy", "mdy", "month"])
def test_every_way_of_writing_a_time(value, zone, tmp_path):
    db = sqlite3.connect(tmp_path / "db")
    db.execute("CREATE TABLE history (title, artist, played_at)")
    db.executemany("INSERT INTO history VALUES (?, ?, ?)", [(s.title, s.artist, value(at)) for s, at in LISTENS])
    db.commit()
    found = sorted(p.played_at for p in others.read(str(tmp_path / "db")).plays)
    assert all(abs(a - b) <= 1 for a, b in zip(found, sorted(at for _, at in LISTENS)))
    assert len(found) == len(LISTENS)


@pytest.mark.parametrize("what", NOT_A_LIBRARY)
def test_a_file_that_isnt_a_library_is_refused(what, tmp_path):
    path = NOT_A_LIBRARY[what](tmp_path / "some file")
    with pytest.raises(ValueError) as refused:
        others.read(str(path))
    assert str(refused.value).endswith(".") and "some file" in str(refused.value)


def test_musicbees_own_file_says_what_to_do_instead(tmp_path):
    (tmp_path / "MusicBeeLibrary.mbl").write_bytes(b"\x01\x02\x03" * 100)
    with pytest.raises(ValueError, match="iTunes Music Library.xml"):
        others.read(str(tmp_path / "MusicBeeLibrary.mbl"))


def test_a_drive_and_a_network_share_in_kodi(tmp_path):
    songs = [Song("One", "A", plays=1)]
    path = kit.kodi(tmp_path / "db", songs)
    for folder, expected in {"smb://me:secret@HomeNAS/My Music/A/": "file://HomeNAS/My%20Music/A/One.mp3",
                             "C:\\Music\\A\\": "file:///C:/Music/A/One.mp3",
                             "https://host.example/x/": None}.items():
        with sqlite3.connect(path) as db:
            db.execute("UPDATE path SET strPath = ?", (folder,))
        db.close()
        [found] = others.read(str(path)).snapshot.tracks
        assert found.location == expected


# ---------- the app's own files ----------

def everything_in(folder):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}


@pytest.mark.parametrize("app", {**KNOWN, "elisa": kit.elisa})
def test_the_apps_files_are_left_alone(app, tmp_path):
    folder = tmp_path / "the app's"
    folder.mkdir()
    path = {**KNOWN, "elisa": kit.elisa}[app](folder / "library.db")
    before = everything_in(folder)
    others.read(str(path))
    assert everything_in(folder) == before


def test_what_a_running_server_wrote_last_is_read_too(tmp_path):
    """Navidrome and Jellyfin keep their newest changes in a file next to the database."""
    folder = tmp_path / "server"
    folder.mkdir()
    path = kit.navidrome(folder / "navidrome.db")
    server = sqlite3.connect(path)
    server.execute("PRAGMA journal_mode = WAL")
    server.execute("PRAGMA wal_autocheckpoint = 0")
    before = others.stamp(str(path))
    server.execute("UPDATE annotation SET play_count = 13 WHERE play_count = 12")
    server.commit()
    assert others.stamp(str(path)) != before
    files = everything_in(folder)
    assert counts(others.read(str(path)))[("Airbag", "Radiohead", "OK Computer")] == 13
    assert everything_in(folder) == files
    server.execute("UPDATE annotation SET play_count = 14 WHERE play_count = 13")  # and it can go on writing
    server.commit()
    server.close()


def test_nothing_is_left_behind(tmp_path, monkeypatch):
    import tempfile
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    others.read(str(kit.strawberry(tmp_path / "db")))
    with pytest.raises(ValueError):
        others.read(str(NOT_A_LIBRARY["a database cut short"](tmp_path / "bad")))
    assert not list(temporary.iterdir())


# ---------- finding them ----------

def test_the_usual_places(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(others, "SYSTEM", "Linux")
    kit.strawberry(tmp_path / ".local/share/strawberry/strawberry/strawberry.db")
    kit.clementine(tmp_path / ".var/app/org.clementine_player.Clementine/config/Clementine/clementine.db")
    for version in (60, 82, 131):
        kit.kodi(tmp_path / f".kodi/userdata/Database/MyMusic{version}.db")
    kit.musicbee(tmp_path / "Music/MusicBee/iTunes Music Library.xml")
    (tmp_path / ".local/share/rhythmbox").mkdir(parents=True)  # nothing in it
    found = {c.app: c.path for c in others.discover()}
    assert found.keys() == {"strawberry", "clementine", "kodi", "musicbee"}
    assert found["kodi"].endswith("MyMusic131.db")


# ---------- as a source ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return Api(Settings(tmp_path / "settings.json"), thumbnail_dir=tmp_path / "thumbs", store_path=tmp_path / "library.sqlite")


def ask(api, method, **args):
    result = api.call(method, args)
    assert "error" not in result, result["error"]
    return result


def recap(api, start=None, end=None):
    report = ask(api, "analyze", period={"start": start, "end": end})["report"]
    return {song["title"]: song["plays"] for song in report["songs"] if song["plays"]}


def touch(path, at):
    os.utime(path, (at, at))


@pytest.mark.parametrize("app", {**KNOWN, **UNKNOWN})
def test_connecting_and_recapping(app, api, tmp_path):
    path = {**KNOWN, **UNKNOWN}[app](tmp_path / "db")
    added = ask(api, "add_library", path=str(path), kind="others")
    [source] = ask(api, "library")["sources"]
    assert (source["kind"], source["mode"]) == (app if app in KNOWN else "other", "database")
    assert added["tracks"] == len(SONGS) and added["plays"] == sum(s.plays for s in SONGS)
    logged = 8 if app in ("navidrome", "mediamonkey") else 0  # of each of the five played songs
    assert recap(api) == {s.title: max(s.plays, logged) for s in SONGS if s.plays}
    assert api.settings["setup_done"]


def test_looking_before_connecting(api, tmp_path):
    seen = ask(api, "look_at_library", path=str(kit.elisa(tmp_path / "elisaDatabase.db")))
    assert (seen["app"], seen["name"], seen["sure"]) == ("other", "elisaDatabase.db", False)
    assert [(s["title"], s["plays"]) for s in seen["songs"]] == [
        ("Airbag", 12), ("Jóga", 7), ("上を向いて歩こう", 5), ("Lucky", 3), ("Don't Stop", 1)]
    seen = ask(api, "look_at_library", path=str(kit.scrobbles_csv(tmp_path / "history.csv")))
    assert [s["title"] for s in seen["songs"]] == [s.title for s, _ in LISTENS[:-6:-1]]
    assert seen["songs"][0]["at"] == LISTENS[-1][1] and seen["listens"] == 40
    assert not ask(api, "library")["sources"]


def test_playing_more_and_reading_again(api, tmp_path):
    path = kit.strawberry(tmp_path / "strawberry.db")
    then = NOW - 90 * 86_400
    touch(path, then)
    ask(api, "add_library", path=str(path), kind="others")
    assert ask(api, "refresh_readings")["new"] == 0
    more = [Song(**{**s.__dict__, "plays": s.plays + 4}) if s.title == "Jóga" else s for s in SONGS]
    path.unlink()
    kit.strawberry(path, more)
    touch(path, NOW)
    assert ask(api, "refresh_readings")["new"] == 1
    day = lambda at: datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d")
    assert recap(api, day(then), day(NOW)) == {"Jóga": 4}


def test_the_same_counts_arent_kept_over_and_over(api, tmp_path):
    """A server writes to its database all day long, whether or not anything was played."""
    path = kit.jellyfin(tmp_path / "jellyfin.db")
    touch(path, NOW - 5 * 86_400)
    ask(api, "add_library", path=str(path), kind="others")
    for minutes in (10, 20, 30):
        touch(path, NOW - 5 * 86_400 + minutes * 60)
        assert ask(api, "refresh_readings") == {"new": 0, "listens": 0, "problems": []}
    touch(path, NOW)  # but once in a while, so a period's ends have one near them
    assert ask(api, "refresh_readings")["new"] == 1
    assert len(ask(api, "library")["readings"]) == 2


def test_forgotten_listens_come_back(api, tmp_path):
    """Dev space: "forget listens", then read the file again."""
    path = kit.navidrome(tmp_path / "navidrome.db")
    source = ask(api, "add_library", path=str(path), kind="others")["source"]["id"]
    assert ask(api, "forget_plays", source_id=source)["deleted"] == 40
    assert ask(api, "refresh_readings")["listens"] == 40


def test_an_old_copy_put_back(api, tmp_path):
    path = kit.strawberry(tmp_path / "strawberry.db")
    touch(path, NOW - 9 * 86_400)
    ask(api, "add_library", path=str(path), kind="others")
    old = path.read_bytes()
    path.unlink()
    kit.strawberry(path, [Song(**{**s.__dict__, "plays": s.plays + 1}) for s in SONGS])
    touch(path, NOW)
    assert ask(api, "refresh_readings")["new"] == 1
    path.write_bytes(old)
    touch(path, NOW - 9 * 86_400)
    assert ask(api, "refresh_readings") == {"new": 0, "listens": 0, "problems": []}
    assert recap(api)["Airbag"] == 13


def test_a_log_grows_and_follows_renames(api, tmp_path):
    path = kit.navidrome(tmp_path / "navidrome.db")
    touch(path, NOW - 60)
    ask(api, "add_library", path=str(path), kind="others")
    db = sqlite3.connect(path)
    airbag = db.execute("SELECT id FROM media_file WHERE title = 'Airbag'").fetchone()[0]
    db.execute("INSERT INTO scrobbles (media_file_id, user_id, submission_time) VALUES (?, ?, ?)", (airbag, ME, NOW))
    db.execute("UPDATE annotation SET play_count = play_count + 1 WHERE item_id = ? AND item_type = 'media_file'", (airbag,))
    db.execute("UPDATE media_file SET title = 'Lucky (Live)' WHERE title = 'Lucky'")
    db.commit()
    db.close()
    assert ask(api, "refresh_readings")["listens"] == 1
    plays = recap(api)
    assert plays["Airbag"] == 13 and plays["Lucky (Live)"] == 8 and "Lucky" not in plays
    assert ask(api, "refresh_readings") == {"new": 0, "listens": 0, "problems": []}


def test_what_the_app_forgot_is_kept(api, tmp_path):
    path = kit.navidrome(tmp_path / "navidrome.db")
    ask(api, "add_library", path=str(path), kind="others")
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM scrobbles WHERE submission_time < ?", (NOW - 20 * 86_400,))
    db.close()
    ask(api, "refresh_readings")
    assert ask(api, "library")["sources"][0]["play_count"] == len(LISTENS)


def test_moving_to_another_time_zone_doesnt_double_a_history(api, tmp_path, monkeypatch):
    """Times without a zone are this computer's: read as another moment once it's in another one."""
    path = tmp_path / "history.csv"
    lines = ["Played at,Title,Artist"] + [f"{kit._local(at)},\"{s.title}\",{s.artist}" for s, at in LISTENS]
    path.write_text("\n".join(lines), encoding="utf-8")
    ask(api, "add_library", path=str(path), kind="others")
    monkeypatch.setenv("TZ", "Europe/Paris")
    time.tzset()
    path.write_text("\n".join(lines + ["2026-12-02 10:00:00,Airbag,Radiohead"]), encoding="utf-8")
    assert ask(api, "refresh_readings")["listens"] == 1
    assert ask(api, "library")["sources"][0]["play_count"] == len(LISTENS) + 1


@pytest.mark.parametrize("app", ["navidrome", "jellyfin"])
def test_several_people_on_one_server(app, api, tmp_path):
    path = str(KNOWN[app](tmp_path / "server.db", others=[(SONGS[0], 100), (SONGS[1], 50)]))
    seen = ask(api, "look_at_library", path=path)
    assert [(p["id"], p["name"]) for p in seen["people"]] == [(SOMEONE, "Someone"), (ME, "Me")]
    assert "whose" in api.call("add_library", {"path": path, "kind": "others"})["error"].lower()
    ask(api, "add_library", path=path, kind="others", person=ME)
    assert recap(api)["Airbag"] == 12
    [source] = ask(api, "library")["sources"]
    assert source["person"] == "Me"
    # Someone else's plays aren't mixed into the ones that are there.
    assert "Me" in api.call("add_library", {"path": path, "kind": "others", "person": SOMEONE})["error"]


def test_a_server_that_gets_a_second_listener_later(api, tmp_path):
    path = kit.jellyfin(tmp_path / "jellyfin.db")
    touch(path, NOW - 9 * 86_400)
    ask(api, "add_library", path=str(path), kind="others")
    path.unlink()
    kit.jellyfin(path, others=[(SONGS[0], 100)])
    touch(path, NOW)
    assert ask(api, "refresh_readings")["problems"] == []
    assert recap(api)["Airbag"] == 12


def test_kodi_after_an_update(api, tmp_path):
    """A new Kodi copies its music database to one with a higher number, and leaves the old one."""
    path = kit.kodi(tmp_path / "MyMusic82.db")
    touch(path, NOW - 9 * 86_400)
    ask(api, "add_library", path=str(path), kind="others")
    kit.kodi(tmp_path / "MyMusic131.db", [*SONGS, Song("New", "Someone", plays=2)])
    assert ask(api, "refresh_readings")["new"] == 1
    assert recap(api)["New"] == 2
    [source] = ask(api, "library")["sources"]
    assert source["path"].endswith("MyMusic131.db")


def test_an_unknown_app_that_changed_its_tables(api, tmp_path):
    """What was confirmed is what's read: nothing is guessed anew behind the person's back."""
    path = kit.elisa(tmp_path / "elisa.db")
    ask(api, "add_library", path=str(path), kind="others")
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE TracksData RENAME COLUMN PlayCounter TO Times")
    db.close()
    [problem] = ask(api, "refresh_readings")["problems"]
    assert "elisa.db" in problem["error"] and "connect it again" in problem["error"]
    assert recap(api)["Airbag"] == 12


def test_a_database_that_isnt_there(api, tmp_path):
    path = kit.strawberry(tmp_path / "strawberry.db")
    ask(api, "add_library", path=str(path), kind="others")
    path.unlink()
    assert "Can't reach" in ask(api, "refresh_readings")["problems"][0]["error"]
    assert "Can't find" in api.call("add_library", {"path": str(path), "kind": "others"})["error"]
    assert len(ask(api, "library")["sources"]) == 1


def test_files_that_have_a_reader_already(api, tmp_path):
    """iTunes' format goes to its reader; the ones with an entry of their own say so."""
    folder = tmp_path / "MusicBee"
    folder.mkdir()
    (folder / "MusicBeeLibrary.mbl").write_bytes(b"x")
    path = str(kit.musicbee(folder / "iTunes Music Library.xml"))
    assert ask(api, "look_at_library", path=path)["app"] == "musicbee"
    ask(api, "add_library", path=path, kind="others")
    itunes = str(kit.musicbee(tmp_path / "iTunes Library.xml"))
    ask(api, "add_library", path=itunes, kind="others")
    assert [(s["kind"], s["mode"], s["name"]) for s in ask(api, "library")["sources"]] == [
        ("musicbee", "file", "MusicBee"), ("itunes", "file", "iTunes")]
    foobar = write_foobar_export(tmp_path / "foobar.xml", [Statistic("A", ["C:\\One.mp3"], count=2)])
    assert "Choose foobar2000" in api.call("look_at_library", {"path": str(foobar)})["error"]
    spotify = tmp_path / "Streaming_History_Audio_2024.json"
    spotify.write_text(json.dumps([{"ts": "2024-01-01T00:00:00Z", "ms_played": 200_000, "spotify_track_uri": "spotify:track:1",
                                    "master_metadata_track_name": "x", "master_metadata_album_artist_name": "y"}]))
    assert "Choose Spotify" in api.call("look_at_library", {"path": str(spotify)})["error"]


@pytest.mark.parametrize("app, warned", [("strawberry", True), ("jellyfin", False)])
def test_drives_only_matter_to_apps_on_this_computer(app, warned, api, tmp_path, monkeypatch):
    """A server's songs are on the server: /media/music there is no drive to plug in here."""
    from tunesback.art import locations
    monkeypatch.setattr(locations, "SYSTEM", "Linux")
    path = KNOWN[app](tmp_path / "db")
    with sqlite3.connect(path) as db:
        if app == "strawberry":
            db.execute("UPDATE songs SET url = replace(url, 'file:///home/me/', 'file:///mnt/nowhere/')")
    db.close()
    ask(api, "add_library", path=str(path), kind="others")
    assert bool(ask(api, "missing_drives")["drives"]) == warned


# ---------- anything at all ----------

number = itertools.count()

words = st.text(st.characters(blacklist_categories=("Cs", "Cc", "Zl", "Zp", "Zs")), min_size=1, max_size=12)
some_songs = st.lists(st.builds(Song, title=words, artist=words, album=words, seconds=st.integers(30, 900),
                                plays=st.integers(0, 5000), year=st.integers(1950, 2026)),
                      min_size=1, max_size=12, unique_by=lambda s: (s.title.casefold(), s.artist.casefold().replace(";", ","), s.album.casefold())
                      ).filter(lambda songs: any(s.plays for s in songs))


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(songs=some_songs, app=st.sampled_from(["strawberry", "clementine", "kodi", "mediamonkey", "elisa", "banshee", "json"]))
def test_any_library_comes_out_as_it_went_in(songs, app, tmp_path):
    path = tmp_path / f"file{next(number)}"
    {**KNOWN, **UNKNOWN}[app](path, songs, **({"listens": []} if app == "mediamonkey" else {}))
    artist = lambda s: s.artist.replace(";", ",") if app == "mediamonkey" else s.artist  # it writes "A; B" for two
    assert sorted(counts(others.read(str(path))).items()) == sorted(((s.title, artist(s), s.album), s.plays) for s in songs)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(app=st.sampled_from(sorted({**KNOWN, **UNKNOWN})), damage=st.lists(st.tuples(st.floats(0, 1), st.binary(min_size=1, max_size=40)),
                                                                         max_size=6), cut=st.floats(0.05, 1))
def test_a_damaged_file_is_read_or_refused(app, damage, cut, tmp_path):
    """Never anything else: no crash, and no hang."""
    path = {**KNOWN, **UNKNOWN}[app](tmp_path / f"file{next(number)}")
    content = bytearray(path.read_bytes())
    for at, scribble in damage:
        start = int(at * (len(content) - 1))
        content[start:start + len(scribble)] = scribble
    path.write_bytes(content[:int(len(content) * cut)])
    try:
        others.read(str(path))
    except ValueError as refused:
        assert str(refused)
