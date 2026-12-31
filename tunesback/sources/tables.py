"""Any app's file of songs as SQLite tables: its own database, or the XML, JSON or CSV it writes.

The app's files are only ever copied. A database is opened from a copy: opening it in place can
leave files next to it, or get in the way of the app that's using it.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from typing import Iterable, Iterator, Optional

log = logging.getLogger(__name__)

FILE = "the file"  # the table that a file without named tables (CSV, a list in JSON) ends up in
_SQLITE = b"SQLite format 3\0"
# What SQLite keeps next to a database: the newest changes, or what to undo after a crash.
_COMPANIONS = ("-wal", "-journal")
_SHADOWS = re.compile(r"_(data|idx|content|docsize|config|segments|segdir|stat|node|parent|rowid)$")
_MAX_COLUMNS = 300
_MAX_SECONDS = 180  # a query that takes longer than this isn't getting anywhere


class Unreadable(ValueError):
    """It isn't a file of songs TunesBack can read. The message is for the person, without the file's name."""


def stamp(path: str) -> tuple[float, int]:
    """Changes whenever the app wrote something: (when, size) of a database and its newest changes."""
    main = os.stat(path)
    changed, size = main.st_mtime, main.st_size
    for companion in _COMPANIONS:
        try:
            st = os.stat(path + companion)
        except OSError:
            continue
        if st.st_size:
            changed, size = max(changed, st.st_mtime), size + st.st_size
    return changed, size


@contextmanager
def open_tables(path: str) -> Iterator[sqlite3.Connection]:
    """The file's tables. Raises Unreadable, or OSError when the file can't be reached."""
    with open(path, "rb") as f:
        head = f.read(4096)
    with tempfile.TemporaryDirectory(prefix="tunesback-") as folder:
        if head.startswith(_SQLITE):
            db = sqlite3.connect(_copy(path, folder))
        else:
            db = sqlite3.connect(":memory:")
        try:
            db.text_factory = lambda text: text.decode("utf-8", "replace")
            if head.startswith(_SQLITE):
                _get_ready(db)
            else:
                _load(db, path, head)
            until = time.monotonic() + _MAX_SECONDS
            db.set_progress_handler(lambda: time.monotonic() > until, 100_000)
            yield db
        finally:
            db.close()


def _copy(path: str, folder: str) -> str:
    """Copy a database with its newest changes, as they are at one moment."""
    target = os.path.join(folder, "copy.db")
    for _ in range(6):
        before = stamp(path)
        for suffix in ("", *_COMPANIONS):
            try:
                shutil.copyfile(path + suffix, target + suffix)
            except FileNotFoundError:
                if not suffix:
                    raise
                if os.path.exists(target + suffix):  # from the attempt before
                    os.remove(target + suffix)
        if stamp(path) == before:
            return target
        time.sleep(0.5)
    raise Unreadable("is being written to right now. Try again in a moment")


def _get_ready(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA trusted_schema = OFF")
    # Ways of sorting that only the app itself has (MediaMonkey's IUNICODE).
    for (sql,) in db.execute("SELECT sql FROM sqlite_master WHERE sql LIKE '%collate%'").fetchall():
        for name in set(re.findall(r"""COLLATE\s+["'`\[]?(\w+)""", sql, re.IGNORECASE)):
            if name.upper() not in ("BINARY", "NOCASE", "RTRIM"):
                db.create_collation(name, _collate)


def _collate(a: str, b: str) -> int:
    a, b = a.casefold(), b.casefold()
    return (a > b) - (a < b)


def quoted(name: str) -> str:
    """A table's or column's name in a query. (Not in double quotes: SQLite takes a column that isn't there
    for a text then, rather than failing.)"""
    return "`" + name.replace("`", "``") + "`"


def tables(db: sqlite3.Connection) -> dict[str, list[str]]:
    """The names of the tables and their columns (search indexes left out)."""
    found = db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall()
    virtual = {name for name, sql in found if re.match(r"\s*CREATE\s+VIRTUAL", sql or "", re.IGNORECASE)}
    out = {}
    for name, _sql in found:
        if name in virtual or name.lower().startswith("sqlite_") or _SHADOWS.sub("", name) in virtual:
            continue
        out[name] = [row[1] for row in db.execute(f"PRAGMA table_info({quoted(name)})")]
    return out


# ---------- files that aren't databases ----------

def _load(db: sqlite3.Connection, path: str, head: bytes) -> None:
    with open(path, "rb") as f:
        text = _decode(f.read()) if head else ""
    start = text.lstrip()[:1]
    if start == "<":
        rows = _xml_rows(text)
    elif start in ("{", "[") and start:
        rows = _json_rows(text)
    else:
        rows = _csv_rows(text)
    by_table: dict[str, list[dict]] = {}
    for table, row in rows:
        by_table.setdefault(table, []).append(row)
    for table, entries in by_table.items():
        _store(db, table, entries)


def _decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    elif b"\0" in content[:4096]:
        encodings = []  # no text has those
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise Unreadable("isn't a database, or a file TunesBack can read")


def _store(db: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    columns: dict[str, str] = {}  # by its name in lower case: SQLite doesn't tell them apart either
    for row in rows:
        for name in row:
            columns.setdefault(name.casefold(), name)
    names = list(columns)[:_MAX_COLUMNS]
    if not names:
        return
    db.execute(f"CREATE TABLE {quoted(table)} ({', '.join(quoted(columns[n]) for n in names)})")
    marks = ", ".join("?" * len(names))
    values = ({name.casefold(): value for name, value in row.items()} for row in rows)
    db.executemany(f"INSERT INTO {quoted(table)} VALUES ({marks})", ([row.get(n) for n in names] for row in values))


def _value(text: Optional[str]):
    """Numbers as numbers, unless that would change how they're written ("007", "1.10")."""
    text = (text or "").strip()
    if re.fullmatch(r"-?\d{1,18}(\.\d{1,9})?", text):
        number = float(text) if "." in text else int(text)
        if str(number) == text:
            return number
    return text or None


def _xml_rows(text: str) -> Iterator[tuple[str, dict]]:
    """A row for each element with something in it, in a table named after it: what's in its
    attributes, its children, and theirs ("album_title")."""
    name = lambda tag: tag.rpartition("}")[2]
    path: list[tuple[ET.Element, set]] = []  # the open elements, and which children they've had
    yield from _xml_root(text)
    try:
        for event, element in ET.iterparse(io.StringIO(text), events=("start", "end")):
            if event == "start":
                path.append((element, set()))
                continue
            path.pop()
            if len(element) or element.attrib:
                yield name(element.tag), {key: value for key, value in _flat_xml(element, name) if value is not None}
            if path:
                parent, had = path[-1]
                if element.tag in had and len(element):  # a long list of them: let go of the ones that are done
                    parent.remove(element)
                had.add(element.tag)
    except ET.ParseError as e:
        raise Unreadable("is damaged, or wasn't saved completely") from e


def _xml_root(text: str) -> Iterator[tuple[str, dict]]:
    root = re.search(r"<([A-Za-z_][\w.-]*)", text[:4096])
    if root:
        yield "xml root", {"name": root[1]}


def _flat_xml(element: ET.Element, name, prefix: str = "", depth: int = 0) -> Iterator[tuple[str, object]]:
    for key, value in element.attrib.items():
        yield prefix + name(key), _value(value)
    for child in reversed(element):  # so the first of several is the one that stays
        key = prefix + name(child.tag)
        if len(child):
            if depth < 2:
                yield from _flat_xml(child, name, key + "_", depth + 1)
        else:
            yield key, _value(child.text)


def _json_rows(text: str) -> Iterable[tuple[str, dict]]:
    try:
        try:
            document = json.loads(text)
        except ValueError:  # one object a line?
            document = [json.loads(line) for line in text.splitlines() if line.strip()]
        return list(_lists(document))
    except (ValueError, RecursionError) as e:
        raise Unreadable("is damaged, or wasn't saved completely") from e


def _lists(value, name: str = FILE, depth: int = 0) -> Iterator[tuple[str, dict]]:
    if isinstance(value, list):
        for entry in value:
            if isinstance(entry, dict):
                yield name, dict(_flat_json(entry))
    elif isinstance(value, dict) and depth < 6:
        for key, inner in value.items():
            yield from _lists(inner, key, depth + 1)


def _flat_json(entry: dict, prefix: str = "", depth: int = 0) -> Iterator[tuple[str, object]]:
    for key, value in entry.items():
        if isinstance(value, dict):
            if depth < 3:
                yield from _flat_json(value, f"{prefix}{key}_", depth + 1)
        elif isinstance(value, list):
            names = [v.get("name") or v.get("title") if isinstance(v, dict) else v for v in value]
            yield prefix + key, ", ".join(str(n) for n in names if isinstance(n, (str, int, float))) or None
        elif isinstance(value, (str, bool, float)) or value is None:
            yield prefix + key, value
        else:
            yield prefix + key, value if abs(value) < 2**63 else float(value)


def _csv_rows(text: str) -> Iterable[tuple[str, dict]]:
    """A table with the columns' names on its first line."""
    best: list[list[str]] = []
    sample = text[:200_000]
    for delimiter in (",", "\t", ";", "|"):
        try:
            rows = [row for row in csv.reader(io.StringIO(sample, newline=""), delimiter=delimiter) if row][:200]
        except csv.Error:
            continue
        names = [name.strip().casefold() for name in rows[0]] if rows else []
        alike = sum(len(row) == len(names) for row in rows[:-1])  # the last one can be cut off by the sample
        if len(names) > 1 and len(rows) > 1 and len(set(names)) == len(names) and all(names[:2]) \
                and alike >= 0.9 * (len(rows) - 1) and len(names) > len(best[0] if best else []):
            best, chosen = rows, delimiter
    if not best:
        raise Unreadable("isn't a database, or a file TunesBack can read")
    try:
        rows = csv.reader(io.StringIO(text, newline=""), delimiter=chosen)
        names = [name.strip() or f"column {i}" for i, name in enumerate(next(rows))]
        return [(FILE, {name: _value(value) for name, value in zip(names, row)}) for row in rows if row]
    except csv.Error as e:
        raise Unreadable("is damaged, or isn't a table TunesBack can read") from e
