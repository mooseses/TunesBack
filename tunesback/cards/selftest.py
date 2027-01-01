"""Render a few cards from made-up data: proves a packaged build can draw cards
(resvg, the bundled fonts, and a system font for other scripts), and has the
certificates it needs to reach any online service, and on Linux what opens a network share."""
from __future__ import annotations

import dataclasses
import random
import sys
from datetime import datetime

from PIL import Image

from .data import CardData, Item
from .deck import CardChoice, draw
from .fonts import FontSpec, bundled_face, runs
from ..sources import http


VARIANTS = {  # (song, artist, album)
    "scripts": [("Midnight City", "M83", "Hurry Up, We're Dreaming"), ("群青日和", "東京事変", "教育"),
                ("사랑했나봐", "윤도현", "Difference"), ("Привет, мир", "Кино", "Группа крови"),
                ("A Considerably Longer Song Title That Goes On (2011 Remaster)", "The Extremely Long Named Orchestra",
                 "An Album With a Name That Takes Up Two Whole Lines")],
    "plain": [("Midnight City", "M83", "Hurry Up, We're Dreaming"), ("Dreams", "Fleetwood Mac", "Rumours"),
              ("Blinding Lights", "The Weeknd", "After Hours"), ("Motion Sickness", "Phoebe Bridgers", "Stranger in the Alps"),
              ("Bags", "Clairo", "Immunity")],
    "long": [("A Considerably Longer Song Title That Goes On and On (2011 Remaster)",
              "The Extremely Long Named Orchestra and Chorus", "Everything We Ever Recorded, Volumes One to Nine (Deluxe Edition)"),
             ("Supercalifragilisticexpialidocious Overture", "Julie Andrews, Dick Van Dyke & The Pearlies",
              "Mary Poppins (Original Motion Picture Soundtrack)"),
             ("Hey Jude", "The Beatles", "1"), ("X", "Y", "Z"),
             ("Another Rather Long Name Here For Testing", "Someone feat. Someone Else", "Another Rather Long Album")],
}


def sample_data(variant: str = "scripts") -> CardData:
    """Made-up data for trying card designs: "plain", "long" titles, or several "scripts"."""
    data = _data(VARIANTS.get(variant, VARIANTS["scripts"]))
    from ..stats.plays import Listen, timeline
    rnd = random.Random(2)
    start = datetime(2025, 1, 1)
    listens = sorted((Listen(int(start.timestamp()) + rnd.randrange(365 * 86400), 200_000,
                             rnd.choice(data.artists).title, "Song") for _ in range(1500)), key=lambda l: l.at)
    first = {a.title.casefold(): (0 if i % 2 else int(datetime(2025, 5, 1).timestamp())) for i, a in enumerate(data.artists)}
    data.timeline = timeline(listens, start, datetime(2026, 1, 1), first, 0)
    data.days = 365
    return data


GENRES = [("Indie Pop", 0.32), ("Synth-pop", 0.21), ("Rock", 0.15), ("Electronic", 0.11), ("R&B/Soul", 0.08), ("Folk", 0.05)]


def _data(songs=None) -> CardData:
    songs = songs or VARIANTS["scripts"]
    items = [Item(t, a, 300 - i * 40, (300 - i * 40) * 200_000, f"art{i}", 0.3 - i * 0.04, album)
             for i, (t, a, album) in enumerate(songs)]
    rnd = random.Random(1)
    art = {f"art{i}": Image.new("RGB", (300, 300), tuple(rnd.randrange(40, 220) for _ in range(3))) for i in range(5)}
    return CardData(rank_by="plays", period="2025", period_long="1 Jan 2025 – 31 Dec 2025", lifetime=False,
                    songs=items, albums=[dataclasses.replace(i, title=i.album) for i in items],
                    artists=[Item(i.subtitle, None, i.plays, i.ms) for i in items],
                    genres=[Item(g, None, 10, 0, share=share) for g, share in GENRES], new_finds=[], total_ms=12_345 * 60_000,
                    total_plays=1234, song_count=500, artist_count=120, album_count=200,
                    listening_age={"age": 34, "era_label": "Mid 00s", "era_start": 2003, "era_end": 2007},
                    load_art=art.get)


def run(path: str) -> int:
    """Draw a strip of cards into `path` (JPEG or PNG). Returns a process exit code."""
    data = _data()
    cards = [draw(CardChoice(t, l, th), data, "story", 0.4) for t, l, th in (
        ("top_songs", "list", "midnight"), ("top_artists", "billboard", "paper"), ("summary", "receipt", "poster"))]
    strip = Image.new("RGB", (sum(c.width for c in cards) + 10 * (len(cards) + 1), cards[0].height + 20), (40, 40, 40))
    for i, card in enumerate(cards):
        strip.paste(card, (10 + i * (card.width + 10), 10))
    strip.save(path, quality=80)
    # Which installed fonts drew what, for checking a platform's fallbacks.
    lines = []
    design = bundled_face(FontSpec("Figtree", 700))
    for item in data.songs:
        for text in (item.title, item.subtitle or ""):
            for face, piece in runs(text, design):
                if face is not design:
                    lines.append(f"{piece!r}: {face.families if face else None} {face.path if face else ''}")
    with open(path + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Drew {len(cards)} cards to {path} at {datetime.now():%H:%M:%S}")
    authorities = http.ssl_context().cert_store_stats()["x509_ca"]
    print(f"Trusts {authorities} certificate authorities")
    if sys.platform == "linux":
        import jeepney.io.blocking  # noqa: F401
        import smbclient  # noqa: F401
        import spnego
        from cryptography.fernet import Fernet
        assert Fernet(Fernet.generate_key()).encrypt(b"") and spnego.client("me", "secret", "nas").step()
        print("Can open network shares")
    return 0 if authorities else 1
