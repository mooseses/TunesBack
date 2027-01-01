"""TunesBack's own history of your listening.

Sources come in two kinds:

- Counter sources (iTunes, foobar2000 and most players) only keep running
  totals per track, so comparing two points in time needs two readings.
  TunesBack takes those readings itself: a live library file it re-reads
  whenever it changed, or a folder of exports it imports new files from. A
  *reading* is the state of one source at one moment.
- Play sources (Last.fm, ListenBrainz, a Spotify data export) log every
  listen with a timestamp. Those are kept as *plays*, one row per listen, so
  any date range can be counted directly.
- A Rockbox player ("device") can be either, or both: its logs become plays,
  and its database's play counts become readings, each time it's connected.
- So can another app's own file ("database": Strawberry, Navidrome, one TunesBack
  has never heard of), read again whenever the app changed it.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional, Sequence

from . import shares
from .art import drives, locations
from .model import Snapshot, Track, normalize_key
from .sources import foobar2000, itunes_xml, others, rockbox
from .sources.plays import Play, SourceRemoved, match_log

# Bumped whenever the schema changes; LibraryStore migrates older files on open.
SCHEMA_VERSION = 3

log = logging.getLogger(__name__)

# How each kind of counter source's files are found and read.
FORMATS = {"itunes": itunes_xml, "musicbee": itunes_xml, "foobar2000": foobar2000}
# An app's counts that are the same as before are written down again after this long.
SAME_COUNTS_EVERY = timedelta(days=1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value);  -- "last_source_id", "listens_dated_at_start"
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,            -- "itunes", "foobar2000", "rockbox", "lastfm", "listenbrainz", "spotify", "plex",
                                   -- an app of others.APPS, or "other"
    mode TEXT NOT NULL,            -- "file" (live library file), "folder" (of exports),
                                   -- "account" (an online profile), "export" (a data download),
                                   -- "device" (a music player's drive) or "database" (an app's own file)
    path TEXT NOT NULL,            -- file or folder, or the account's user name
    location TEXT NOT NULL,        -- "local", "network", "online" or "device"
    added_at TEXT NOT NULL,
    options TEXT NOT NULL DEFAULT '{}',  -- JSON: sync progress and the like
    UNIQUE (kind, path)
);
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    date TEXT NOT NULL,            -- when the library was in this state
    taken_at TEXT NOT NULL,        -- when TunesBack read it
    origin TEXT NOT NULL,          -- "automatic" or "imported"
    file_path TEXT NOT NULL,
    file_mtime REAL NOT NULL,
    file_size INTEGER NOT NULL,
    track_count INTEGER NOT NULL,
    total_plays INTEGER NOT NULL,
    UNIQUE (source_id, file_path, file_mtime, file_size)
);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    persistent_id TEXT, name TEXT, artist TEXT, album_artist TEXT, album TEXT, genre TEXT,
    year INTEGER, duration_ms INTEGER, date_added TEXT, location TEXT,
    art_url TEXT,
    UNIQUE (source_id, key)
);
CREATE TABLE IF NOT EXISTS counts (
    reading_id INTEGER NOT NULL REFERENCES readings(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL,
    plays INTEGER NOT NULL,
    skips INTEGER NOT NULL,
    PRIMARY KEY (reading_id, track_id)
);
CREATE TABLE IF NOT EXISTS plays (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    played_at INTEGER NOT NULL,    -- when the listen started, Unix time (UTC)
    ms_played INTEGER,             -- how long, when the source says
    skipped INTEGER NOT NULL DEFAULT 0,
    clock INTEGER,                 -- when, by the source's own log (see Play.clock)
    UNIQUE (source_id, played_at, track_id)
);
CREATE INDEX IF NOT EXISTS plays_by_time ON plays (source_id, played_at);
CREATE INDEX IF NOT EXISTS plays_by_track ON plays (track_id, played_at);
"""

# Steps from each older schema version to the next: columns to add, as (table, column, type).
_MIGRATIONS = {
    1: [("sources", "options", "TEXT NOT NULL DEFAULT '{}'"), ("tracks", "art_url", "TEXT")],
    2: [("plays", "clock", "INTEGER")],
}


def _with_options(row: sqlite3.Row) -> dict:
    out = dict(row)
    try:
        out["options"] = json.loads(out.get("options") or "{}")
    except ValueError:
        out["options"] = {}
    return out


@dataclass(frozen=True)
class ReadingResult:
    status: str  # "new", "unchanged", "error", or "listens" (a player's logs read: `plays` new ones)
    reading: Optional[dict] = None
    error: Optional[str] = None
    plays: int = 0
    drive: Optional[drives.Drive] = None  # what to connect to read it


def _out_of_reach(path: str) -> ReadingResult:
    if locations.is_stand_in(path):
        return ReadingResult("error", error=(
            f"TunesBack's Flatpak lost its access to “{os.path.basename(path)}”. Choose it again to go on: your "
            "readings are kept."))
    return ReadingResult("error", error=f"Can't reach {path}. Is the drive connected?")


def _lost_on(share: str) -> ReadingResult:
    """Nothing is at an address on a share."""
    drive = drives.of_share(share)
    if drives.is_connected(drive):
        return ReadingResult("error", error=f"Can't find {share} anymore. Was it moved?")
    name = share.rpartition("/")[2]
    return ReadingResult("error", error=f"“{name}” is on {drive.host}, which isn't connected.", drive=drive)


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _track_key(track: Track) -> str:
    return track.persistent_id or "k:" + "\x1f".join(track.match_key)


def play_key(play: Play) -> str:
    """How a listened-to track is keyed in the store (title, artist, album)."""
    return "k:" + "\x1f".join((normalize_key(play.name), normalize_key(play.artist), normalize_key(play.album)))


_play_key = play_key


class LibraryStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            path.chmod(0o600)  # what a source needs to sign in is in here
        except OSError as e:
            log.debug("Couldn't make %s private: %s", path, e)
        self._lock = threading.RLock()
        with self._lock, self._db:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.execute("PRAGMA secure_delete = ON")  # a sign-in that was removed doesn't linger in the file
            self._migrate()
            self._db.executescript(SCHEMA)
            self._date_listens_at_start()
            self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        exists = self._db.execute("SELECT 1 FROM sqlite_master WHERE name = 'sources'").fetchone()
        if not exists:
            return  # a new file: the schema below creates everything
        version = version or 1  # files from before versioning
        while version < SCHEMA_VERSION:
            for table, column, kind in _MIGRATIONS.get(version, []):
                # A table can be missing (the schema below creates it whole), and the column can be there
                # already: an older TunesBack that opens a newer file writes its own version number on it.
                columns = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
                if columns and column not in columns:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            version += 1

    def _date_listens_at_start(self) -> None:
        """Once: Betas 2 and 3 dated a player's listens when the song ended, as its playback log does.
        (Noted in the file, not by its version: an older TunesBack can open it and write its own.)"""
        if self._db.execute("SELECT 1 FROM meta WHERE key = 'listens_dated_at_start'").fetchone():
            return
        self._db.execute("""UPDATE OR IGNORE plays SET played_at = played_at - ms_played / 1000
                            WHERE ms_played IS NOT NULL
                              AND source_id IN (SELECT id FROM sources WHERE mode = 'device')""")
        self._db.execute("INSERT INTO meta (key, value) VALUES ('listens_dated_at_start', 1)")

    def close(self) -> None:
        self._db.close()

    # --- sources ---

    def add_source(self, kind: str, mode: str, path: str, location: str) -> dict:
        """Remember a source, or find it when it's there already ("new" says which)."""
        find = "SELECT * FROM sources WHERE kind = ? AND path = ?"
        with self._lock, self._db:
            row = self._db.execute(find, (kind, path)).fetchone()
            if row is not None:
                return {**row, "new": False}
            # An id is never used twice: a sync still running for a source that was removed must not
            # take another one for it.
            used = self._db.execute("SELECT MAX(id) FROM sources UNION SELECT value FROM meta WHERE key = 'last_source_id'")
            source_id = max((r[0] or 0 for r in used), default=0) + 1
            self._db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_source_id', ?)", (source_id,))
            self._db.execute(
                "INSERT INTO sources (id, kind, mode, path, location, added_at) VALUES (?, ?, ?, ?, ?, ?)",
                (source_id, kind, mode, path, location, _now()))
            return {**self._db.execute(find, (kind, path)).fetchone(), "new": True}

    def _must_exist(self, source_id: int) -> sqlite3.Row:
        """For writes (inside their transaction): the source's row, or SourceRemoved when it's gone."""
        row = self._db.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise SourceRemoved(source_id)
        return row

    def sources(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("""
                SELECT s.*,
                       (SELECT COUNT(*) FROM readings r WHERE r.source_id = s.id) AS reading_count,
                       (SELECT MAX(taken_at) FROM readings r WHERE r.source_id = s.id) AS last_reading,
                       (SELECT COUNT(*) FROM plays p WHERE p.source_id = s.id) AS play_count,
                       (SELECT MIN(played_at) FROM plays p WHERE p.source_id = s.id) AS first_play,
                       (SELECT MAX(played_at) FROM plays p WHERE p.source_id = s.id) AS last_play
                FROM sources s ORDER BY s.id""").fetchall()
        return [_with_options(r) for r in rows]

    def source(self, source_id: int) -> Optional[dict]:
        with self._lock:
            row = self._db.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        return _with_options(row) if row else None

    def find_source(self, kind: str, path: str) -> Optional[dict]:
        with self._lock:
            row = self._db.execute("SELECT * FROM sources WHERE kind = ? AND path = ?", (kind, path)).fetchone()
        return _with_options(row) if row else None

    def set_path(self, source_id: int, path: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE sources SET path = ? WHERE id = ?", (path, source_id))

    def move_source(self, source_id: int, path: str) -> None:
        """A library is somewhere else now: the files read before are known there too, not read again."""
        with self._lock, self._db:
            old = self._must_exist(source_id)["path"]
            self._db.execute("UPDATE sources SET path = ? WHERE id = ?", (path, source_id))
            self._db.execute("""UPDATE OR IGNORE readings SET file_path = ? || substr(file_path, length(?) + 1)
                                WHERE source_id = ? AND (file_path = ? OR substr(file_path, 1, length(?) + 1) = ? || '/')""",
                             (path, old, source_id, old, old, old))
        log.info("%s is now at %s", old, path)

    def _follow(self, source: dict) -> tuple[str, Optional[str]]:
        """A library's path, or the one its drive is at now, and its address if TunesBack can read it on a share itself."""
        path = source["path"]
        there = shares.exists(path)
        share = locations.on_share(path) if source["mode"] != "database" else None  # SQLite only opens real files
        if not there and locations.is_stand_in(path):
            share = source["options"].get("share")
        elif share != source["options"].get("share"):
            self.set_options(source["id"], share=share)  # a stand-in doesn't say so once it's lost
        now = locations.real_path(path) if there else locations.moved_to(path) or path
        if share and (locations.is_stand_in(now) or not there and now == path) and shares.exists(share):
            now = share
        if now == path or self.find_source(source["kind"], now):  # added again since
            return path, share
        self.move_source(source["id"], now)
        return now, share

    def set_options(self, source_id: int, **changes) -> dict:
        """Merge changes into a source's options (e.g. how far a sync got)."""
        with self._lock, self._db:
            row = self._db.execute("SELECT options FROM sources WHERE id = ?", (source_id,)).fetchone()
            options = {**json.loads(row["options"] or "{}"), **changes} if row else dict(changes)
            self._db.execute("UPDATE sources SET options = ? WHERE id = ?", (json.dumps(options), source_id))
        return options

    def remove_source(self, source_id: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM sources WHERE id = ?", (source_id,))

    # --- readings ---

    def readings(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("""
                SELECT r.id, r.source_id, r.date, r.taken_at, r.origin, r.file_path,
                       r.track_count, r.total_plays, s.kind, s.mode, s.path AS source_path
                FROM readings r JOIN sources s ON s.id = r.source_id
                ORDER BY r.date, r.id""").fetchall()
        return [dict(r) for r in rows]

    def refresh(self, source_id: int) -> list[ReadingResult]:
        """Read a source again: a changed library file, new files in an exports folder, or a
        connected player."""
        source = self.source(source_id)
        if source is None:
            return [ReadingResult("error", error="That library is no longer set up.")]
        if source["mode"] == "device":
            return self.read_device(source_id)
        if source["mode"] not in ("file", "folder", "database"):
            return []  # play sources are synced, not read
        path, share = self._follow(source)
        if source["mode"] == "database":
            return self.read_database(source_id)
        if share and not shares.exists(path):
            return [_lost_on(share)]
        if source["mode"] == "folder":
            return self.import_folder(source_id, path, origin="automatic")
        return [self.read_file(source_id, path, origin="automatic")]

    def _format(self, source_id: int):
        source = self.source(source_id)
        return FORMATS.get(source["kind"] if source else "itunes", itunes_xml)

    def import_folder(self, source_id: int, folder: str, origin: str = "imported") -> list[ReadingResult]:
        if not shares.isdir(folder):
            return [_out_of_reach(folder)]
        return [self.read_file(source_id, info.path, origin, info.date)
                for info in self._format(source_id).scan_folder(folder)]

    def read_file(self, source_id: int, path: str, origin: str, date: Optional[datetime] = None) -> ReadingResult:
        """Record a reading of one library file, unless that exact file was read before."""
        fmt = self._format(source_id)
        if fmt is foobar2000:
            known = self.known_tracks(source_id)
            return self._take_reading(source_id, path, origin, lambda: fmt.load_snapshot(path, date, known))
        return self._take_reading(source_id, path, origin, lambda: fmt.load_snapshot(path, date))

    def _take_reading(self, source_id: int, path: str, origin: str, load) -> ReadingResult:
        try:
            st = shares.stat(path)
        except OSError:
            return _out_of_reach(path)
        stamp = (st.st_mtime, st.st_size)
        existing = self._read_before(source_id, path, stamp)
        if existing:
            return ReadingResult("unchanged", reading=existing)
        try:
            snapshot = load()
        except (ValueError, OSError) as e:
            return ReadingResult("error", error=str(e))
        reading_id = self._store(source_id, snapshot, origin, path, stamp)
        log.info("Recorded reading %s of %s (%d tracks)", reading_id, path, len(snapshot.tracks))
        return ReadingResult("new", reading=self._reading(reading_id))

    def _read_before(self, source_id: int, path: str, stamp: Sequence) -> Optional[dict]:
        """The reading that was taken of this very file. (KDE leaves out the fraction of the second it was changed in.)"""
        with self._lock:
            row = self._db.execute(
                "SELECT id FROM readings WHERE source_id = ? AND file_path = ? AND ABS(file_mtime - ?) < 1 AND file_size = ?",
                (source_id, path, *stamp)).fetchone()
        return self._reading(row["id"]) if row else None

    def known_tracks(self, source_id: int) -> dict[str, Track]:
        """A source's tracks by persistent ID, as last read (their tags, for reading the next export)."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM tracks WHERE source_id = ? AND persistent_id IS NOT NULL",
                                    (source_id,)).fetchall()
        return {r["persistent_id"]: Track(
            persistent_id=r["persistent_id"], name=r["name"], artist=r["artist"], album_artist=r["album_artist"],
            album=r["album"], genre=r["genre"], year=r["year"], duration_ms=r["duration_ms"] or 0, play_count=0,
            skip_count=0, date_added=None, location=r["location"]) for r in rows}

    def read_device(self, source_id: int) -> list[ReadingResult]:
        """Read a Rockbox player, if it's connected: new listens from its logs, and a reading of its
        database's play counts when they changed. A player that isn't plugged in is no error."""
        source = self.source(source_id)
        root = rockbox.find_root(source["path"]) or self._moved_player(source)
        if root is None:
            log.info("%s isn't connected", source["path"])
            return []
        reading = rockbox.read_device(root)
        results = [ReadingResult("listens", plays=self.add_plays(source_id, reading.plays))]
        if reading.snapshot is not None:
            snapshot = reading.snapshot
            results.append(self._take_reading(source_id, snapshot.path, "automatic", lambda: snapshot))
        player = reading.player
        self.set_options(source_id, player={"target": player.target, "version": player.version,
                                            "logs": list(player.logs), "undated": reading.undated,
                                            "read_at": _now()})
        return results

    def read_database(self, source_id: int, contents: Optional[others.Contents] = None) -> list[ReadingResult]:
        """Read another app's file, if the app changed it: new listens from its log, and a reading of its
        counts. `contents`: what's in it, when it was read already (to connect it)."""
        source = self.source(source_id)
        path, known = others.newest(source["path"]), source["options"].get("database") or {}
        try:
            stamp = list(others.stamp(path))
            if contents is None:
                if stamp == known.get("stamp"):
                    return [ReadingResult("unchanged")]
                layout = others.Layout(**known["layout"]) if known.get("layout") else None
                contents = others.read(path, known.get("person"), layout)
        except OSError:
            return [_out_of_reach(path)]
        except ValueError as e:
            return [ReadingResult("error", error=str(e))]
        if path != source["path"]:
            self.set_path(source_id, path)
        results = []
        if contents.plays:
            new = self.add_plays(source_id, contents.plays)
            new -= match_log(self, source_id, contents.plays)  # the log is read whole: follow what was renamed in it
            results.append(ReadingResult("listens", plays=max(new, 0)))
        if contents.snapshot is not None:
            # With a log, counts matter only for what was played before it began: one reading has that.
            counted = any(r["source_id"] == source_id for r in self.readings())
            if (contents.plays and counted or self._read_before(source_id, path, stamp)
                    or self._just_counted(source_id, contents.snapshot)):
                with self._lock, self._db:
                    self._keep_details(source_id, contents.snapshot.tracks)  # a song can have been renamed
            else:
                reading_id = self._store(source_id, contents.snapshot, "automatic", path, stamp)
                results.append(ReadingResult("new", reading=self._reading(reading_id)))
        self.set_options(source_id, database={**known, "stamp": stamp})
        return results or [ReadingResult("unchanged")]

    def _just_counted(self, source_id: int, snapshot: Snapshot) -> bool:
        """Whether the latest reading has these very counts, and isn't old. (A server writes to its
        database all day long, played or not.)"""
        latest = max((r for r in self.readings() if r["source_id"] == source_id), key=lambda r: r["date"], default=None)
        if latest is None or abs(snapshot.date - datetime.fromisoformat(latest["date"])) >= SAME_COUNTS_EVERY:
            return False
        counts = lambda tracks: sorted((_track_key(t), t.play_count, t.skip_count) for t in tracks)
        return counts(self.load(latest["id"]).tracks) == counts(snapshot.tracks)

    def _moved_player(self, source: dict) -> Optional[str]:
        """The same player connected somewhere else (another drive letter or mount point)."""
        target = (source["options"].get("player") or {}).get("target")
        if not target:
            return None
        taken = {s["path"] for s in self.sources() if s["kind"] == source["kind"]}
        matches = [p for p in rockbox.discover() if p.target == target and p.path not in taken]
        if len(matches) != 1:
            return None
        self.set_path(source["id"], matches[0].path)
        log.info("%s is now connected at %s", source["path"], matches[0].path)
        return matches[0].path

    def _store(self, source_id: int, snapshot: Snapshot, origin: str, path: str, stamp: Sequence) -> int:
        with self._lock, self._db:
            self._must_exist(source_id)
            cursor = self._db.execute(
                """INSERT INTO readings (source_id, date, taken_at, origin, file_path, file_mtime, file_size,
                                         track_count, total_plays) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (source_id, snapshot.date.isoformat(timespec="seconds"), _now(), origin, path, *stamp,
                 len(snapshot.tracks), sum(t.play_count for t in snapshot.tracks)))
            reading_id = cursor.lastrowid
            self._keep_details(source_id, snapshot.tracks)
            ids = dict(self._db.execute("SELECT key, id FROM tracks WHERE source_id = ?", (source_id,)).fetchall())
            self._db.executemany(
                "INSERT OR REPLACE INTO counts (reading_id, track_id, plays, skips) VALUES (?, ?, ?, ?)",
                [(reading_id, ids[_track_key(t)], t.play_count, t.skip_count) for t in snapshot.tracks])
        return reading_id

    def _keep_details(self, source_id: int, tracks: Iterable[Track]) -> None:
        """Track details are kept once per source, as they were last read. (Inside a transaction.)"""
        self._must_exist(source_id)
        self._db.executemany(
            """INSERT INTO tracks (source_id, key, persistent_id, name, artist, album_artist, album, genre,
                                   year, duration_ms, date_added, location)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (source_id, key) DO UPDATE SET
                 name = excluded.name, artist = excluded.artist, album_artist = excluded.album_artist,
                 album = excluded.album, genre = excluded.genre, year = excluded.year,
                 duration_ms = excluded.duration_ms, date_added = excluded.date_added,
                 location = excluded.location""",
            [(source_id, _track_key(t), t.persistent_id, t.name, t.artist, t.album_artist, t.album, t.genre,
              t.year, t.duration_ms, t.date_added.isoformat() if t.date_added else None, t.location)
             for t in tracks])

    def _reading(self, reading_id: int) -> Optional[dict]:
        return next((r for r in self.readings() if r["id"] == reading_id), None)

    def load(self, reading_id: int) -> Snapshot:
        with self._lock:
            reading = self._db.execute("SELECT * FROM readings WHERE id = ?", (reading_id,)).fetchone()
            if reading is None:
                raise KeyError(reading_id)
            rows = self._db.execute("""
                SELECT t.*, c.plays, c.skips FROM counts c JOIN tracks t ON t.id = c.track_id
                WHERE c.reading_id = ?""", (reading_id,)).fetchall()
        tracks = [Track(
            persistent_id=r["persistent_id"], name=r["name"], artist=r["artist"], album_artist=r["album_artist"],
            album=r["album"], genre=r["genre"], year=r["year"], duration_ms=r["duration_ms"] or 0,
            play_count=r["plays"], skip_count=r["skips"],
            date_added=datetime.fromisoformat(r["date_added"]) if r["date_added"] else None,
            location=r["location"]) for r in rows]
        return Snapshot(path=reading["file_path"], date=datetime.fromisoformat(reading["date"]), tracks=tracks)

    def remove_readings(self, reading_ids: Iterable[int]) -> None:
        with self._lock, self._db:
            self._db.executemany("DELETE FROM readings WHERE id = ?", [(i,) for i in reading_ids])

    # --- plays ---

    def add_plays(self, source_id: int, plays: Iterable[Play]) -> int:
        """Store listens; ones already stored are skipped. Returns how many were new.
        Raises SourceRemoved when the source isn't there anymore."""
        plays = list(plays)
        if not plays:
            return 0
        with self._lock, self._db:
            if self._must_exist(source_id)["mode"] == "device":
                plays = self._not_logged_yet(source_id, plays)
            tracks: dict[str, Play] = {}
            for play in plays:  # each track's newest listen in the batch
                key = _play_key(play)
                if key not in tracks or play.played_at > tracks[key].played_at:
                    tracks[key] = play
            # Keep what's known about a track: a later play without a length or art doesn't erase it.
            # The cover comes from the track's newest listen, whatever order listens arrive in (syncs
            # fetch some again, newest first or oldest first). Newest by the source's own log: when a
            # song's length becomes known, the time its listens started moves (see Play.clock).
            self._db.executemany(
                """INSERT INTO tracks (source_id, key, name, artist, album_artist, album, duration_ms, art_url,
                                       genre, year, location)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (source_id, key) DO UPDATE SET
                     duration_ms = COALESCE(excluded.duration_ms, tracks.duration_ms),
                     genre = COALESCE(excluded.genre, tracks.genre),
                     year = COALESCE(excluded.year, tracks.year),
                     location = COALESCE(excluded.location, tracks.location),
                     art_url = CASE WHEN excluded.art_url IS NOT NULL AND NOT EXISTS (
                         SELECT 1 FROM plays p WHERE p.track_id = tracks.id AND COALESCE(p.clock, p.played_at) > ?)
                       THEN excluded.art_url ELSE tracks.art_url END""",
                [(source_id, key, p.name, p.artist, p.album_artist or p.artist, p.album, p.duration_ms, p.art_url,
                  p.genre, p.year, p.location, p.played_at if p.clock is None else p.clock) for key, p in tracks.items()])
            ids = dict(self._db.execute("SELECT key, id FROM tracks WHERE source_id = ?", (source_id,)).fetchall())
            before = self._db.total_changes
            self._db.executemany(
                """INSERT OR IGNORE INTO plays (source_id, track_id, played_at, ms_played, skipped, clock)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [(source_id, ids[_play_key(p)], p.played_at, p.ms_played, int(p.skipped), p.clock) for p in plays])
            return self._db.total_changes - before

    def _not_logged_yet(self, source_id: int, plays: list[Play]) -> list[Play]:
        """Leave out the lines of a player's logs that were read before.

        What the player's own clock said is what tells: the same line can come back with other tags
        (filled in differently since), or as another time (this computer's time zone changed since).
        Two tracks can be logged in the same second, so as many lines of a second are new as there are
        more of them than before.
        """
        stored: dict[int, set[str]] = {}
        no_clock = set()  # Beta 2 didn't keep the clock's time
        for at, clock, key in self._db.execute(
                "SELECT p.played_at, p.clock, t.key FROM plays p JOIN tracks t ON t.id = p.track_id WHERE p.source_id = ?",
                (source_id,)):
            if clock is None:
                no_clock.add(at)
            else:
                stored.setdefault(clock, set()).add(key)
        lines: dict[int, dict[str, Play]] = {}
        for play in plays:
            lines.setdefault(play.clock, {}).setdefault(play_key(play), play)
        new, seen_again = [], []
        for clock, logged in lines.items():
            before = stored.get(clock, set())
            unknown = [play for key, play in logged.items() if key not in before]
            for play in unknown[:max(len(logged) - len(before), 0)]:
                if play.played_at in no_clock:
                    seen_again.append((clock, source_id, play.played_at))
                else:
                    new.append(play)
        self._db.executemany("UPDATE plays SET clock = ? WHERE source_id = ? AND played_at = ? AND clock IS NULL",
                             seen_again)
        return new

    def plays(self, source_ids: Iterable[int], start: Optional[int] = None, end: Optional[int] = None) -> list[sqlite3.Row]:
        """Listens from these sources with start <= played_at < end, oldest first, with track details."""
        ids = list(source_ids)
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        query = f"""SELECT p.source_id, p.played_at, p.ms_played, p.skipped, t.id AS track_id, t.name, t.artist,
                           t.album_artist, t.album, t.genre, t.year, t.duration_ms, t.location, t.art_url
                    FROM plays p JOIN tracks t ON t.id = p.track_id
                    WHERE p.source_id IN ({marks}) AND p.played_at >= ? AND p.played_at < ?
                    ORDER BY p.played_at"""
        with self._lock:
            return self._db.execute(query, (*ids, start if start is not None else -2**62,
                                            end if end is not None else 2**62)).fetchall()

    def existing_plays(self, source_id: int, start: int, end: int) -> dict[tuple[int, str], Optional[int]]:
        """The stored listens with start <= played_at <= end: (played_at, track key), and their Play.clock."""
        with self._lock:
            rows = self._db.execute("""SELECT p.played_at, t.key, p.clock FROM plays p JOIN tracks t ON t.id = p.track_id
                                       WHERE p.source_id = ? AND p.played_at BETWEEN ? AND ?""",
                                    (source_id, start, end)).fetchall()
        return {(r[0], r[1]): r[2] for r in rows}

    def remove_plays(self, source_id: int, plays: Iterable[tuple[int, str]]) -> int:
        """Delete stored listens, given as (played_at, track key), and the tracks left without
        any. Returns how many listens were deleted."""
        with self._lock, self._db:
            before = self._db.total_changes
            self._db.executemany(
                """DELETE FROM plays WHERE source_id = ? AND played_at = ?
                   AND track_id IN (SELECT id FROM tracks WHERE source_id = ? AND key = ?)""",
                [(source_id, at, source_id, key) for at, key in plays])
            removed = self._db.total_changes - before
            self._db.execute("""DELETE FROM tracks WHERE source_id = ?
                                AND id NOT IN (SELECT track_id FROM plays WHERE source_id = ?)
                                AND id NOT IN (SELECT track_id FROM counts)""",
                             (source_id, source_id))
        return removed

    def forget_plays(self, source_id: int) -> int:
        """Delete a source's listens and sync progress (it then imports everything again)."""
        with self._lock, self._db:
            deleted = self._db.execute("DELETE FROM plays WHERE source_id = ?", (source_id,)).rowcount
        self.set_options(source_id, sync={})
        known = self.source(source_id)["options"].get("database")
        if known:
            self.set_options(source_id, database={**known, "stamp": None})
        return deleted

    def changes(self) -> int:
        """Goes up whenever something in the library changes."""
        with self._lock:
            return self._db.total_changes

    def stats(self) -> dict:
        with self._lock:
            counts = {table: self._db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                      for table in ("sources", "readings", "tracks", "counts", "plays")}
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
        return {"schema": version, "rows": counts}

    def first_plays(self, source_ids: Iterable[int]) -> list[sqlite3.Row]:
        """When each track was first played (for spotting what was new in a period)."""
        ids = list(source_ids)
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        with self._lock:
            return self._db.execute(f"""
                SELECT t.name, t.artist, MIN(p.played_at) AS first
                FROM plays p JOIN tracks t ON t.id = p.track_id
                WHERE p.source_id IN ({marks}) AND p.skipped = 0 GROUP BY t.id""", ids).fetchall()

    def song_locations(self, source_id: int) -> list[Optional[str]]:
        """Where the songs in a source's latest reading are."""
        with self._lock:
            return [row["location"] for row in self._db.execute("""
                SELECT t.location FROM counts c JOIN tracks t ON t.id = c.track_id
                WHERE c.reading_id = (SELECT id FROM readings WHERE source_id = ? ORDER BY date DESC, id DESC LIMIT 1)""",
                (source_id,))]

    def library_tracks(self) -> list[sqlite3.Row]:
        """Every track of every counter source, newest details first: used to fill in what
        play sources don't know (genre, year, length, the music file for artwork)."""
        with self._lock:
            return self._db.execute("""
                SELECT t.name, t.artist, t.album, t.genre, t.year, t.duration_ms, t.location
                FROM tracks t JOIN sources s ON s.id = t.source_id
                WHERE s.mode IN ('file', 'folder', 'device', 'database') ORDER BY t.id DESC""").fetchall()
