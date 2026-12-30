"""Real (if dull) music files: a tone, with tags. Needs ffmpeg."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class Tone:
    title: str
    artist: str = "Test Artist"
    album: str = "First Album"
    number: int = 1
    seconds: float = 6
    genre: Optional[str] = "Rock"
    year: Optional[int] = 2010
    album_artist: Optional[str] = None

    @property
    def path(self) -> str:
        """Where it goes in a music folder."""
        return f"{self.album_artist or self.artist}/{self.album}/{self.number:02d} {self.title}.mp3"


def write_tones(folder: Path, tones: Iterable[Tone]) -> list[Path]:
    files = []
    for tone in tones:
        file = folder / tone.path
        file.parent.mkdir(parents=True, exist_ok=True)
        tags = {"title": tone.title, "artist": tone.artist, "album": tone.album, "track": tone.number,
                "genre": tone.genre, "date": tone.year, "album_artist": tone.album_artist}
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"sine=frequency={220 + 40 * tone.number}:duration={tone.seconds}", "-b:a", "64k",
                        *(part for k, v in tags.items() if v for part in ("-metadata", f"{k}={v}")), str(file)],
                       check=True)
        files.append(file)
    return files
