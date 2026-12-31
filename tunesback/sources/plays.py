"""Listens from sources that log every play (scrobblers, streaming exports)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from ..model import clean_text

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Play:
    """One listen."""

    name: str
    artist: str
    album: str
    played_at: int  # when it started, Unix time (UTC)
    ms_played: Optional[int] = None  # how long it was listened to, when known
    skipped: bool = False
    album_artist: Optional[str] = None
    duration_ms: Optional[int] = None  # the track's full length, when known
    art_url: Optional[str] = None
    # What a player that keeps the music itself knows (Rockbox): the file, for its artwork.
    genre: Optional[str] = None
    year: Optional[int] = None
    location: Optional[str] = None
    # The time in the source's own log, when played_at is worked out from it. This names the listen for
    # good, while played_at depends on the time zone this computer was in (a player's clock has none), or
    # on the length of the song's file (Plex notes when half of it was over).
    clock: Optional[int] = None

    @classmethod
    def make(cls, name, artist, album, played_at, **kw) -> Optional["Play"]:
        """A Play with cleaned-up text, or None when there's no title or artist."""
        name, artist = clean_text(name), clean_text(artist)
        if not name or not artist:
            return None
        return cls(name, artist, clean_text(album) or "", int(played_at), **kw)


class SourceError(Exception):
    """A problem with a source that the user should see (wrong user name, no connection...)."""


class Stopped(Exception):
    """The user cancelled a sync; what was fetched so far is kept."""


class SourceRemoved(Exception):
    """The source was removed while it was being synced or read."""


# Each sync asks again for the listens of this long before the newest one stored. Scrobblers
# can send listens late (an iPod's, once it's plugged in; Last.fm takes them up to two weeks
# old), and listens get corrected or deleted on the service: the window catches those.
RECHECK_SECONDS = 14 * 24 * 3600
# A sync won't remove more stored listens than this (the larger of the two), however few the
# service sent back: a glitch answering with empty pages mustn't wipe someone's history.
MAX_REMOVED, MAX_REMOVED_SHARE = 20, 0.05


def sync_history(store, source_id: int, newer, older, progress=lambda text: None,
                 stop=lambda: False) -> int:
    """Bring a play source up to date. Returns how many new listens were stored.

    `newer(after)` yields batches of plays newer than `after`; `older(before)`
    yields batches going back in time from `before` (or from now, when None).
    The first sync fetches the whole history, newest first, and remembers how
    far back it got after every batch, so an interrupted import carries on
    where it stopped. Later syncs fetch what's new, starting two weeks before
    the newest listen stored, then keep going back if the history isn't
    complete yet.

    Once a fetch has finished, the listens stored for the time it covered are
    made to match what the service sent: a listen renamed there is replaced
    here, and (in the two weeks re-checked) one deleted there goes. A source
    that sends its whole history each time (Plex) has renames followed in all
    of it. Only the local copy changes: nothing is ever sent to the service.
    """
    from ..library import play_key  # the store's module imports this one

    state = dict((store.source(source_id) or {}).get("options", {}).get("sync", {}))
    new = 0

    def save() -> None:
        store.set_options(source_id, sync=state)

    if state.get("newest") is not None:
        progress("Checking for new listens…")
        newest = state["newest"]
        after = newest - RECHECK_SECONDS
        until = max(int(time.time()), newest)
        seen, logged = set(), set()  # what the service sent: (played_at, song), and the times in its own log
        for batch in newer(after):
            if stop():
                raise Stopped
            new += store.add_plays(source_id, batch)
            seen.update((p.played_at, play_key(p)) for p in batch)
            logged.update(p.clock for p in batch if p.clock is not None)
            newest = max(newest, max(p.played_at for p in batch))
            progress(f"{new:,} new listens…")
        new -= _match_service(store, source_id, seen, logged, after + 1, until, remove_gone=True)
        if any(at <= after for at, _ in seen):
            new -= _match_service(store, source_id, seen, logged, -2**62, after, remove_gone=False)
        # Only now: a catch-up that stopped half way must start over next time.
        state["newest"] = newest
        save()

    if not state.get("complete") or state.get("newest") is None:
        if state.get("newest") is None and state.get("complete"):
            # The account had no listens when it was last synced: this is the real first import,
            # and until it finishes the history isn't complete (a stop would otherwise lose
            # everything older than where it stopped).
            state["complete"] = False
            save()
        before = state.get("oldest")
        until = before if before is not None else max(int(time.time()), state.get("newest") or 0)
        seen, logged = set(), set()
        for batch in older(before):
            if stop():
                raise Stopped
            new += store.add_plays(source_id, batch)
            seen.update((p.played_at, play_key(p)) for p in batch)
            logged.update(p.clock for p in batch if p.clock is not None)
            low, high = min(p.played_at for p in batch), max(p.played_at for p in batch)
            state["oldest"] = low if state.get("oldest") is None else min(state["oldest"], low)
            state["newest"] = high if state.get("newest") is None else max(state["newest"], high)
            save()
            progress(f"{new:,} listens so far, back to {_month(state['oldest'])}…")
        # An import that was stopped fetches the listen it stopped at again: if that was renamed
        # meanwhile, the old copy goes. (Deletions are only followed in the re-checked weeks.)
        new -= _match_service(store, source_id, seen, logged, -2**62, until, remove_gone=False)
        state["complete"] = True
        save()
    return max(new, 0)  # cleaning up a duplicate stored by an older version isn't a negative listen


def match_log(store, source_id: int, plays: list[Play]) -> int:
    """After storing a log that's read whole each time: replace the listens that are in it under another
    name now, or at another time (this computer's time zone changed). Ones it no longer has are kept.
    Returns how many were replaced."""
    from ..library import play_key
    seen = {(p.played_at, play_key(p)) for p in plays}
    logged = {p.clock for p in plays if p.clock is not None}
    return _match_service(store, source_id, seen, logged, -2**62, 2**62, remove_gone=False)


def _match_service(store, source_id: int, seen: set[tuple[int, str]], logged: set[int], start: int, end: int,
                   remove_gone: bool) -> int:
    """After a fetch that covered start..end (inclusive) completely: remove the stored listens
    in that time the service didn't send. Returns how many were replaced by a listen sent for
    the same second, or with the same time in the service's log (a rename or a new length, so not
    a new listen)."""
    stored = store.existing_plays(source_id, start, end)
    stale = stored.keys() - seen
    if not stale:
        return 0
    seconds = {at for at, _ in seen}
    replaced = {s for s in stale if s[0] in seconds or stored[s] in logged}
    gone = stale - replaced
    remove = set(replaced)
    if gone and remove_gone:
        if len(gone) > max(MAX_REMOVED, len(stored) * MAX_REMOVED_SHARE):
            log.warning("Source %s: the service no longer has %d of %d listens from %s to %s; keeping them",
                        source_id, len(gone), len(stored), start, end)
        else:
            log.info("Source %s: %d listens deleted on the service", source_id, len(gone))
            remove |= gone
    if replaced:
        log.info("Source %s: %d listens renamed on the service", source_id, len(replaced))
    if remove:
        store.remove_plays(source_id, remove)
    return len(replaced)


def _month(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%B %Y")
