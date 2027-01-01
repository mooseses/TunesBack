"""Everything the interface can ask the Python side to do.

Each public method takes JSON-compatible arguments and returns a JSON-compatible
dict. Expected failures are returned as {"error": message}.
"""
from __future__ import annotations

import dataclasses
import getpass
import logging
import os
import platform
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from io import BytesIO
from pathlib import Path
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urlsplit

from .. import __version__, shares, updates
from ..version import parse as parse_version
from ..art import artwork, drives, locations
from ..art.artwork import ThumbnailCache
from ..cards import CardChoice, CardData, build_data, catalog, draw, normalize, plan, resolve_theme
from ..cards.layouts.base import FORMATS
from ..cards.registry import CARD_TYPES
from ..cards.themes import THEMES
from ..library import LibraryStore, ReadingResult, play_key
from ..cards import canvas as card_canvas
from ..cards.selftest import sample_data
from ..recap import NAMES, SCROBBLERS, build_recap, coverage, is_counter, listening_age, server_name, source_name
from ..sources import foobar2000, http, itunes_xml, lastfm, others, plex, rockbox, spotify
from ..sources.catalog import CATALOG
from ..sources.lastfm import LastFm
from ..sources.listenbrainz import ListenBrainz
from ..sources.plex import Plex
from ..sources.plays import Play, SourceError, SourceRemoved, Stopped, sync_history
from ..stats.listening_age import ListeningAge
from ..stats.report import Report, build_report
from . import connect, devtools, launch
from .settings import FLAGS, Settings, cache_dir, config_dir, configure_logging, data_dir, log_dir, where_it_is
from .sign_ins import SignIns

if TYPE_CHECKING:
    from .window import DesktopWindow

log = logging.getLogger(__name__)

WEBSITE = "https://github.com/mooseses/TunesBack"


def version_label() -> str:
    """For people: "2.0.0 Beta 1"."""
    version = parse_version(__version__)
    return version.display() if version else __version__


class UserError(Exception):
    """A problem to show to the user as-is."""


class Cancelled(Exception):
    pass


class Api:
    def __init__(self, settings: Settings, thumbnail_dir: Optional[Path] = None, store_path: Optional[Path] = None):
        self.settings = settings
        self.window: Optional["DesktopWindow"] = None  # None when running in a plain browser
        self._lock = threading.Lock()
        self._analysis_lock = threading.Lock()
        self._report: Optional[Report] = None
        self._report_version = 0
        self._age: Optional[tuple[tuple, Optional[ListeningAge]]] = None  # and what it was worked out from
        self._card_lock = threading.Lock()
        self._card_data: Optional[CardData] = None
        self._card_data_key: Optional[tuple] = None
        self._card_cache: OrderedDict[tuple, bytes] = OrderedDict()
        # Long jobs report progress on their own channel, so a sync in the
        # background and an analysis in the foreground don't mix.
        self._progress = {"analysis": {"running": False, "stage": ""}, "sync": {"running": False, "stage": ""}}
        self._cancel = {"analysis": threading.Event(), "sync": threading.Event()}
        self._sync_lock = threading.Lock()
        self._plex_sign_in: Optional[dict] = None  # the one under way: {"account", "code", "servers"}
        self._thumb_dir = thumbnail_dir or cache_dir() / "thumbnails"
        self._thumbs = ThumbnailCache(cache_dir=self._thumb_dir)
        artwork.REMOTE_CACHE = self._thumb_dir.parent / "covers"
        artwork.PRIVATE_COVER = self._plex_cover
        self._store_path = store_path or data_dir() / "library.sqlite"
        self._calls: deque = deque(maxlen=200)  # recent API calls, for the Dev space
        self._render_times: deque = deque(maxlen=60)
        self._apply_flags()
        self.store = LibraryStore(self._store_path)
        shares.FIND = connect.find
        self._sign_ins = SignIns(self._store_path.with_name("shares.json"))
        if connect.by_itself():
            self._sign_ins.load()
        self._migrate_snapshot_folder()

    # --- dispatch ---

    ACTIONS = frozenset({
        "state", "update_settings", "open_logs", "open_website", "open_url", "pick_folder", "pick_file", "progress", "cancel",
        "catalog", "discover", "look_at_library", "add_library", "move_library", "import_exports", "refresh_readings", "library", "remove_library",
        "missing_drives", "connect_drive",
        "add_account", "plex_sign_in", "plex_servers", "connect_plex", "import_history", "sync_sources", "set_lastfm_key",
        "dev_info", "dev_log", "dry_run_sync", "reset_sync", "forget_plays", "clear_caches",
        "window_set_controls_visible", "window_sidebar", "window_toggle_sidebar", "window_theme_changed", "reset_all", "check_updates",
        "coverage", "analyze", "artwork", "card_options", "cards", "save_cards", "restart",
        "window_info", "window_minimize", "window_toggle_maximize", "window_close",
        "window_start_move", "window_start_resize",
    })

    def call(self, method: str, args: dict[str, Any]) -> dict:
        if method not in self.ACTIONS:
            return {"error": f"Unknown action: {method}"}
        handler = getattr(self, method)
        started = time.perf_counter()
        try:
            result = handler(**args)
        except UserError as e:
            result = {"error": str(e)}
        except TypeError as e:
            log.exception("Bad arguments for %s", method)
            result = {"error": f"Bad request: {e}"}
        except Exception as e:  # keep the interface alive and leave a trace in the log
            log.exception("%s failed", method)
            result = {"error": f"Something went wrong: {e}"}
        if method not in ("dev_log", "progress"):
            self._calls.append({"at": time.strftime("%H:%M:%S"), "action": method,
                                "ms": round((time.perf_counter() - started) * 1000, 1),
                                "error": result.get("error") if isinstance(result, dict) else None})
        return result

    # --- app state ---

    def state(self) -> dict:
        return {
            "version": __version__,
            "version_label": version_label(),
            "prerelease": bool(parse_version(__version__) and parse_version(__version__).prerelease),
            "platform": platform.system(),
            "desktop": self.window is not None,
            "window": self.window.info() if self.window else None,
            "settings": self.settings.as_dict(),
            "from_store": updates.from_store(),
            "log_dir": str(where_it_is(log_dir(), "tunesback.log")),
        }

    def update_settings(self, changes: dict) -> dict:
        before = self.settings["debug_logging"]
        values = self.settings.update(changes)
        if values["debug_logging"] != before:
            configure_logging(values["debug_logging"])
        if "flags" in changes:
            self._apply_flags()
        if "theme" in changes and self.window is not None:
            self.window.set_theme(values["theme"])
        return {"settings": values}

    def _apply_flags(self) -> None:
        flags = self.settings["flags"]
        for name in http.SIMULATE:
            http.SIMULATE[name] = bool(flags.get(name))
        if card_canvas.GUIDES != bool(flags.get("card_guides")):
            card_canvas.GUIDES = bool(flags.get("card_guides"))
            with self._card_lock:
                self._card_cache.clear()

    def open_website(self) -> dict:
        launch.open_url(WEBSITE)
        return {"ok": True}

    # Pages the interface may open in the system browser (help for setting up sources, and Plex's sign-in page).
    LINK_HOSTS = ("www.last.fm", "www.spotify.com", "listenbrainz.org", "github.com", "app.plex.tv", "www.plex.tv")

    def open_url(self, url: str) -> dict:
        parts = urlsplit(str(url))
        if parts.scheme != "https" or parts.hostname not in self.LINK_HOSTS:
            raise UserError("TunesBack only opens its help pages.")
        launch.open_url(parts.geturl())
        return {"ok": True}

    def restart(self) -> dict:
        """Start a fresh copy of the app, then close this one (e.g. to apply the title bar setting)."""
        if self.window is None:
            raise UserError("Restart TunesBack to apply this change.")
        launch.start_another_copy()
        self.window.close()
        return {"ok": True}

    # --- window controls (custom title bar) ---

    def _window(self) -> "DesktopWindow":
        if self.window is None:
            raise UserError("Not available in the browser.")
        return self.window

    def window_info(self) -> dict:
        return {"window": self.window.info() if self.window else None}

    def window_minimize(self) -> dict:
        self._window().minimize()
        return {"ok": True}

    def window_toggle_maximize(self) -> dict:
        self._window().toggle_maximize()
        return {"ok": True}

    def window_close(self) -> dict:
        self._window().close()
        return {"ok": True}

    def window_start_move(self) -> dict:
        self._window().start_move()
        return {"ok": True}

    def window_start_resize(self, edge: str) -> dict:
        self._window().start_resize(edge)
        return {"ok": True}

    def open_logs(self) -> dict:
        log_dir().mkdir(parents=True, exist_ok=True)
        path = str(where_it_is(log_dir(), "tunesback.log"))
        launch.open_folder(path)
        return {"path": path}

    # --- choosing files ---

    def pick_folder(self) -> dict:
        if self.window is None:
            return {"path": None, "unsupported": True}
        return {"path": self.window.pick_folder()}

    def pick_file(self, kind: str = "itunes") -> dict:
        if self.window is None:
            return {"path": None, "unsupported": True}
        types = {"spotify": ("Spotify data (*.zip;*.json)",),
                 "foobar2000": ("Playback statistics (*.xml)",),
                 "others": ("All files (*.*)",)}.get(kind, ("Library exports (*.xml)",))
        return {"path": self.window.pick_file(types)}

    # --- set-up and library readings ---

    def catalog(self) -> dict:
        return {"sources": CATALOG, "lastfm_key": bool(self._lastfm_key()), "lastfm_key_url": lastfm.KEY_URL,
                "lastfm_key_info": self._key_info()}

    def discover(self, root: Optional[str] = None, kind: str = "itunes") -> dict:
        if kind == "rockbox":
            return {"candidates": [
                {"path": p.path, "kind": "player", "date": None, "size": None,
                 "note": " ".join(filter(None, [p.target, p.version])) or None, "logs": list(p.logs)}
                for p in rockbox.discover()
            ]}
        if kind == "others":
            return {"candidates": [{"path": c.path, "kind": "library", "app": c.app, "name": others.APPS[c.app].name}
                                   for c in others.discover()]}
        if root is not None:
            root = os.path.expanduser(root.strip())
            if not os.path.isdir(root):
                raise UserError("That folder doesn't exist, or the drive isn't connected.")
        return {"candidates": [
            {"path": c.path, "kind": c.kind, "date": c.date.isoformat() if c.date else None,
             "size": c.size, "note": c.note}
            for c in itunes_xml.discover(root)
        ]}

    def look_at_library(self, path: str, person: Optional[str] = None) -> dict:
        """What's in another app's file, before it's connected: a few songs, for the person to see that it was
        read right, and who listened when it's a server's."""
        path = os.path.expanduser((path or "").strip())
        kind = self._itunes_kind(path)
        if kind:
            return {"app": kind, "name": NAMES[kind], "sure": True, "people": [], "songs": [], "listens": 0}
        contents = self._contents(path, person)
        kind = contents.layout.app
        if contents.plays:
            newest = sorted(contents.plays, key=lambda p: -p.played_at)[:5]
            songs = [{"title": p.name, "artist": p.artist, "album": p.album, "at": p.played_at} for p in newest]
        else:
            tracks = contents.snapshot.tracks if contents.snapshot else []
            most = sorted(tracks, key=lambda t: (-t.play_count, t.name.casefold()))[:5]
            songs = [{"title": t.name, "artist": t.artist, "album": t.album, "plays": t.play_count} for t in most]
        return {"app": kind, "name": source_name({"kind": kind, "path": path, "mode": "database"}), "sure": contents.layout.sure,
                "people": [dataclasses.asdict(p) for p in contents.people], "songs": songs, "listens": len(contents.plays)}

    def _itunes_kind(self, path: str) -> Optional[str]:
        """Whose library this is, when it's in iTunes' format (MusicBee writes one too)."""
        if not os.path.isfile(path):
            raise UserError("Can't find that file. Is the drive connected?")
        try:
            return others.itunes_kind(path)
        except OSError as e:
            raise UserError(f"Can't open that file: {e}") from e

    def _contents(self, path: str, person: Optional[str]) -> others.Contents:
        try:
            return others.read(others.newest(path), person)
        except ValueError as e:
            raise UserError(str(e)) from e
        except OSError as e:
            raise UserError(f"Can't open that file: {e}") from e

    def _add_other(self, path: str, person: Optional[str]) -> dict:
        """Connect another app's own file."""
        kind = self._itunes_kind(path)
        if kind:
            return self.add_library(path, kind=kind)
        path = others.newest(path)
        contents = self._contents(path, person)
        layout = contents.layout
        if contents.people and contents.snapshot is None and not contents.plays:
            raise UserError("Several people listen there. Choose whose plays to add.")
        chosen = next((p for p in contents.people if p.id == person), contents.people[0] if contents.people else None)
        source = self.store.source(self.store.add_source(layout.app, "database", path, "local")["id"])
        before = source["options"].get("database") or {}
        if chosen and before.get("person") not in (None, chosen.id):
            raise UserError(f"{source_name(source)} is connected for {before['listener']} already. Remove it on the Services "
                            f"page first, to have {chosen.name}'s plays instead.")
        self.store.set_options(source["id"], database={
            "person": chosen.id if chosen else None, "listener": chosen.name if chosen else None,
            # An app TunesBack knows can change its tables: it's looked at anew each time.
            "layout": dataclasses.asdict(layout) if layout.app == others.OTHER else None})
        results = self.store.read_database(source["id"], contents)
        self.settings.update({"setup_done": True})
        tracks = contents.snapshot.tracks if contents.snapshot else []
        return {"source": self._source_json(source["id"]), "listens": sum(r.plays for r in results),
                "readings": sum(1 for r in results if r.reading), "tracks": len(tracks) or None,
                "plays": sum(t.play_count for t in tracks) or None}

    def add_library(self, path: str, location: str = "local", kind: str = "itunes", person: Optional[str] = None) -> dict:
        """Remember a library (file or folder of exports, a player, or another app's file) and take its
        first reading. `person`: whose plays, from a server that several people use."""
        path = os.path.expanduser((path or "").strip())
        if kind == "rockbox":
            return self._add_player(path)
        if kind == "others":
            return self._add_other(path, person)
        if kind not in ("itunes", "musicbee", "foobar2000"):
            raise UserError("Unknown kind of library.")
        location = "network" if location == "network" else "local"
        source = self.store.add_source(kind, self._library_mode(path, kind), path, location)
        results = self.store.refresh(source["id"])
        errors = [r.error for r in results if r.status == "error"]
        readings = [r.reading for r in results if r.reading]
        if not readings:
            if source["new"]:  # one that was there already keeps its history
                self.store.remove_source(source["id"])
            raise UserError(errors[0] if errors else "TunesBack couldn't read that library.")
        self.settings.update({"setup_done": True})
        latest = max(readings, key=lambda r: r["date"])
        return {"source": self._source_json(source["id"]), "readings": len(readings),
                "tracks": latest["track_count"], "plays": latest["total_plays"]}

    @staticmethod
    def _library_mode(path: str, kind: str) -> str:
        """"folder" or "file": which of them the exports at a path are."""
        fmt = foobar2000 if kind == "foobar2000" else itunes_xml
        if shares.isdir(path):
            if not fmt.scan_folder(path):
                raise UserError("There are no foobar2000 statistics exports in that folder." if kind == "foobar2000"
                                else "There are no library exports in that folder.")
            return "folder"
        if shares.isfile(path):
            try:
                with shares.open_file(path) as f:
                    header = f.read(16 * 1024)
            except OSError as e:
                raise UserError(f"Can't open that file: {e}") from e
            if kind == "foobar2000" and not foobar2000.is_statistics_export(header):
                raise UserError("That file isn't a foobar2000 statistics export. In foobar2000, choose "
                                "Library → Playback Statistics → Export statistics.")
            if kind != "foobar2000" and not itunes_xml.is_library_export(header):
                raise UserError("That file isn't an iTunes or Apple Music library export.")
            return "file"
        raise UserError("Can't find that file or folder. Is the drive connected?")

    def _add_player(self, path: str) -> dict:
        root = rockbox.find_root(path)
        if root is None:
            raise UserError("That isn't a Rockbox player: there's no .rockbox folder on it. "
                            "Connect the player and choose its drive.")
        source = self.store.add_source("rockbox", "device", root, "device")
        results = self.store.refresh(source["id"])
        listens = sum(r.plays for r in results)
        readings = [r.reading for r in results if r.reading]
        info = self._source_json(source["id"])
        if not info["play_count"] and not readings:
            if source["new"]:  # one that was there already keeps its history
                self.store.remove_source(source["id"])
            raise UserError("TunesBack found Rockbox, but nothing on it records your listening yet. Turn on "
                            "Settings → Playback Settings → Logging (Rockbox 4), or the database's “Gather "
                            "runtime data”, play some music, then try again.")
        self.settings.update({"setup_done": True})
        latest = max(readings, key=lambda r: r["date"]) if readings else None
        return {"source": info, "listens": listens, "readings": len(readings),
                "tracks": latest["track_count"] if latest else None, "plays": latest["total_plays"] if latest else None,
                "undated": (info.get("player") or {}).get("undated", 0)}

    def import_exports(self, folder: str, source_id: Optional[int] = None) -> dict:
        """Add a folder of older exports as history for a library."""
        folder = os.path.expanduser((folder or "").strip())
        if source_id is None:
            sources = sorted((s for s in self.store.sources() if s["kind"] in ("itunes", "foobar2000")),
                             key=lambda s: s["kind"] != "itunes")
            if not sources:
                return self.add_library(folder)
            # A folder of foobar2000 exports goes to foobar2000, even when there's an iTunes library too.
            if foobar2000.scan_folder(folder) and not itunes_xml.scan_folder(folder):
                sources = [s for s in sources if s["kind"] == "foobar2000"] or sources
            source_id = sources[0]["id"]
        results = self.store.import_folder(int(source_id), folder)
        new = sum(1 for r in results if r.status == "new")
        errors = [r.error for r in results if r.status == "error"]
        if not new and errors:
            raise UserError(errors[0])
        if not results:
            raise UserError("There are no library exports in that folder.")
        return {"imported": new, "skipped": len(results) - new}

    def refresh_readings(self) -> dict:
        """Take a new reading of every library that changed (done at start-up)."""
        new, listens, problems = 0, 0, []
        for source in self.store.sources():
            try:
                results = self.store.refresh(source["id"])
            except SourceRemoved:
                continue
            except Exception as e:  # one library's trouble mustn't keep the others from being read
                log.exception("Reading %s failed", source["path"])
                results = [ReadingResult("error", error=f"Something went wrong: {e}")]
            for result in results:
                if result.status == "new":
                    new += 1
                elif result.status == "listens":
                    listens += result.plays
                elif result.status == "error":
                    path = (self.store.source(source["id"]) or source)["path"]  # its drive can have moved
                    problems.append({
                        "source": path, "error": result.error, "drive": result.drive and dataclasses.asdict(result.drive),
                        # Another place to read it from may be all it takes.
                        "missing": source["mode"] in ("file", "folder") and not result.drive and not shares.exists(path)})
        return {"new": new, "listens": listens, "problems": problems}

    def move_library(self, source_id: int, path: str) -> dict:
        """Go on with a library from another file or folder, with everything read from it before."""
        source = self.store.source(int(source_id))
        if source is None or source["mode"] not in ("file", "folder"):
            raise UserError("That library is no longer set up.")
        if self._library_mode(path, source["kind"]) != source["mode"]:
            raise UserError(f"Choose a {source['mode']}, as before.")
        if self.store.find_source(source["kind"], path) not in (None, source):
            raise UserError("That one is connected already. You can remove this one.")
        self.store.move_source(source["id"], path)
        return {"source": self._source_json(source["id"])}

    # --- the drives the songs are on ---

    def missing_drives(self) -> dict:
        """The drives the libraries' songs are on that aren't connected, so their covers are missing."""
        missing = [drive for source in self.store.sources() if source["mode"] in ("file", "folder", "database")
                   and not (source["kind"] in others.APPS and others.APPS[source["kind"]].server)
                   for drive in drives.missing(self.store.song_locations(source["id"]))]
        return {"drives": [dataclasses.asdict(drive) for drive in dict.fromkeys(missing)]}

    def connect_drive(self, drive: dict, user: Optional[str] = None, sign_in: bool = True,
                      password: Optional[str] = None) -> dict:
        """Connect one of those drives, a step at a time: returns the `step` that's left to the user
        (see connect.connect()). `sign_in`: open the share for them to sign in, when it's time to.
        `remembered`: whether TunesBack could keep the password, if it needed one."""
        drive = drives.Drive(**drive)
        names = self.settings["share_users"]
        user = (user or "").strip() or names.get(drive.host)
        try:
            step = None if drives.is_connected(drive) and password is None else connect.connect(drive, user, sign_in, password)
        except connect.CantConnect as e:
            raise UserError(str(e)) from e
        connected = drives.is_connected(drive)
        remembered = self._sign_ins.keep(drive.host, user or "", password) if connected and password is not None else True
        if connected:
            if user:
                self.settings.update({"share_users": {**names, drive.host: user}})
            self._look_for_covers_again()
        return {"connected": connected, "step": None if connected else step, "user": user or getpass.getuser(),
                "remembered": remembered}

    def _look_for_covers_again(self) -> None:
        """Forget which songs had a cover and which had none, and draw the cards anew."""
        self._thumbs.clear()
        with self._lock:
            self._report_version += 1

    # --- play sources ---

    def _lastfm_key(self) -> Optional[str]:
        return lastfm.bundled_key() or self.settings["lastfm_api_key"]

    def _service(self, source: dict, api_key: Optional[str] = None):
        stop = self._cancel["sync"].is_set
        if source["kind"] == "lastfm":
            key = api_key or self._lastfm_key()
            if not key:
                raise UserError("Last.fm needs an API key. Add one in set-up.")
            return LastFm(source["path"], key, stop=stop)
        if source["kind"] == "listenbrainz":
            return ListenBrainz(source["path"], stop=stop)
        if source["kind"] == "plex":
            def remember(connection: dict) -> None:
                self.store.set_options(source["id"], plex=connection)
                self._look_for_covers_again()
            return Plex(source["options"]["plex"], stop=stop, remember=remember)
        raise UserError("That source can't be synced.")

    def add_account(self, kind: str, username: str, api_key: Optional[str] = None) -> dict:
        """Connect a Last.fm or ListenBrainz profile and import its history."""
        username = (username or "").strip()
        if kind not in ("lastfm", "listenbrainz"):
            raise UserError("Unknown kind of account.")
        if not username:
            raise UserError("Enter a user name.")
        api_key = (api_key or "").strip() or None
        self._cancel["sync"].clear()
        try:
            account = self._service({"kind": kind, "path": username}, api_key).check()
        except SourceError as e:
            raise UserError(str(e)) from e
        except Stopped as e:
            raise UserError("Stopped before anything was imported.") from e
        if kind == "lastfm" and api_key and not lastfm.bundled_key():
            self.settings.update({"lastfm_api_key": api_key})
        source = self.store.add_source(kind, "account", account["name"], "online")
        return {"expected": account["plays"], **self._first_sync(source["id"], account["name"])}

    def _first_sync(self, source_id: int, name: str) -> dict:
        self.settings.update({"setup_done": True})
        result = self.sync_sources(source_id=source_id, keep_stop=True)
        if self.store.source(source_id) is None:
            raise UserError(f"{name} was removed before its import finished.")
        return {"source": self._source_json(source_id), **result}

    # Connecting Plex takes three steps, as the person signs in on Plex's own page in between.

    def plex_sign_in(self) -> dict:
        """Start signing in: returns the page where the person does it."""
        known = next((s["options"].get("plex") for s in self.store.sources() if s["kind"] == "plex"), None) or {}
        client = known.get("client") or (self._plex_sign_in or {}).get("client") or str(uuid.uuid4())
        try:
            code, page = plex.Account(client).new_code()
        except SourceError as e:
            raise UserError(str(e)) from e
        self._plex_sign_in = {"client": client, "code": code, "token": None, "servers": []}
        return {"url": page}

    def plex_servers(self) -> dict:
        """The servers to choose from, once the person has signed in; "waiting" until then."""
        signing_in = self._plex_sign_in
        if signing_in is None:
            raise UserError("Sign in with Plex first.")
        try:
            token = signing_in["token"] or plex.Account(signing_in["client"]).token(signing_in["code"])
            if token is None:
                return {"waiting": True}
            signing_in["token"] = token
            signing_in["servers"] = plex.Account(signing_in["client"], token).servers()
        except SourceError as e:
            raise UserError(str(e)) from e
        if not signing_in["servers"]:
            raise UserError("This Plex account has no server of its own. TunesBack reads what you played from a "
                            "server you own: one that's shared with you only shows its history to its owner.")
        return {"servers": [{"id": s.id, "name": s.name, "online": s.online} for s in signing_in["servers"]]}

    def connect_plex(self, server: str) -> dict:
        """Read the history of one of those servers."""
        signing_in = self._plex_sign_in or {}
        chosen = next((s for s in signing_in.get("servers", []) if s.id == server), None)
        if chosen is None:
            raise UserError("Sign in with Plex first.")
        self._cancel["sync"].clear()
        try:
            connection = plex.connect(chosen, signing_in["client"], signing_in["token"])
        except SourceError as e:
            raise UserError(str(e)) from e
        source = self.store.add_source("plex", "account", chosen.id, "online")
        self.store.set_options(source["id"], plex=connection)
        self._look_for_covers_again()
        return self._first_sync(source["id"], chosen.name)

    def _plex_cover(self, location: str) -> Optional[tuple[str, dict[str, str]]]:
        source = self.store.find_source("plex", location[len("plex://"):].partition("/")[0])
        return plex.cover_request(source["options"]["plex"], location) if source else None

    def import_history(self, path: str, kind: str = "spotify") -> dict:
        """Import a downloaded listening history (Spotify)."""
        path = os.path.expanduser((path or "").strip())
        if kind != "spotify":
            raise UserError("Unknown kind of history.")
        if not os.path.exists(path):
            raise UserError("Can't find that file or folder.")
        try:
            plays = spotify.read_export(path)
        except SourceError as e:
            raise UserError(str(e)) from e
        # A newer download of the same account goes into the same source; listens already there are skipped.
        existing = next((s for s in self.store.sources() if s["kind"] == "spotify"), None)
        if existing:
            self.store.set_path(existing["id"], path)
            source = existing
        else:
            source = self.store.add_source("spotify", "export", path, "local")
        # Spotify's two kinds of download have the same listens: keep the Extended history's copy.
        stored = [Play(r["name"], r["artist"], r["album"], r["played_at"], ms_played=r["ms_played"],
                       skipped=bool(r["skipped"])) for r in self.store.plays([source["id"]])]
        repeats = {(p.played_at, play_key(p)) for p in spotify.repeats([*stored, *plays])}
        new = self.store.add_plays(source["id"], [p for p in plays if (p.played_at, play_key(p)) not in repeats])
        new -= self.store.remove_plays(source["id"], repeats)
        self.settings.update({"setup_done": True})
        return {"source": self._source_json(source["id"]), "plays": len(plays), "new": max(new, 0)}

    def sync_sources(self, source_id: Optional[int] = None, quiet: bool = False, keep_stop: bool = False) -> dict:
        """Fetch new listens from online accounts (one, or all of them). `quiet`: return
        at once if a sync is already running. `keep_stop`: honour a Stop pressed earlier."""
        if not self._sync_lock.acquire(blocking=not quiet):
            return {"new": 0, "problems": [], "busy": True}
        if not keep_stop:
            self._cancel["sync"].clear()
        new, problems, stopped = 0, [], False
        try:
            accounts = [s for s in self.store.sources() if s["mode"] == "account"
                        and (source_id is None or s["id"] == int(source_id))]
            for source in accounts:
                name = source_name(source)
                found, error = 0, None
                before = source.get("play_count") or 0
                with self._lock:
                    self._progress["sync"] = {"running": True, "stage": f"{name}: connecting…", "source": source["id"]}
                try:
                    service = self._service(source)
                    found = sync_history(self.store, source["id"], service.newer, service.older,
                                         progress=lambda text, name=name, sid=source["id"]: self._set_stage(
                                             "sync", f"{name}: {text}", source=sid),
                                         stop=self._cancel["sync"].is_set)
                    new += found
                    if source["kind"] == "plex":
                        self.store.set_options(source["id"], undated=service.undated)
                except Stopped:
                    # What was fetched before the stop is kept.
                    stopped = True
                    found = next((s["play_count"] for s in self.store.sources() if s["id"] == source["id"]), before) - before
                    new += found
                    self._record_sync(source["id"], found, None, stopped=True)
                    break
                except SourceRemoved:
                    log.info("%s was removed while it was syncing", name)
                    continue
                except (SourceError, UserError) as e:
                    error = str(e)
                    problems.append({"source": name, "error": error})
                self._record_sync(source["id"], found, error)
        finally:
            with self._lock:
                self._progress["sync"] = {"running": False, "stage": ""}
            self._sync_lock.release()
        return {"new": new, "problems": problems, "stopped": stopped}

    def _record_sync(self, source_id: int, new: int, error: Optional[str], stopped: bool = False) -> None:
        """Remember how a sync went: shown on the Services page."""
        options = (self.store.source(source_id) or {}).get("options", {})
        entry = {"at": datetime.now().isoformat(timespec="seconds"), "new": new, "error": error, "stopped": stopped}
        history = [entry, *(options.get("history") or [])][:10]
        self.store.set_options(source_id, last_sync=entry, history=history)

    def set_lastfm_key(self, api_key: str) -> dict:
        """Change the Last.fm API key (checked against a connected account first)."""
        api_key = (api_key or "").strip()
        if not api_key:
            raise UserError("Enter an API key.")
        account = next((s for s in self.store.sources() if s["kind"] == "lastfm"), None)
        if account:
            try:
                LastFm(account["path"], api_key, stop=self._cancel["sync"].is_set).check()
            except SourceError as e:
                raise UserError(str(e)) from e
        self.settings.update({"lastfm_api_key": api_key})
        return {"ok": True, "lastfm_key": self._key_info()}

    def _key_info(self) -> dict:
        if lastfm.bundled_key():
            return {"source": "bundled"}
        key = self.settings["lastfm_api_key"]
        return {"source": "yours", "ends": key[-4:]} if key else {"source": None}

    def library(self) -> dict:
        return {
            "sources": [self._source_json(s["id"]) for s in self.store.sources()],
            "readings": self.store.readings(),
        }

    def remove_library(self, source_id: int) -> dict:
        self.store.remove_source(int(source_id))
        self._sign_out_of_unused_shares()
        if not self.store.sources():
            self.settings.update({"setup_done": False})
        return self.library()

    def _sign_out_of_unused_shares(self) -> None:
        used = set()
        for source in self.store.sources():
            share = locations.on_share(source["path"]) or source["options"].get("share")
            used |= drives.hosts(self.store.song_locations(source["id"])) | ({drives.of_share(share).host} if share else set())
        self._sign_ins.forget(keep=used)
        self._look_for_covers_again()
        used = {shares.short_name(host) for host in used}
        names = self.settings["share_users"]
        self.settings.update({"share_users": {host: name for host, name in names.items() if shares.short_name(host) in used}})

    def _source_json(self, source_id: int) -> dict:
        source = next((s for s in self.store.sources() if s["id"] == source_id), None) or {}
        out = {k: source.get(k) for k in ("id", "kind", "mode", "path", "location", "reading_count", "last_reading",
                                          "play_count", "first_play", "last_play")}
        out["name"] = source_name(source) if source else None
        out["counter"] = is_counter(source) if source else False
        out["scrobbler"] = source.get("kind") in SCROBBLERS
        options = source.get("options") or {}
        out["server"] = server_name(source)
        out["player"] = options.get("player")
        out["person"] = (options.get("database") or {}).get("listener")
        out["undated"] = options.get("undated") or 0
        sync = options.get("sync") or {}
        out["complete"] = sync.get("complete", True) if source.get("mode") == "account" else True
        out["synced_back_to"] = sync.get("oldest")
        out["last_sync"] = options.get("last_sync")
        out["history"] = options.get("history") or []
        return out

    def _migrate_snapshot_folder(self) -> None:
        """TunesBack 1.x pointed at a folder of exports; adopt it as a library."""
        folder = self.settings["last_folder"]
        if self.settings["setup_done"] or self.store.sources() or not folder or not os.path.isdir(folder):
            return
        if itunes_xml.scan_folder(folder):
            source = self.store.add_source("itunes", "folder", folder, "local")
            self.store.refresh(source["id"])
            self.settings.update({"setup_done": True})

    # --- analysis ---

    def progress(self, channel: str = "analysis") -> dict:
        with self._lock:
            return dict(self._progress.get(channel, {"running": False, "stage": ""}))

    def cancel(self, channel: str = "analysis") -> dict:
        if channel in self._cancel:
            self._cancel[channel].set()
        return {"ok": True}

    def _set_stage(self, channel: str, text: str, **extra) -> None:
        with self._lock:
            self._progress[channel] = {"running": True, "stage": text, **extra}

    def _stage(self, text: str) -> None:
        if self._cancel["analysis"].is_set():
            raise Cancelled
        self._set_stage("analysis", text)

    def coverage(self, period: Optional[dict] = None) -> dict:
        """How much of a date range each source has, by source id (see recap.coverage)."""
        start, end = self._dates(period)
        return {"sources": {str(s["id"]): coverage(self.store, s, start, end) for s in self.store.sources()}}

    def analyze(self, end: Optional[int] = None, start: Optional[int] = None, sources: Optional[list] = None,
                period: Optional[dict] = None, combine: str = "same") -> dict:
        """Build a recap: between two readings (`start`, `end` reading ids), or for a date
        range (`period` {"start", "end"} as YYYY-MM-DD, start null for all time) over `sources`."""
        if not self._analysis_lock.acquire(blocking=False):
            raise UserError("An analysis is already running.")
        self._cancel["analysis"].clear()
        try:
            combine = "separate" if combine == "separate" else "same"
            report = self._readings_report(end, start) if end is not None else self._range_report(sources, period, combine)
            self._stage("Working out your listening age…")
            report.listening_age = self._listening_age(combine)
            self._stage("Done")
            with self._lock:
                self._report = report
                self._report_version += 1
            return {"report": report.to_dict()}
        except Cancelled:
            return {"cancelled": True}
        finally:
            with self._lock:
                self._progress["analysis"] = {"running": False, "stage": ""}
            self._analysis_lock.release()

    def _listening_age(self, combine: str) -> Optional[ListeningAge]:
        """From everything in the library, so it stays the same until something is added to it."""
        key = (self.store.changes(), combine, datetime.now().year)
        if self._age is None or self._age[0] != key:
            self._age = key, listening_age(self.store, combine)
        return self._age[1]

    def _readings_report(self, end: int, start: Optional[int]) -> Report:
        readings = {r["id"]: r for r in self.store.readings()}
        end_info = readings.get(int(end))
        start_info = readings.get(int(start)) if start is not None else None
        if end_info is None or (start is not None and start_info is None):
            raise UserError("Pick a reading first.")
        if start_info and start_info["date"] > end_info["date"]:
            raise UserError("The start of the period is after its end.")
        if start_info and start_info["id"] == end_info["id"]:
            raise UserError("Pick two different readings to compare.")
        start_snapshot = None
        if start_info:
            self._stage("Loading the start of the period…")
            start_snapshot = self.store.load(start_info["id"])
        self._stage("Loading the end of the period…")
        end_snapshot = self.store.load(end_info["id"])
        self._stage("Crunching numbers…")
        report = build_report(end_snapshot, start_snapshot)
        source = self.store.source(end_info["source_id"])
        report.sources = [{"id": source["id"], "name": source_name(source), "kind": source["kind"],
                           "covers": {"start": start_info["date"] if start_info else None, "end": end_info["date"]}}]
        return report

    @staticmethod
    def _dates(period: Optional[dict]) -> tuple[Optional[datetime], Optional[datetime]]:
        """A period from the page ({"start", "end"} as YYYY-MM-DD, both days included) as [start, end)."""
        period = period or {}
        try:
            start = datetime.strptime(period["start"], "%Y-%m-%d") if period.get("start") else None
            end = datetime.strptime(period["end"], "%Y-%m-%d") + timedelta(days=1) if period.get("end") else None
        except (TypeError, ValueError) as e:
            raise UserError("Those dates don't look right.") from e
        if start and end and start >= end:
            raise UserError("The start of the period is after its end.")
        return start and max(start, datetime(1971, 1, 1)), end  # Windows can't count from before 1970

    def _range_report(self, source_ids: Optional[list], period: Optional[dict], combine: str) -> Report:
        everything = self.store.sources()
        wanted = {int(i) for i in source_ids} if source_ids else {s["id"] for s in everything}
        chosen = [s for s in everything if s["id"] in wanted]
        if not chosen:
            raise UserError("Pick a source first.")
        start, end = self._dates(period)
        report = build_recap(self.store, chosen, start, end, combine, self._stage)
        if not report.total_plays and not report.total_skips:
            raise UserError("There are no plays in that period. Try a longer one, or another source.")
        return report

    def artwork(self, locations: list) -> dict:
        wanted = [loc for loc in locations[:200] if isinstance(loc, str)]
        return {"art": self._thumbs.get_many(wanted)}

    # --- wrapped cards ---

    SIZES = {"thumb": 0.24, "preview": 0.5, "full": 1.0}

    def _data_for_cards(self, rank_by: Optional[str] = None) -> tuple[CardData, tuple]:
        """The current recap, prepared for the cards (rebuilt when the recap or ranking changes)."""
        with self._lock:
            report, version = self._report, self._report_version
        if report is None:
            raise UserError("Generate a recap first.")
        key = (version, "time" if (rank_by or self.settings["rank_by"]) == "time" else "plays",
               bool(self.settings["age_cards"]))
        with self._card_lock:
            if self._card_data_key != key:
                data = build_data(report, key[1])
                # Listening age cards only once you've chosen to have them.
                self._card_data = data if key[2] else dataclasses.replace(data, listening_age=None)
                self._card_data_key = key
                self._card_cache.clear()
            return self._card_data, key

    def card_options(self) -> dict:
        return catalog()

    def cards(self, deck: Optional[dict] = None, rank_by: Optional[str] = None) -> dict:
        """The deck for the current recap. Passing `deck` saves it as the new design.

        `version` is part of the cards' addresses (the browser keeps images by address): it changes
        when anything they show does.
        """
        changed = deck is not None
        deck = normalize(deck if changed else self.settings["cards"])
        if changed:
            self.settings.update({"cards": deck})
        data, key = self._data_for_cards(rank_by)
        return {
            "deck": deck,
            "version": "-".join(str(part) for part in key),
            "period": data.period,
            "cover_swatch": resolve_theme("cover", data).swatch,
            "cards": [{"type": c.type, "name": CARD_TYPES[c.type].name, "layout": c.layout,
                       "layout_name": CARD_TYPES[c.type].layouts[c.layout].name, "theme": c.theme, "hidden": c.hidden,
                       "options": dict(c.options)}
                      for c in plan(data, deck)],
        }

    def card_image(self, card_type: str, layout: str, theme: str, fmt: str, size: str, seed: int = 0,
                   rank_by: Optional[str] = None, sample: Optional[str] = None,
                   options: Optional[dict] = None) -> Optional[bytes]:
        """One card as a JPEG (for the gallery, the editor or a download), with what was chosen of the
        layout's `options`. `sample` draws made-up data instead of the recap (the Dev space's card lab)."""
        if (card_type not in CARD_TYPES or layout not in CARD_TYPES[card_type].layouts
                or theme not in ("cover", *THEMES) or fmt not in FORMATS or size not in self.SIZES):
            return None
        if sample:
            data, key = sample_data(sample), ("sample", sample)
        else:
            data, key = self._data_for_cards(rank_by)
        if not CARD_TYPES[card_type].applies(data):
            return None
        choice = CardChoice(card_type, layout, theme, options=CARD_TYPES[card_type].layouts[layout].changed(options or {}))
        cache_key = (key, choice, fmt, size, seed)
        with self._card_lock:
            if cache_key in self._card_cache:
                self._card_cache.move_to_end(cache_key)
                return self._card_cache[cache_key]
        started = time.perf_counter()
        image = draw(choice, data, fmt, self.SIZES[size], seed)
        self._render_times.append({"card": f"{card_type} · {layout} · {theme}", "format": fmt, "size": size,
                                   "ms": round((time.perf_counter() - started) * 1000)})
        buf = BytesIO()
        image.save(buf, format="JPEG", quality=95 if size == "full" else 86, subsampling=0 if size == "full" else 2)
        jpeg = buf.getvalue()
        with self._card_lock:
            self._card_cache[cache_key] = jpeg
            while len(self._card_cache) > 80:
                self._card_cache.popitem(last=False)
        return jpeg

    def card_filename(self, card_type: str) -> str:
        data, _key = self._data_for_cards()
        name = CARD_TYPES[card_type].name if card_type in CARD_TYPES else "Card"
        safe = re.sub(r"[^\w\- ]+", "", f"TunesBack {data.period} {name}").strip()
        return re.sub(r"\s+", " ", safe) + ".jpg"

    def save_cards(self, types: Optional[list] = None, folder: Optional[str] = None,
                   rank_by: Optional[str] = None) -> dict:
        """Save cards at full size: the given card types, or every card that isn't hidden."""
        deck = normalize(self.settings["cards"])
        data, _key = self._data_for_cards(rank_by)
        chosen = [c for c in plan(data, deck) if (c.type in types if types is not None else not c.hidden)]
        if not chosen:
            raise UserError("Choose at least one card to save.")
        if folder is None:
            if self.window is None:
                raise UserError("Choose where to save the cards.")
            folder = self.window.pick_folder()
            if not folder:
                return {"saved": 0, "cancelled": True}
        os.makedirs(folder, exist_ok=True)
        for choice in chosen:
            jpeg = self.card_image(choice.type, choice.layout, choice.theme, deck["format"], "full", deck["seed"], rank_by,
                                   options=dict(choice.options))
            with open(os.path.join(folder, self.card_filename(choice.type)), "wb") as f:
                f.write(jpeg)
        return {"saved": len(chosen), "folder": folder}

    # --- the Dev space ---

    def dev_info(self) -> dict:
        db = self._store_path
        return {
            "versions": devtools.versions(self.window.info().get("backend") if self.window else None),
            "paths": {"Settings": str(where_it_is(config_dir(), "settings.json")), "Library database": str(where_it_is(db.parent, db.name) / db.name),
                      "Logs": str(where_it_is(log_dir(), "tunesback.log")),
                      "Thumbnails": str(where_it_is(self._thumb_dir)),
                      "Covers": str(where_it_is(artwork.REMOTE_CACHE))},
            "database": {**self.store.stats(), "size": db.stat().st_size if db.exists() else 0},
            "caches": {"thumbnails": devtools.folder_size(self._thumb_dir),
                       "covers": devtools.folder_size(artwork.REMOTE_CACHE) if artwork.REMOTE_CACHE else 0,
                       "cards in memory": len(self._card_cache)},
            "fonts": devtools.font_report(),
            "flags": [{"id": k, "label": v, "on": bool(self.settings["flags"].get(k))} for k, v in FLAGS.items()],
        }

    def dev_log(self) -> dict:
        return {"calls": list(self._calls)[::-1], "renders": list(self._render_times)[::-1]}

    def dry_run_sync(self, source_id: Optional[int] = None, kind: Optional[str] = None, username: Optional[str] = None,
                     api_key: Optional[str] = None, batches: int = 3, fresh: bool = False) -> dict:
        """Fetch from an account as a sync would, without storing anything; reports what it saw."""
        if source_id is not None:
            source = self.store.source(int(source_id))
            if source is None or source["mode"] != "account":
                raise UserError("Pick an online account.")
        else:
            if kind not in ("lastfm", "listenbrainz") or not (username or "").strip():
                raise UserError("Pick a service and enter a user name.")
            source = {"id": None, "kind": kind, "path": username.strip()}
        if not self._sync_lock.acquire(blocking=False):
            raise UserError("A sync is running. Try again when it's done.")
        self._cancel["sync"].clear()
        service = None
        try:
            service = self._service(source, (api_key or "").strip() or None)
            fresh = bool(fresh) or source["id"] is None  # an account that isn't connected starts from nothing
            run = devtools.DryRun(self.store, source["id"], fresh, max(1, min(int(batches), 50)))
            outcome = "finished"
            try:
                sync_history(run, source["id"] or 0, service.newer, service.older,
                             progress=lambda text: self._set_stage("sync", f"Dry run: {text}"),
                             stop=self._cancel["sync"].is_set)
            except devtools.LimitReached:
                outcome = "stopped after the batch limit"
            except Stopped:
                outcome = "cancelled"
            except SourceError as e:
                outcome = f"failed: {e}"
            return run.report(outcome, service.client.stats)
        finally:
            with self._lock:
                self._progress["sync"] = {"running": False, "stage": ""}
            self._sync_lock.release()

    def reset_sync(self, source_id: int) -> dict:
        """Forget how far a sync got; the next one fetches everything again (nothing is duplicated)."""
        self.store.set_options(int(source_id), sync={})
        return self.library()

    def forget_plays(self, source_id: int) -> dict:
        deleted = self.store.forget_plays(int(source_id))
        return {"deleted": deleted, **self.library()}

    def clear_caches(self) -> dict:
        freed = devtools.empty_folder(self._thumb_dir)
        if artwork.REMOTE_CACHE:
            freed += devtools.empty_folder(artwork.REMOTE_CACHE)
        self._thumbs.clear()
        with self._card_lock:
            self._card_cache.clear()
        return {"freed": freed}

    def window_sidebar(self, model: dict) -> dict:
        """The page's sidebar, for a native sidebar to mirror."""
        if self.window is not None and isinstance(model, dict):
            self.window.set_sidebar_model(model)
        return {"ok": True}

    def reset_all(self, forget_library: bool = False) -> dict:
        """Start over: every setting back to its default (so set-up runs again), and with
        `forget_library`, every source and everything imported from it too."""
        if forget_library:
            for source in self.store.sources():
                self.store.remove_source(source["id"])
            self.clear_caches()
        self.settings.reset()
        self._sign_ins.forget()
        self._look_for_covers_again()
        configure_logging(False)
        self._apply_flags()
        with self._lock:
            self._report = None
        if self.window is not None:
            self.window.set_theme(self.settings["theme"])
            self.window.reset_layout()  # the size and sidebar width of a first launch
        log.info("Reset all settings%s", " and forgot the library" if forget_library else "")
        return {"ok": True}

    UPDATE_EVERY = 20 * 3600  # automatic checks: about once a day

    def check_updates(self, automatic: bool = False) -> dict:
        """Ask GitHub for a newer release. Automatic checks (on start-up) happen at most once a
        day, only when turned on, keep quiet about errors and about a release you skipped.
        The Microsoft Store updates its own version, which therefore never asks."""
        if updates.from_store():
            return {"checked": False}
        if automatic and (not self.settings["update_check"]
                          or time.time() - self.settings["update_last"] < self.UPDATE_EVERY):
            return {"checked": False}
        try:
            result = updates.check(betas=self.settings["update_betas"])
        except SourceError as e:
            log.info("Update check: %s", e)
            return {"checked": False} if automatic else {"error": str(e)}
        self.settings.update({"update_last": time.time()})
        log.info("Update check: %s", f"{result['version']} available" if result["available"] else "up to date")
        if automatic and result.get("tag") and result["tag"] == self.settings["update_skipped"]:
            return {"checked": True, **result, "available": False}
        return {"checked": True, **result}

    def window_theme_changed(self) -> dict:
        """The system switched between light and dark (matters while the theme is "system")."""
        if self.window is not None:
            self.window.set_theme(self.settings["theme"])
        return {"ok": True}

    def window_toggle_sidebar(self) -> dict:
        if self.window is not None:
            self.window.toggle_sidebar(lambda hidden: self.settings.update({"sidebar_hidden": hidden}))
        return {"ok": True}

    def window_set_controls_visible(self, visible: bool) -> dict:
        if self.window is not None:
            self.window.set_controls_visible(bool(visible))
        return {"ok": True}
