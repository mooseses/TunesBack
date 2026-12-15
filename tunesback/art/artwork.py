"""Read album artwork from audio files, with a small thumbnail cache."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from typing import Optional

import mutagen
from PIL import Image

from ..model import LOCATION_SEPARATOR, LOOKUP_PREFIX
from .locations import resolve_location

log = logging.getLogger(__name__)

_FOLDER_IMAGES = ("cover.jpg", "cover.png", "folder.jpg", "folder.png", "front.jpg", "front.png", "albumart.jpg")


def _embedded_art(path: str) -> Optional[bytes]:
    audio = mutagen.File(path)
    if audio is None:
        return None
    tags = getattr(audio, "tags", None)
    if tags:
        for key in tags.keys():
            if key.startswith("APIC"):  # MP3 / ID3
                return tags[key].data
            if key == "covr" and tags["covr"]:  # MP4 / AAC / ALAC
                return bytes(tags["covr"][0])
    pictures = getattr(audio, "pictures", None)  # FLAC
    if pictures:
        return pictures[0].data
    return None


def _folder_art(path: str) -> Optional[bytes]:
    folder = os.path.dirname(path)
    try:
        names = {n.lower(): n for n in os.listdir(folder)}
    except OSError:
        return None
    for candidate in _FOLDER_IMAGES:
        if candidate in names:
            with open(os.path.join(folder, names[candidate]), "rb") as f:
                return f.read()
    return None


# Covers from online services (Last.fm, the Cover Art Archive) are kept here once downloaded.
REMOTE_CACHE: Optional[Path] = None


def is_remote(location: Optional[str]) -> bool:
    return bool(location) and location.startswith(("https://", "http://"))


def _remote_bytes(url: str) -> Optional[bytes]:
    """A cover image from the web, cached on disk so it's only downloaded once."""
    cached = REMOTE_CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".img") if REMOTE_CACHE else None
    if cached is not None and cached.exists():
        try:
            data = cached.read_bytes()
            if _is_image(data):
                return data
            cached.unlink()  # an error page kept by an older version: fetch the cover again
        except OSError:
            pass
    from ..sources.http import USER_AGENT, ssl_context
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=10, context=ssl_context()) as response:
            data = response.read(5_000_000)
    except (OSError, ValueError) as e:
        log.debug("Couldn't download artwork %s: %s", url, e)
        return None
    if not _is_image(data):
        # An error page answered with 200, a cut-off download: not kept, so it's tried again later.
        log.debug("Not an image at %s", url)
        return None
    if cached is not None:
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(data)
        except OSError:
            pass
    return data


# ---------- covers looked up by name (the last resort) ----------
# When neither the music file nor a service has a cover (the library's files are on a drive this
# computer can't reach, say), the album is looked up by artist and album name on Apple's iTunes
# Search API, which needs no key. Each answer, a cover or none, is kept, so an album is asked once.
LOOKUP_ONLINE = True  # the "Look up missing covers online" setting
_LOOKUP_URL = "https://itunes.apple.com/search"
_lookup_lock = threading.Lock()
_lookup_memory: dict[str, Optional[str]] = {}
_lookup_paused_until = 0.0  # after Apple says "too many requests"
_LOOKUP_INTERVAL = 0.4  # seconds between requests (Apple allows about 20 a minute in bursts)
_lookup_last = 0.0


def _lookup_key(artist: str, album: str) -> str:
    from ..model import artist_key, normalize_key
    return f"{artist_key(artist)}\t{normalize_key(album)}"


def _lookup_store() -> Optional[Path]:
    return REMOTE_CACHE / "lookups.json" if REMOTE_CACHE else None


def _lookup_cached(key: str) -> tuple[bool, Optional[str]]:
    with _lookup_lock:
        if not _lookup_memory and _lookup_store() and _lookup_store().exists():
            try:
                _lookup_memory.update(json.loads(_lookup_store().read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        if key in _lookup_memory:
            return True, _lookup_memory[key]
    return False, None


def _lookup_remember(key: str, url: Optional[str]) -> None:
    with _lookup_lock:
        _lookup_memory[key] = url
        store = _lookup_store()
        if store is None:
            return
        try:
            store.parent.mkdir(parents=True, exist_ok=True)
            temp = store.with_suffix(".tmp")
            temp.write_text(json.dumps(_lookup_memory), encoding="utf-8")
            os.replace(temp, store)
        except OSError as e:
            log.debug("Couldn't save cover lookups: %s", e)


def _search_itunes(artist: str, album: str) -> Optional[list]:
    """Apple's albums for "artist album", or None when it couldn't be asked (so ask again later)."""
    global _lookup_last, _lookup_paused_until
    from ..sources.http import USER_AGENT, ssl_context
    with _lookup_lock:
        now = time.monotonic()
        if now < _lookup_paused_until:
            return None
        wait = _lookup_last + _LOOKUP_INTERVAL - now
        _lookup_last = max(now, _lookup_last + _LOOKUP_INTERVAL)
    if wait > 0:
        time.sleep(wait)
    query = urllib.parse.urlencode({"term": f"{artist} {album}", "entity": "album", "media": "music", "limit": 10})
    request = urllib.request.Request(f"{_LOOKUP_URL}?{query}", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=10, context=ssl_context()) as response:
            return json.loads(response.read(2_000_000)).get("results") or []
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            with _lookup_lock:
                _lookup_paused_until = time.monotonic() + 60
        log.debug("Cover lookup for %s - %s failed: %s", artist, album, e)
    except (OSError, ValueError) as e:
        log.debug("Cover lookup for %s - %s failed: %s", artist, album, e)
    return None


def _best_cover(results: list, artist: str, album: str) -> Optional[str]:
    """The cover of the result that is this album by this artist; None rather than a wrong one."""
    from ..model import artist_key, normalize_key
    want_artist, want_album = artist_key(artist), normalize_key(album)
    for r in results:
        url = r.get("artworkUrl100")
        if not url or normalize_key(r.get("collectionName")) != want_album:
            continue
        theirs = artist_key(r.get("artistName"))
        if theirs == want_artist or set(theirs.split("|")) & set(want_artist.split("|")):
            return url.replace("100x100bb", "600x600bb")
    return None


def lookup_cover(place: str) -> Optional[str]:
    """The web address of the cover a lookup place names, or None (also while lookups are off)."""
    if not LOOKUP_ONLINE:
        return None
    query = urllib.parse.parse_qs(place[len(LOOKUP_PREFIX):])
    artist, album = (query.get("artist") or [""])[0], (query.get("album") or [""])[0]
    if not artist or not album:
        return None
    key = _lookup_key(artist, album)
    known, url = _lookup_cached(key)
    if known:
        return url
    results = _search_itunes(artist, album)
    if results is None:
        return None  # not asked: nothing kept, so it's tried again later
    url = _best_cover(results, artist, album)
    _lookup_remember(key, url)
    return url


def _is_image(data: bytes) -> bool:
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
        return True
    except Exception:
        return False


def _decode(data: bytes, max_size: Optional[int]) -> Image.Image:
    image = Image.open(BytesIO(data))
    if max_size:
        image.draft("RGB", (max_size, max_size))
    image.load()
    return image.convert("RGB")


def places(location: Optional[str]) -> list[str]:
    """The places a location lists, best first (see model.artwork_locations)."""
    return [p for p in (location or "").split(LOCATION_SEPARATOR) if p]


def load_artwork(location: Optional[str], max_size: Optional[int] = None) -> Optional[Image.Image]:
    """Artwork for a library location (or a cover's web address), or None. A location listing
    several places gives the artwork from the first that has some.

    With `max_size`, JPEGs are decoded at a reduced scale, which is several
    times faster than decoding a large cover and shrinking it afterwards.
    """
    for place in places(location):
        image = _load_one(place, max_size)
        if image is not None:
            return image
    return None


def _load_one(location: str, max_size: Optional[int]) -> Optional[Image.Image]:
    if location.startswith(LOOKUP_PREFIX):
        url = lookup_cover(location)
        return _load_one(url, max_size) if url else None
    if is_remote(location):
        data = _remote_bytes(location)
        try:
            return _decode(data, max_size) if data else None
        except Exception as e:
            log.debug("Artwork unreadable at %s: %s", location, e)
            return None
    path = resolve_location(location)
    if not path:
        return None
    return _load_from_path(path, max_size)


def _load_from_path(path: str, max_size: Optional[int]) -> Optional[Image.Image]:
    try:
        data = _embedded_art(path)
    except Exception as e:  # unreadable tags: fall back to a cover image next to the file
        log.debug("No readable tags in %s: %s", path, e)
        data = None
    try:
        data = data or _folder_art(path)
        if data:
            return _decode(data, max_size)
    except Exception as e:  # corrupt tags or images should never break a run
        log.warning("Artwork unreadable for %s: %s", path, e)
    return None


class ThumbnailCache:
    """Small JPEG thumbnails as data URIs, cached in memory and on disk.

    Disk entries are keyed by file path, size and modification time, so a
    changed file gets a fresh thumbnail and the cache never needs clearing.
    """

    _VERSION = 1

    def __init__(self, size: int = 160, cache_dir: Optional[Path] = None, workers: int = 4):
        self._size = size
        self._dir = cache_dir
        self._memory: dict[str, Optional[str]] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="artwork")
        if cache_dir is not None:
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                log.warning("Thumbnail cache disabled: %s", e)
                self._dir = None

    def clear(self) -> None:
        with self._lock:
            self._memory.clear()

    def get(self, location: str) -> Optional[str]:
        with self._lock:
            if location in self._memory:
                return self._memory[location]
        uri = self._load(location)
        with self._lock:
            self._memory[location] = uri
        return uri

    def get_many(self, locations: list[str]) -> dict[str, Optional[str]]:
        """Thumbnails for several locations, decoded in parallel."""
        return dict(zip(locations, self._pool.map(self.get, locations)))

    def _disk_path(self, path: str) -> Optional[Path]:
        if self._dir is None:
            return None
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = f"{self._VERSION}|{self._size}|{path}|{st.st_size}|{st.st_mtime_ns}"
        return self._dir / (hashlib.sha1(key.encode("utf-8", "surrogatepass")).hexdigest() + ".jpg")

    def _load(self, location: str) -> Optional[str]:
        for place in places(location):
            uri = self._load_one(place)
            if uri is not None:
                return uri
        return None

    def _load_one(self, location: str) -> Optional[str]:
        if location.startswith(LOOKUP_PREFIX):
            url = lookup_cover(location)
            return self._load_one(url) if url else None
        if is_remote(location):
            image = load_artwork(location, self._size * 2)
            return _thumbnail_uri(image, self._size) if image else None
        path = resolve_location(location)
        if not path:
            return None
        disk = self._disk_path(path)
        if disk is not None:
            try:
                return _data_uri(disk.read_bytes())
            except OSError:
                pass
        image = _load_from_path(path, self._size * 2)
        if image is None:
            return None
        image.thumbnail((self._size, self._size))
        buf = BytesIO()
        image.save(buf, format="JPEG", quality=85)
        data = buf.getvalue()
        if disk is not None:
            try:
                disk.write_bytes(data)
            except OSError as e:
                log.debug("Could not cache thumbnail: %s", e)
        return _data_uri(data)


def _thumbnail_uri(image: Image.Image, size: int) -> str:
    image.thumbnail((size, size))
    buf = BytesIO()
    image.save(buf, format="JPEG", quality=85)
    return _data_uri(buf.getvalue())


def _data_uri(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
