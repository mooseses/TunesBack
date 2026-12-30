"""Working out where an app TunesBack has never heard of keeps its songs and their play counts.

Two shapes are looked for, by what the columns are called and then by what's in them: a table of
songs with a play count each, and a log with a row for each listen. A song's artist, album or count
can be in the row itself or in a table it points to. What's found is written down as a query for
each, which is then used as it is every time the file is read again.
"""
from __future__ import annotations

import calendar
import math
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from statistics import median
from typing import NamedTuple, Optional

from .tables import FILE, quoted, tables

# ---------- what columns are called ----------
# Names are compared as words run together ("Play Count", "iPlayCount", "play_count" are "playcount").
# The ones in the second set only count when nothing better is there, and never with a word before them.

_NAMES = {
    "title": ({"title", "trackname", "tracktitle", "songname", "songtitle", "tracktext"}, {"track", "song", "name"}),
    "artist": ({"artist", "artists", "artistname", "artistnames", "trackartist", "songartist", "performer"}, {"band", "creator"}),
    "album": ({"album", "albumname", "albumtitle", "releasename", "releasetitle"}, {"release", "record"}),
    "album_artist": ({"albumartist", "albumartists", "albumartistname", "albumartistnames"}, set()),
    "genre": ({"genre", "genres", "genrename"}, {"style"}),
    "year": ({"year", "releaseyear", "albumyear"}, {"releasedate"}),
    "length": ({"duration", "length", "tracklength", "songlength", "runtime", "runningtime", "totaltime",
                "trackduration", "songduration"}, {"milliseconds", "seconds", "time"}),
    "plays": ({"playcount", "playcounter", "playscount", "plays", "timesplayed", "playedcount", "countplayed", "numplays",
               "numberofplays", "playcnt", "playbackcount", "listencount", "listens", "timeslistened", "scrobbles",
               "scrobblecount", "totalplays", "playedtimes", "playtimes", "numplayed"}, {"popularity", "count"}),
    "skips": ({"skipcount", "skips", "skipcounter", "timesskipped", "skippedcount", "numskips", "skipcnt"}, set()),
    "path": ({"path", "filepath", "filename", "fileuri", "fileurl", "location", "uri", "url", "songpath", "trackpath"}, {"file"}),
    "at": ({"playedat", "listenedat", "scrobbledat", "playdate", "listendate", "scrobbledate", "dateplayed", "playeddate",
            "timeplayed", "playedon", "startedat", "starttime", "uts", "submissiontime", "scrobbletime", "listentime",
            "playtime", "playbackdate", "playbacktime"},
           {"timestamp", "date", "datetime", "time", "ts", "when", "at", "createdat", "utctime", "localtime", "start"}),
    "ms_played": ({"msplayed", "playedms", "playduration", "playedduration", "durationplayed", "listenedms", "listenedduration",
                   "secondsplayed", "playedseconds", "timelistened"}, set()),
}
# Words before a name that don't make it another thing's ("strTitle", "track_metadata_artist_name").
_BEFORE = {"s", "i", "n", "str", "int", "txt", "tag", "track", "song", "music", "media", "core", "meta", "metadata",
           "file", "master", "main", "item", "recording", "total", "utc", "id3"}
_AFTER = {"disp", "display", "text", "string", "str", "utf8", "raw", "ms", "msec", "millis", "milliseconds", "sec", "secs",
          "seconds", "ns", "nanos", "nanosec", "nanoseconds", "us", "micros", "microseconds", "utc", "local", "unix", "epoch"}
_UNITS = {"ms": 1, "msec": 1, "millis": 1, "milliseconds": 1, "sec": 1000, "secs": 1000, "seconds": 1000,
          "ns": 1e-6, "nanos": 1e-6, "nanosec": 1e-6, "nanoseconds": 1e-6, "us": 1e-3, "micros": 1e-3, "microseconds": 1e-3,
          "ticks": 1e-4}
_IDS = {"id", "ids", "fk", "key", "ref", "guid", "uuid"}
_LOGS = {"history", "histories", "play", "plays", "played", "playback", "playbacks", "listen", "listens", "listening",
         "scrobble", "scrobbles", "log", "logs", "event", "events", "recent"}
_NOT_SONGS = {"album", "artist", "playlist", "genre", "podcast", "episode", "radio", "station", "video", "movie", "film",
              "show", "book", "audiobook", "url", "queue", "user", "bookmark"}
_SONGS = {"song", "track", "mediafile", "media", "file", "item", "recording", "audio", "title", "library", "entry", "thefile"}


@lru_cache(maxsize=None)
def _words(name: str) -> tuple[str, ...]:
    spaced = re.sub(r"([a-z0-9])([A-Z])|([A-Z])([A-Z][a-z])", r"\1\3 \2\4", name)
    return tuple(word for word in re.split(r"[\W_]+", spaced.lower()) if word)


def _singular(word: str) -> str:
    return "series" if word == "series" else word[:-3] + "y" if word.endswith("ies") else word[:-1] if word.endswith("s") else word


@lru_cache(maxsize=None)
def _role(column: str) -> Optional[tuple[str, int]]:
    """(what the column is, how sure that is: smaller is surer), by its name."""
    words = list(_words(column))
    trailing = 0
    while len(words) > 1 and words[-1] in _AFTER and "".join(words) not in _ALL_NAMES:
        words.pop()
        trailing += 1
    for start in range(len(words)):
        if any(word not in _BEFORE for word in words[:start]):
            return None
        name = "".join(words[start:])
        for role, (names, weak) in _NAMES.items():
            if name in names:
                return role, start + trailing
            if name in weak and start == 0:
                return role, 10 + trailing
    return None


_ALL_NAMES = {name for sets in _NAMES.values() for names in sets for name in names}


class _Table(NamedTuple):
    name: str
    columns: list[str]
    entity: str  # what it's a table of: "CoreArtists" → "artist"
    words: frozenset
    key: Optional[str]
    references: dict[str, tuple[str, Optional[str]]]  # declared: column → (table, its column)


# ---------- what's in them ----------

_SINCE = calendar.timegm((2000, 1, 1, 0, 0, 0))  # nobody's app logged a listen before
_DAY = 86_400
# How apps write a moment as a number: the number as Unix time.
CLOCKS = {
    "s": lambda n: n,
    "ms": lambda n: n / 1e3,
    "us": lambda n: n / 1e6,
    "ns": lambda n: n / 1e9,
    "us since 1601": lambda n: n / 1e6 - 11_644_473_600,  # browsers'
    "filetime": lambda n: n / 1e7 - 11_644_473_600,  # Windows'
    "ticks": lambda n: n / 1e7 - 62_135_596_800,  # .NET's
    "days": lambda n: (n - 25_569) * _DAY,  # Delphi's and Excel's: since 1899
    "julian": lambda n: (n - 2_440_587.5) * _DAY,
    "since 2001": lambda n: n + 978_307_200,  # Apple's (last: any small number is a moment on its first day)
}
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_TIME = r"(\d{1,2}):(\d\d)(?::(\d\d)(?:[.,]\d+)?)?\s*(am|pm)?\s*(z|utc|gmt|[+-]\d\d:?\d\d)?"
_YMD = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[t ,]+" + _TIME + ")?", re.IGNORECASE)
_NUMBERS = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?:[t ,]+" + _TIME + ")?", re.IGNORECASE)
_D_MON = re.compile(r"(?:\w{3,9},? )?(\d{1,2})[ -]([a-z]{3})[a-z]*\.?,?[ -](\d{4})(?:[t ,]+" + _TIME + ")?", re.IGNORECASE)
_MON_D = re.compile(r"(?:\w{3,9},? )?([a-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})(?:[t ,]+" + _TIME + ")?", re.IGNORECASE)


def _written(text: str, month_first: bool) -> Optional[tuple[datetime, Optional[timedelta], bool]]:
    """A moment in words: (what the clock said, its offset from UTC when it says, whether it has a time of day)."""
    text = text.strip()
    if match := _YMD.fullmatch(text):
        year, month, day = match[1], match[2], match[3]
    elif match := _NUMBERS.fullmatch(text):
        year, month, day = (match[3], match[1], match[2]) if month_first else (match[3], match[2], match[1])
    elif match := _D_MON.fullmatch(text):
        year, month, day = match[3], _MONTHS.get(match[2].lower(), 0), match[1]
    elif match := _MON_D.fullmatch(text):
        year, month, day = match[3], _MONTHS.get(match[1].lower(), 0), match[2]
    else:
        return None
    hour, minute, second, half, zone = match.groups()[-5:]
    hours = int(hour or 0)
    if half:
        hours = hours % 12 + (12 if half.lower() == "pm" else 0)
    try:
        when = datetime(int(year), int(month), int(day), hours, int(minute or 0), int(second or 0))
    except ValueError:
        return None
    offset = None
    if zone:
        digits = re.sub(r"\D", "", zone)
        offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:])) if digits else timedelta()
        offset = -offset if zone.startswith("-") else offset
    return when, offset, hour is not None


def moment(value, clock: str) -> tuple[Optional[int], Optional[int]]:
    """(Unix time, and what the app's clock said when that has no time zone). `clock` is one of CLOCKS,
    or "written", with "utc" and "month first" when it's that."""
    if value is None or value == "":
        return None, None
    try:
        if clock in CLOCKS:
            return round(CLOCKS[clock](float(value))), None
        found = _written(str(value), "month first" in clock)
        if found is None:
            return None, None
        when, offset, _ = found
        said = calendar.timegm(when.timetuple())
        if offset is not None or "utc" in clock:
            return said - int((offset or timedelta()).total_seconds()), None
        return int(when.timestamp()), said  # this computer's time
    except (ValueError, OverflowError, OSError):
        return None, None


def _clock_of(values: list, column: str) -> Optional[str]:
    """How a column writes moments, or None when it doesn't (or only days, which can't be a log)."""
    values = [v for v in values if v not in (None, "", 0, -1, "0")]
    if not values:
        return None
    latest = time.time() + 2 * _DAY
    if all(isinstance(v, (int, float)) for v in values):
        for clock, unix in CLOCKS.items():
            fit = sum(_SINCE <= unix(v) <= latest for v in values)
            if fit >= 0.95 * len(values):
                return None if all(unix(v) % _DAY == 0 for v in values) and len(values) > 1 else clock
        return None
    texts = [str(v) for v in values]
    numeric = [(int(m[1]), int(m[2]), "." in t) for t in texts if (m := _NUMBERS.fullmatch(t.strip()))]
    month_first = any(second > 12 for _, second, _ in numeric)
    if numeric and not month_first and not any(first > 12 or dots for first, _, dots in numeric):
        return None  # 03/04/2024 in all of them: no telling which is the day
    read = [_written(t, month_first) for t in texts]
    good = [r for r in read if r and r[2] and _SINCE <= calendar.timegm(r[0].timetuple()) <= latest + _DAY]
    if len(good) < 0.95 * len(texts) or (len(good) > 1 and len({r[0].time() for r in good}) == 1):
        return None
    return " ".join(["written", *(["month first"] if month_first else []),
                     *(["utc"] if {"utc", "gmt"} & set(_words(column)) else [])])


def length_ms(value, factor: float) -> Optional[int]:
    """A song's length, from a number or "4:44"."""
    try:
        if isinstance(value, str) and ":" in value:
            seconds = 0.0
            for part in value.split(":"):
                seconds = seconds * 60 + float(part)
            return round(seconds * 1000)
        return round(float(value) * factor) if value not in (None, "") else None
    except (ValueError, OverflowError):
        return None


def _factor_of(values: list, column: str) -> Optional[float]:
    """What to multiply a column of lengths by for milliseconds."""
    values = [v for v in values if v not in (None, "", 0, -1)]
    if values and all(isinstance(v, str) and re.fullmatch(r"\d+(:\d\d)+(\.\d+)?", v) for v in values):
        return 1.0
    numbers = [v for v in values if isinstance(v, (int, float)) and v > 0]
    if len(numbers) < 0.9 * len(values) or not numbers:
        return None
    for word in _words(column):
        if word in _UNITS:
            return _UNITS[word]
    # The one that makes the usual song a few minutes long.
    return min((1000, 1, 1e-3, 1e-6), key=lambda factor: abs(math.log(median(numbers) * factor / 230_000)))


def _is_text(values: list, share: float = 0.2) -> bool:
    """Names rather than numbers, in enough of the rows (a table can have more in it than songs)."""
    names = [v for v in values if isinstance(v, str) and v.strip()]
    return bool(names) and len(names) >= share * len(values)


def _is_count(values: list) -> bool:
    numbers = [v for v in values if v not in (None, "")]
    return bool(numbers) and all(isinstance(v, (int, float)) and v == int(v) and -1 <= v < 10_000_000 for v in numbers)


# ---------- putting it together ----------

class Queries(NamedTuple):
    songs: Optional[str]
    listens: Optional[str]


class _Query:
    """A query from one table, joined with the ones its columns are in."""

    def __init__(self, table: _Table):
        self.table = table
        self.columns: dict[str, str] = {}
        self.joins: list[str] = []

    def join(self, select: str, on: str) -> str:
        alias = f"j{len(self.joins) + 1}"
        self.joins.append(f"LEFT JOIN ({select}) {alias} ON {alias}.k = {on}")
        return alias

    def sql(self, where: str) -> str:
        columns = ", ".join(f"{value} AS {name}" for name, value in self.columns.items())
        return f"SELECT {columns} FROM {quoted(self.table.name)} t {' '.join(self.joins)} WHERE {where}"


class _Guess:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.tables = []
        for name, columns in tables(db).items():
            info = db.execute(f"PRAGMA table_info({quoted(name)})").fetchall()
            primary = [row[1] for row in info if row[5]]
            words = [_singular(w) for w in _words(name)]
            entity = "".join(w for w in words if w not in ("core", "tbl", "table", "data", "info", "t")) or name.lower()
            key = primary[0] if len(primary) == 1 else next(
                (c for c in columns if "".join(_words(c)) in ("id", entity + "id", "id" + entity)), None)
            references = {row[3]: (row[2], row[4]) for row in db.execute(f"PRAGMA foreign_key_list({quoted(name)})")}
            self.tables.append(_Table(name, columns, entity, frozenset(_words(name)) | set(words), key, references))

    def values(self, expression: str, source: str, limit: int = 3000) -> list:
        return [row[0] for row in self.db.execute(f"SELECT {expression} FROM {source} LIMIT {limit}")]

    def column(self, table: _Table, role: str, fits) -> Optional[str]:
        """The table's own column for this, if one is called that and `fits` what's in it."""
        named = sorted((found[1], i, c) for i, c in enumerate(table.columns) if (found := _role(c)) and found[0] == role)
        for _, _, column in named:
            if role == "title" and "".join(_words(column)) == "name" and table.entity not in _SONGS:
                continue
            if fits(self.values(quoted(column), quoted(table.name)), column):
                return column
        return None

    def link(self, a: _Table, b: _Table) -> Optional[tuple[str, str]]:
        """The column of `a` that says which row of `b`, and the column of `b` it's in."""
        for column, (other, theirs) in a.references.items():
            if other.lower() == b.name.lower() and (theirs or b.key):
                return column, theirs or b.key
        if b.key is None or a is b:
            return None
        for column in a.columns:
            words = _words(column)
            of = "".join(_singular(w) for w in words if w not in _IDS)
            if of == b.entity and (len(words) > 1 and _IDS & set(words) and column != a.key
                                   or all(isinstance(v, int) for v in self.values(quoted(column), quoted(a.name), 50))):
                return column, b.key
        return None

    def named(self, entity: str) -> list[_Table]:
        return [t for t in self.tables if t.entity == entity]

    def name_of(self, table: _Table, role: str) -> Optional[str]:
        """The column with the names, in a table of artists, albums or genres."""
        for column in table.columns:
            if "".join(_words(column)) in ("name", "title", role, role + "name", role + "title") \
                    and _is_text(self.values(quoted(column), quoted(table.name))):
                return column
        return None

    def text(self, query: _Query, role: str, table: Optional[_Table] = None, alias: str = "t", key: Optional[str] = None,
             through: bool = True) -> Optional[str]:
        """Where a song's artist, album or genre is: in its row, a table that points to, a table between
        the two, or (for the artist) with its album."""
        table = table or query.table
        own = self.column(table, role, lambda values, _: _is_text(values, 0.2 if role == "artist" else 0))
        if own:
            return f"{alias}.{quoted(own)}"
        for other in self.named(role):
            name = self.name_of(other, role)
            if name is None:
                continue
            if link := self.link(table, other):
                joined = query.join(f"SELECT {quoted(link[1])} AS k, {quoted(name)} AS v FROM {quoted(other.name)} "
                                    f"GROUP BY {quoted(link[1])}", f"{alias}.{quoted(link[0])}")
                return f"{joined}.v"
            for between in self.tables:
                here, there = self.link(between, table), self.link(between, other)
                if here and there and between is not table and between is not other:
                    joined = query.join(
                        f"SELECT b.{quoted(here[0])} AS k, group_concat(o.{quoted(name)}, ', ') AS v FROM {quoted(between.name)} b "
                        f"JOIN {quoted(other.name)} o ON o.{quoted(there[1])} = b.{quoted(there[0])} "
                        f"GROUP BY b.{quoted(here[0])}", f"{alias}.{quoted(here[1])}")
                    return f"{joined}.v"
        if role == "artist" and through:
            for album in self.named("album"):
                if link := self.link(table, album):
                    joined = query.join(f"SELECT {quoted(link[1])} AS k, * FROM {quoted(album.name)} GROUP BY {quoted(link[1])}",
                                        f"{alias}.{quoted(link[0])}")
                    found = self.text(query, "artist", album, joined, through=False)
                    if found:
                        return found
                    query.joins.pop()
        return None

    def count(self, query: _Query, role: str) -> Optional[str]:
        """Where a song's play or skip count is: in its row, or in a table of them."""
        table = query.table
        fits = lambda values, _: _is_count(values)
        own = self.column(table, role, fits)
        if own:
            return f"t.{quoted(own)}"
        for other in self.tables:
            if other is table or other.entity in _NOT_SONGS:
                continue
            column = self.column(other, role, fits)
            if column is None:
                continue
            if link := self.link(table, other):
                here, there = link
            elif link := self.link(other, table):
                there, here = link
            else:
                continue
            joined = query.join(f"SELECT {quoted(there)} AS k, sum({quoted(column)}) AS v FROM {quoted(other.name)} "
                                f"GROUP BY {quoted(there)}", f"t.{quoted(here)}")
            return f"{joined}.v"
        return None

    def describe(self, query: _Query) -> bool:
        """Fill in what a table of songs says about them. False when it isn't one."""
        table = query.table
        if table.words & _NOT_SONGS and not table.words & {"song", "track"} or "playlist" in table.words:
            return False
        title = self.column(table, "title", lambda values, _: _is_text(values))
        if title is None:
            return False
        artist = self.text(query, "artist") or self.text(query, "album_artist")
        if artist is None:
            return False
        query.columns.update(title=f"t.{quoted(title)}", artist=artist)
        for role in ("album", "album_artist", "genre"):
            if role not in query.columns and (found := self.text(query, role)):
                query.columns[role] = found
        if year := self.column(table, "year", lambda values, _: any(re.match(r"\d{4}", str(v)) for v in values)):
            query.columns["year"] = f"t.{quoted(year)}"
        factors = {}
        if length := self.column(table, "length", lambda values, c: factors.setdefault(c, _factor_of(values, c)) is not None):
            query.columns["length_ms"] = f"tb_length(t.{quoted(length)}, {factors[length]!r})"
        files = lambda values, _: _is_text(values) and sum("/" in str(v) or "\\" in str(v) for v in values) > len(values) / 2
        if path := self.column(table, "path", files):
            query.columns["path"] = f"t.{quoted(path)}"
        return True

    def songs(self) -> Optional[str]:
        """The table with the most played songs in it."""
        best = ((-1, -1), None)
        for table in self.tables:
            query = _Query(table)
            if not self.describe(query):
                continue
            plays = self.count(query, "plays")
            if plays is None:
                continue
            query.columns["plays"] = plays
            if skips := self.count(query, "skips"):
                query.columns["skips"] = skips
            sql = query.sql("1")
            played = self.db.execute(f"SELECT count(*), sum(plays > 0) FROM ({sql}) WHERE title <> '' AND artist <> ''").fetchone()
            if ((played[1] or 0), played[0]) > best[0]:
                best = ((played[1] or 0, played[0]), sql)
        return best[1]

    def listens(self) -> Optional[str]:
        """The longest log of listens."""
        best = (0, None)
        for table in self.tables:
            own = [found for c in table.columns if (found := _role(c))]
            if any(role == "plays" for role, _ in own) or table.words & {"playlist", "queue", "search"}:
                continue
            clocks = {}
            sure = table.name == FILE or bool(table.words & _LOGS)
            fits = lambda values, c: ((sure or _role(c)[1] < 10)
                                      and clocks.setdefault(c, _clock_of(values, c)) is not None)
            at = self.column(table, "at", fits)
            if at is None:
                continue
            query = _Query(table)
            if not self.describe(query) and not self.listened_song(query):
                continue
            when = f"t.{quoted(at)}, '{clocks[at]}'"
            query.columns.update(at=f"tb_time({when})", clock=f"tb_clock({when})")
            factors = {}
            if ms := self.column(table, "ms_played", lambda values, c: factors.setdefault(c, _factor_of(values, c)) is not None):
                query.columns["ms_played"] = f"tb_length(t.{quoted(ms)}, {factors[ms]!r})"
            sql = query.sql("1")
            count = self.db.execute(f"SELECT count(*) FROM ({sql}) WHERE title <> '' AND artist <> '' AND at > {_SINCE}").fetchone()[0]
            if count > best[0]:
                best = (count, sql)
        return best[1]

    def listened_song(self, query: _Query) -> bool:
        """For a log that only says which song: join the table of songs."""
        for songs in self.tables:
            link = self.link(query.table, songs)
            inner = _Query(songs)
            if songs is query.table or link is None or not self.describe(inner):
                continue
            inner.columns["k"] = f"t.{quoted(link[1])}"
            joined = query.join(inner.sql("1") + f" GROUP BY t.{quoted(link[1])}", f"t.{quoted(link[0])}")
            query.columns.update({name: f"{joined}.{name}" for name in inner.columns if name != "k"})
            return True
        return False


def prepare(db: sqlite3.Connection) -> None:
    """Give the queries what they need to read moments and lengths."""
    db.create_function("tb_time", 2, lambda value, clock: moment(value, clock)[0], deterministic=True)
    db.create_function("tb_clock", 2, lambda value, clock: moment(value, clock)[1], deterministic=True)
    db.create_function("tb_length", 2, length_ms, deterministic=True)


def guess(db: sqlite3.Connection) -> Queries:
    """The queries for the songs and the log in this file, as far as there are any."""
    prepare(db)
    found = _Guess(db)
    return Queries(found.songs(), found.listens())
