"""foobar2000's playback statistics, from the XML it exports.

The Playback Statistics component (built into foobar2000 2.x, foo_playcount
before that) counts plays per song. Library → Playback Statistics → Export
statistics saves them as XML: an <Entry> per song with its play count and
first and last played times, and an <Item> per file it covers. Each export is
a reading, like an iTunes library export.

The export names files, not songs, so titles and artists come from the files'
own tags (or failing that their names and folders). Tags read once are kept
with the source and reused while the file is still counted under the same
statistics ID, which foobar2000 derives from the song's tags. Names that had
to be guessed are looked for in the file again with each new export.
"""
from __future__ import annotations

import logging
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import PurePosixPath, PureWindowsPath
from typing import Mapping, Optional

from .. import shares
from ..model import Snapshot, Track, clean_text
from .itunes_xml import SnapshotInfo, _date_from_filename
from .tags import FileTags, guess_from_path, read_tags

log = logging.getLogger(__name__)

_HEADER_BYTES = 16 * 1024
_ENTRY = re.compile(rb"<entry\b[^>]*\b(?:count|id)\s*=", re.IGNORECASE)
_ITEM = re.compile(rb"<item\b[^>]*\bpath\s*=", re.IGNORECASE)
_FILETIME_EPOCH = 11644473600  # seconds from 1601-01-01 (Windows FILETIME) to 1970-01-01


def is_statistics_export(header: bytes) -> bool:
    return bool(_ENTRY.search(header) and _ITEM.search(header))


def _attrs(element: ET.Element) -> dict[str, str]:
    return {key.rsplit("}", 1)[-1].lower(): value for key, value in element.attrib.items()}


def _tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1].lower()


def _int(value: Optional[str]) -> int:
    try:
        return int(float(value)) if value not in (None, "") else 0
    except ValueError:
        return 0


def parse_time(attrs: Mapping[str, str], name: str) -> Optional[datetime]:
    """A time from an entry, naive UTC: the FILETIME number, else its "Friendly" text (UTC)."""
    ticks = _int(attrs.get(name.lower()))
    if ticks > 0:
        try:
            return datetime.fromtimestamp(ticks // 10_000_000 - _FILETIME_EPOCH, timezone.utc).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            pass
    text = (attrs.get(name.lower() + "friendly") or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def file_location(path: str) -> Optional[str]:
    """A file:// URI for a path as foobar2000 writes it ("C:\\Music\\x.flac", "file://C:\\...")."""
    path = (path or "").strip()
    if path.lower().startswith("file://"):
        path = path[7:]
    if re.match(r"^[A-Za-z]:[\\/]", path) or path.startswith("\\\\"):
        try:
            return PureWindowsPath(path).as_uri()
        except ValueError:
            return None
    if path.startswith("/"):
        return PurePosixPath(path).as_uri()
    return None  # an archive, a stream or something else that isn't a plain file


def local_path(path: str) -> Optional[str]:
    """The file on this computer, when it's here."""
    path = (path or "").strip()
    if path.lower().startswith("file://"):
        path = path[7:]
    return path if path and os.path.isfile(path) else None


def export_date(path: str) -> tuple[datetime, str]:
    """When an export was saved: a date in its name, else when the file was written."""
    from_name = _date_from_filename(path)
    if from_name and from_name.year > 1900:
        return from_name, "filename"
    return datetime.fromtimestamp(shares.stat(path).st_mtime, timezone.utc).replace(tzinfo=None), "modified"


def scan_folder(folder: str) -> list[SnapshotInfo]:
    """Statistics exports in a folder, oldest first."""
    if not shares.isdir(folder):
        return []
    found = []
    for name in shares.listdir(folder):
        path = os.path.join(folder, name)
        if not name.lower().endswith(".xml") or not shares.isfile(path):
            continue
        try:
            with shares.open_file(path) as f:
                if not is_statistics_export(f.read(_HEADER_BYTES)):
                    continue
            date, source = export_date(path)
            found.append(SnapshotInfo(path=path, date=date, label=date.strftime("%Y-%m-%d"),
                                      size=shares.stat(path).st_size, date_source=source))
        except OSError as e:
            log.warning("Could not read %s: %s", path, e)
    found.sort(key=lambda info: (info.date, info.path))
    counts = Counter(info.label for info in found)
    seen: Counter = Counter()
    labelled = []
    for info in found:
        label = info.label
        if counts[label] > 1:
            seen[label] += 1
            label = f"{label} ({seen[label]})"
        labelled.append(SnapshotInfo(path=info.path, date=info.date, label=label, size=info.size,
                                     date_source=info.date_source))
    return labelled


def _was_guessed(known: Track, paths: list[str]) -> bool:
    """Whether what's known came from the file's name and folders (the file couldn't be read then).
    A file's own tags come with its length, even when they say the same."""
    if known.duration_ms or not paths:
        return False
    guess = _named(guess_from_path(paths[0]))
    return (known.name, known.artist, known.album) == (guess.title, guess.artist, guess.album)


def _named(tags: FileTags) -> FileTags:
    """Tags with something in place of what's missing, as tracks are stored."""
    artist = tags.artist or tags.album_artist or "Unknown Artist"
    return replace(tags, title=tags.title or "Unknown", artist=artist, album_artist=tags.album_artist or artist,
                   album=tags.album or "Unknown Album")


def _tags_for(attrs: Mapping[str, str], paths: list[str], known: Optional[Track]) -> FileTags:
    # Some exports (and other tools writing this format) name the song themselves.
    title = clean_text(attrs.get("title"))
    artist = clean_text(attrs.get("artist"))
    if title and artist:
        return FileTags(title=title, artist=artist, album=clean_text(attrs.get("album")),
                        album_artist=clean_text(attrs.get("albumartist") or attrs.get("album_artist")))
    if known is not None and not _was_guessed(known, paths):
        return FileTags(title=known.name, artist=known.artist, album=known.album, album_artist=known.album_artist,
                        genre=known.genre, year=known.year, duration_ms=known.duration_ms or None)
    for path in paths:
        local = local_path(path)
        tags = read_tags(local) if local else None
        if tags:
            return tags
    return guess_from_path(paths[0]) if paths else FileTags(title=None, artist=None, guessed=True)


def load_snapshot(path: str, date: Optional[datetime] = None,
                  known: Optional[Mapping[str, Track]] = None) -> Snapshot:
    """Read an export. `known` maps a track's persistent ID to what an earlier reading found
    (its tags), so files aren't opened again. Raises ValueError for a file that isn't one."""
    known = known or {}
    tracks: list[Track] = []
    newest_play: Optional[datetime] = None
    seen_entry = False
    try:
        with shares.open_file(path) as f:
            for _event, element in ET.iterparse(f, events=("end",)):
                if _tag(element) != "entry":
                    continue
                seen_entry = True
                attrs = _attrs(element)
                paths = [p for p in (_attrs(item).get("path") for item in element if _tag(item) == "item") if p]
                if not paths and not attrs.get("id"):
                    element.clear()
                    continue
                # The statistics ID follows the song's tags; with the file's path it says the tags read
                # last time still hold.
                persistent_id = f"foobar2000:{attrs.get('id') or ''}:{paths[0] if paths else ''}"
                tags = _named(_tags_for(attrs, paths, known.get(persistent_id)))
                last = parse_time(attrs, "LastPlayed")
                if last and (newest_play is None or last > newest_play):
                    newest_play = last
                tracks.append(Track(
                    persistent_id=persistent_id, name=tags.title, artist=tags.artist,
                    album_artist=tags.album_artist, album=tags.album,
                    genre=tags.genre, year=tags.year, duration_ms=tags.duration_ms or 0,
                    play_count=max(_int(attrs.get("count")), 0), skip_count=0,
                    date_added=parse_time(attrs, "Added"),
                    location=next((loc for loc in map(file_location, paths) if loc), None)))
                element.clear()
    except ET.ParseError as e:
        raise ValueError(f"{os.path.basename(path)} isn't a readable statistics export ({e})") from e
    if not seen_entry:
        raise ValueError(f"{os.path.basename(path)} isn't a foobar2000 statistics export")
    if date is None:
        date = export_date(path)[0]
    # The export can't predate the last play it records.
    if newest_play and newest_play > date:
        date = newest_play
    log.info("Parsed %d songs from %s", len(tracks), path)
    return Snapshot(path=path, date=date, tracks=tracks)
