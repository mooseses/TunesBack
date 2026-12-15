"""Source-independent data model.

Every source (iTunes XML today, scrobble services later) is reduced to these
types before any statistics are computed.
"""
from __future__ import annotations

import re
import unicodedata
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

_WHITESPACE = re.compile(r"\s+")


def clean_text(value: object) -> Optional[str]:
    """Collapse all whitespace (including newlines and tabs) to single spaces.

    Library metadata regularly contains embedded line breaks, which break
    single-line layouts and text measurement downstream.
    """
    if value is None:
        return None
    text = _WHITESPACE.sub(" ", str(value)).strip()
    return text or None


def normalize_key(value: Optional[str]) -> str:
    """Case- and accent-insensitive key used to match tracks across snapshots."""
    if not value:
        return ""
    folded = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in folded if not unicodedata.combining(c))


_QUOTES = str.maketrans({"’": "'", "‘": "'", "‛": "'", "ʼ": "'", "′": "'", "´": "'", "`": "'",
                        "“": '"', "”": '"', "„": '"', "″": '"'})
# Parts of a title that don't make it another song: a featured artist (also credited as an
# artist by some services) and an explicit tag. Remasters, live versions, remixes and edits stay
# apart: they're different recordings.
_TITLE_EXTRAS = re.compile(
    r"\s*[(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s[^)\]]*[)\]]"
    r"|\s+(?:feat\.?|ft\.?|featuring)\s.*$"
    r"|\s*[(\[]\s*explicit(?:\s+version)?\s*[)\]]"
    r"|\s+-\s+explicit(?:\s+version)?$")
# Ways of joining artists' names that services spell differently: "A & B", "A, B", "A and B".
_ARTIST_JOINS = re.compile(r"\s*(?:&|,|\+|\band\b)\s*")


def title_key(title: Optional[str]) -> str:
    """A song title for matching it across services and libraries: normalize_key, with quotes
    straightened and featured artists and explicit tags left out (remasters stay apart)."""
    key = normalize_key(title).translate(_QUOTES)
    stripped = _TITLE_EXTRAS.sub("", key).strip()
    return _WHITESPACE.sub(" ", stripped or key)


def artist_key(artist: Optional[str]) -> str:
    """An artist credit for matching across services: "A & B", "A, B" and "A and B" match."""
    key = normalize_key(artist).translate(_QUOTES)
    return "|".join(part for part in _ARTIST_JOINS.split(key) if part) or key


# A track's artwork location can list several places, one per line, best first: the music file
# in the library, then a cover's web address from a service, say. The first that has artwork wins.
LOCATION_SEPARATOR = "\n"


# The last place in a location can name an album instead ("lookup:artist=…&album=…"): its cover is
# then looked up online by name (art/artwork.py), for when the music file can't be reached.
LOOKUP_PREFIX = "lookup:"
_NO_NAME = {"", "unknown artist", "unknown album", "<untagged>", "various artists"}


def lookup_place(artist: Optional[str], album: Optional[str]) -> Optional[str]:
    """A place that finds an album's cover by its name, or None without a real artist and album."""
    artist, album = (artist or "").strip(), (album or "").strip()
    if artist.casefold() in _NO_NAME or album.casefold() in _NO_NAME:
        return None
    return LOOKUP_PREFIX + urllib.parse.urlencode({"artist": artist, "album": album})


def artwork_locations(*places: Optional[str]) -> Optional[str]:
    """Places to find a track's artwork, best first, as one location (None when there are none)."""
    unique = dict.fromkeys(p for p in places if p)
    return LOCATION_SEPARATOR.join(unique) or None


@dataclass(frozen=True, slots=True)
class Track:
    """A track as it appears in one library snapshot, with cumulative counters."""

    persistent_id: Optional[str]
    name: str
    artist: str
    album_artist: str
    album: str
    genre: Optional[str]
    year: Optional[int]
    duration_ms: int
    play_count: int
    skip_count: int
    date_added: Optional[datetime]
    location: Optional[str]  # raw file:// URI as stored in the library (or artwork_locations())

    @property
    def match_key(self) -> tuple[str, str, str]:
        """Fallback identity for when persistent IDs differ (e.g. a rebuilt library)."""
        return (normalize_key(self.name), normalize_key(self.artist), normalize_key(self.album))


@dataclass(slots=True)
class Snapshot:
    """One exported library at a point in time."""

    path: str
    date: datetime
    tracks: list[Track] = field(default_factory=list)
    library_id: Optional[str] = None
