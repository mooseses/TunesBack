"""Plex: the music its owner played on their own Plex Media Server, from the server's history.

Signing in happens on Plex's own page, in the browser: TunesBack asks plex.tv for a code, opens the
page, and gets a token for the account once the person has said yes there. plex.tv then says which
servers they own and where those are. Everything else is between this computer and the server.

The history has an entry for every play, with the names the song had then, made at the moment half
of the song was over. What the song is called now, its length, genre and cover come from the
library. An entry says which song in the library it was, until that song is removed; adding it
again (or the whole library, when it's made anew) doesn't bring that back, so then the song is found
by its names. The library also counts plays that never got into the history ("Mark as played", counts
from an older server): they have no date, so they can't be in a recap, and `undated` says how many.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import platform
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, Optional

from .. import __version__
from ..model import normalize_key
from .http import SIMULATE, USER_AGENT, Client, ssl_context
from .plays import Play, SourceError

log = logging.getLogger(__name__)

PLEX_TV = "https://plex.tv/"
SIGN_IN_PAGE = "https://app.plex.tv/auth#?"
PAGE_SIZE = 1000
OWNER = 1  # the number every server gives the person it belongs to
TRACK, ALBUM = 10, 9  # Plex's numbers for them
PROBE_SECONDS = 4
COVER_SIZE = 600
# Networks inside a home. Only there is a server spoken to without encryption, if it has to be:
# "local" in plex.tv's list is what the server calls itself, and a rented one says it too.
_HOME = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")]


class SignedOut(SourceError):
    def __init__(self):
        super().__init__("Plex no longer accepts TunesBack's sign-in. Connect Plex again to sign in again.")


def _about(client: str, token: Optional[str] = None) -> dict[str, str]:
    """What Plex asks every app to say about itself. `client` names this copy of TunesBack; Plex
    lists it under Authorized Devices. The token goes here, never into an address."""
    headers = {"X-Plex-Product": "TunesBack", "X-Plex-Version": __version__, "X-Plex-Client-Identifier": client,
               "X-Plex-Platform": platform.system(), "X-Plex-Device-Name": "TunesBack", "Accept-Encoding": "gzip"}
    return {**headers, "X-Plex-Token": token} if token else headers


# ---------- plex.tv ----------

@dataclass(frozen=True)
class Server:
    id: str
    name: str
    token: str
    addresses: list[str]  # nearest first
    online: bool

    @classmethod
    def from_plex(cls, device: dict) -> "Server":
        connections = device.get("connections") or []
        near = lambda c: 2 if c.get("relay") else 0 if c.get("local") else 1
        addresses = []
        for c in sorted(connections, key=near):
            plain = f"http://{c.get('address')}:{c.get('port')}"
            uri = c.get("uri") or ""
            if uri.startswith("https://"):
                addresses.append(uri)
            # Some routers refuse names that point into the home, and Plex's encrypted addresses are such names.
            if c.get("local") and not device.get("httpsRequired") and _in_a_home(c.get("address")):
                addresses.append(plain)
        return cls(device["clientIdentifier"], device.get("name") or "Plex", device.get("accessToken") or "",
                   list(dict.fromkeys(addresses)), bool(device.get("presence")))


def _in_a_home(address: Optional[str]) -> bool:
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return False
    return ip.version == 4 and any(ip in network for network in _HOME)


class Account:
    """The person's account on plex.tv."""

    def __init__(self, client: str, token: Optional[str] = None):
        self.client_id = client
        self.client = Client(PLEX_TV, "plex.tv", headers=_about(client, token))

    def new_code(self) -> tuple[int, str]:
        """Start signing in: the code's number, and the page where the person approves it."""
        code = _create_sign_in_code(_about(self.client_id))
        page = SIGN_IN_PAGE + urllib.parse.urlencode({
            "clientID": self.client_id, "code": code["code"], "context[device][product]": "TunesBack"})
        return int(code["id"]), page

    def token(self, code: int) -> Optional[str]:
        """The account's token, once the person has approved the code."""
        status, body = self.client.get(f"api/v2/pins/{int(code)}")
        if status == 404:
            raise SourceError("Signing in took too long, and Plex's code ran out. Try again.")
        if status != 200 or not isinstance(body, dict):
            raise SourceError(f"plex.tv said: something went wrong (error {status}).")
        return body.get("authToken") or None

    def servers(self) -> list[Server]:
        """The servers this person owns. (A server only shows its owner the history.)"""
        status, body = self.client.get("api/v2/resources", {"includeHttps": 1, "includeRelay": 1})
        if status == 401:
            raise SignedOut
        if status != 200 or not isinstance(body, list):
            raise SourceError(f"plex.tv said: something went wrong (error {status}).")
        return [Server.from_plex(d) for d in body
                if d.get("owned") and "server" in (d.get("provides") or "").split(",") and d.get("clientIdentifier")]


def _create_sign_in_code(headers: dict) -> dict:
    """The one request TunesBack ever sends that isn't a plain read (tests/test_read_only.py): it
    makes plex.tv hand out a code to sign in with, and changes nothing of anyone's."""
    try:
        if SIMULATE["offline"]:
            raise OSError("offline")
        request = urllib.request.Request(PLEX_TV + "api/v2/pins?strong=true", data=b"", method="POST",
                                         headers={**headers, "User-Agent": USER_AGENT, "Accept": "application/json",
                                                  "Accept-Encoding": "identity"})
        context = ssl_context() if PLEX_TV.startswith("https") else None
        with urllib.request.urlopen(request, timeout=20, context=context) as response:
            code = json.loads(response.read())
        return {"id": code["id"], "code": code["code"]}
    except urllib.error.HTTPError as e:
        raise SourceError(f"plex.tv isn't answering properly right now (error {e.code}). Try again later.") from e
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.info("plex.tv: %s", e)
        raise SourceError("Couldn't reach plex.tv. Check your internet connection and try again.") from e


# ---------- the server ----------

def connect(server: Server, client: str, token: str) -> dict:
    """What a Plex source keeps to read this server from now on (in its options)."""
    address = _first_to_answer(server.addresses, server.id)
    if address is None:
        raise SourceError(f"You're signed in, but TunesBack couldn't reach “{server.name}”. Is the server on, "
                          "and can this computer connect to it?")
    return {"id": server.id, "name": server.name, "client": client, "account_token": token, "token": server.token,
            "addresses": server.addresses, "address": address}


def _first_to_answer(addresses: Iterable[str], server_id: str) -> Optional[str]:
    """The nearest of these addresses where the server is. All are asked at once, and none is given
    the token before it has said it's the right server."""
    addresses = list(dict.fromkeys(addresses))
    if not addresses:
        return None

    def is_there(address: str) -> bool:
        client = Client(address + "/", "Plex", min_interval=0, timeout=PROBE_SECONDS, retries=0)
        try:
            _, body = client.get("identity")
        except SourceError:
            return False
        return isinstance(body, dict) and (body.get("MediaContainer") or {}).get("machineIdentifier") == server_id

    pool = ThreadPoolExecutor(len(addresses), thread_name_prefix="plex")
    try:
        answers = [pool.submit(is_there, address) for address in addresses]
        return next((a for a, answer in zip(addresses, answers) if answer.result()), None)
    finally:
        pool.shutdown(wait=False)


def cover_request(connection: dict, location: str) -> tuple[str, dict[str, str]]:
    """The address and headers to fetch a cover with, for a location like plex://<server>/library/…
    (Those are what's stored: the server's address changes, and its token stays out of the library.)"""
    image = location[len(f"plex://{connection['id']}"):]
    query = urllib.parse.urlencode({"width": COVER_SIZE, "height": COVER_SIZE, "minSize": 1, "upscale": 0, "url": image})
    headers = _about(connection["client"], connection["token"])
    del headers["Accept-Encoding"]
    return f"{connection['address']}/photo/:/transcode?{query}", headers


Names = tuple[str, str, str]


def _names(item: dict) -> Names:
    """What finds a song again, for an entry in the history or a song in the library. The album is part
    of it: the same title on another album can be a remaster."""
    return tuple(normalize_key(item.get(k)) for k in ("title", "grandparentTitle", "parentTitle"))


def _by_name(songs: dict[str, dict]) -> dict[Names, dict]:
    return {_names(song): song for song in songs.values()}


class Plex:
    """One server's history. `connection` is what connect() returned; `remember` is given it again
    when something in it changed (the server has moved)."""

    def __init__(self, connection: dict, stop: Callable[[], bool] = lambda: False,
                 remember: Callable[[dict], None] = lambda connection: None):
        self.connection = dict(connection)
        self.stop = stop
        self.remember = remember
        self.undated: Optional[int] = None  # known once the history has been read to its end
        self.client = self._client()

    def _client(self) -> Client:
        return Client(self.connection["address"] + "/", "your Plex server", min_interval=0, stop=self.stop,
                      headers=_about(self.connection["client"], self.connection["token"]))

    # The whole history, each time. It's small, and near; and the names in it are the ones the songs had
    # when they were played, so a song renamed since is only noticed by looking at all of it again.

    def newer(self, after: int) -> Iterator[list[Play]]:
        return self._history()

    def older(self, before: Optional[int]) -> Iterator[list[Play]]:
        return self._history()

    def _history(self) -> Iterator[list[Play]]:
        self._find_server()
        songs, genres = self._library(played=True)
        counted: Counter[Names] = Counter()
        for song in songs.values():
            counted[_names(song)] += song.get("viewCount") or 0
        by_name = _by_name(songs)
        complete = False  # whether songs that were never played are in there too
        for page in self._pages("status/sessions/history/all", {"sort": "viewedAt:desc", "accountID": OWNER}):
            entries = [e for e in page if e.get("type") == "track" and e.get("viewedAt")]
            keys = dict.fromkeys(e["ratingKey"] for e in entries if e.get("ratingKey"))
            self._look_up([k for k in keys if k not in songs], songs)
            if not complete and any(not e.get("ratingKey") and _names(e) not in by_name for e in entries):
                # Added again as another file, a song has lost its count.
                everything, genres = self._library(played=False)
                by_name = {**_by_name(everything), **by_name}
                complete = True
            plays = []
            for entry in entries:
                song = (songs[entry["ratingKey"]] if entry.get("ratingKey") else by_name.get(_names(entry))) or {}
                counted[_names(song or entry)] -= 1
                plays.append(self._play(entry, song, genres))
            if any(plays):
                yield [p for p in plays if p]
        self.undated = sum(n for n in counted.values() if n > 0)

    def _find_server(self) -> None:
        known = self.connection
        address = _first_to_answer([known["address"]], known["id"]) or _first_to_answer(known["addresses"], known["id"])
        if address is None:
            try:
                account = Account(known["client"], known["account_token"])
                server = next((s for s in account.servers() if s.id == known["id"]), None)
            except SignedOut:
                raise
            except SourceError:
                server = None  # plex.tv is out of reach too
            if server is not None:
                known = {**known, "name": server.name, "token": server.token, "addresses": server.addresses}
                address = _first_to_answer(server.addresses, server.id)
        if address is None:
            raise SourceError(f"Couldn't reach your Plex server “{known['name']}”. Is it on, and is this computer online?")
        if {**known, "address": address} != self.connection:
            self.connection = {**known, "address": address}
            self.remember(self.connection)
            self.client = self._client()

    def _get(self, path: str, params: Optional[dict] = None) -> dict:
        status, body = self.client.get(path, params)
        if status == 401:
            raise SignedOut
        if status == 404:
            return {}
        if status != 200 or not isinstance(body, dict):
            raise SourceError(f"Your Plex server said: something went wrong (error {status}).")
        return body.get("MediaContainer") or {}

    def _pages(self, path: str, params: dict) -> Iterator[list[dict]]:
        start = 0
        while True:
            answer = self._get(path, {**params, "X-Plex-Container-Start": start, "X-Plex-Container-Size": PAGE_SIZE})
            items = answer.get("Metadata") or []
            yield items
            start += len(items)
            if not items or start >= answer.get("totalSize", 0):
                return

    def _library(self, played: bool) -> tuple[dict[str, dict], dict[str, str]]:
        """The songs in the library, or just those that were ever played, and the genre of their albums
        (songs have none)."""
        songs, genres = {}, {}
        for section in self._get("library/sections").get("Directory") or []:
            if section.get("type") != "artist":
                continue
            everything, only = f"library/sections/{section['key']}/all", {"viewCount>": 1} if played else {}  # >=1
            for page in self._pages(everything, {"type": TRACK, "excludeElements": "Media,Image,UltraBlurColors", **only}):
                songs.update((song["ratingKey"], song) for song in page)
            for page in self._pages(everything, {"type": ALBUM, "excludeElements": "Image,UltraBlurColors", **only}):
                genres.update((album["ratingKey"], album["Genre"][0]["tag"]) for album in page if album.get("Genre"))
        return songs, genres

    def _look_up(self, keys: list[str], songs: dict[str, dict]) -> None:
        """Songs in the history that the library says were never played (marked as unplayed)."""
        for i in range(0, len(keys), 100):
            songs.update(dict.fromkeys(keys[i:i + 100], {}))
            found = self._get("library/metadata/" + ",".join(keys[i:i + 100])).get("Metadata") or []
            songs.update((song["ratingKey"], song) for song in found)

    def _play(self, entry: dict, song: dict, genres: dict[str, str]) -> Optional[Play]:
        duration = song.get("duration")
        album = song.get("parentTitle") or entry.get("parentTitle")
        album_artist = song.get("grandparentTitle") or entry.get("grandparentTitle")
        cover = song.get("parentThumb") or song.get("thumb") or ""
        return Play.make(
            song.get("title") or entry.get("title"), song.get("originalTitle") or album_artist,
            "" if album == "[Unknown Album]" else album,
            entry["viewedAt"] - (duration or 0) // 2000, clock=entry["viewedAt"],  # it's noted half way through
            album_artist=album_artist, duration_ms=duration, genre=genres.get(song.get("parentRatingKey")),
            year=song.get("parentYear"),
            art_url=f"plex://{self.connection['id']}{cover}" if cover and not cover.endswith("/-1") else None)
