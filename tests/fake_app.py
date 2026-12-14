"""TunesBack against fake online services, in a throwaway home: try Last.fm, ListenBrainz and
Spotify without an account, and without touching your own settings or library.

    python -m tests.fake_app             # in your browser
    python -m tests.fake_app --window    # in the desktop window
    python -m tests.fake_app --home DIR --port 8790 --no-open   # how the end-to-end test runs it

Set-up then finds the test iTunes library on its own, and accepts:
  Last.fm       "demo" (also "nobody", who doesn't exist, and "private", who hides their listening)
  ListenBrainz  "demo"
  Spotify       the folder printed below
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
from datetime import datetime, timezone
from pathlib import Path

from .fakes import LASTFM_KEY, TEST_LIBRARY, fake_lastfm, fake_listenbrainz, listening, write_spotify_export

USER = "demo"
UTC = timezone.utc
START, END = datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
LASTFM_FROM = int(datetime(2024, 3, 1, tzinfo=UTC).timestamp())
LISTENBRAINZ_FROM = int(datetime(2025, 6, 1, tzinfo=UTC).timestamp())
SPOTIFY_UNTIL = int(datetime(2025, 1, 1, tzinfo=UTC).timestamp())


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
    return {
        "listens": listens,
        "lastfm": [l for l in listens if l.ts >= LASTFM_FROM],
        "listenbrainz": [l for l in listens if l.ts >= LISTENBRAINZ_FROM],
        "spotify": [l for l in listens if l.ts < SPOTIFY_UNTIL],
        "library": library,
        "spotify_path": spotify,
    }


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.fake_app", description=__doc__.splitlines()[0])
    parser.add_argument("--home", type=Path, help="keep TunesBack's settings and library here (default: a new temporary folder)")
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
    from tunesback.sources import lastfm, listenbrainz

    lastfm.API = lastfm_service.url
    listenbrainz.API = listenbrainz_service.url
    os.environ["TUNESBACK_LASTFM_API_KEY"] = LASTFM_KEY

    info = {
        "home": str(home), "library": str(data["library"]), "spotify": str(data["spotify_path"]), "user": USER,
        "lastfm_url": lastfm_service.url, "listenbrainz_url": listenbrainz_service.url,
        "plays": {"lastfm": len(data["lastfm"]), "listenbrainz": len(data["listenbrainz"]),
                  "spotify": len(data["spotify"]), "unique": len(data["listens"])},
    }
    (home / "fake_app.json").write_text(json.dumps(info, indent=1))
    print(f"""Fake services for TunesBack (home: {home})
  iTunes        set-up finds {data['library']}
  Last.fm       "{USER}": {info['plays']['lastfm']} scrobbles (also "nobody" and "private")
  ListenBrainz  "{USER}": {info['plays']['listenbrainz']} listens
  Spotify       {data['spotify_path']}: {info['plays']['spotify']} listens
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
