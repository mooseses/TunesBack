"""Building a recap from one or more sources over a period."""
from __future__ import annotations

import os
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from .library import LibraryStore
from .sources.others import APPS
from .stats.period import TrackActivity, period_activity
from .stats.plays import Enricher, activity_from_plays, main_artist_key, merge, song_key, timeline
from .stats.report import Report, report_from_activity

COUNTER_MODES = ("file", "folder")
BOTH_MODES = ("device", "database")  # these can have listens, counts, or both
NAMES = {"itunes": "iTunes", "lastfm": "Last.fm", "listenbrainz": "ListenBrainz", "spotify": "Spotify",
         "foobar2000": "foobar2000", "rockbox": "Rockbox", "plex": "Plex",
         **{app: about.name for app, about in APPS.items()}}


def source_name(source: dict) -> str:
    name = NAMES.get(source["kind"]) or os.path.basename(source["path"])  # an app it doesn't know: its file
    account = server_name(source) or source["path"]
    return f"{name} ({account})" if source["mode"] == "account" else name


def server_name(source: dict) -> Optional[str]:
    """What the person called their Plex server. (Its path is the number Plex knows it by.)"""
    return ((source.get("options") or {}).get("plex") or {}).get("name")


def is_counter(source: dict) -> bool:
    """Whether a source is recapped from readings (play counts at points in time) rather than
    from listens. A player (or an app's own file) counts as one until its logs give it listens."""
    if source["mode"] in BOTH_MODES:
        return not source.get("play_count")
    return source["mode"] in COUNTER_MODES


def _readings_for(store: LibraryStore, source_id: int) -> list[dict]:
    return [r for r in store.readings() if r["source_id"] == source_id]


def _pick_readings(readings: list[dict], start: Optional[datetime], end: Optional[datetime]):
    """The readings closest to the ends of a period: (start reading or None, end reading or None).

    Readings rarely fall exactly on the period's ends, so the nearest ones are
    used, on either side; the recap says which dates they actually cover.
    """
    dated = sorted(((datetime.fromisoformat(r["date"]), r) for r in readings), key=lambda x: x[0])
    if not dated:
        return None, None
    near = lambda target: (lambda x: abs((x[0] - target).total_seconds()))
    end_date, end_reading = dated[-1] if end is None else min(dated, key=near(end))
    if start is None:
        return None, end_reading
    earlier = [x for x in dated if x[0] < end_date]
    if not earlier:
        return None, None  # nothing before it to compare with
    return min(earlier, key=near(start))[1], end_reading


# How far from a period's ends a source may start or stop and still have the whole period (less for a short one).
NEAR = timedelta(days=14)

# How far off the date on a player's files can be: some systems read its clock in another time zone.
_FILE_DATE_MARGIN = timedelta(hours=14)


def _mostly_within(first: dict, last: dict, start: datetime, end: datetime) -> bool:
    """Whether the time between two readings is mostly in a period. Nothing says when, between them,
    something was played, so their difference only stands for a period they mostly share."""
    since, until = datetime.fromisoformat(first["date"]), datetime.fromisoformat(last["date"])
    return min(until, end) - max(since, start) >= (until - since) / 2


def _readings_before_the_logs(store: LibraryStore, source: dict, start: Optional[datetime],
                              end: Optional[datetime]) -> Optional[tuple[Optional[dict], dict]]:
    """The readings that say what a player's database counted in the period before its logs began:
    (start reading or None, end reading), or None when they don't say."""
    if not (source["mode"] in BOTH_MODES and source.get("play_count") and source.get("reading_count")):
        return None
    if start is not None and start.timestamp() >= source["first_play"]:
        return None
    began = datetime.fromtimestamp(source["first_play"], timezone.utc).replace(tzinfo=None)  # as readings are dated
    first, last = _pick_readings(_readings_for(store, source["id"]), start, began if end is None else min(end, began))
    if last is None or first is not None and not _mostly_within(first, last, start, min(began, end or began)):
        return None
    return first, last


def _before_the_logs(store: LibraryStore, source: dict, start: Optional[datetime],
                     end: Optional[datetime]) -> Optional[tuple[list[TrackActivity], Optional[dict], dict]]:
    """What a player's database counted in the period before its logs began: (activity, start reading
    or None, end reading), or None when its readings don't say.

    The database goes on counting once logging is on, so the logged listens a reading already
    includes are taken off its counts.
    """
    readings = _readings_before_the_logs(store, source, start, end)
    if readings is None:
        return None
    first, last = readings
    counted = period_activity(store.load(last["id"]), store.load(first["id"]) if first else None)

    # Logged by the time the player wrote these counts (and not after TunesBack read them).
    margin = _FILE_DATE_MARGIN if source["mode"] == "device" else timedelta()
    written = min(datetime.fromisoformat(last["date"]) + margin, datetime.fromisoformat(last["taken_at"]))
    logged = Counter(song_key(row["name"], row["artist"]) for row in store.plays(
        [source["id"]], end=int(written.replace(tzinfo=timezone.utc).timestamp()) + 1))
    activity = []
    for item in counted:
        key = song_key(item.track.name, item.track.artist)
        taken_off = min(item.plays, logged[key])
        logged[key] -= taken_off
        if item.plays > taken_off:
            activity.append(replace(item, plays=item.plays - taken_off))
    return activity, first, last


def coverage(store: LibraryStore, source: dict, start: Optional[datetime], end: Optional[datetime],
             now: Optional[datetime] = None) -> dict:
    """How much of [start, end) a source has: {"state", "start", "end"}.

    `state` is "full", "part" (it starts later or ends earlier), "wide" (its readings lie well outside
    the period, so it counts more than that) or "none". `start` and `end` are the dates it does have, or
    for a library the readings a recap uses; with "none", everything it has. `start` is None when a
    library counts from its very beginning.
    """
    now = now or datetime.now()
    until = min(end, now) if end else now
    slack = NEAR if start is None else min(NEAR, max(timedelta(days=2), (until - start) / 20))

    def result(state: str, first: Optional[datetime], last: Optional[datetime]) -> dict:
        return {"state": state, "start": first and first.isoformat(timespec="seconds"),
                "end": last and last.isoformat(timespec="seconds")}

    if is_counter(source):
        readings = _readings_for(store, source["id"])
        dates = [datetime.fromisoformat(r["date"]) for r in readings]
        first, last = _readings_in(readings, start, end, until)
        if last is None:
            return result("none", min(dates, default=None), max(dates, default=None))
        since = datetime.fromisoformat(first["date"]) if first else None
        to = datetime.fromisoformat(last["date"])
        if since and since > start + slack or to < until - slack:
            return result("part", since, to)
        return result("wide" if since and since < start - slack or to > until + slack else "full", since, to)

    if not source.get("play_count"):
        return result("none", None, None)
    since, to = datetime.fromtimestamp(source["first_play"]), datetime.fromtimestamp(source["last_play"])
    if source["mode"] == "device":  # what was played since is still on it
        read_at = (source["options"].get("player") or {}).get("read_at")
        to = max(to, datetime.fromisoformat(read_at)) if read_at else to
    elif source["mode"] != "export":  # kept up to date by itself
        to = max(to, now)
    counted = _readings_before_the_logs(store, source, start, end)
    if counted:
        since = datetime.fromisoformat(counted[0]["date"]) if counted[0] else since
    elif since >= until or start and to <= start:
        return result("none", since, to)
    return result("part" if start and since > start + slack or to < until - slack else "full", since, to)


def _readings_in(readings: list[dict], start: Optional[datetime], end: Optional[datetime],
                 until: datetime) -> tuple[Optional[dict], Optional[dict]]:
    """The readings to recap a period from, or (None, None) when they say nothing about it."""
    first, last = _pick_readings(readings, start, end)
    if first and not _mostly_within(first, last, start, until):
        return None, None
    return first, last


def build_recap(store: LibraryStore, sources: Sequence[dict], start: Optional[datetime], end: Optional[datetime],
                combine: str = "same", stage=lambda text: None) -> Report:
    """A report for [start, end) from the given sources. `start` None means all time.

    A player with both logs and play counts is recapped from its logs, plus what its database
    counted before they began.
    """
    counter = [s for s in sources if is_counter(s)]
    plays = [s for s in sources if not is_counter(s)]
    now = datetime.now()
    activities, described = [], []
    listens_by_source = []
    estimated = False

    for source in counter:
        stage(f"Reading {source_name(source)}…")
        first, last = _readings_in(_readings_for(store, source["id"]), start, end, min(end, now) if end else now)
        if last is None:
            described.append({"id": source["id"], "name": source_name(source), "kind": source["kind"], "covers": None})
            continue
        activity = period_activity(store.load(last["id"]), store.load(first["id"]) if first else None)
        activities.append(activity)
        described.append({"id": source["id"], "name": source_name(source), "kind": source["kind"],
                          "covers": {"start": first["date"] if first else None, "end": last["date"]}})

    first_song: dict = {}
    first_artist: dict = {}
    history_start = None
    if plays:
        stage("Counting your listens…")
        ids = [s["id"] for s in plays]
        enricher = Enricher(store.library_tracks())
        for row in store.first_plays(ids):
            key = song_key(row["name"], row["artist"])
            first_song[key] = min(first_song.get(key, row["first"]), row["first"])
            artist = main_artist_key(row["artist"])
            first_artist[artist] = min(first_artist.get(artist, row["first"]), row["first"])
            history_start = row["first"] if history_start is None else min(history_start, row["first"])
        start_ts = int(start.timestamp()) if start else None
        end_ts = int(end.timestamp()) if end else None
        if start:  # what a player had counted by then isn't new, though no log says when it was played
            for source in plays:
                earlier = _before_the_logs(store, source, None, start)
                for item in earlier[0] if earlier else []:
                    first_song[song_key(item.track.name, item.track.artist)] = 0
                    first_artist[main_artist_key(item.track.artist)] = 0
        for source in plays:
            rows = store.plays([source["id"]], start_ts, end_ts)
            activity, listens, guessed = activity_from_plays(rows, enricher, first_song if start else None, start_ts)
            estimated = estimated or guessed
            listens_by_source.append(listens)
            covers = {"start": datetime.fromtimestamp(rows[0]["played_at"]).isoformat(timespec="seconds"),
                      "end": datetime.fromtimestamp(rows[-1]["played_at"]).isoformat(timespec="seconds")} if rows else None
            before = _before_the_logs(store, source, start, end)
            if before:
                counted, first, last = before
                activity = merge([counted, activity], "separate")
                covers = {"start": first["date"] if first else None,
                          "end": max(last["date"], covers["end"]) if covers else last["date"]}
            activities.append(activity)
            described.append({"id": source["id"], "name": source_name(source), "kind": source["kind"], "covers": covers})

    stage("Crunching numbers…")
    merged = merge(activities, combine) if activities else []
    # The timeline comes from play sources; when they log the same listening, use the fullest one.
    if combine == "separate":
        listens = sorted((l for group in listens_by_source for l in group), key=lambda l: l.at)
    else:
        listens = max(listens_by_source, key=len, default=[])

    end_date = (end - timedelta(seconds=1)) if end else _latest(described)
    report = report_from_activity(merged, start, end_date,
                                  timeline(listens, start, end, first_artist, history_start) if listens else None,
                                  estimated)
    by_id = {s["id"]: s for s in sources}
    report.sources = [{**d, "coverage": coverage(store, by_id[d["id"]], start, end, now)} for d in described]
    return report


def _latest(described: list[dict]) -> datetime:
    ends = [datetime.fromisoformat(d["covers"]["end"]) for d in described if d["covers"]]
    return max(ends) if ends else datetime.now()
