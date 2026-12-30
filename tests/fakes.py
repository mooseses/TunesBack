"""Fake Last.fm and ListenBrainz servers, and made-up listening to feed them and Spotify.

Used by the unit tests (tests/test_sources.py), by `python -m tests.fake_app` (TunesBack against
these fakes, for trying the online sources without an account) and by the end-to-end test.

The fakes answer like the real APIs do for the calls TunesBack makes: user.getInfo and
user.getRecentTracks (paged, newest first, with the "now playing" entry) on Last.fm, listen-count
and listens (min_ts / max_ts) on ListenBrainz. Last.fm's special users: "nobody" doesn't exist,
"private" hides their listening. Every other name is a user with the given listens.
"""
from __future__ import annotations

import hashlib
import io
import json
import plistlib
import random
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional, Union
from urllib.parse import parse_qs, urlsplit

TEST_LIBRARY = Path(__file__).parent / "fixtures" / "Test Library.xml"
LASTFM_KEY = "KEY"  # the only API key the fake Last.fm accepts


class FakeService:
    """A tiny HTTP server answering from handler(path, query) -> (status, body): a dict or list is
    sent as JSON, bytes as a PNG, a str as an HTML page.

    `faults` are checked before the handler: each is a function (path, query) -> (status, body),
    or None to let the request through. `fail()` adds the common ones.

    `posts` are the paths that take a POST (signing in to Plex starts with one). The handler finds
    X-Plex-… headers in its query too: Plex takes them either way.
    """

    def __init__(self, handler: Callable[[str, dict], tuple], posts: tuple[str, ...] = ()):
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                url = urlsplit(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                service.requests.append((url.path, query))
                query = {**query, **{k: v for k, v in self.headers.items() if k.startswith("X-Plex-")}}
                answer = next((a for a in (f(url.path, query) for f in list(service.faults)) if a), None)
                status, body = answer or handler(url.path, query)
                if isinstance(body, bytes):
                    data, kind = body, "image/png"
                elif isinstance(body, str):
                    data, kind = body.encode(), "text/html"
                else:
                    data, kind = json.dumps(body).encode(), "application/json"
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def refuse(self):
                # TunesBack only reads from services. Any attempt to write is noted, for the
                # tests to fail on, and refused.
                length = int(self.headers.get("Content-Length") or 0)
                service.writes.append((self.command, self.path, self.rfile.read(length) if length else b""))
                self.send_response(405)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                self.do_GET() if urlsplit(self.path).path in posts else self.refuse()

            do_PUT = do_PATCH = do_DELETE = refuse

        self.requests: list = []
        self.writes: list = []  # (method, path, body) of every request that wasn't a GET
        self.faults: list[Callable[[str, dict], Optional[tuple]]] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"

    def fail(self, status: int, body=None, times: int = 1,
             when: Callable[[str, dict], bool] = lambda path, query: True) -> None:
        """Answer the next `times` matching requests with this status and body (a JSON error,
        say) instead of the real answer."""
        left = [times]

        def fault(path: str, query: dict) -> Optional[tuple]:
            if left[0] > 0 and when(path, query):
                left[0] -= 1
                return status, body if body is not None else {"error": "fault"}
            return None
        self.faults.append(fault)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


# ---------- listening ----------

@dataclass(frozen=True)
class Listen:
    ts: int  # when it started, Unix seconds
    name: str
    artist: str
    album: str
    duration_ms: int


def library_songs(path: Path = TEST_LIBRARY) -> list[dict]:
    """The music in an iTunes library export."""
    from tunesback.sources.itunes_xml import _is_music  # the same songs TunesBack counts

    with path.open("rb") as f:
        tracks = plistlib.load(f)["Tracks"].values()
    return [t for t in tracks if "Name" in t and _is_music(t)]


def listening(count: int, start: datetime, end: datetime, seed: int = 7, songs: Optional[list[dict]] = None) -> list[Listen]:
    """`count` listens between start and end, one at a time: songs played more in iTunes come up
    more, evenings are busiest. The same arguments always give the same listens."""
    songs = songs if songs is not None else library_songs()
    rng = random.Random(seed)
    weights = [max(1, s.get("Play Count", 0)) ** 1.15 for s in songs]
    hours = [1, 1, 0, 0, 0, 0, 1, 3, 5, 4, 3, 3, 4, 3, 3, 4, 5, 6, 8, 9, 10, 9, 6, 3]
    days = (end - start).days
    times: set[int] = set()
    listens = []
    while len(listens) < count:
        song = rng.choices(songs, weights)[0]
        day = start + timedelta(days=rng.randrange(days))
        at = day + timedelta(hours=rng.choices(range(24), hours)[0], minutes=rng.randrange(60), seconds=rng.randrange(60))
        ts = int(at.timestamp())
        if ts in times:
            continue
        times.add(ts)
        listens.append(Listen(ts, song["Name"], song.get("Artist") or song.get("Album Artist") or "",
                              song.get("Album") or "", int(song.get("Total Time") or 210_000)))
    return sorted(listens, key=lambda l: l.ts)


def write_spotify_export(listens: list[Listen], folder: Path) -> Path:
    """`listens` as Spotify's Extended streaming history download (unzipped): one file a year."""
    folder.mkdir(parents=True, exist_ok=True)
    years: dict[int, list] = {}
    for l in listens:
        ended = datetime.fromtimestamp(l.ts + l.duration_ms // 1000, timezone.utc)
        years.setdefault(ended.year, []).append({
            "ts": ended.strftime("%Y-%m-%dT%H:%M:%SZ"), "platform": "fake", "ms_played": l.duration_ms,
            "master_metadata_track_name": l.name, "master_metadata_album_artist_name": l.artist,
            "master_metadata_album_album_name": l.album, "spotify_track_uri": f"spotify:track:{l.ts}",
            "reason_end": "trackdone", "skipped": False})
    for year, entries in years.items():
        (folder / f"Streaming_History_Audio_{year}.json").write_text(json.dumps(entries))
    return folder


def cover(seed: str) -> bytes:
    """A plain square in a colour of its own, standing in for an album's cover."""
    from PIL import Image

    digest = hashlib.sha1(seed.encode()).digest()
    buf = io.BytesIO()
    Image.new("RGB", (300, 300), tuple(64 + b % 160 for b in digest[:3])).save(buf, "PNG")
    return buf.getvalue()


def edit(listens: list, ts: int, **changes) -> Listen:
    """Change the listen at `ts` in place, as when its title is corrected on the service."""
    i = next(i for i, l in enumerate(listens) if l.ts == ts)
    listens[i] = replace(listens[i], **changes)
    return listens[i]


def delete(listens: list, ts: int) -> None:
    """Remove the listen at `ts`, as when it's deleted on the service."""
    listens[:] = [l for l in listens if (l.ts if isinstance(l, Listen) else l) != ts]


def _time(listen: Union[int, Listen]) -> int:
    return listen.ts if isinstance(listen, Listen) else listen


def _in_order(listens: list[Union[int, Listen]]) -> list[Union[int, Listen]]:
    """Oldest first. Several can have the same time (tests/real/test_listenbrainz.py)."""
    return sorted(listens, key=_time)


# ---------- Last.fm ----------

def _synthetic_scrobble(i: int, ts: int) -> dict:
    return {"name": f"Song {i % 7}", "artist": {"name": f"Artist {i % 3}", "#text": ""},
            "album": {"#text": "Album"}, "date": {"uts": str(ts)},
            "image": [{"size": "small", "#text": "http://x/small.jpg"}, {"size": "extralarge", "#text": f"http://x/{i}.jpg"}]}


def art_path(listen: Listen) -> str:
    """Where the fake Last.fm serves the cover of this listen's album."""
    return f"/art/{hashlib.sha1(f'{listen.artist}|{listen.album}'.encode()).hexdigest()[:12]}.png"


def fake_lastfm(scrobbles: list[Union[int, Listen]], fail_once: bool = False,
                art: Optional[dict] = None) -> FakeService:
    """Last.fm with these scrobbles: timestamps (made-up songs) or Listens (real ones, with covers
    served by the fake). `art` maps a cover's path (/art/<id>.png) to another answer for it:
    (status, body)."""
    state = {"failed": False}
    art = art if art is not None else {}

    def track(s: Union[int, Listen]) -> dict:
        if not isinstance(s, Listen):
            return _synthetic_scrobble(s, s)
        url = service.url + art_path(s)[1:]
        return {"name": s.name, "artist": {"name": s.artist, "#text": ""}, "album": {"#text": s.album},
                "date": {"uts": str(s.ts)}, "image": [{"size": "small", "#text": url}, {"size": "extralarge", "#text": url}]}

    def handler(path: str, q: dict) -> tuple:
        if path.startswith("/art/"):
            return art.get(path) or (200, cover(path))
        if q.get("api_key") != LASTFM_KEY:
            return 403, {"error": 10, "message": "Invalid API key"}
        if q["user"] == "nobody":
            return 404, {"error": 6, "message": "User not found"}
        if q["user"] == "private" and q["method"] == "user.getRecentTracks":
            return 403, {"error": 17, "message": "Login: User requires to be logged in"}
        if fail_once and not state["failed"]:
            state["failed"] = True
            return 500, {"error": 29, "message": "Rate limit exceeded"}
        in_order = _in_order(scrobbles)  # read afresh: tests add scrobbles as they go
        if q["method"] == "user.getInfo":
            return 200, {"user": {"name": q["user"], "playcount": str(len(in_order)), "registered": {"unixtime": "1000"}}}
        low, high = int(q.get("from", 0)), int(q.get("to", 2**40))
        chosen = [s for s in reversed(in_order) if low <= _time(s) <= high]
        limit, page = int(q.get("limit", 50)), int(q.get("page", 1))
        tracks = [track(s) for s in chosen[(page - 1) * limit: page * limit]]
        if page == 1 and q.get("from") is None:
            tracks.insert(0, {**_synthetic_scrobble(0, 0), "@attr": {"nowplaying": "true"}, "date": None})
        pages = max(1, -(-len(chosen) // limit)) if chosen else 0
        return 200, {"recenttracks": {"track": tracks, "@attr": {"page": str(page), "totalPages": str(pages), "total": str(len(chosen))}}}

    service = FakeService(handler)
    return service


# ---------- ListenBrainz ----------

def fake_listenbrainz(listens: list[Union[int, Listen]], user: str = "rob") -> FakeService:
    """ListenBrainz with one user, `user`, who has these listens: timestamps (made-up songs, with
    Cover Art Archive ids) or Listens (real ones, without)."""

    def listen(l: Union[int, Listen]) -> dict:
        if isinstance(l, Listen):
            return {"listened_at": l.ts, "recording_msid": str(l.ts), "track_metadata": {
                "artist_name": l.artist, "track_name": l.name, "release_name": l.album,
                "additional_info": {"duration_ms": l.duration_ms}}}
        return {"listened_at": l, "recording_msid": str(l), "track_metadata": {
            "artist_name": "Artist", "track_name": f"Song {l % 5}", "release_name": "Album",
            "additional_info": {"duration_ms": 200000},
            "mbid_mapping": {"caa_release_mbid": "rel", "caa_id": 42}}}

    def handler(path: str, q: dict) -> tuple:
        name = path.split("/")[2]
        if name != user:
            return 404, {"code": 404, "error": "Cannot find user: " + name}
        in_order = _in_order(listens)
        if path.endswith("listen-count"):
            return 200, {"payload": {"count": len(in_order)}}
        count = int(q.get("count", 25))
        if "min_ts" in q:
            chosen = [l for l in in_order if _time(l) > int(q["min_ts"])][:count]
            chosen.reverse()
        else:
            chosen = [l for l in reversed(in_order) if _time(l) < int(q.get("max_ts", 2**40))][:count]
        return 200, {"payload": {"count": len(chosen), "listens": [listen(l) for l in chosen], "user_id": name}}

    return FakeService(handler)
