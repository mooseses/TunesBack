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


# How far off the date on a player's files can be: some systems read its clock in another time zone.
_FILE_DATE_MARGIN = timedelta(hours=14)


def _before_the_logs(store: LibraryStore, source: dict, start: Optional[datetime],
                     end: Optional[datetime]) -> Optional[tuple[list[TrackActivity], Optional[dict], dict]]:
    """What a player's database counted in the period before its logs began: (activity, start reading
    or None, end reading), or None when its readings don't say.

    The database goes on counting once logging is on, so the logged listens a reading already
    includes are taken off its counts.
    """
    if start is not None and start.timestamp() >= source["first_play"]:
        return None
    began = datetime.fromtimestamp(source["first_play"], timezone.utc).replace(tzinfo=None)  # as readings are dated
    first, last = _pick_readings(_readings_for(store, source["id"]), start, began if end is None else min(end, began))
    if last is None:
        return None
    if first is not None:
        # Nothing says when, between the two readings, something was played: that time has to be mostly
        # in the period. (The logs have the period's listens; these counts only add to them.)
        since, until = datetime.fromisoformat(first["date"]), datetime.fromisoformat(last["date"])
        shared = min(until, began, end or began) - max(since, start)
        if shared < (until - since) / 2:
            return None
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


def build_recap(store: LibraryStore, sources: Sequence[dict], start: Optional[datetime], end: Optional[datetime],
                combine: str = "same", stage=lambda text: None) -> Report:
    """A report for [start, end) from the given sources. `start` None means all time.

    A player with both logs and play counts is recapped from its logs, plus what its database
    counted before they began.
    """
    counter = [s for s in sources if is_counter(s)]
    plays = [s for s in sources if not is_counter(s)]
    activities, described = [], []
    listens_by_source = []
    estimated = False

    for source in counter:
        stage(f"Reading {source_name(source)}…")
        first, last = _pick_readings(_readings_for(store, source["id"]), start, end)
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
        players = {s["id"] for s in plays if s["mode"] in BOTH_MODES and s["play_count"] and s["reading_count"]}
        if start:  # what a player had counted by then isn't new, though no log says when it was played
            for source in plays:
                earlier = _before_the_logs(store, source, None, start) if source["id"] in players else None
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
            before = _before_the_logs(store, source, start, end) if source["id"] in players else None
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
    report.sources = described
    return report


def _latest(described: list[dict]) -> datetime:
    ends = [datetime.fromisoformat(d["covers"]["end"]) for d in described if d["covers"]]
    return max(ends) if ends else datetime.now()
