"""Reading other music apps' own files: exactly for the ones TunesBack knows, and by working out
what's in them for the rest (guess.py).

An app's file gives its songs with their play counts, a log of listens, or both. The app's files
are only ever read (from a copy: tables.py).
"""
from __future__ import annotations

import logging
import os
import platform
import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable, Iterator, Optional
from urllib.parse import quote, unquote, urlsplit

from ..model import Snapshot, Track, clean_text
from . import foobar2000, itunes_xml, spotify
from .guess import guess, prepare
from .plays import Play
from .tables import Unreadable, open_tables, quoted, stamp, tables

__all__ = ["App", "APPS", "Contents", "Layout", "Listener", "discover", "newest", "read", "stamp"]

log = logging.getLogger(__name__)

SYSTEM = platform.system()
OTHER = "other"  # the kind of a source from an app TunesBack doesn't know


@dataclass(frozen=True)
class Layout:
    """How to read a file. Each query gives what it can of a Track's or a Play's details, by name."""
    app: str = OTHER
    songs: Optional[str] = None
    listens: Optional[str] = None
    people: Optional[str] = None  # a server's: id, name and plays of everyone who listened there
    sure: bool = False  # it was tested with the real app's own files


@dataclass(frozen=True)
class Listener:
    id: str
    name: str
    plays: int


@dataclass(frozen=True)
class Contents:
    layout: Layout
    snapshot: Optional[Snapshot]  # None when the file only has a log
    plays: list[Play]
    people: list[Listener]  # when there are several and none was chosen, there are no plays


# ---------- the apps it knows ----------

class _Columns:
    """A database's tables, for queries that have to work with several versions of an app."""

    def __init__(self, db: sqlite3.Connection):
        self.tables = {name.lower(): {c.lower() for c in columns} for name, columns in tables(db).items()}

    def has(self, table: str, *columns: str) -> bool:
        return set(map(str.lower, columns)) <= self.tables.get(table.lower(), set())

    def first(self, table: str, *columns: str, of: str = "") -> str:
        """The first of these columns the table has, or NULL."""
        return next((f"{of}{quoted(c)}" for c in columns if c.lower() in self.tables[table.lower()]), "NULL")


def _part(start: str) -> str:
    """SQL that tells songs in the same file apart (an album in one file, with a cue sheet)."""
    return f"CASE WHEN {start} > 0 THEN '#' || {start} ELSE '' END"


def _qt_player(app: str, path: str) -> Callable[[_Columns], Optional[Layout]]:
    """Strawberry, and Clementine that it came from. Lengths are in nanoseconds."""
    def layout(db: _Columns) -> Optional[Layout]:
        wanted = ("title", "artist", "album", "albumartist", "playcount", "skipcount", "lastplayed", "length", path)
        if not db.has("songs", *wanted) or db.has("songs", "url", "filename"):
            return None
        # Songs streamed from a service through Strawberry are in tables of their own.
        songs = ["songs", *sorted(t for t in db.tables if t.endswith("_songs") and db.has(t, *wanted, "year", "genre"))]
        return Layout(app, " UNION ALL ".join(f"""
            SELECT {path} || {_part(db.first(t, "beginning"))} AS id, title, artist, album,
                   albumartist AS album_artist, genre, year, length / 1000000 AS length_ms, playcount AS plays,
                   skipcount AS skips, {path} AS path FROM {quoted(t)}""" for t in songs), sure=True)
    return layout


def _rhythmbox(db: _Columns) -> Optional[Layout]:
    if not (db.has("rhythmdb", "version") and db.has("entry", "type", "title", "artist", "location")):
        return None
    first = lambda column: db.first("entry", column)
    # Its dates are days since the year 1.
    return Layout("rhythmbox", f"""
        SELECT location AS id, title, artist, {first("album")} AS album, {first("album-artist")} AS album_artist,
               nullif({first("genre")}, 'Unknown') AS genre, strftime('%Y', nullif({first("date")}, 0) + 1721424.5) AS year,
               {first("duration")} * 1000 AS length_ms, {first("play-count")} AS plays, location AS path
        FROM entry WHERE type = 'song'""", sure=True)


def _kodi(db: _Columns) -> Optional[Layout]:
    if not (db.has("song", "strTitle", "iTimesPlayed", "idAlbum", "idPath", "strFileName") and db.has("album", "strAlbum")
            and db.has("path", "strPath")):
        return None
    song = lambda *columns: db.first("song", *columns, of="s.")
    return Layout("kodi", f"""
        SELECT p.strPath || s.strFileName || {_part(song("iStartOffset"))} AS id,
               s.strTitle AS title, {song("strArtistDisp", "strArtists")} AS artist, a.strAlbum AS album,
               {db.first("album", "strArtistDisp", "strArtists", of="a.")} AS album_artist, {song("strGenres")} AS genre,
               {song("strReleaseDate", "iYear")} AS year, {song("iDuration")} * 1000 AS length_ms, s.iTimesPlayed AS plays,
               p.strPath || s.strFileName AS path
        FROM song s LEFT JOIN album a ON a.idAlbum = s.idAlbum LEFT JOIN path p ON p.idPath = s.idPath""", sure=True)


def _navidrome(db: _Columns) -> Optional[Layout]:
    if not (db.has("media_file", "id", "title", "artist", "album") and db.has("annotation", "item_id", "item_type", "play_count")):
        return None
    of = lambda *columns: db.first("media_file", *columns, of="m.")
    genre = f"nullif({of('genre')}, '')"
    if db.has("media_file", "tags"):
        genre = f"coalesce({genre}, CASE WHEN json_valid(m.tags) THEN json_extract(m.tags, '$.genre[0].value') END)"
    libraries = db.has("library", "id", "path") and db.has("media_file", "library_id")
    details = f"""m.title, m.artist, m.album, {of("album_artist")} AS album_artist, {genre} AS genre, {of("year")} AS year,
                  {of("duration")} * 1000 AS length_ms, {"l.path || '/' || " if libraries else ""}{of("path")} AS path"""
    library = "LEFT JOIN library l ON l.id = m.library_id" if libraries else ""
    listens = f"""
        SELECT {details}, s.submission_time AS at FROM scrobbles s JOIN media_file m ON m.id = s.media_file_id {library}
        WHERE s.user_id = :person""" if db.has("scrobbles", "media_file_id", "user_id", "submission_time") else None
    return Layout("navidrome", f"""
        SELECT m.id, {details}, a.play_count AS plays FROM media_file m {library}
        LEFT JOIN annotation a ON a.item_id = m.id AND a.item_type = 'media_file' AND a.user_id = :person""", listens, """
        SELECT u.id, coalesce(nullif(u.name, ''), u.user_name) AS name, sum(a.play_count) AS plays
        FROM annotation a JOIN user u ON u.id = a.user_id WHERE a.item_type = 'media_file' GROUP BY u.id""", sure=True)


def _jellyfin(db: _Columns) -> Optional[Layout]:
    if db.has("TypedBaseItems", "guid"):
        raise Unreadable("is from an older Jellyfin. Update Jellyfin, then choose its jellyfin.db")
    if not (db.has("BaseItems", "Id", "Name", "Artists", "Type") and db.has("UserData", "ItemId", "UserId", "PlayCount")
            and db.has("Users", "Id", "Username")):
        return None
    song = "Type = 'MediaBrowser.Controller.Entities.Audio.Audio'"
    # It can count the same plays under several keys (CustomDataKey): they're one count.
    return Layout("jellyfin", f"""
        SELECT b.Id AS id, b.Name AS title, replace(b.Artists, '|', ', ') AS artist, b.Album AS album,
               replace(b.AlbumArtists, '|', ', ') AS album_artist, substr(b.Genres, 1, instr(b.Genres || '|', '|') - 1) AS genre,
               b.ProductionYear AS year, b.RunTimeTicks / 10000 AS length_ms, u.plays, b.Path AS path
        FROM BaseItems b LEFT JOIN (SELECT ItemId, max(PlayCount) AS plays FROM UserData WHERE UserId = :person GROUP BY ItemId) u
             ON u.ItemId = b.Id WHERE b.{song}""", None, f"""
        SELECT u.Id AS id, u.Username AS name, sum(d.plays) AS plays FROM Users u JOIN (
            SELECT UserId, ItemId, max(PlayCount) AS plays FROM UserData GROUP BY UserId, ItemId) d ON d.UserId = u.Id
        JOIN BaseItems b ON b.Id = d.ItemId AND b.{song} GROUP BY u.Id""", sure=True)


def _mediamonkey(db: _Columns) -> Optional[Layout]:
    """From its documentation and scripts people wrote for it, not from the real app: so not `sure`."""
    if not db.has("Songs", "ID", "SongTitle", "Artist", "Album", "PlayCounter", "SongPath"):
        return None
    of = lambda column: db.first("Songs", column, of="s.")
    first = lambda column: f"trim(substr({of(column)}, 1, instr({of(column)} || ';', ';') - 1))"
    details = f"""s.SongTitle AS title, replace(s.Artist, ';', ',') AS artist, s.Album AS album,
                  replace({of("AlbumArtist")}, ';', ',') AS album_artist, {first("Genre")} AS genre, {of("Year")} AS year,
                  {of("SongLength")} AS length_ms, s.SongPath AS path"""
    # Days since the end of 1899, and in UTC: how far this computer was from it is in UTCOffset.
    listens = f"""
        SELECT {details}, CAST(round((p.PlayDate - 25569) * 86400) AS INTEGER) AS at FROM Played p JOIN Songs s ON s.ID = p.IDSong
        """ if db.has("Played", "IDSong", "PlayDate") else None
    return Layout("mediamonkey", f"SELECT s.ID AS id, {details}, s.PlayCounter AS plays, {of('SkipCount')} AS skips FROM Songs s",
                  listens)


@dataclass(frozen=True)
class App:
    name: str
    layout: Optional[Callable[[_Columns], Optional[Layout]]]  # None: it's read by itunes_xml
    places: dict[str, tuple[str, ...]]  # where it keeps its file, on each system
    server: bool = False  # its songs are on the server's own drives


APPS = {
    "strawberry": App("Strawberry", _qt_player("strawberry", "url"), {
        "Linux": ("~/.local/share/strawberry/strawberry/strawberry.db",
                  "~/.var/app/org.strawberrymusicplayer.strawberry/data/strawberry/strawberry/strawberry.db"),
        "Darwin": ("~/Library/Application Support/strawberry/strawberry/strawberry.db",),
        "Windows": ("%LOCALAPPDATA%/strawberry/strawberry/strawberry.db", "%APPDATA%/strawberry/strawberry/strawberry.db")}),
    "clementine": App("Clementine", _qt_player("clementine", "filename"), {
        "Linux": ("~/.config/Clementine/clementine.db",
                  "~/.var/app/org.clementine_player.Clementine/config/Clementine/clementine.db"),
        "Darwin": ("~/Library/Application Support/Clementine/clementine.db",),
        "Windows": ("~/.config/Clementine/clementine.db",)}),
    "rhythmbox": App("Rhythmbox", _rhythmbox, {
        "Linux": ("~/.local/share/rhythmbox/rhythmdb.xml",
                  "~/.var/app/org.gnome.Rhythmbox3/data/rhythmbox/rhythmdb.xml")}),
    "kodi": App("Kodi", _kodi, {
        "Linux": ("~/.kodi/userdata/Database/MyMusic*.db", "~/.var/app/tv.kodi.Kodi/data/userdata/Database/MyMusic*.db"),
        "Darwin": ("~/Library/Application Support/Kodi/userdata/Database/MyMusic*.db",),
        "Windows": ("%APPDATA%/Kodi/userdata/Database/MyMusic*.db",
                    "%LOCALAPPDATA%/Packages/XBMCFoundation.Kodi_4n2hpmxwrvr6p/LocalCache/Roaming/Kodi/userdata/Database/MyMusic*.db")}),
    "musicbee": App("MusicBee", None, {"Windows": ("~/Music/MusicBee/iTunes Music Library.xml",),
                                       "Linux": ("~/Music/MusicBee/iTunes Music Library.xml",)}),
    "mediamonkey": App("MediaMonkey", _mediamonkey, {
        "Windows": ("%APPDATA%/MediaMonkey5/MM5.DB", "%APPDATA%/MediaMonkey/MM.DB")}),
    "navidrome": App("Navidrome", _navidrome, {
        "Linux": ("/var/lib/navidrome/navidrome.db",), "Windows": ("%PROGRAMDATA%/Navidrome/navidrome.db",)}, server=True),
    "jellyfin": App("Jellyfin", _jellyfin, {
        "Linux": ("/var/lib/jellyfin/data/jellyfin.db", "~/.local/share/jellyfin/data/jellyfin.db"),
        "Darwin": ("~/Library/Application Support/jellyfin/data/jellyfin.db",),
        "Windows": ("%PROGRAMDATA%/Jellyfin/Server/data/jellyfin.db", "%LOCALAPPDATA%/jellyfin/data/jellyfin.db")}, server=True),
}


# ---------- finding them ----------

@dataclass(frozen=True)
class Candidate:
    app: str
    path: str


def discover() -> list[Candidate]:
    """The apps' files that are in their usual places on this computer."""
    found = []
    for app, about in APPS.items():
        for place in about.places.get(SYSTEM, ()):
            place = os.path.expandvars(os.path.expanduser(place)) if "%" not in place else _windows_place(place)
            if place is None:
                continue
            path = newest(place)
            if os.path.isfile(path) and os.access(path, os.R_OK):
                found.append(Candidate(app, os.path.normpath(path)))
    return found


def _windows_place(place: str) -> Optional[str]:
    variable, _, rest = place[1:].partition("%")
    folder = os.environ.get(variable)
    return folder + rest if folder else None


def newest(path: str) -> str:
    """The database Kodi uses now. An update of Kodi can copy it to one with a higher number, and
    leave the old one behind."""
    folder, name = os.path.split(path)
    if not re.fullmatch(r"MyMusic(\d+|\*)\.db", name):
        return path
    try:
        versions = [int(m[1]) for n in os.listdir(folder) if (m := re.fullmatch(r"MyMusic(\d+)\.db", n))]
    except OSError:
        return path
    return os.path.join(folder, f"MyMusic{max(versions)}.db") if versions else path


# ---------- reading them ----------

def read(path: str, person: Optional[str] = None, layout: Optional[Layout] = None) -> Contents:
    """What's in an app's file: `person`'s, on a server that several people use. `layout`: how it was
    read before, when it isn't an app TunesBack knows. Raises ValueError or OSError."""
    name = os.path.basename(path)
    try:
        _has_its_own_reader(path)
        with open_tables(path) as db:
            return _read(db, path, person, layout)
    except Unreadable as e:
        raise ValueError(f"“{name}” {e}.") from e
    except (sqlite3.Error, UnicodeError, OverflowError) as e:
        log.warning("Reading %s: %s", path, e)
        if layout is not None and isinstance(e, sqlite3.OperationalError):
            raise ValueError(f"“{name}” isn't kept the way it was anymore. Remove it on the Services page, "
                             "then connect it again.") from e
        raise ValueError(f"“{name}” is damaged, or isn't a database TunesBack can read.") from e


def itunes_kind(path: str) -> Optional[str]:
    """Whose library a file in iTunes' format is, or None when it isn't one."""
    with open(path, "rb") as f:
        if not itunes_xml.is_library_export(f.read(16 * 1024)):
            return None
    folder = os.path.dirname(path)
    beside = any(name.lower().endswith(".mbl") for name in os.listdir(folder or "."))
    return "musicbee" if beside or "musicbee" in path.lower() else "itunes"


def _has_its_own_reader(path: str) -> None:
    if path.lower().endswith(".mbl"):
        raise Unreadable("is in a format only MusicBee reads. In MusicBee, turn on Edit → Preferences → Library → "
                         "“iTunes Music Library.xml”, then choose that file")
    with open(path, "rb") as f:
        if foobar2000.is_statistics_export(f.read(16 * 1024)):
            raise Unreadable("has foobar2000's playback statistics. Choose foobar2000 instead")
    if spotify.is_history(path):
        raise Unreadable("is from Spotify. Choose Spotify instead")


def _known(db: sqlite3.Connection) -> Optional[Layout]:
    columns = _Columns(db)
    for app in APPS.values():
        found = app.layout(columns) if app.layout else None
        if found:
            return found
    return None


def _read(db: sqlite3.Connection, path: str, person: Optional[str], layout: Optional[Layout]) -> Contents:
    if layout is None:
        layout = _known(db)
        if layout is None:
            queries = guess(db)
            layout = Layout(OTHER, *queries)
        if not layout.songs and not layout.listens:
            raise Unreadable("has no songs with their artists and how often you played them, as far as TunesBack can tell")
    prepare(db)
    db.row_factory = sqlite3.Row
    people = []
    if layout.people:
        people = sorted((Listener(str(row["id"]), clean_text(row["name"]) or "?", row["plays"])
                         for row in db.execute(layout.people) if row["plays"]), key=lambda p: -p.plays)
        if person is None and len(people) == 1:
            person = people[0].id
        if person is None and people:
            return Contents(layout, None, [], people)
    who = {"person": person} if layout.people else {}
    tracks = _tracks(db.execute(layout.songs, who)) if layout.songs else []
    plays = list(_plays(db.execute(layout.listens, who))) if layout.listens else []
    if not plays and not any(t.play_count for t in tracks):
        raise Unreadable("doesn't have anything you've played yet")
    # The counts are as they were when the app last wrote its file.
    written = datetime.fromtimestamp(stamp(path)[0], timezone.utc).replace(tzinfo=None)
    return Contents(layout, Snapshot(path, written, tracks) if tracks else None, plays, people)


class _Row:
    """A query's row: any detail that isn't in it is None."""

    def __init__(self, names: list[str]):
        self.at = {name: i for i, name in enumerate(names)}
        self.values: tuple = ()

    def text(self, name: str) -> Optional[str]:
        value = self.values[self.at[name]] if name in self.at else None
        return clean_text(value.decode("utf-8", "replace") if isinstance(value, bytes) else value)

    def number(self, name: str) -> Optional[int]:
        value = self.values[self.at[name]] if name in self.at else None
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError, OverflowError):
            return None

    def details(self) -> dict:
        year = re.match(r"\d{4}", self.text("year") or "")
        year = int(year[0]) if year else None
        length = self.number("length_ms")
        return {"genre": self.text("genre"), "year": year if year and 1000 < year < 3000 else None,
                "duration_ms": length if length and length > 0 else None, "location": file_uri(self.text("path"))}


def _rows(cursor: sqlite3.Cursor) -> Iterator[_Row]:
    row = _Row([column[0] for column in cursor.description])
    for values in cursor:
        row.values = tuple(values)
        yield row


def _tracks(cursor: sqlite3.Cursor) -> list[Track]:
    found: dict[object, Track] = {}
    for row in _rows(cursor):
        name = row.text("title")
        artist = row.text("artist") or row.text("album_artist")
        plays, skips = max(row.number("plays") or 0, 0), max(row.number("skips") or 0, 0)
        if not name or not (artist or plays):
            continue
        details = row.details()
        track = Track(persistent_id=row.text("id") or details["location"], name=name, artist=artist or "Unknown Artist",
                      album_artist=row.text("album_artist") or artist or "Unknown Artist",
                      album=row.text("album") or "Unknown Album", play_count=plays, skip_count=skips, date_added=None,
                      **{**details, "duration_ms": details["duration_ms"] or 0})
        key = track.persistent_id or track.match_key
        same = found.get(key)
        found[key] = track if same is None else replace(same, play_count=same.play_count + plays,
                                                        skip_count=same.skip_count + skips)
    return list(found.values())


def _plays(cursor: sqlite3.Cursor) -> Iterator[Play]:
    for row in _rows(cursor):
        at = row.number("at")
        if not at or at <= 0:
            continue
        play = Play.make(row.text("title"), row.text("artist") or row.text("album_artist"), row.text("album"), at,
                         album_artist=row.text("album_artist"), ms_played=row.number("ms_played"), clock=row.number("clock"),
                         **row.details())
        if play:
            yield play


def file_uri(path: Optional[str]) -> Optional[str]:
    """A song's place as a library's file:// address, from a path or address as an app writes it."""
    if not path:
        return None
    try:
        if path.lower().startswith("file:"):
            return path if "%" in path else "file://" + quote(unquote(path[len("file://"):]))
        if path.lower().startswith("smb://"):
            share = urlsplit(path.replace("#", "%23").replace("?", "%3F"))
            return f"file://{share.hostname and path[6:].split('/', 1)[0].rpartition('@')[2]}{quote(unquote(share.path))}"
        if re.match(r"[A-Za-z]:[\\/]|\\\\\w", path):
            return PureWindowsPath(path).as_uri()
        return PurePosixPath(path).as_uri() if path.startswith("/") else None
    except ValueError:
        return None
