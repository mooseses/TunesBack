"""A fake Plex: plex.tv, where people sign in, and someone's own Plex Media Server.

It answers TunesBack's requests the way the real ones do (Plex Media Server 1.43.6; tests/real
runs the same reading against the real thing): the history has the listens at the moment half the
song was over, with the names the song had then; the library has the songs as they are now, and how
often each was played, also when that was never in the history ("Mark as played").
"""
from __future__ import annotations

from typing import Optional

from .fakes import FakeService, Listen, cover

SERVER_ID, SERVER_TOKEN, ACCOUNT_TOKEN = "f4ke5erver", "server-secret", "account-secret"
Song = tuple[str, str, str]  # title, artist, album


class FakePlex:
    """`listens` is what its owner played; tests change it, and the rest, as they go."""

    def __init__(self, listens: list[Listen], name: str = "Attic"):
        self.listens = listens
        self.name = name
        self.others: list[Listen] = []  # what someone else played on the same server
        self.videos: list[int] = []  # when something that isn't music was played
        self.counted: dict[Song, int] = {}  # plays the server only counted, by song
        self.deleted: set[Song] = set()  # songs no longer in the library
        self.library_since = 0  # when its music library was made; listens from before don't say which song it was
        self.renamed: dict[Song, str] = {}  # songs whose title was changed in the library
        self.compilations: set[str] = set()  # albums by "Various Artists"
        self.genres: dict[str, str] = {}  # by album
        self.durations: dict[Song, int] = {}  # files replaced by ones of another length
        self.approved = True  # whether the person has said yes on Plex's sign-in page
        self.approves_after = 0  # ...or how many times TunesBack asks until they have
        self.expired = False  # whether the sign-in code ran out
        self.devices: Optional[list[dict]] = None  # the account's devices, instead of just this server
        self._ids: dict = {}
        self.server = FakeService(self._server)
        self.tv = FakeService(self._plex_tv, posts=("/api/v2/pins",))

    def close(self) -> None:
        self.server.close()
        self.tv.close()

    # --- plex.tv ---

    def device(self, **changes) -> dict:
        port = int(self.server.url.rstrip("/").rsplit(":", 1)[1])
        return {"name": self.name, "product": "Plex Media Server", "provides": "server", "owned": True, "presence": True,
                "clientIdentifier": SERVER_ID, "accessToken": SERVER_TOKEN, "httpsRequired": False, "relay": False,
                "connections": [{"protocol": "http", "address": "127.0.0.1", "port": port,
                                 "uri": f"http://127.0.0.1:{port}", "local": True, "relay": False, "IPv6": False}],
                **changes}

    def _plex_tv(self, path: str, q: dict) -> tuple:
        if path == "/auth":  # for the browser, on app.plex.tv
            return 200, "<title>Plex</title><h1>A pretend Plex sign-in page</h1><p>TunesBack will be let in shortly."
        if not q.get("X-Plex-Client-Identifier"):
            return 400, {"errors": [{"code": 1000, "message": "X-Plex-Client-Identifier is missing", "status": 400}]}
        if path == "/api/v2/pins":
            return 201, {"id": 77, "code": "longcode", "product": q.get("X-Plex-Product"), "expiresIn": 1800, "authToken": None}
        if path == "/api/v2/pins/77":
            if self.expired:
                return 404, {"errors": [{"code": 1020, "message": "Code not found or expired", "status": 404}]}
            self.approves_after -= 1
            approved = self.approved and self.approves_after < 0
            return 200, {"id": 77, "code": "longcode", "authToken": ACCOUNT_TOKEN if approved else None}
        if path == "/api/v2/resources":
            if q.get("X-Plex-Token") != ACCOUNT_TOKEN:
                return 401, {"errors": [{"code": 1001, "message": "User could not be authenticated", "status": 401}]}
            return 200, self.devices if self.devices is not None else [self.device()]
        return 404, "<h1>404 Not Found</h1>"

    # --- the server ---

    def _id(self, *of) -> int:
        return self._ids.setdefault(of, len(self._ids) + 1)

    def _album_artist(self, song: Song) -> str:
        return "Various Artists" if song[2] in self.compilations else song[1]

    def _duration(self, song: Song) -> int:
        return self.durations.get(song) or next(l.duration_ms for l in [*self.listens, *self.others] if _song(l) == song)

    def _entry(self, listen: Listen, account: int) -> dict:
        song = _song(listen)
        entry = {"historyKey": f"/status/sessions/history/{listen.ts}", "librarySectionID": "2", "title": listen.name,
                 "parentTitle": listen.album, "grandparentTitle": self._album_artist(song), "type": "track",
                 "viewedAt": listen.ts + listen.duration_ms // 2000, "accountID": account, "deviceID": 1}
        if song not in self.deleted and entry["viewedAt"] >= self.library_since:
            entry["ratingKey"] = str(self._id("song", song))
        return entry

    def _track(self, song: Song) -> dict:
        album = self._id("album", song[2])
        track = {"ratingKey": str(self._id("song", song)), "parentRatingKey": str(album), "type": "track",
                 "title": self.renamed.get(song, song[0]), "parentTitle": song[2], "grandparentTitle": self._album_artist(song),
                 "viewCount": self.plays(song), "duration": self._duration(song), "parentYear": 1997,
                 "parentThumb": f"/library/metadata/{album}/thumb/1700000000"}
        if song[2] in self.compilations:
            track["originalTitle"] = song[1]
        return track

    def plays(self, song: Song) -> int:
        return sum(_song(l) == song for l in self.listens) + self.counted.get(song, 0)

    def _songs(self) -> list[Song]:
        return [s for s in dict.fromkeys(map(_song, [*self.listens, *self.others])) if s not in self.deleted]

    def _server(self, path: str, q: dict) -> tuple:
        if path == "/identity":  # the only thing it tells anyone
            return 200, {"MediaContainer": {"size": 0, "claimed": True, "machineIdentifier": SERVER_ID, "version": "1.43.6"}}
        if q.get("X-Plex-Token") != SERVER_TOKEN:
            return 401, "<h1>401 Unauthorized</h1>"
        if path.startswith("/:/"):  # these change what's played, and Plex takes them as a GET
            self.server.writes.append(("GET", path, b""))
            return 200, ""
        if path == "/status/sessions/history/all":
            entries = [*(self._entry(l, 1) for l in self.listens), *(self._entry(l, 5) for l in self.others),
                       *({"historyKey": f"/status/sessions/history/{at}", "librarySectionID": "1", "title": "A film",
                          "type": "movie", "viewedAt": at, "accountID": 1} for at in self.videos)]
            if "accountID" in q:
                entries = [e for e in entries if e["accountID"] == int(q["accountID"])]
            entries.sort(key=lambda e: e["viewedAt"], reverse=q.get("sort") == "viewedAt:desc")
            return _page(entries, q)
        if path == "/library/sections":
            return 200, {"MediaContainer": {"size": 2, "Directory": [
                {"key": "1", "type": "movie", "title": "Films"}, {"key": "2", "type": "artist", "title": "Music"}]}}
        if path == "/library/sections/2/all":
            songs = [s for s in self._songs() if self.plays(s) or q.get("viewCount>") != "1"]  # viewCount>=1
            if q.get("type") == "10":
                return _page([self._track(s) for s in songs], q)
            if q.get("type") == "9":
                return _page([{"ratingKey": str(self._id("album", album)), "type": "album", "title": album,
                               **({"Genre": [{"tag": self.genres[album]}]} if album in self.genres else {})}
                              for album in dict.fromkeys(s[2] for s in songs)], q)
        if path.startswith("/library/metadata/") and "/thumb/" not in path:
            wanted = path.rsplit("/", 1)[1].split(",")
            found = [t for t in map(self._track, self._songs()) if t["ratingKey"] in wanted]
            return _page(found, q) if found else (404, "<h1>404 Not Found</h1>")
        if path == "/photo/:/transcode":
            return 200, cover(q["url"])
        return 404, "<h1>404 Not Found</h1>"


def _song(listen: Listen) -> Song:
    return listen.name, listen.artist, listen.album


def _page(items: list, q: dict) -> tuple:
    start, size = int(q.get("X-Plex-Container-Start", 0)), int(q.get("X-Plex-Container-Size", len(items)))
    page = items[start:start + size]
    container = {"size": len(page), "totalSize": len(items), "offset": start}
    if page:  # an empty page has no list at all
        container["Metadata"] = page
    return 200, {"MediaContainer": container}
