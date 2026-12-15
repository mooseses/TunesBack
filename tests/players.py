"""Fake music players for tests: a Rockbox player's drive and foobar2000 statistics exports,
written byte for byte the way the real thing writes them.

The Rockbox formats follow Rockbox's own source: apps/playback.c (the playback log),
apps/plugins/lastfm_scrobbler.c (the scrobbler log and playback_old.log) and
apps/tagcache.c (the database). `RockboxPlayer` also plays the scrobbler plugin and a desktop
scrobbler, so tests can walk a player through everything that happens to its logs.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional
from xml.sax.saxutils import quoteattr

from tunesback.sources.rockbox import LAYOUTS

TAGCACHE_MAGIC = 0x54434810
FLAG_DELETED = 0x1


@dataclass
class Song:
    """A file on the player."""

    path: str  # "/Music/Artist/Album/01 - Title.mp3"
    title: Optional[str]
    artist: Optional[str]
    album: Optional[str] = "Album"
    album_artist: Optional[str] = None
    genre: Optional[str] = None
    year: int = 0
    length_ms: int = 200_000
    play_count: int = 0
    last_played: int = 0
    deleted: bool = False


@dataclass
class Listen:
    """One track played on the player. `at` is the player's clock: wall time written as if UTC."""

    song: Song
    at: int
    elapsed_ms: int

    def playback_line(self) -> str:
        return f"{self.at}:{self.elapsed_ms}:{self.song.length_ms}:{self.song.path}\n"

    def scrobbler_line(self) -> str:
        rating = "L" if self.elapsed_ms >= self.song.length_ms // 100 * 50 else "S"
        tail = f"\t-1\t{self.song.length_ms // 1000}\t{rating}\t{self.at}\t\n"
        if not self.song.title:  # the plugin's line for a file it can't read tags from
            return f"<UNTAGGED>\t\t{self.song.path.rsplit('/', 1)[-1]}" + tail
        return f"{self.song.artist or ''}\t{self.song.album or ''}\t{self.song.title}" + tail


def wall_clock(local: datetime) -> int:
    """What a Rockbox player's clock writes for a local wall time."""
    return int((local - datetime(1970, 1, 1)).total_seconds())


def write_tagcache(rockbox_dir: Path, songs: list[Song], tags: int = 23, order: str = "<") -> None:
    """The database files, as tagcache.c commits them: database_idx.tcd (a header, then a fixed
    entry per track: an int32 per tag and a flag) and database_N.tcd per text tag."""
    layout = LAYOUTS[tags]
    text_tags = {"artist", "album", "genre", "title", "filename", "composer", "comment", "albumartist", "grouping",
                 "canonicalartist"}
    values = {
        "artist": lambda s: s.artist or "<Untagged>", "album": lambda s: s.album or "<Untagged>",
        "genre": lambda s: s.genre or "<Untagged>", "title": lambda s: s.title or "<Untagged>",
        "filename": lambda s: s.path, "composer": lambda s: "<Untagged>", "comment": lambda s: "<Untagged>",
        "albumartist": lambda s: s.album_artist or "<Untagged>", "grouping": lambda s: "<Untagged>",
        "canonicalartist": lambda s: s.artist or s.album_artist or "<Untagged>",
        "year": lambda s: s.year, "length": lambda s: s.length_ms, "playcount": lambda s: s.play_count,
        "lastplayed": lambda s: s.last_played,
    }
    offsets: dict[int, dict[str, int]] = {}
    for index, name in enumerate(layout):
        if name not in text_tags:
            continue
        body = bytearray()
        seen: dict[str, int] = {}
        for i, song in enumerate(songs):
            text = values[name](song)
            if text in seen and name != "filename":
                continue  # each distinct artist, album... is stored once
            seen[text] = 12 + len(body)
            data = text.encode("utf-8") + b"\0"
            length = len(data)
            if (length + 8) % 8:
                length += 8 - (length + 8) % 8
            body += struct.pack(order + "2i", length, i) + data + b"X" * (length - len(data))
        offsets[index] = seen
        header = struct.pack(order + "I2i", TAGCACHE_MAGIC, len(body), len(seen))
        (rockbox_dir / f"database_{index}.tcd").write_bytes(header + bytes(body))
    entries = bytearray()
    for song in songs:
        row = []
        for index, name in enumerate(layout):
            if name in text_tags:
                row.append(offsets[index][values[name](song)])
            else:
                row.append(int(values.get(name, lambda s: 0)(song)))
        row.append(FLAG_DELETED if song.deleted else 0)
        entries += struct.pack(f"{order}{len(row)}i", *row)
    header = struct.pack(order + "I5i", TAGCACHE_MAGIC, len(entries), len(songs), 1, 1, 0)
    (rockbox_dir / "database_idx.tcd").write_bytes(header + bytes(entries))


@dataclass
class RockboxPlayer:
    """A Rockbox player's drive, mounted at `root`."""

    root: Path
    target: str = "ipodvideo"
    version: str = "4.0"
    songs: list[Song] = field(default_factory=list)
    played: list[Listen] = field(default_factory=list)  # every listen ever, for checking

    def __post_init__(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "rockbox-info.txt").write_text(
            f"Target: {self.target}\nTarget id: 22\nMemory: 32\nCPU: arm\nManufacturer: apple\n"
            f"Version: {self.version}\nBinary: rockbox.ipod\n")

    @property
    def dir(self) -> Path:
        return self.root / ".rockbox"

    @property
    def playback_log(self) -> Path:
        return self.dir / "playback.log"

    @property
    def scrobbler_log(self) -> Path:
        return self.root / ".scrobbler.log"

    def add_files(self, songs: Iterable[Song], write_files: bool = False) -> None:
        for song in songs:
            self.songs.append(song)
            if write_files:
                file = self.root / song.path.lstrip("/")
                file.parent.mkdir(parents=True, exist_ok=True)
                write_mp3(file, song)

    def play(self, song: Song, local: datetime, elapsed_ms: Optional[int] = None) -> Listen:
        """Play a track: Rockbox logs it when it ends (or is stopped), at that time."""
        listen = Listen(song, wall_clock(local), song.length_ms if elapsed_ms is None else elapsed_ms)
        if not self.playback_log.exists():
            self.playback_log.write_text(f"# Started Ver. {self.version} Time {local:%Y%m%d %H%M%S}\n")
        with open(self.playback_log, "a", encoding="utf-8") as f:
            f.write(listen.playback_line())
        self.played.append(listen)
        if self.songs and song in self.songs:
            song.play_count += 1
            song.last_played = len(self.played)
        return listen

    def rotate(self) -> Path:
        """What Rockbox does to a playback log past 512 KB: renames it playback_NNNN.log."""
        n = 1
        while (self.dir / f"playback_{n:04d}.log").exists():
            n += 1
        target = self.dir / f"playback_{n:04d}.log"
        self.playback_log.rename(target)
        return target

    def run_scrobbler_plugin(self, delete_log: bool = True) -> None:
        """The Last.fm Scrobbler plugin's export: playback logs into playback_old.log (marked) and
        onto the end of .scrobbler.log, with tags; the playback logs are then deleted (its default)."""
        logs = sorted(self.dir.glob("playback_[0-9][0-9][0-9][0-9].log"))
        if self.playback_log.exists():
            logs.insert(0, self.playback_log)  # yes, the current log first: as the plugin does
        lines = []
        for log in logs:
            for line in log.read_text(encoding="utf-8").splitlines():
                if line and not line.startswith("#"):
                    lines.append(line)
        with open(self.dir / "playback_old.log", "w", encoding="utf-8") as old:
            old.write("#Parsed Playback log tags: '#' comment, '!' too short, '@' duplicate\n")
            for line in lines:
                old.write(" " + line + "\n")
        new = not self.scrobbler_log.exists()
        with open(self.scrobbler_log, "a", encoding="utf-8") as f:
            if new:
                f.write(f"#AUDIOSCROBBLER/1.1\n#TZ/UNKNOWN\n#CLIENT/Rockbox {self.target} {self.version}\n"
                        "#ARTIST #ALBUM #TITLE #TRACKNUM #LENGTH #RATING #TIMESTAMP #MUSICBRAINZ_TRACKID\n")
            by_line = {listen.playback_line().rstrip("\n"): listen for listen in self.played}
            for line in lines:
                f.write(by_line[line].scrobbler_line())
        if delete_log:
            for log in logs:
                log.unlink()

    def upload_scrobbles(self) -> None:
        """A desktop scrobbler sends .scrobbler.log to Last.fm and deletes it."""
        if self.scrobbler_log.exists():
            self.scrobbler_log.unlink()

    def update_database(self, tags: int = 23, order: str = "<") -> None:
        write_tagcache(self.dir, self.songs, tags, order)

    def files(self) -> dict[str, bytes]:
        """Everything on the drive, to check that reading it changed nothing."""
        return {str(p.relative_to(self.root)): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()}


def write_mp3(path: Path, song: Song) -> None:
    """A tiny MP3 that mutagen can read: an ID3 tag and a few silent MPEG frames."""
    from mutagen.easyid3 import EasyID3

    frame = b"\xff\xfb\x90\x64" + b"\0" * 413  # MPEG-1 layer III, 128 kbps, 44.1 kHz
    path.write_bytes(frame * 20)
    if song.title:
        tags = EasyID3()
        tags.update({"title": song.title, "artist": song.artist or "", "album": song.album or ""})
        if song.genre:
            tags["genre"] = song.genre
        tags.save(str(path))


# --- foobar2000 ---

FILETIME_EPOCH = 11644473600


def filetime(when: datetime) -> int:
    return (int(when.replace(tzinfo=timezone.utc).timestamp()) + FILETIME_EPOCH) * 10_000_000


@dataclass
class Statistic:
    """A foobar2000 Playback Statistics record: a song, its count, and the files it covers."""

    id: str
    paths: list[str]
    count: int
    first: Optional[datetime] = None
    last: Optional[datetime] = None
    added: Optional[datetime] = None


def write_foobar_export(path: Path, stats: Iterable[Statistic], root: str = "PlaybackStatistics",
                        friendly_only: bool = False) -> Path:
    """An "Export statistics" file: an <Entry> per song, an <Item Path> per file."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f'<{root} Version="3">']
    for s in stats:
        attrs = [f'ID="{s.id}"', f'Count="{s.count}"']
        for name, when in (("FirstPlayed", s.first), ("LastPlayed", s.last), ("Added", s.added)):
            if when is not None:
                if not friendly_only:
                    attrs.append(f'{name}="{filetime(when)}"')
                attrs.append(f'{name}Friendly="{when:%Y-%m-%d %H:%M:%S}"')
        items = "".join(f"<Item Path={quoteattr(p)}></Item>" for p in s.paths)
        lines.append(f"<Entry {' '.join(attrs)}>{items}</Entry>")
    lines.append(f"</{root}>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def later(when: datetime, **kw) -> datetime:
    return when + timedelta(**kw)


def touch(path: Path, when: datetime) -> None:
    ts = when.replace(tzinfo=timezone.utc).timestamp()
    os.utime(path, (ts, ts))
