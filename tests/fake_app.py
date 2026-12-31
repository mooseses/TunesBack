"""TunesBack against fake online services, in a throwaway home: try Last.fm, ListenBrainz and
Spotify without an account, and without touching your own settings or library.

    python -m tests.fake_app             # in your browser
    python -m tests.fake_app --window    # in the desktop window
    python -m tests.fake_app --nas       # with an iTunes library whose songs are on a NAS that isn't connected
    python -m tests.fake_app --nas-flatpak   # the same for the Flatpak on KDE, with a library of exports on the NAS too
    python -m tests.fake_app --home DIR --port 8790 --no-open   # how the end-to-end test runs it

Set-up then finds the test iTunes library and a Rockbox player on its own, and accepts:
  Last.fm       "demo" (also "nobody", who doesn't exist, and "private", who hides their listening)
  ListenBrainz  "demo"
  Spotify       the folder printed below
  foobar2000    the statistics export printed below
  Plex          signs in by itself after a moment; its server has the listens of 2022
  Others        finds Strawberry's library, and reads the two files printed below
They hold one person's listening in 2024 and 2025: Spotify through 2024, Last.fm from March 2024,
ListenBrainz alongside it from June 2025. Where they overlap, each listen should count once.
DIR/fake_app.json says where everything is and how many listens each source has.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from . import databases
from .conftest import track, write_library
from .fakes import LASTFM_KEY, TEST_LIBRARY, fake_lastfm, fake_listenbrainz, listening, write_spotify_export
from .fake_plex import FakePlex
from .players import RockboxPlayer, Song, Statistic, touch, write_foobar_export, write_mp3

USER = "demo"
UTC = timezone.utc
START, END = datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
LASTFM_FROM = int(datetime(2024, 3, 1, tzinfo=UTC).timestamp())
LISTENBRAINZ_FROM = int(datetime(2025, 6, 1, tzinfo=UTC).timestamp())
SPOTIFY_UNTIL = int(datetime(2025, 1, 1, tzinfo=UTC).timestamp())
PLEX_COUNTED = 12  # plays the Plex server has no date for


def use_home(home: Path) -> None:
    """Point TunesBack's settings, library and logs at `home`, on every system."""
    os.environ.update({
        "HOME": str(home), "USERPROFILE": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"), "XDG_DATA_HOME": str(home / ".local"),
        "APPDATA": str(home / "AppData" / "Roaming"), "LOCALAPPDATA": str(home / "AppData" / "Local"),
    })


def prepare(home: Path) -> dict:
    """The test library where set-up looks for one, a Spotify download, and the listening for the
    fakes. Returns what fake_app.json describes."""
    library = home / "Music" / "iTunes" / "iTunes Music Library.xml"
    library.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(TEST_LIBRARY, library)
    listens = listening(2400, START, END)
    spotify = write_spotify_export([l for l in listens if l.ts < SPOTIFY_UNTIL], home / "Downloads" / "Spotify Extended Streaming History")
    player, player_listens = prepare_player(home / "Players" / "IPOD")
    foobar, foobar_plays = prepare_foobar(home)
    others = {
        "strawberry": databases.strawberry(home / ".local" / "share" / "strawberry" / "strawberry" / "strawberry.db"),
        "elisa": databases.elisa(home / "Downloads" / "elisaDatabase.db"),
        "navidrome": databases.navidrome(home / "Downloads" / "navidrome.db", others=[(databases.SONGS[0], 100)]),
    }
    plex_listens = listening(400, START.replace(year=2022), START.replace(year=2023), seed=11)
    return {
        "player": player, "player_listens": player_listens, "foobar": foobar, "foobar_plays": foobar_plays,
        "listens": listens, "plex": plex_listens,
        "lastfm": [l for l in listens if l.ts >= LASTFM_FROM],
        "listenbrainz": [l for l in listens if l.ts >= LISTENBRAINZ_FROM],
        "spotify": [l for l in listens if l.ts < SPOTIFY_UNTIL],
        "library": library,
        "spotify_path": spotify,
        "others": {app: str(path) for app, path in others.items()},
    }


# 2023, before the online services' listening, so the two never mix.
PLAYER_SONGS = [
    Song("/Music/Radiohead/OK Computer/01 - Airbag.mp3", "Airbag", "Radiohead", "OK Computer", genre="Rock", year=1997),
    Song("/Music/Radiohead/OK Computer/04 - Exit Music (For a Film).mp3", "Exit Music (For a Film)", "Radiohead",
         "OK Computer", genre="Rock", year=1997, length_ms=264_000),
    Song("/Music/Björk/Homogenic/03 - Jóga.mp3", "Jóga", "Björk", "Homogenic", genre="Electronic", year=1997),
    Song("/Music/Portishead/Dummy/04 - Glory Box.mp3", "Glory Box", "Portishead", "Dummy", genre="Trip Hop", year=1994),
]


def prepare_player(root: Path) -> tuple[RockboxPlayer, int]:
    """A Rockbox player that has been through it all: some listens scrobbled and uploaded long
    ago (only playback_old.log remembers the last batch), some in .scrobbler.log, some still in
    the playback log."""
    player = RockboxPlayer(root)
    player.add_files([Song(**s.__dict__) for s in PLAYER_SONGS])
    start = datetime(2023, 2, 1, 19, 0)
    for day in range(60):
        for i in range(3):
            song = player.songs[(day + i) % len(player.songs)]
            player.play(song, start + timedelta(days=day, minutes=6 * i))
        if day in (20, 40):
            player.run_scrobbler_plugin()
        if day == 20:
            player.upload_scrobbles()
    player.update_database()
    # The first three weeks were uploaded and deleted, and the plugin's second run wrote over
    # playback_old.log: the player no longer has them.
    return player, len(player.played) - 21 * 3


def prepare_foobar(home: Path) -> tuple[Path, int]:
    """A foobar2000 statistics export, for music files in ~/Music."""
    stats = []
    for i, song in enumerate(PLAYER_SONGS):
        file = home / "Music" / "foobar2000" / song.path.lstrip("/")
        file.parent.mkdir(parents=True, exist_ok=True)
        write_mp3(file, song)
        stats.append(Statistic(f"{i:016x}", [str(file)], count=5 * (i + 1), last=datetime(2023, 3, 1)))
    export = write_foobar_export(home / "Music" / "foobar2000 statistics.xml", stats)
    touch(export, datetime(2023, 4, 1))
    return export, sum(s.count for s in stats)


def put_songs_on_a_nas(home: Path, library: Path) -> Path:
    """Replace the library with one whose songs are on a NAS, and stand in for KDE and the NAS:
    signing in as USER works. Returns the table of mounted drives; empty it to disconnect."""
    from tunesback.app import connect
    from tunesback.art import locations

    share = home / "NAS" / "My Music"
    songs = []
    for i in range(1, 13):
        folder = share / "Music" / f"Album {i}"
        folder.mkdir(parents=True)
        (folder / "song.m4a").touch()
        Image.new("RGB", (300, 300), f"hsl({i * 30}, 60%, 50%)").save(folder / "cover.jpg")
        songs.append(track(i, f"Song {i}", f"Artist {i}", f"Album {i}", plays=60 - i,
                           Location=f"file://localhost//HomeNAS/My%20Music/Music/Album%20{i}/song.m4a"))
    write_library(library, songs)
    mounts = home / "mounts"
    mounts.touch()
    signed_in = set()

    def dbus(service, path, interface, method, *args):
        address = urlsplit(args[0][0] if method == "ShowFolders" else args[0])
        if method == "ShowFolders":
            signed_in.add(address.username)
        elif address.username == USER and USER in signed_in:
            mounts.write_text(f"//homenas.local/My\\040Music {str(share).replace(' ', chr(92) + '040')} cifs ro 0 0\n")
        else:
            raise OSError("KIOFuse failed to mount: Operation not permitted")

    os.environ["XDG_CURRENT_DESKTOP"] = "KDE"
    connect.SYSTEM = locations.SYSTEM = "Linux"
    connect._reachable = lambda host: f"{host}.local"
    connect._dbus = dbus
    locations.MOUNTS = str(mounts)
    return mounts


def put_a_library_on_a_nas(home: Path) -> Path:
    """The Flatpak on KDE, after a new login: its library's exports and songs are on a NAS that TunesBack has to open
    itself. USER's password is "secret". Returns the file that says the password store is locked, when it's there."""
    import tunesback.shares as shares
    from tunesback.app import connect, sign_ins
    from tunesback.app.api import Api
    from tunesback.app.settings import Settings
    from tunesback.art import locations

    from .fake_nas import FakeNas

    library = home / "library.xml"
    put_songs_on_a_nas(home, library)
    nas = FakeNas(home / "NAS", user=USER)
    exports = nas.folder / "My Music" / "Exports"
    exports.mkdir()
    library.rename(exports / "2024.xml")
    locked = home / "locked"

    def app_secret() -> bytes:
        if locked.exists():
            raise OSError("Locked")
        return b"s" * 64

    shares._client = lambda: nas
    connect.IN_FLATPAK, connect.find, sign_ins.app_secret = True, nas.find, app_secret
    # What KDE's file picker gave, which is gone since.
    run = home / "run"
    picked = run / "doc" / "1a2b" / "Exports"
    picked.parent.mkdir(parents=True)
    picked.symlink_to(exports)
    locations.runtime_dir = lambda: str(run)

    def getxattr(path, name):
        os.stat(path)
        return b"/run/user/1000/kio-fuse-AbCd/smb/homenas.local/My Music/Exports"
    os.getxattr = getxattr
    Api(Settings()).call("add_library", {"path": str(picked)})
    picked.unlink()
    return locked


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.fake_app", description=__doc__.splitlines()[0])
    parser.add_argument("--home", type=Path, help="keep TunesBack's settings and library here (default: a new temporary folder)")
    parser.add_argument("--nas", action="store_true", help="put the iTunes library's songs on a NAS that isn't connected")
    parser.add_argument("--nas-flatpak", action="store_true", help="skip set-up: the Flatpak on KDE, with a library and its songs on a NAS")
    parser.add_argument("--exports", help="skip set-up: a library made of this folder of iTunes exports")
    parser.add_argument("--window", action="store_true", help="open the desktop window instead of a browser tab")
    parser.add_argument("--port", type=int, default=0, help="in the browser: port to listen on")
    parser.add_argument("--no-open", action="store_true", help="in the browser: don't open a tab")
    parser.add_argument("--debug", action="store_true", help="verbose logging and web inspector")
    args = parser.parse_args()

    home = args.home or Path(tempfile.mkdtemp(prefix="tunesback-fake-"))
    home.mkdir(parents=True, exist_ok=True)
    home = home.resolve()
    use_home(home)
    data = prepare(home)

    lastfm_service = fake_lastfm(data["lastfm"])
    listenbrainz_service = fake_listenbrainz(data["listenbrainz"], user=USER)
    fake_plex = FakePlex(data["plex"])
    fake_plex.approves_after = 2
    fake_plex.counted = {(data["plex"][0].name, data["plex"][0].artist, data["plex"][0].album): PLEX_COUNTED}
    from tunesback.sources import lastfm, listenbrainz, plex, rockbox

    lastfm.API = lastfm_service.url
    rockbox._mount_points = lambda: [str(data["player"].root.parent / "USB STICK"), str(data["player"].root)]
    listenbrainz.API = listenbrainz_service.url
    plex.PLEX_TV, plex.SIGN_IN_PAGE = fake_plex.tv.url, fake_plex.tv.url + "auth#?"
    os.environ["TUNESBACK_LASTFM_API_KEY"] = LASTFM_KEY

    if args.exports:
        from tunesback.app.api import Api
        from tunesback.app.settings import Settings

        api = Api(Settings())
        api.call("add_library", {"path": args.exports})
        api.store.close()

    info = {
        "home": str(home), "library": str(data["library"]), "spotify": str(data["spotify_path"]), "user": USER,
        "lastfm_url": lastfm_service.url, "listenbrainz_url": listenbrainz_service.url,
        "plex_url": fake_plex.server.url,
        "plays": {"lastfm": len(data["lastfm"]), "listenbrainz": len(data["listenbrainz"]),
                  "spotify": len(data["spotify"]), "unique": len(data["listens"]),
                  "rockbox": data["player_listens"], "foobar2000": data["foobar_plays"],
                  "plex": len(data["plex"]), "plex_counted": PLEX_COUNTED},
        "player": str(data["player"].root), "foobar2000": str(data["foobar"]), "others": data["others"],
    }
    if args.nas:
        info["mounts"] = str(put_songs_on_a_nas(home, data["library"]))
    if args.nas_flatpak:
        info["locked"] = str(put_a_library_on_a_nas(home))
    (home / "fake_app.json").write_text(json.dumps(info, indent=1))
    print(f"""Fake services for TunesBack (home: {home})
  iTunes        set-up finds {data['library']}
  Last.fm       "{USER}": {info['plays']['lastfm']} scrobbles (also "nobody" and "private")
  ListenBrainz  "{USER}": {info['plays']['listenbrainz']} listens
  Spotify       {data['spotify_path']}: {info['plays']['spotify']} listens
  Rockbox       set-up finds {info['player']}: {info['plays']['rockbox']} listens (2023)
  foobar2000    {info['foobar2000']}: {info['plays']['foobar2000']} plays
  Plex          {info['plays']['plex']} listens (2022)
  Others        set-up finds {info['others']['strawberry']};
                also {info['others']['elisa']} and {info['others']['navidrome']}
  Together      {info['plays']['unique']} listens, each counted once""", flush=True)

    from tunesback.__main__ import main as tunesback

    argv = ["--debug"] if args.debug else []
    if not args.window:
        argv += ["--browser", "--port", str(args.port)] + (["--no-open"] if args.no_open else [])
    try:
        tunesback(argv)
    finally:
        lastfm_service.close()
        listenbrainz_service.close()
        if not args.home:
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
