"""Rockbox players: what the player records about your listening, read off its drive.

A Rockbox player can keep three records, each one optional:

- The playback log (Rockbox 4: Settings → Playback Settings → Logging):
  `.rockbox/playback.log`, a line per track played, `time:elapsed ms:length
  ms:path`. A log past 512 KB is renamed playback_0001.log and so on. The
  Last.fm Scrobbler plugin moves the lines into `.rockbox/playback_old.log`,
  marking each one, and adds them to the scrobbler log.
- The scrobbler log, `.scrobbler.log` at the root of the drive: the
  Audioscrobbler format, a tab-separated line per track with its tags, written
  by the scrobbler plugin (or by Rockbox itself, before version 4). Desktop
  scrobblers empty it after uploading.
- The database (`.rockbox/database_*.tcd`): every track's tags, and how often
  each was played when "Gather runtime data" is on.

The logs become listens; TunesBack keeps them, so a log that is emptied later
loses nothing. The database fills in what the playback log doesn't say (it
only has paths), and its play counts become readings, like an iTunes library.

The playback log has the time a track ended, or was stopped; a listen is dated
when it started. The scrobbler log should have the start, says its format, but
Rockbox 4's plugin copies the playback log's time: a listen found only there
(the playback log was gone before TunesBack read it) can be a song late.

Times in both logs come from the player's clock, which has no time zone: its
wall clock time, written as if it were UTC. They are taken to be in this
computer's time zone. Players without a clock write no usable times; those
listens are counted as undated and left out.
"""
from __future__ import annotations

import ctypes
import logging
import os
import platform
import re
import string
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from ..model import Snapshot, Track, clean_text
from .plays import Play
from .tags import FileTags, guess_from_path, read_tags

log = logging.getLogger(__name__)

ROCKBOX_DIR = ".rockbox"
SCROBBLER_LOGS = (".scrobbler.log", ".scrobbler-timeless.log")
_NUMBERED_LOG = re.compile(r"^playback_(\d{4})\.log$", re.IGNORECASE)
UNTAGGED = {"<untagged>"}  # the scrobbler log's "<UNTAGGED>", the database's "<Untagged>"
# Times before this are a clockless player's milliseconds since it was switched on.
EARLIEST = 946684800  # 2000-01-01
# A listen at least this far into a track counts as a play, not a skip (as Last.fm counts).
PLAYED_SHARE, PLAYED_MS = 0.5, 240_000


# --- the logs ---

@dataclass(slots=True)
class Entry:
    """One line of a log, before it is matched to its track."""

    at: int  # the log's time, as the player wrote it
    utc: bool = False  # the time is real UTC, not the player's wall clock
    elapsed_ms: Optional[int] = None
    length_ms: Optional[int] = None
    path: Optional[str] = None  # where the file is on the player, "/Music/..."
    skipped: bool = False
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None


def _skipped(elapsed_ms: int, length_ms: int) -> bool:
    return elapsed_ms < min(length_ms * PLAYED_SHARE, PLAYED_MS)


def read_playback_log(path: str) -> list[Entry]:
    """Lines of a playback log, in the order played. Handles the scrobbler plugin's marks in
    playback_old.log: ' ' kept, '!' too short (a skip), '@' a duplicate it set aside."""
    entries = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\r\n")
            mark = line[:1] if line[:1] in (" ", "!", "@") else ""
            line = line[len(mark):]
            if not line or line.startswith("#") or mark == "@":
                continue
            at, elapsed, length, file = (line.split(":", 3) + ["", "", "", ""])[:4]
            try:
                at, elapsed, length = int(at), int(elapsed), int(length)
            except ValueError:
                log.debug("Skipping a line of %s: %r", path, line)
                continue
            if length <= 0 or elapsed < 0 or elapsed > length or not file:
                continue  # as the scrobbler plugin does: a stream, or a damaged line
            entries.append(Entry(at=at, elapsed_ms=elapsed, length_ms=length, path=file,
                                 skipped=mark == "!" or _skipped(elapsed, length)))
    return entries


def read_scrobbler_log(path: str) -> list[Entry]:
    """Lines of an Audioscrobbler log (format 1.1)."""
    entries = []
    utc = False
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if line.startswith("#"):
                if line.upper().startswith("#TZ/"):
                    utc = line[4:].strip().upper() == "UTC"
                continue
            fields = line.split("\t")
            if len(fields) < 7:
                continue
            artist, album, title, _number, length, rating, at = fields[:7]
            try:
                at, length_s = int(at), int(length)
            except ValueError:
                log.debug("Skipping a line of %s: %r", path, line)
                continue
            entry = Entry(at=at, utc=utc, length_ms=length_s * 1000 if length_s > 0 else None,
                          skipped=rating.strip().upper() == "S")
            if artist.strip().casefold() in UNTAGGED:
                entry.path = title  # the file's name, for want of tags
            else:
                entry.artist, entry.album, entry.title = clean_text(artist), clean_text(album), clean_text(title)
            entries.append(entry)
    return entries


def _playback_logs(rockbox_dir: str) -> list[str]:
    """The playback logs, oldest first: what the scrobbler plugin set aside, the full ones, the current one."""
    try:
        names = os.listdir(rockbox_dir)
    except OSError:
        return []
    lower = {n.lower(): n for n in names}
    numbered = sorted((n for n in names if _NUMBERED_LOG.match(n)), key=lambda n: int(_NUMBERED_LOG.match(n).group(1)))
    found = [lower.get("playback_old.log"), *numbered, lower.get("playback.log")]
    return [os.path.join(rockbox_dir, n) for n in found if n]


def merge_resumes(entries: Iterable[Entry]) -> tuple[list[Entry], set[int]]:
    """One listen per play: a track stopped and later carried on from where it was (with no other
    track played in between) is logged twice; keep the later line. Returns the listens and the times of
    the lines set aside, so the same lines in the scrobbler log can be set aside too."""
    kept: list[Entry] = []
    merged: set[int] = set()
    # Each line once: the scrobbler plugin copies them into playback_old.log, and can be set to keep the originals.
    lines = {(e.at, e.path, e.elapsed_ms): e for e in entries}
    # In time order: it writes the current log before older, rotated ones.
    for entry in sorted(lines.values(), key=lambda e: e.at):
        last = kept[-1] if kept else None
        carried_on = (entry.elapsed_ms or 0) - (last.elapsed_ms or 0) if last else 0
        # Carrying on takes at least as long as the extra it played (give or take the clock's second).
        if (last is not None and last.path == entry.path and last.length_ms == entry.length_ms
                and carried_on > 0 and entry.at - last.at >= carried_on // 1000 - 2):
            merged.add(last.at)
            kept[-1] = entry
        else:
            kept.append(entry)
    return kept, merged - {e.at for e in kept}


def from_player_clock(at: int, utc: bool = False) -> int:
    """Unix time for a time the player wrote: its wall clock, taken to be in this computer's time zone."""
    if utc:
        return at
    wall = datetime(1970, 1, 1) + timedelta(seconds=at)
    return int(wall.timestamp())  # a naive datetime is local time


# --- the database ---

_TAGS_20 = ["artist", "album", "genre", "title", "filename", "composer", "comment", "albumartist", "grouping",
            "year", "discnumber", "tracknumber", "bitrate", "length", "playcount", "rating", "playtime",
            "lastplayed", "commitid", "mtime"]
_TAGS_22 = _TAGS_20 + ["lastelapsed", "lastoffset"]  # Rockbox 3.x
_TAGS_23 = _TAGS_22[:12] + ["canonicalartist"] + _TAGS_22[12:]  # Rockbox 4
LAYOUTS = {20: _TAGS_20, 22: _TAGS_22, 23: _TAGS_23}
STRING_TAGS = ("artist", "album", "genre", "title", "filename", "composer", "comment", "albumartist", "grouping",
               "canonicalartist")
FLAG_DELETED = 0x1
_MAGIC_PREFIX = 0x544348  # "TCH", then the format version
_MASTER = "database_idx.tcd"
_HEADER = 24  # magic, data size, entry count, serial, commit id, dirty


@dataclass(frozen=True, slots=True)
class DatabaseTrack:
    path: str
    title: Optional[str]
    artist: Optional[str]
    album: Optional[str]
    album_artist: Optional[str]
    genre: Optional[str]
    year: Optional[int]
    length_ms: Optional[int]
    play_count: int
    last_played: int  # a counter the player increases with each play, not a time


@dataclass
class Database:
    path: str  # the master file
    tracks: list[DatabaseTrack] = field(default_factory=list)

    def __post_init__(self):
        self.by_path = {t.path: t for t in self.tracks}
        self.by_folded_path = {t.path.casefold(): t for t in self.tracks}

    def find(self, path: str) -> Optional[DatabaseTrack]:
        return self.by_path.get(path) or self.by_folded_path.get(path.casefold())

    @property
    def gathers_counts(self) -> bool:
        """Whether "Gather runtime data" is on (or was, at some point)."""
        return any(t.play_count or t.last_played for t in self.tracks)


def _endian(data: bytes) -> Optional[str]:
    for order in ("<", ">"):
        if len(data) >= 4 and struct.unpack_from(order + "I", data)[0] >> 8 == _MAGIC_PREFIX:
            return order
    return None


def read_database(rockbox_dir: str) -> Optional[Database]:
    """The player's database, or None when it has none. Raises ValueError for one in a format
    TunesBack doesn't know."""
    master = os.path.join(rockbox_dir, _MASTER)
    try:
        with open(master, "rb") as f:
            data = f.read()
    except OSError:
        return None
    order = _endian(data)
    if order is None or len(data) < _HEADER:
        raise ValueError("The player's database isn't in a format TunesBack knows.")
    _magic, datasize, count = struct.unpack_from(order + "3i", data)
    if count <= 0:
        return Database(master)
    size = datasize // count if datasize > 0 and datasize % count == 0 else (len(data) - _HEADER) // count
    tags = LAYOUTS.get(size // 4 - 1)
    if tags is None or _HEADER + size * count > len(data):
        raise ValueError("The player's database is from a version of Rockbox TunesBack doesn't know.")
    files: dict[int, Optional[bytes]] = {}

    def text(tag_index: int, offset: int) -> Optional[str]:
        if tag_index not in files:
            try:
                with open(os.path.join(rockbox_dir, f"database_{tag_index}.tcd"), "rb") as f:
                    files[tag_index] = f.read()
            except OSError:
                files[tag_index] = None
        blob = files[tag_index]
        if blob is None or offset < 12 or offset + 8 > len(blob):
            return None
        length, _idx = struct.unpack_from(order + "2i", blob, offset)
        if length <= 0 or offset + 8 + length > len(blob):
            return None
        value = blob[offset + 8:offset + 8 + length].split(b"\0", 1)[0].decode("utf-8", "replace")
        value = clean_text(value)
        return None if value is None or value.casefold() in UNTAGGED else value

    entry = struct.Struct(f"{order}{len(tags) + 1}i")
    index = {name: i for i, name in enumerate(tags)}
    tracks = []
    for n in range(count):
        values = entry.unpack_from(data, _HEADER + n * size)
        if values[-1] & FLAG_DELETED:
            continue
        get = lambda name: values[index[name]]
        path = text(index["filename"], get("filename"))
        if not path:
            continue
        tracks.append(DatabaseTrack(
            path=path, title=text(index["title"], get("title")), artist=text(index["artist"], get("artist")),
            album=text(index["album"], get("album")), album_artist=text(index["albumartist"], get("albumartist")),
            genre=text(index["genre"], get("genre")), year=get("year") if 1000 < get("year") < 3000 else None,
            length_ms=get("length") or None, play_count=max(get("playcount"), 0),
            last_played=max(get("lastplayed"), 0)))
    return Database(master, tracks)


# --- the player ---

def find_root(path: Optional[str]) -> Optional[str]:
    """The player's drive, given it or its .rockbox folder; None when it isn't a Rockbox player
    (or isn't connected)."""
    if not path:
        return None
    path = os.path.normpath(os.path.expanduser(path.strip()))
    if os.path.basename(path).lower() == ROCKBOX_DIR:
        path = os.path.dirname(path)
    return path if os.path.isdir(os.path.join(path, ROCKBOX_DIR)) else None


def player_info(root: str) -> dict:
    """What .rockbox/rockbox-info.txt says: {"target": "ipod6g", "version": "4.0", ...}."""
    info = {}
    try:
        with open(os.path.join(root, ROCKBOX_DIR, "rockbox-info.txt"), encoding="utf-8", errors="replace") as f:
            for line in f:
                key, sep, value = line.partition(":")
                if sep:
                    info[key.strip().lower().replace(" ", "_")] = value.strip()
    except OSError:
        pass
    return info


def _mount_points() -> list[str]:
    system = platform.system()
    if system == "Windows":
        try:  # removable and fixed drives only: asking a disconnected network drive can hang
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            drives = [f"{letter}:\\" for i, letter in enumerate(string.ascii_uppercase) if mask >> i & 1]
            return [d for d in drives if d[0] not in "AB" and ctypes.windll.kernel32.GetDriveTypeW(d) in (2, 3)]
        except (AttributeError, OSError):
            return []
    bases = ["/Volumes"] if system == "Darwin" else []
    if system != "Darwin":
        user = os.environ.get("USER") or ""
        bases = [f"/media/{user}", f"/run/media/{user}", "/media", "/mnt"]
    points = []
    for base in bases:
        try:
            points += [os.path.join(base, n) for n in sorted(os.listdir(base))]
        except OSError:
            continue
    return points


@dataclass(frozen=True, slots=True)
class Player:
    path: str
    target: Optional[str]
    version: Optional[str]
    logs: tuple[str, ...]  # which records it keeps: "playback", "scrobbler", "database"


def describe(root: str) -> Player:
    info = player_info(root)
    rockbox_dir = os.path.join(root, ROCKBOX_DIR)
    logs = []
    if _playback_logs(rockbox_dir):
        logs.append("playback")
    if any(os.path.isfile(os.path.join(root, name)) for name in SCROBBLER_LOGS):
        logs.append("scrobbler")
    if os.path.isfile(os.path.join(rockbox_dir, _MASTER)):
        logs.append("database")
    return Player(path=root, target=info.get("target"), version=info.get("version"), logs=tuple(logs))


def discover(places: Optional[Iterable[str]] = None) -> list[Player]:
    """Rockbox players connected to this computer."""
    found = []
    for place in (_mount_points() if places is None else places):
        root = find_root(place)
        if root and root not in (p.path for p in found):
            found.append(describe(root))
    return found


@dataclass
class DeviceReading:
    """Everything read off a player in one go."""

    player: Player
    plays: list[Play]
    undated: int  # listens with no usable time (a player without a clock)
    database: Optional[Database]
    snapshot: Optional[Snapshot]  # the database's play counts, when it keeps them


def _file_uri(root: str, path: str) -> Optional[str]:
    if not path.startswith("/") or path.startswith("/<"):  # "/<MMC1>/...": a second drive we can't see
        return None
    return Path(root, *[p for p in path.split("/") if p]).as_uri()


class _Resolver:
    """Tags for a file on the player: the database, then the file itself, then its name."""

    def __init__(self, root: str, database: Optional[Database]):
        self.root, self.database = root, database
        self._files: dict[str, FileTags] = {}

    def tags(self, path: str) -> FileTags:
        known = self.database.find(path) if self.database else None
        if known and known.title:
            return FileTags(title=known.title, artist=known.artist or known.album_artist, album=known.album,
                            album_artist=known.album_artist, genre=known.genre, year=known.year,
                            duration_ms=known.length_ms)
        if path not in self._files:
            uri = _file_uri(self.root, path)
            on_disk = Path(self.root, *[p for p in path.split("/") if p]) if uri else None
            self._files[path] = (read_tags(str(on_disk)) if on_disk and on_disk.is_file() else None) \
                or guess_from_path(path)
        return self._files[path]

    def extra(self, path: Optional[str]) -> dict:
        """Genre and year from the database, for a listen whose tags came from the scrobbler log."""
        known = self.database.find(path) if self.database and path else None
        return {"genre": known.genre, "year": known.year} if known else {}


def _play(entry: Entry, resolver: _Resolver, root: str) -> Optional[Play]:
    extra: dict = {}
    if entry.title and entry.artist:
        title, artist, album, album_artist = entry.title, entry.artist, entry.album, None
        extra = resolver.extra(entry.path)
    elif entry.path:
        tags = resolver.tags(entry.path) if entry.path.startswith("/") else guess_from_path(entry.path)
        title, artist, album, album_artist = tags.title, tags.artist, tags.album, tags.album_artist
        extra = {"genre": tags.genre, "year": tags.year}
        entry.length_ms = entry.length_ms or tags.duration_ms
    else:
        return None
    started = from_player_clock(entry.at, entry.utc) - (entry.elapsed_ms or 0) // 1000
    return Play.make(title, artist or "Unknown Artist", album, started,
                     ms_played=entry.elapsed_ms, skipped=entry.skipped, album_artist=album_artist,
                     duration_ms=entry.length_ms, location=_file_uri(root, entry.path) if entry.path else None,
                     clock=entry.at,
                     **{k: v for k, v in extra.items() if v})


def read_logs(root: str, database: Optional[Database] = None, now: Optional[float] = None) -> tuple[list[Play], int]:
    """Listens from every log on the player, each once. Returns (listens, how many had no usable time)."""
    rockbox_dir = os.path.join(root, ROCKBOX_DIR)
    played: list[Entry] = []
    for path in _playback_logs(rockbox_dir):
        try:
            played += read_playback_log(path)
        except OSError as e:
            log.warning("Can't read %s: %s", path, e)
    played, merged = merge_resumes(played)
    scrobbled: list[Entry] = []
    for name in SCROBBLER_LOGS:
        path = os.path.join(root, name)
        if os.path.isfile(path):
            try:
                scrobbled += read_scrobbler_log(path)
            except OSError as e:
                log.warning("Can't read %s: %s", path, e)

    # The scrobbler plugin copies playback log lines into the scrobbler log with the same time:
    # one listen, with the path and length from one and the tags from the other. Two tracks can be
    # logged in the same second (one ends and the next is skipped at once).
    by_time: dict[int, list[Entry]] = {}
    for entry in played:
        by_time.setdefault(entry.at, []).append(entry)
    listens = []
    for entry in scrobbled:
        if entry.at in merged:
            continue
        same_second = by_time.get(entry.at)
        if same_second:
            seconds = (entry.length_ms or 0) // 1000
            logged = next((e for e in same_second if e.length_ms // 1000 == seconds and e.skipped == entry.skipped),
                          same_second[0])
            same_second.remove(logged)
            logged.title, logged.artist, logged.album = entry.title, entry.artist, entry.album
            logged.utc = entry.utc
            entry = logged
        listens.append(entry)
    listens += (e for same_second in by_time.values() for e in same_second)

    latest = (now if now is not None else time.time()) + 24 * 3600
    resolver = _Resolver(root, database)
    plays, undated = [], 0
    for entry in listens:
        if entry.at < EARLIEST or from_player_clock(entry.at, entry.utc) > latest:
            undated += 1
            continue
        play = _play(entry, resolver, root)
        if play is not None:
            plays.append(play)
    plays.sort(key=lambda p: p.played_at)
    return plays, undated


def database_snapshot(root: str, database: Database) -> Snapshot:
    """The database's play counts as a reading, dated when the player last wrote them."""
    try:
        written = min(os.path.getmtime(database.path), time.time())
    except OSError:
        written = time.time()
    tracks = []
    for t in database.tracks:
        guess = guess_from_path(t.path) if not (t.title and t.artist) else None
        artist = t.artist or t.album_artist or (guess.artist if guess else None) or "Unknown Artist"
        tracks.append(Track(
            persistent_id="rockbox:" + t.path, name=t.title or (guess.title if guess else None) or "Unknown",
            artist=artist, album_artist=t.album_artist or artist,
            album=t.album or (guess.album if guess else None) or "Unknown Album",
            genre=t.genre, year=t.year, duration_ms=t.length_ms or 0, play_count=t.play_count, skip_count=0,
            date_added=None, location=_file_uri(root, t.path)))
    # Readings are dated in UTC, without a time zone, like an iTunes export's date.
    date = datetime.fromtimestamp(written, timezone.utc).replace(tzinfo=None)
    return Snapshot(path=database.path, date=date, tracks=tracks)


def read_device(root: str, now: Optional[float] = None) -> DeviceReading:
    """Read a connected player: its listens, and its database's play counts when it keeps them."""
    player = describe(root)
    try:
        database = read_database(os.path.join(root, ROCKBOX_DIR))
    except ValueError as e:
        log.warning("%s: %s", root, e)
        database = None
    plays, undated = read_logs(root, database, now)
    snapshot = database_snapshot(root, database) if database and database.gathers_counts else None
    log.info("Read %s: %d listens (%d undated), database: %s", root, len(plays), undated,
             f"{len(database.tracks)} tracks" if database else "none")
    return DeviceReading(player=player, plays=plays, undated=undated, database=database, snapshot=snapshot)

