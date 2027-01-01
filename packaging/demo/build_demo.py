"""A demo music library for the pictures in the README and on the website.

    python packaging/demo/build_demo.py OUT_DIR

Writes the library in music.txt as an iTunes library, with a folder per album that has its real
cover (from the Cover Art Archive; an album it can't get keeps TunesBack's placeholder) and an
empty file per song, so TunesBack finds the covers the way it does on your computer. What was
played comes from a made-up listening history in Spotify's format: two years of it, with favourites,
an evening peak, busier weekends, skips and days without music. The covers are only used for these
pictures and aren't committed.

Writes OUT_DIR/Music/..., OUT_DIR/exports/*.xml and OUT_DIR/Streaming_History_Audio_<year>.json.
"""
import hashlib
import json
import plistlib
import random
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple, Optional

YEAR = 2026  # the year the pictures are about
PLAYS = 5200  # listens in it
COVERS = "https://coverartarchive.org/release-group/{}/front-500"


class Song(NamedTuple):
    id: int
    name: str
    artist: str
    album: str
    genre: str
    year: int
    seconds: int
    weight: float  # how much it's played
    new: bool  # first heard in YEAR


def read_music(path: Path = Path(__file__).with_name("music.txt")) -> tuple[list[Song], dict[tuple[str, str], str]]:
    """The songs in music.txt, and each album's ID at MusicBrainz."""
    songs, covers = [], {}
    album = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = [f.strip() for f in line.split("|")]
        if not line.startswith(" "):
            artist, title, year, genre, weight, mbid, *new = fields
            album = (artist, title, int(year), genre, float(weight), bool(new))
            covers[artist, title] = mbid
            continue
        name, length, *boost = fields
        minutes, seconds = length.split(":")
        artist, title, year, genre, weight, new = album
        songs.append(Song(1000 + 2 * len(songs), name, artist, title, genre, year, int(minutes) * 60 + int(seconds),
                          weight * float(boost[0] if boost else 1), new))
    return songs, covers


def safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip()


def folder(out: Path, artist: str, album: str) -> Path:
    return out / "Music" / safe(artist) / safe(album)


def fetch_cover(mbid: str) -> Optional[bytes]:
    request = urllib.request.Request(COVERS.format(mbid), headers={"User-Agent": "demo-library/1.0"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except OSError as e:
            problem = e
    print(f"  no cover for {mbid}: {problem}", file=sys.stderr)
    return None


def write_library(path: Path, out: Path, songs: list[Song], date: datetime) -> None:
    tracks = {str(s.id): {
        "Track ID": s.id, "Name": s.name, "Artist": s.artist, "Album Artist": s.artist, "Album": s.album, "Genre": s.genre,
        "Year": s.year, "Total Time": s.seconds * 1000, "Kind": "AAC audio file", "Track Type": "File",
        "Date Added": datetime(YEAR - 2, 6, 1), "Persistent ID": hashlib.md5(f"{s.artist}{s.name}".encode()).hexdigest()[:16].upper(),
        "Location": (folder(out, s.artist, s.album) / f"{safe(s.name)}.m4a").as_uri()} for s in songs}
    with path.open("wb") as f:
        plistlib.dump({"Major Version": 1, "Minor Version": 1, "Application Version": "12.13", "Date": date, "Tracks": tracks}, f)


def write_history(out: Path, year: int, songs: list[Song], plays: int, rng: random.Random) -> None:
    start, hours = datetime(year, 1, 1, tzinfo=timezone.utc), [2, 1, 0, 0, 0, 0, 1, 4, 6, 4, 3, 3, 5, 4, 3, 4, 5, 7, 9, 10, 11, 10, 8, 4]
    days = []
    for n in range(365):
        day = start + timedelta(days=n)
        holiday = 196 <= n < 208  # two weeks away, and now and then a day without music
        if not holiday and rng.random() > 0.05:
            season = 1.25 if day.month in (6, 7, 11, 12) else 0.9 if day.month in (2, 9) else 1
            days.append((day, season * (1.45 if day.weekday() >= 5 else 1) * rng.uniform(0.5, 1.6)))
    # A favourite changes over the year: each month leans towards a few of the artists.
    artists = sorted({s.artist for s in songs})
    lean = {month: set(rng.sample(artists, 4)) for month in range(1, 13)}
    history = []
    for day, _ in rng.choices(days, [w for _, w in days], k=plays):
        song = rng.choices(songs, [s.weight * (2.4 if s.artist in lean[day.month] else 1) for s in songs])[0]
        ended = day + timedelta(hours=rng.choices(range(24), hours)[0], minutes=rng.randrange(60), seconds=rng.randrange(60))
        finished = rng.random() > 0.06
        history.append({
            "ts": ended.strftime("%Y-%m-%dT%H:%M:%SZ"), "platform": "demo",
            "ms_played": song.seconds * 1000 if finished else rng.randrange(4_000, 25_000),
            "master_metadata_track_name": song.name, "master_metadata_album_artist_name": song.artist,
            "master_metadata_album_album_name": song.album, "spotify_track_uri": f"spotify:track:demo{song.id}",
            "reason_end": "trackdone" if finished else "fwdbtn",
        })
    history.sort(key=lambda e: e["ts"])
    (out / f"Streaming_History_Audio_{year}.json").write_text(json.dumps(history))
    print(f"{len(history)} listens in {year}")


def main(out: Path) -> None:
    out = out.resolve()  # file URIs need an absolute path
    songs, covers = read_music()
    for song in songs:
        place = folder(out, song.artist, song.album)
        place.mkdir(parents=True, exist_ok=True)
        (place / f"{safe(song.name)}.m4a").touch()
    wanted = {key: mbid for key, mbid in covers.items() if not (folder(out, *key) / "cover.jpg").exists()}
    with ThreadPoolExecutor(4) as pool:
        for key, cover in zip(wanted, pool.map(fetch_cover, wanted.values())):
            if cover:
                (folder(out, *key) / "cover.jpg").write_bytes(cover)
    print(f"{len(songs)} songs, covers for {len(list(out.glob('Music/*/*/cover.jpg')))} of {len(covers)} albums")

    # Two readings of the library, before and after the year: it was all played elsewhere, and the
    # library adds what the history doesn't say (genres, release years and covers).
    (out / "exports").mkdir(exist_ok=True)
    for date in (datetime(YEAR - 1, 12, 31, 20), datetime(YEAR, 12, 31, 20)):
        write_library(out / "exports" / f"{date:%Y-%m-%d}.xml", out, songs, date)
    rng = random.Random(4)
    write_history(out, YEAR - 1, [s for s in songs if not s.new], PLAYS // 3, rng)
    write_history(out, YEAR, songs, PLAYS, rng)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
