"""What a music file says about itself: its tags, or failing that its name and folders.

Players that only record a file's path (Rockbox's playback log, foobar2000's
statistics) are filled in from here.
"""
from __future__ import annotations

import logging
import ntpath
import re
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
from typing import Optional

import mutagen

from ..model import clean_text

log = logging.getLogger(__name__)

# "01 - Title", "1. Title", "01 Title", "1-03 Title", "A2 Title" (vinyl sides); not "99 Problems".
_TRACK_NUMBER = re.compile(r"^\s*(?:\d{1,2}[-.])?(?:\d{1,3}\s*[-.)_]\s*|0\d{1,2}\s+|[A-Da-d]\d{1,2}\s+)(?=\S)")
_YEAR = re.compile(r"(\d{4})")
# Folders that hold music but say nothing about it.
_GENERIC_FOLDERS = {"music", "my music", "mp3", "mp3s", "flac", "audio", "songs", "itunes", "itunes media",
                    "media", "albums", "artists", "library", "music library", "unknown", "various",
                    "compilations", "downloads", "podcasts", "playlists", "<microsd1>", "<mmc1>", "<hd1>"}


@dataclass(frozen=True, slots=True)
class FileTags:
    title: Optional[str]
    artist: Optional[str]
    album: Optional[str] = None
    album_artist: Optional[str] = None
    genre: Optional[str] = None
    year: Optional[int] = None
    duration_ms: Optional[int] = None
    guessed: bool = False  # from the file's name and folders, not its tags


def _first(tags, *keys) -> Optional[str]:
    for key in keys:
        try:
            value = tags.get(key)
        except (KeyError, ValueError):
            continue
        if isinstance(value, list):
            value = value[0] if value else None
        text = clean_text(str(value)) if value is not None else None
        if text:
            return text
    return None


def _year(text: Optional[str]) -> Optional[int]:
    match = _YEAR.search(text or "")
    year = int(match.group(1)) if match else None
    return year if year and 1000 < year < 3000 else None


def read_tags(path: str) -> Optional[FileTags]:
    """A file's own tags, or None when it can't be read or has no title."""
    try:
        audio = mutagen.File(path, easy=True)
    except Exception as e:  # mutagen raises many kinds of errors on odd files
        log.debug("Can't read tags from %s: %s", path, e)
        return None
    if audio is None:
        return None
    tags = audio.tags or {}
    length = getattr(getattr(audio, "info", None), "length", None)
    title = _first(tags, "title")
    if not title:
        return None
    artist = _first(tags, "artist", "albumartist", "performer")
    return FileTags(
        title=title, artist=artist, album=_first(tags, "album"),
        album_artist=_first(tags, "albumartist", "album artist"), genre=_first(tags, "genre"),
        year=_year(_first(tags, "date", "year", "originaldate")),
        duration_ms=int(length * 1000) if length else None)


def _parts(path: str) -> list[str]:
    """A path's folders and name, whichever kind of separators it uses."""
    if "\\" in path or ntpath.splitdrive(path)[0]:
        parts = PureWindowsPath(path).parts
    else:
        parts = PurePosixPath(path).parts
    return [p for p in parts if p not in ("/", "\\") and not p.endswith((":\\", ":/", ":"))]


def guess_from_path(path: str) -> FileTags:
    """Title, artist and album from a path like .../Artist/Album/01 - Title.mp3, or
    .../Artist - Title.mp3. Anything it can't tell is None."""
    parts = _parts(path)
    if not parts:
        return FileTags(title=None, artist=None, guessed=True)
    stem = parts[-1].rsplit(".", 1)[0] if "." in parts[-1] else parts[-1]
    stem = _TRACK_NUMBER.sub("", stem, count=1).strip() or stem.strip()
    folders = [p for p in parts[:-1] if p.casefold() not in _GENERIC_FOLDERS]
    artist = album = None
    if " - " in stem:
        first, rest = (s.strip() for s in stem.split(" - ", 1))
        # "Artist - Title", unless folders name the artist and it's another one ("Title - Live").
        if len(folders) < 2 or first.casefold() == folders[-2].casefold():
            artist, stem = first, rest
    if len(folders) >= 2:
        album = folders[-1]
        artist = artist or folders[-2]
    elif len(folders) == 1:
        album = folders[0] if artist else None
        artist = artist or folders[0]
    return FileTags(title=clean_text(stem), artist=clean_text(artist), album=clean_text(album), guessed=True)
