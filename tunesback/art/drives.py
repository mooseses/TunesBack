"""The drives and network shares a library's songs are on, and whether they're connected.

A library only says where its songs are. Without their drive TunesBack still has the plays, but not
the covers, which are in the song files.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Optional

from .. import shares
from . import locations
from .locations import FileUri, parse_file_uri

# A drive with fewer of a library's songs than this isn't worth bringing up.
WORTH_MENTIONING = 0.1


@dataclass(frozen=True)
class Drive:
    """A network share (with the computer it's on as `host`), or a drive you plug in."""
    name: str
    host: Optional[str] = None
    root: str = ""  # a plugged-in drive's top folder, as a library writes it: "/Volumes/Music"


def of_share(address: str) -> Drive:
    """The share that an address (see shares.py) is on."""
    host, parts = shares.split(address)
    return Drive(parts[0], host=host)


def hosts(songs: Iterable[Optional[str]]) -> set[str]:
    """The computers whose shares these songs are on."""
    return {song.host for song in map(parse_file_uri, filter(None, songs)) if song and song.host}


def missing(songs: Iterable[Optional[str]]) -> list[Drive]:
    """The drives that hold these songs (their locations in a library) and aren't connected."""
    songs = [parse_file_uri(song) for song in songs if song]
    held = defaultdict(list)
    for song in filter(None, songs):
        if drive := _drive_of(song):
            held[drive].append(song)
    return [drive for drive, on_it in sorted(held.items(), key=lambda item: -len(item[1]))
            if len(on_it) >= len(songs) * WORTH_MENTIONING and not _under_a_letter(on_it) and not is_connected(drive)]


def _under_a_letter(songs: list[FileUri]) -> bool:
    """Whether Windows has the drive these songs are on under another name, going by a few of them."""
    return any(shares.exists(path) for song in songs[::len(songs) // 20 + 1] for path in locations.under_a_letter(song))


def is_connected(drive: Drive) -> bool:
    """Whether there's anything on it: the folder a drive is mounted on is there without it too, empty."""
    top = FileUri(drive.host, "/" + drive.name) if drive.host else FileUri(None, drive.root)
    return any(locations._listdir(folder) for folder in locations.candidates(top))


def _drive_of(song: FileUri) -> Optional[Drive]:
    """The drive a song is on, unless that's this computer's own disk (or another computer's)."""
    parts = song.parts
    if song.host:
        return Drive(parts[0], host=song.host) if parts else None
    if locations.SYSTEM == "Windows":
        letter = re.match(r"/([A-Za-z]:)/", song.path)
        return Drive(letter[1], root=f"/{letter[1]}/") if letter else None
    # Where the system puts drives: /Volumes/Music, /mnt/music, /media/me/Music or /run/media/me/Music
    if locations.SYSTEM == "Darwin":
        folder = 1 if parts[:1] == ["Volumes"] else None
    elif parts[:2] == ["run", "media"]:
        folder = 3
    elif parts[:1] == ["media"]:
        folder = 2 if parts[1:2] == [locations.user()] else 1
    else:
        folder = 1 if parts[:1] == ["mnt"] else None
    if folder is None or len(parts) <= folder + 1:
        return None
    return Drive(parts[folder], root="/" + "/".join(parts[:folder + 1]))
