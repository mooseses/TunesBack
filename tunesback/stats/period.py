"""Turn snapshots (cumulative counters) into listening activity for a period."""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from ..model import Snapshot, Track, artist_key, title_key

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TrackActivity:
    """What happened to one track during the period."""

    track: Track
    plays: int
    skips: int
    is_new: bool  # not in the library at the start of the period
    listened_ms: Optional[int] = None  # measured listening time, when the source logs it

    @property
    def ms(self) -> int:
        if self.listened_ms is not None:
            return self.listened_ms
        return self.plays * self.track.duration_ms


class _StartIndex:
    """Looks up a track's state at the start of the period.

    Persistent IDs are authoritative. When a library is rebuilt they change, so
    fall back to name/artist/album, but only when that key is unambiguous.
    """

    def __init__(self, snapshot: Snapshot):
        self.by_id: dict[str, Track] = {}
        by_key: dict[tuple, list[Track]] = defaultdict(list)
        for t in snapshot.tracks:
            if t.persistent_id:
                self.by_id[t.persistent_id] = t
            by_key[t.match_key].append(t)
        self.by_key = {k: v[0] for k, v in by_key.items() if len(v) == 1}
        self._tracks = snapshot.tracks
        self._loose: Optional[list[dict]] = None

    def find(self, track: Track) -> Optional[Track]:
        if track.persistent_id and track.persistent_id in self.by_id:
            return self.by_id[track.persistent_id]
        return self.by_key.get(track.match_key)

    def find_loose(self, track: Track, claimed: set[str]) -> Optional[Track]:
        """For a track that was in the library before the period but wasn't found: match it
        ignoring remaster tags, featured artists and the like (title_key, artist_key), first with
        the album, then without, when that's unambiguous. Start tracks whose persistent ID is
        still in the library (`claimed`) are someone else's."""
        if self._loose is None:
            self._loose = [defaultdict(list), defaultdict(list)]
            for t in self._tracks:
                if t.persistent_id in claimed:
                    continue
                for index, key in zip(self._loose, _loose_keys(t)):
                    index[key].append(t)
        for index, key in zip(self._loose, _loose_keys(track)):
            found = index.get(key, [])
            if len(found) == 1:
                return found[0]
            if found:
                return None  # ambiguous: guessing could take another track's plays
        return None


def _loose_keys(t: Track) -> tuple[tuple, tuple]:
    song = (title_key(t.name), artist_key(t.album_artist or t.artist))
    return (*song, title_key(t.album)), song


def period_activity(end: Snapshot, start: Optional[Snapshot] = None) -> list[TrackActivity]:
    """Plays and skips per track between two snapshots.

    Without a start snapshot the period is "all time up to `end`". Counters that
    went down (a reset or re-import) count as zero rather than negative.

    A track the library says was added before the start, but that can't be found
    at the start (a rebuilt library whose tracks were also retagged), counts as
    nothing in the period: its plays then aren't known, and counting its whole
    history would flood the period with old listening.
    """
    index = _StartIndex(start) if start else None
    claimed = {t.persistent_id for t in end.tracks if t.persistent_id}
    activity = []
    unmatched = 0
    for track in end.tracks:
        before = index.find(track) if index else None
        if start is not None and before is None and track.date_added is not None and track.date_added <= start.date:
            before = index.find_loose(track, claimed)
            if before is None:
                unmatched += track.play_count > 0
                continue
        plays = track.play_count - (before.play_count if before else 0)
        skips = track.skip_count - (before.skip_count if before else 0)
        plays, skips = max(plays, 0), max(skips, 0)
        if not plays and not skips:
            continue

        is_new = False
        if start is not None and before is None and plays:
            # Not found at the start, and not added before it (that's handled above).
            is_new = True
        activity.append(TrackActivity(track=track, plays=plays, skips=skips, is_new=is_new))
    if unmatched:
        log.info("%d tracks added before %s couldn't be found in that reading; left out of the period",
                 unmatched, start.date if start else None)
    return activity
