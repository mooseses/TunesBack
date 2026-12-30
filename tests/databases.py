"""Other music apps' databases, as "Others" meets them.

The known apps' tables are the ones the real apps create (copied from Strawberry 1.0, Clementine 1.4,
Rhythmbox 3.4, Kodi 20, Navidrome and Jellyfin, which tests/real/test_others.py runs for real; from
its documented tables for MediaMonkey), less the columns that nothing here looks at. The ones after
them are apps and exports TunesBack has never heard of, and files it mustn't take for a library.

Each `write` function puts the same `songs` (and `listens`) in a file, the way that app would.
"""
from __future__ import annotations

import csv
import io
import json
import pickle
import sqlite3
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from xml.sax.saxutils import escape

from .conftest import track, write_library

NOW = int(datetime(2026, 12, 1, 12, tzinfo=timezone.utc).timestamp())


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    album: str = "Album"
    album_artist: Optional[str] = None
    genre: Optional[str] = "Rock"
    year: Optional[int] = 2010
    seconds: int = 200
    plays: int = 0
    skips: int = 0

    @property
    def path(self) -> str:
        return f"/home/me/Music/{self.artist}/{self.album}/{self.title}.mp3"

    @property
    def uri(self) -> str:
        return "file://" + quote(self.path)

    @property
    def last(self) -> int:
        """When it was played last, for the apps that keep that."""
        return NOW - self.plays * 3600


SONGS = [
    Song("Airbag", "Radiohead", "OK Computer", "Radiohead", "Rock", 1997, 284, plays=12, skips=2),
    Song("Lucky", "Radiohead", "OK Computer", "Radiohead", "Rock", 1997, 259, plays=3),
    Song("Jóga", "Björk", "Homogenic", None, "Electronic", 1997, 305, plays=7),
    Song("Don't Stop", "A feat. B", "It's \"Now\"; & Then", "Various Artists", "Pop", 2001, 180, plays=1),
    Song("上を向いて歩こう", "坂本九", "ベスト", "坂本九", "Pop", 1961, 185, plays=5),
    Song("Never Played", "Radiohead", "Kid A", "Radiohead", "Rock", 2000, 240),
]
# (song, when): newest last. Navidrome's and MediaMonkey's own logs, and exports of a history.
LISTENS = [(SONGS[i % 5], NOW - (40 - i) * 86_400 - i * 1000) for i in range(40)]


def _sqlite(path: Path, schema: str, rows: dict[str, list[dict]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.create_collation("IUNICODE", lambda a, b: (a.casefold() > b.casefold()) - (a.casefold() < b.casefold()))
    db.executescript(schema)
    for table, entries in rows.items():
        for row in entries:
            db.execute(f'INSERT INTO "{table}" ({", ".join(chr(34) + c + chr(34) for c in row)}) '
                       f'VALUES ({", ".join("?" * len(row))})', list(row.values()))
    db.commit()
    db.close()
    return path


def _utc(at: int, form: str = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime(form)


def _local(at: int, form: str = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.fromtimestamp(at).strftime(form)


# ---------- the apps TunesBack knows ----------

def strawberry(path: Path, songs=SONGS) -> Path:
    return _sqlite(path, """
        CREATE TABLE schema_version (version INTEGER NOT NULL);
        CREATE TABLE directories (path TEXT NOT NULL, subdirs INTEGER NOT NULL);
        CREATE TABLE songs (title TEXT, album TEXT, artist TEXT, albumartist TEXT, track INTEGER NOT NULL DEFAULT -1,
          year INTEGER NOT NULL DEFAULT -1, originalyear INTEGER NOT NULL DEFAULT -1, genre TEXT,
          compilation INTEGER NOT NULL DEFAULT 0, beginning INTEGER NOT NULL DEFAULT 0, length INTEGER NOT NULL DEFAULT 0,
          source INTEGER NOT NULL DEFAULT 0, directory_id INTEGER NOT NULL DEFAULT -1, url TEXT NOT NULL,
          mtime INTEGER NOT NULL DEFAULT -1, ctime INTEGER NOT NULL DEFAULT -1, unavailable INTEGER DEFAULT 0,
          playcount INTEGER NOT NULL DEFAULT 0, skipcount INTEGER NOT NULL DEFAULT 0,
          lastplayed INTEGER NOT NULL DEFAULT -1, effective_albumartist TEXT, rating INTEGER DEFAULT -1);
        CREATE TABLE tidal_songs (title TEXT, album TEXT, artist TEXT, albumartist TEXT, url TEXT NOT NULL,
          length INTEGER NOT NULL DEFAULT 0, playcount INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE playlist_items (playlist INTEGER NOT NULL, title TEXT, artist TEXT, playcount INTEGER);
        CREATE VIRTUAL TABLE songs_fts USING fts5(ftstitle, ftsalbum, ftsartist)""", {
        "songs": [{"title": s.title, "album": s.album, "artist": s.artist, "albumartist": s.album_artist or "",
                   "year": s.year or -1, "genre": s.genre or "", "length": s.seconds * 10**9, "url": s.uri,
                   "ctime": NOW - 10**7, "playcount": s.plays, "skipcount": s.skips,
                   "lastplayed": s.last if s.plays else -1} for s in songs]})


def clementine(path: Path, songs=SONGS) -> Path:
    return _sqlite(path, """
        CREATE TABLE schema_version (version INTEGER NOT NULL);
        CREATE TABLE directories (path TEXT NOT NULL, subdirs INTEGER NOT NULL);
        CREATE TABLE songs (/* Metadata from taglib */ title TEXT, album TEXT, artist TEXT, albumartist TEXT, composer TEXT,
          track INTEGER, disc INTEGER, bpm REAL, year INTEGER, genre TEXT, comment TEXT, compilation INTEGER, length INTEGER,
          /* Information about the file on disk */ directory INTEGER NOT NULL, filename TEXT NOT NULL, mtime INTEGER NOT NULL,
          ctime INTEGER NOT NULL, filesize INTEGER NOT NULL, art_automatic TEXT, playcount INTEGER NOT NULL DEFAULT 0,
          lastplayed INTEGER, rating INTEGER, skipcount INTEGER NOT NULL DEFAULT 0, unavailable INTEGER DEFAULT 0)""", {
        "songs": [{"title": s.title, "album": s.album, "artist": s.artist, "albumartist": s.album_artist or "",
                   "year": s.year or -1, "genre": s.genre or "", "length": s.seconds * 10**9, "directory": 1,
                   "filename": s.uri.encode(), "mtime": NOW, "ctime": NOW, "filesize": 1, "playcount": s.plays,
                   "skipcount": s.skips, "lastplayed": s.last if s.plays else -1} for s in songs]})


def rhythmbox(path: Path, songs=SONGS) -> Path:
    days = lambda year: datetime(year, 1, 1).toordinal()
    entries = "".join(
        f"""  <entry type="song">
    <title>{escape(s.title)}</title>
    <genre>{escape(s.genre or "Unknown")}</genre>
    <artist>{escape(s.artist)}</artist>
    <album>{escape(s.album)}</album>
    <duration>{s.seconds}</duration>
    <location>{escape(s.uri)}</location>
    <first-seen>{NOW - 10**7}</first-seen>
{f"    <play-count>{s.plays}</play-count>{chr(10)}    <last-played>{s.last}</last-played>{chr(10)}" if s.plays else ""}    <date>{days(s.year) if s.year else 0}</date>
{f"    <album-artist>{escape(s.album_artist)}</album-artist>{chr(10)}" if s.album_artist else ""}  </entry>
""" for s in songs)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<?xml version="1.0" standalone="yes"?>
<rhythmdb version="2.0">
{entries}  <entry type="iradio">
    <title>A station</title>
    <artist></artist>
    <play-count>99</play-count>
    <location>https://radio.example/stream</location>
  </entry>
  <entry type="podcast-post">
    <title>An episode</title>
    <artist>A podcast</artist>
    <play-count>50</play-count>
  </entry>
  <entry type="ignore">
    <location>file:///home/me/Music/cover.jpg</location>
  </entry>
</rhythmdb>
""", encoding="utf-8")
    return path


def kodi(path: Path, songs=SONGS) -> Path:
    albums = list(dict.fromkeys((s.album, s.album_artist or s.artist) for s in songs))
    return _sqlite(path, """
        CREATE TABLE version (idVersion integer, iCompressCount integer);
        CREATE TABLE album (idAlbum integer primary key, strAlbum varchar(256), strArtistDisp text, strGenres text,
          strReleaseDate TEXT, bCompilation integer not null default '0', dateAdded TEXT);
        CREATE TABLE path (idPath integer primary key, strPath varchar(512), strHash text);
        CREATE TABLE song (idSong integer primary key, idAlbum integer, idPath integer, strArtistDisp text,
          strArtistSort text, strGenres text, strTitle varchar(512), iTrack integer, iDuration integer,
          strReleaseDate TEXT, strFileName text, iTimesPlayed integer, iStartOffset integer, iEndOffset integer,
          lastplayed varchar(20) default NULL, dateAdded TEXT, dateNew TEXT, dateModified TEXT)""", {
        "album": [{"idAlbum": i, "strAlbum": album, "strArtistDisp": artist} for i, (album, artist) in enumerate(albums, 1)],
        "path": [{"idPath": i, "strPath": s.path.rsplit("/", 1)[0] + "/"} for i, s in enumerate(songs, 1)],
        "song": [{"idAlbum": albums.index((s.album, s.album_artist or s.artist)) + 1, "idPath": i, "strArtistDisp": s.artist,
                  "strGenres": s.genre or "", "strTitle": s.title, "iDuration": s.seconds,
                  "strReleaseDate": f"{s.year}-06-16" if s.year else "", "strFileName": s.path.rsplit("/", 1)[1],
                  "iTimesPlayed": s.plays, "lastplayed": _local(s.last) if s.plays else None,
                  "dateNew": _local(NOW - 10**7)} for i, s in enumerate(songs, 1)]})


ME, SOMEONE = "me-0001", "someone-0002"


def navidrome(path: Path, songs=SONGS, listens=LISTENS, others=()) -> Path:
    """`others`: (song, plays) of someone else on the same server."""
    ids = {s: f"id{i:020d}" for i, s in enumerate(songs)}
    note = lambda user, song, plays, kind="media_file": {
        "user_id": user, "item_id": ids[song], "item_type": kind, "play_count": plays, "play_date": song.last * 1000}
    return _sqlite(path, """
        CREATE TABLE "media_file" (id varchar(255) not null primary key, path varchar(255) default '' not null,
          title varchar(255) default '' not null, album varchar(255) default '' not null,
          artist varchar(255) default '' not null, artist_id varchar(255) default '' not null,
          album_artist varchar(255) default '' not null, year integer default 0 not null, duration real default 0 not null,
          genre varchar(255) default '' not null, order_title varchar collate NOCASE default '' not null,
          tags jsonb default '{}' not null, missing boolean default false not null, created_at INTEGER);
        CREATE TABLE "user" (id varchar(255) not null primary key, user_name varchar(255) default '' not null unique,
          name varchar(255) collate NOCASE default '' not null, password varchar(255) default '' not null);
        CREATE TABLE "annotation" (user_id varchar(255) not null REFERENCES user(id), item_id varchar(255) default '' not null,
          item_type varchar(255) default '' not null, play_count integer default 0, rating integer default 0,
          play_date INTEGER, unique (user_id, item_id, item_type));
        CREATE TABLE "scrobbles" (id INTEGER PRIMARY KEY, media_file_id VARCHAR(255) NOT NULL REFERENCES media_file(id),
          user_id VARCHAR(255) NOT NULL REFERENCES user(id), submission_time INTEGER NOT NULL)""", {
        "user": [{"id": ME, "user_name": "me", "name": "Me"}, {"id": SOMEONE, "user_name": "someone", "name": "Someone"}],
        "media_file": [{"id": ids[s], "path": s.path[len("/home/me/Music/"):], "title": s.title, "album": s.album,
                        "artist": s.artist, "album_artist": s.album_artist or s.artist, "year": s.year or 0,
                        "duration": s.seconds + 0.04, "tags": json.dumps({"genre": [{"id": "g", "value": s.genre}]} if s.genre else {}),
                        "created_at": (NOW - 10**7) * 1000} for s in songs],
        "annotation": [*(note(ME, s, s.plays) for s in songs if s.plays), *(note(ME, s, 999, "album") for s in songs[:2]),
                       *(note(SOMEONE, s, plays) for s, plays in others)],
        "scrobbles": [{"media_file_id": ids[s], "user_id": ME, "submission_time": at} for s, at in listens]})


def jellyfin(path: Path, songs=SONGS, others=()) -> Path:
    ids = {s: str(uuid.uuid5(uuid.NAMESPACE_URL, s.uri)).upper() for s in songs}
    song = "MediaBrowser.Controller.Entities.Audio.Audio"

    def played(user, s, plays):  # it keeps each song's count under two keys
        return [{"ItemId": ids[s], "UserId": user, "CustomDataKey": key, "PlayCount": plays, "IsFavorite": 0, "Played": 1,
                 "PlaybackPositionTicks": 0, "LastPlayedDate": _utc(s.last) + ".3303184"}
                for key in (ids[s].lower(), f"{s.artist}-{s.album}-0001{s.title}")]
    return _sqlite(path, """
        CREATE TABLE "BaseItems" ("Id" TEXT NOT NULL CONSTRAINT "PK_BaseItems" PRIMARY KEY, "Album" TEXT NULL,
          "AlbumArtists" TEXT NULL, "Artists" TEXT NULL, "DateCreated" TEXT NULL, "Genres" TEXT NULL, "MediaType" TEXT NULL,
          "Name" TEXT NULL, "Path" TEXT NULL, "ProductionYear" INTEGER NULL, "RunTimeTicks" INTEGER NULL, "Type" TEXT NOT NULL);
        CREATE TABLE "Users" ("Id" TEXT NOT NULL CONSTRAINT "PK_Users" PRIMARY KEY, "Username" TEXT NOT NULL, "Password" TEXT NULL);
        CREATE TABLE "UserData" ("ItemId" TEXT NOT NULL, "UserId" TEXT NOT NULL, "CustomDataKey" TEXT NOT NULL,
          "IsFavorite" INTEGER NOT NULL, "LastPlayedDate" TEXT NULL, "PlayCount" INTEGER NOT NULL,
          "PlaybackPositionTicks" INTEGER NOT NULL, "Played" INTEGER NOT NULL,
          CONSTRAINT "PK_UserData" PRIMARY KEY ("ItemId", "UserId", "CustomDataKey"))""", {
        "Users": [{"Id": ME, "Username": "Me"}, {"Id": SOMEONE, "Username": "Someone"}],
        "BaseItems": [{"Id": "F", "Name": "A Film", "Type": "MediaBrowser.Controller.Entities.Movies.Movie"},
                      *({"Id": ids[s], "Name": s.title, "Album": s.album, "Artists": s.artist.replace(" feat. ", "|"),
                         "AlbumArtists": s.album_artist, "DateCreated": _utc(NOW - 10**7) + ".5006748", "Genres": s.genre,
                         "Path": "/media" + s.path, "ProductionYear": s.year, "RunTimeTicks": s.seconds * 10**7,
                         "Type": song} for s in songs)],
        "UserData": [{"ItemId": "F", "UserId": ME, "CustomDataKey": "F", "PlayCount": 40, "IsFavorite": 0, "Played": 1,
                      "PlaybackPositionTicks": 0},
                     *(row for s in songs if s.plays for row in played(ME, s, s.plays)),
                     *(row for s, plays in others for row in played(SOMEONE, s, plays))]})


def _delphi(at: int) -> float:
    """Days since the end of 1899, as Delphi (which MediaMonkey is written in) counts."""
    return at / 86_400 + 25_569


def mediamonkey(path: Path, songs=SONGS, listens=LISTENS) -> Path:
    return _sqlite(path, """
        CREATE TABLE Songs (ID INTEGER PRIMARY KEY AUTOINCREMENT, IDAlbum INTEGER, Artist TEXT COLLATE IUNICODE,
          AlbumArtist TEXT COLLATE IUNICODE, Album TEXT COLLATE IUNICODE, SongTitle TEXT COLLATE IUNICODE,
          SongPath TEXT COLLATE IUNICODE, IDMedia INTEGER, SongLength INTEGER, Year INTEGER, Genre TEXT COLLATE IUNICODE,
          PlayCounter INTEGER, SkipCount INTEGER, LastTimePlayed REAL, DateAdded REAL);
        CREATE TABLE Played (IDPlayed INTEGER PRIMARY KEY AUTOINCREMENT, IDSong INTEGER, PlayDate REAL, UTCOffset REAL);
        CREATE INDEX IdxSongsTitle ON Songs (SongTitle)""", {
        "Songs": [{"Artist": s.artist, "AlbumArtist": s.album_artist or "", "Album": s.album, "SongTitle": s.title,
                   "SongPath": ":\\Music\\" + s.path[len("/home/me/Music/"):].replace("/", "\\"), "SongLength": s.seconds * 1000,
                   "Year": (s.year or 0) * 10_000, "Genre": s.genre or "", "PlayCounter": s.plays, "SkipCount": s.skips,
                   "LastTimePlayed": _delphi(s.last) if s.plays else 0, "DateAdded": _delphi(NOW - 10**7)} for s in songs],
        "Played": [{"IDSong": songs.index(s) + 1, "PlayDate": _delphi(at), "UTCOffset": -5 / 24} for s, at in listens]})


def musicbee(path: Path, songs=SONGS) -> Path:
    """The library MusicBee exports for other apps, in iTunes' format."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_library(path, [
        track(i, s.title, s.artist, s.album, s.plays, s.skips, **{k: v for k, v in {
            "Album Artist": s.album_artist, "Genre": s.genre, "Year": s.year, "Total Time": s.seconds * 1000,
            "Location": s.uri.replace("file:///", "file://localhost/")}.items() if v}) for i, s in enumerate(songs, 1)])


# ---------- apps and exports it doesn't ----------

def elisa(path: Path, songs=SONGS) -> Path:
    """KDE's player: a song's play count is in another table, found by its file."""
    return _sqlite(path, """
        CREATE TABLE `DatabaseVersion` (`Version` INTEGER PRIMARY KEY NOT NULL default 0);
        CREATE TABLE `Artists` (`ID` INTEGER PRIMARY KEY NOT NULL, `Name` VARCHAR(55) NOT NULL, UNIQUE (`Name`));
        CREATE TABLE "TracksData" (`FileName` VARCHAR(255) NOT NULL, `FileModifiedTime` DATETIME NOT NULL,
          `ImportDate` INTEGER NOT NULL, `FirstPlayDate` INTEGER, `LastPlayDate` INTEGER, `PlayCounter` INTEGER NOT NULL,
          PRIMARY KEY (`FileName`));
        CREATE TABLE "Tracks" (`ID` INTEGER PRIMARY KEY AUTOINCREMENT, `FileName` VARCHAR(255) NOT NULL, `Priority` INTEGER NOT NULL,
          `Title` VARCHAR(85) NOT NULL, `ArtistName` VARCHAR(55), `AlbumTitle` VARCHAR(55), `AlbumArtistName` VARCHAR(55),
          `AlbumPath` VARCHAR(255), `TrackNumber` INTEGER, `Duration` INTEGER NOT NULL, `Rating` INTEGER NOT NULL DEFAULT 0,
          `Genre` VARCHAR(55), `Year` INTEGER, `HasEmbeddedCover` BOOLEAN NOT NULL,
          CONSTRAINT fk_fileName FOREIGN KEY (`FileName`) REFERENCES `TracksData`(`FileName`) ON DELETE CASCADE,
          CONSTRAINT fk_artist FOREIGN KEY (`ArtistName`) REFERENCES `Artists`(`Name`));
        CREATE TABLE "Radios" (`ID` INTEGER PRIMARY KEY AUTOINCREMENT, `HttpAddress` VARCHAR(255) NOT NULL, `Title` VARCHAR(85) NOT NULL)""", {
        "TracksData": [{"FileName": "file://" + s.path, "FileModifiedTime": _utc(NOW, "%Y-%m-%dT%H:%M:%S.500"),
                        "ImportDate": (NOW - 10**7) * 1000, "LastPlayDate": s.last * 1000 if s.plays else None,
                        "PlayCounter": s.plays} for s in songs],
        "Artists": [{"Name": name} for name in dict.fromkeys(s.artist for s in songs)],
        "Tracks": [{"FileName": "file://" + s.path, "Priority": 1, "Title": s.title, "ArtistName": s.artist,
                    "AlbumTitle": s.album, "AlbumArtistName": s.album_artist, "Duration": s.seconds * 1000,
                    "Genre": s.genre, "Year": s.year, "HasEmbeddedCover": 0} for s in songs]})


def _numbers(names) -> dict:
    return {name: i for i, name in enumerate(dict.fromkeys(names), 1)}


def lollypop(path: Path, songs=SONGS) -> Path:
    """GNOME's: artists joined to songs by a table in between, and plays called popularity."""
    artists, albums = _numbers(s.artist for s in songs), _numbers(s.album for s in songs)
    return _sqlite(path, """
        CREATE TABLE albums (id INTEGER PRIMARY KEY, name TEXT NOT NULL, year INT, timestamp INT, uri TEXT NOT NULL,
          popularity INT NOT NULL, rate INT NOT NULL, mtime INT NOT NULL);
        CREATE TABLE artists (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sortname TEXT NOT NULL);
        CREATE TABLE album_artists (album_id INT NOT NULL, artist_id INT NOT NULL);
        CREATE TABLE tracks (id INTEGER PRIMARY KEY, name TEXT NOT NULL, uri TEXT NOT NULL, duration INT, tracknumber INT,
          album_id INT NOT NULL, year INT, timestamp INT, popularity INT NOT NULL, loved INT NOT NULL DEFAULT 0,
          rate INT NOT NULL, ltime INT NOT NULL, mtime INT NOT NULL);
        CREATE TABLE track_artists (track_id INT NOT NULL, artist_id INT NOT NULL)""", {
        "artists": [{"id": i, "name": name, "sortname": name} for name, i in artists.items()],
        "albums": [{"id": i, "name": name, "uri": "file:///x", "popularity": 77, "rate": 0, "mtime": NOW}
                   for name, i in albums.items()],
        "tracks": [{"id": i, "name": s.title, "uri": s.uri, "duration": s.seconds * 1000, "album_id": albums[s.album],
                    "year": s.year, "popularity": s.plays, "rate": 0, "ltime": s.last if s.plays else 0, "mtime": NOW}
                   for i, s in enumerate(songs, 1)],
        "track_artists": [{"track_id": i, "artist_id": artists[s.artist]} for i, s in enumerate(songs, 1)]})


def banshee(path: Path, songs=SONGS) -> Path:
    """An older GNOME player's: everything in tables of its own, joined by number."""
    artists, albums = _numbers(s.artist for s in songs), _numbers(s.album for s in songs)
    return _sqlite(path, """
        CREATE TABLE CoreArtists (ArtistID INTEGER PRIMARY KEY, Name TEXT, NameLowered TEXT);
        CREATE TABLE CoreAlbums (AlbumID INTEGER PRIMARY KEY, ArtistID INTEGER, Title TEXT, TitleLowered TEXT, ArtistName TEXT);
        CREATE TABLE CoreTracks (PrimarySourceID INTEGER NOT NULL, TrackID INTEGER PRIMARY KEY, ArtistID INTEGER,
          AlbumID INTEGER, Uri TEXT, Title TEXT, TitleLowered TEXT, Year INTEGER, Genre TEXT, Duration INTEGER,
          PlayCount INTEGER, SkipCount INTEGER, LastPlayedStamp INTEGER, DateAddedStamp INTEGER)""", {
        "CoreArtists": [{"ArtistID": i, "Name": name, "NameLowered": name.lower()} for name, i in artists.items()],
        "CoreAlbums": [{"AlbumID": i, "Title": name, "TitleLowered": name.lower()} for name, i in albums.items()],
        "CoreTracks": [{"PrimarySourceID": 1, "TrackID": i, "ArtistID": artists[s.artist], "AlbumID": albums[s.album],
                        "Uri": s.uri, "Title": s.title, "TitleLowered": s.title.lower(), "Year": s.year, "Genre": s.genre,
                        "Duration": s.seconds * 1000, "PlayCount": s.plays, "SkipCount": s.skips,
                        "LastPlayedStamp": s.last if s.plays else None, "DateAddedStamp": NOW - 10**7}
                       for i, s in enumerate(songs, 1)]})


def spreadsheet(path: Path, songs=SONGS, delimiter=",", encoding="utf-8") -> Path:
    """Counts someone exported to a spreadsheet."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter)
    writer.writerow(["Title", "Artist", "Album", "Album Artist", "Genre", "Year", "Duration", "Play Count", "Skip Count"])
    for s in songs:
        writer.writerow([s.title, s.artist, s.album, s.album_artist or "", s.genre, s.year,
                         f"{s.seconds // 60}:{s.seconds % 60:02d}", s.plays, s.skips])
    path.write_bytes(out.getvalue().encode(encoding))
    return path


def json_library(path: Path, songs=SONGS) -> Path:
    path.write_text(json.dumps({"version": 3, "tracks": [
        {"id": i, "name": s.title, "artist": {"name": s.artist}, "album": {"title": s.album}, "durationMs": s.seconds * 1000,
         "playCount": s.plays} for i, s in enumerate(songs)]}, ensure_ascii=False), encoding="utf-8")
    return path


def scrobbles_csv(path: Path, listens=LISTENS) -> Path:
    """A history as exporters for Last.fm write it: newest first, times in UTC."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["uts", "utc_time", "artist", "artist_mbid", "album", "album_mbid", "track", "track_mbid"])
        for s, at in reversed(listens):
            writer.writerow([at, _utc(at, "%d %b %Y, %H:%M"), s.artist, "", s.album, "", s.title, ""])
    return path


def history_db(path: Path, listens=LISTENS) -> Path:
    """A small scrobbler's: one table with a row for each listen, its time as text with a zone."""
    return _sqlite(path, """CREATE TABLE plays (id INTEGER PRIMARY KEY, played_at TEXT, track_name TEXT, artist_name TEXT,
                                                release_name TEXT, ms_played INTEGER)""", {
        "plays": [{"played_at": _utc(at, "%Y-%m-%dT%H:%M:%SZ"), "track_name": s.title, "artist_name": s.artist,
                   "release_name": s.album, "ms_played": s.seconds * 900} for s, at in listens]})


# ---------- files that aren't a music library ----------

def _browser_history(path):
    return _sqlite(path, """CREATE TABLE urls (id INTEGER PRIMARY KEY, url LONGVARCHAR, title LONGVARCHAR, visit_count INTEGER,
                              typed_count INTEGER, last_visit_time INTEGER);
                            CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER NOT NULL, visit_time INTEGER NOT NULL)""",
                   {"urls": [{"url": f"https://site.example/{i}", "title": f"Page {i}", "visit_count": i, "typed_count": 0,
                              "last_visit_time": 13_300_000_000_000_000} for i in range(9)],
                    "visits": [{"url": i, "visit_time": 13_300_000_000_000_000} for i in range(9)]})


def _photos(path):
    return _sqlite(path, "CREATE TABLE photos (id INTEGER PRIMARY KEY, title TEXT, camera TEXT, taken_at INTEGER, views INTEGER)",
                   {"photos": [{"title": f"IMG_{i}", "camera": "X100", "taken_at": NOW, "views": i} for i in range(9)]})


def _no_counts(path):
    return _sqlite(path, "CREATE TABLE songs (id INTEGER PRIMARY KEY, title TEXT, artist TEXT, album TEXT, year INT, date_added INT)",
                   {"songs": [{"title": s.title, "artist": s.artist, "album": s.album, "year": s.year, "date_added": NOW} for s in SONGS]})


def _never_played(path):
    return strawberry(path, [Song("One", "Someone"), Song("Two", "Someone")])


def _truncated(path):
    whole = strawberry(path).read_bytes()
    path.write_bytes(whole[:len(whole) // 3])
    return path


def _scribbled(path):
    whole = bytearray(strawberry(path).read_bytes())
    for at in range(120, len(whole)):
        whole[at] = (whole[at] * 7 + at) % 256
    path.write_bytes(whole)
    return path


def _zip(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("library.db", b"nothing")
    return path


def _bytes(content: bytes):
    def write(path):
        path.write_bytes(content)
        return path
    return write


NOT_A_LIBRARY = {
    "a browser's history": _browser_history,
    "photos": _photos,
    "songs without play counts": _no_counts,
    "songs nobody played": _never_played,
    "a database cut short": _truncated,
    "a scribbled over database": _scribbled,
    "a zip": _zip,
    "nothing": _bytes(b""),
    "a picture": _bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8),
    "a Python pickle": _bytes(pickle.dumps([{"title": "x", "artist": "y", "plays": 3}])),
    "broken XML": _bytes(b"<?xml version='1.0'?><rhythmdb><entry type='song'><title>x</title>"),
    "other XML": _bytes(b"<rss><channel><item><title>News</title><author>Me</author><pubDate>2026</pubDate></item></channel></rss>"),
    "broken JSON": _bytes(b'[{"title": "x", "artist": '),
    "other JSON": _bytes(b'{"a": [1, 2, 3], "b": {"title": "x"}}'),
    "a letter": _bytes(b"Dear Sir,\nI write to you, dear reader, about title, artist and plays.\nYours, me\n"),
    "a spreadsheet of a tracklist": _bytes(b"title,artist,date\nOne,A,2020-01-01\nTwo,B,2021-05-06\nThree,C,2022-02-02\n"),
}
