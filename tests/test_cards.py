from dataclasses import dataclass, replace
from datetime import datetime

import pytest
from PIL import Image

from tunesback.cards import CardChoice, build_data, catalog, draw, normalize, plan
from tunesback.cards.canvas import Backdrop, Canvas
from tunesback.cards.data import Item
from tunesback.cards.deck import lay_out
from tunesback.cards.fonts import FontSpec, text_width
from tunesback.cards.layouts.base import FORMATS
from tunesback.cards.registry import CARD_TYPES
from tunesback.cards.selftest import sample_data as made_up
from tunesback.cards.text import ELLIPSIS, Style, fit
from tunesback.cards.themes import THEMES, cover_theme
from tunesback.sources.itunes_xml import load_snapshot
from tunesback.stats.report import build_report

from .conftest import SAMPLE_LIBRARY, track


def no_art(_location):
    return None


def some_art(location):
    return Image.new("RGB", (300, 300), (200, 60, 90)) if location else None


@pytest.fixture(scope="module")
def sample_data():
    return build_data(build_report(load_snapshot(str(SAMPLE_LIBRARY))), load_art=some_art)


def test_every_layout_theme_and_format_renders(sample_data):
    for card in CARD_TYPES.values():
        if not card.layouts or not card.applies(sample_data):
            continue
        for layout in card.layouts:
            for theme in ("cover", *THEMES):
                for fmt, size in (("story", (270, 480)), ("portrait", (270, 338)), ("landscape", (360, 270))):
                    image = draw(CardChoice(card.id, layout, theme), sample_data, fmt, scale=0.25)
                    assert image.size == size, (card.id, layout, theme, fmt)


def test_every_format_renders_at_every_size_the_app_asks_for(sample_data):
    from tunesback.app.api import Api
    for fmt, (width, height) in FORMATS.items():
        for scale in Api.SIZES.values():  # some aren't whole pixels
            image = draw(CardChoice("top_songs", "list", "midnight"), sample_data, fmt, scale)
            assert image.size == (round(width * scale), round(height * scale))


def test_long_and_international_text(library):
    long = "A Considerably Longer Song Title That Goes On and On (2011 Remaster) " * 3
    end = load_snapshot(str(library("e.xml", [
        track(1, long, artist="The Extremely Long Named Orchestra and Chorus of Somewhere", plays=9,
              Genre="Singer/Songwriter/Something Else Entirely", Year=2005),
        track(2, "群青日和", artist="東京事変", album="教育", plays=5, Genre="J-Pop", Year=2004),
        track(3, "사랑했나봐", artist="윤도현", plays=4),
        track(4, "Привет, мир", artist="Кино", plays=3),
    ], datetime(2025, 12, 31))))
    data = build_data(build_report(end), load_art=no_art)
    for choice in plan(data, {"seed": 7}):
        for layout in CARD_TYPES[choice.type].layouts:
            for fmt in FORMATS:
                draw(CardChoice(choice.type, layout, choice.theme), data, fmt, scale=0.2)


def test_text_shrinks_wraps_then_ends_with_ellipsis():
    style = Style(FontSpec("Figtree", 900), 100, max_lines=2)
    short = fit("Short", style, 800)
    assert short.lines == ("Short",) and short.size == 100
    long = fit("A Considerably Longer Song Title That Goes On and On and On", style, 800)
    assert len(long.lines) == 2 and long.lines[-1].endswith(ELLIPSIS) and long.size < 100
    assert all(text_width(line, style.font, long.size) <= 800 for line in long.lines)
    assert fit("", style, 800).lines == ()
    assert fit("Hey   Jude\n", Style(FontSpec("Figtree"), 50), 800).lines == ("Hey Jude",)


def test_deck_follows_the_data_and_the_seed(library):
    end = load_snapshot(str(library("e.xml", [track(1, "Line\nbreak", plays=3)], datetime(2019, 5, 1))))
    data = build_data(build_report(end), load_art=no_art)
    types = [c.type for c in plan(data)]
    assert "genres" not in types and "listening_age" not in types and "clock" not in types
    assert types[0] == "top_songs" and "summary" in types
    assert data.period == "All time"

    sample = build_data(build_report(load_snapshot(str(SAMPLE_LIBRARY))), load_art=no_art)
    default = plan(sample)
    assert all(c.layout == next(iter(CARD_TYPES[c.type].layouts)) for c in default)
    assert plan(sample, {"seed": 42}) == plan(sample, {"seed": 42})
    assert plan(sample, {"seed": 42}) != plan(sample, {"seed": 43})
    chosen = plan(sample, {"seed": 42, "theme": "paper", "cards": {"top_songs": {"layout": "receipt", "hidden": True}}})
    assert all(c.theme == "paper" for c in chosen)
    assert chosen[0] == CardChoice("top_songs", "receipt", "paper", hidden=True)


def test_saved_deck_is_cleaned_up():
    deck = normalize({"format": "poster", "theme": "nope", "seed": -1,
                      "cards": {"top_songs": {"layout": "bogus", "theme": "mint"}, "unknown": {}}})
    assert deck == {"format": "story", "theme": "mix", "seed": 0, "cards": {"top_songs": {"theme": "mint"}}}


def test_period_labels(library):
    def label(start, end):
        tracks = [track(1, "A", plays=1)]
        s = load_snapshot(str(library("s.xml", tracks, start)))
        e = load_snapshot(str(library("e.xml", [track(1, "A", plays=5)], end)))
        return build_data(build_report(e, s), load_art=no_art).period
    assert label(datetime(2024, 12, 28), datetime(2026, 1, 3)) == "2025"
    assert label(datetime(2025, 3, 1), datetime(2025, 9, 1)) == "Mar – Sep 2025"
    assert label(datetime(2024, 6, 1), datetime(2025, 6, 1)) == "Jun 2024 – Jun 2025"


def test_ranking_changes_the_cards(library):
    end = load_snapshot(str(library("e.xml", [
        track(1, "Frequent", plays=10, **{"Total Time": 60_000}),
        track(2, "Epic", plays=2, **{"Total Time": 1_200_000}),
    ])))
    report = build_report(end)
    assert build_data(report, "plays", load_art=no_art).songs[0].title == "Frequent"
    assert build_data(report, "time", load_art=no_art).songs[0].title == "Epic"
    assert build_data(report, load_art=no_art).minutes == 50


def test_cover_theme_uses_the_artwork():
    red = cover_theme(Image.new("RGB", (64, 64), (220, 30, 40)))
    assert red.id == "cover" and red.bg != THEMES["midnight"].bg
    assert cover_theme(None).bg == THEMES["midnight"].bg


def test_catalog_lists_layouts_and_themes():
    info = catalog()
    assert [(f["id"], f["name"]) for f in info["formats"]] == [
        ("story", "Story"), ("portrait", "Portrait 4:5"), ("landscape", "Landscape 4:3")]
    assert {"mix", "cover", "midnight", "paper"} <= {t["id"] for t in info["themes"]}
    assert all(c["layouts"] for c in info["cards"])


def test_timeline_cards_render(sample_data):
    import random
    from dataclasses import replace

    from tunesback.stats.plays import Listen, timeline

    rnd = random.Random(1)
    start = datetime(2025, 1, 1)
    listens = sorted((Listen(int(start.timestamp()) + rnd.randrange(365 * 86400), 200_000, rnd.choice("ABCDE"), "S")
                      for _ in range(2000)), key=lambda l: l.at)
    data = replace(sample_data, timeline=timeline(listens, start, datetime(2026, 1, 1),
                                                  {"a": 0, "b": int(datetime(2025, 6, 1).timestamp())}, 0))
    types = {c.type for c in plan(data)}
    assert {"clock", "months", "streak", "discoveries"} <= types
    for card in ("clock", "months", "streak", "discoveries"):
        for layout in CARD_TYPES[card].layouts:
            for theme in THEMES:
                for fmt in FORMATS:
                    draw(CardChoice(card, layout, theme), data, fmt, scale=0.2)


def test_shuffled_mix_gives_neighbouring_cards_different_themes(sample_data):
    from tunesback.cards.deck import THEME_IDS
    choices = plan(sample_data, {"theme": "mix", "seed": 12345})
    themes = [c.theme for c in choices]
    window = min(len(themes), len(THEME_IDS))
    assert len(set(themes[:window])) == window
    assert themes != [c.theme for c in plan(sample_data, {"theme": "mix", "seed": 999})]


# ---------- where things go ----------

@dataclass
class Text:
    text: str
    size: float
    left: float
    top: float  # of the capitals
    right: float
    low: float  # including letters that hang below the line


class Measured(Canvas):
    """A canvas that notes where every text and picture goes."""

    def __init__(self, width, height):
        super().__init__(width, height)
        self.texts: list[Text] = []
        self.pictures: list[tuple[float, float, float, float]] = []  # left, top, width, height

    def draw_block(self, block, x, y, align="left", anchor="top"):
        super().draw_block(block, x, y, align, anchor)
        if not block.lines:
            return
        last = block.line_step * (len(block.lines) - 1)
        baseline = {"top": y + block.cap_height, "bottom": y - last, "baseline": y}[anchor]
        left = {"left": x, "center": x - block.width / 2, "right": x - block.width}[align]
        hangs = not block.style.upper and any(c in "gjpqy,()" for c in block.lines[-1])
        self.texts.append(Text(" ".join(block.lines), block.size, left, baseline - block.cap_height, left + block.width,
                               baseline + last + (block.descent * 0.75 if hangs else 0)))

    def image(self, img, x, y, w, h, **kwargs):
        super().image(img, x, y, w, h, **kwargs)
        if w > 50:
            self.pictures.append((x, y, w, h))
        else:
            self.mark = (x, y, w, h)  # TunesBack's icon

    def find(self, text: str) -> Text:
        return next(t for t in self.texts if t.text.casefold() == text.casefold())


def measured(card: str, layout: str, data, theme="midnight", fmt="story", **options) -> Measured:
    canvas = Measured(*FORMATS[fmt])
    lay_out(canvas, CardChoice(card, layout, theme, options=tuple(options.items())), data, fmt)
    return canvas


def full_data(variant="plain"):
    """Made-up data with a cover for everything and as many songs, albums and artists as a card can have."""
    data = made_up(variant)
    more = [Item(f"Song {i}", f"Artist {i}", 120 - i, (120 - i) * 200_000, "art0", 0.02, album=f"Album {i}") for i in range(5)]
    return replace(data, songs=data.songs + more, albums=data.albums + more[:4],
                   artists=[replace(a, art=f"art{i}") for i, a in enumerate(data.artists)] + more)


LAYOUTS = [(card.id, layout) for card in CARD_TYPES.values() for layout in card.layouts]
FONTS = ("midnight", "paper", "poster", "mono")  # a theme for each of the headline fonts


@pytest.mark.parametrize("variant", ["plain", "long", "scripts"])
@pytest.mark.parametrize("fmt", FORMATS)
def test_nothing_overlaps_or_leaves_the_margins(fmt, variant):
    data, wrong = full_data(variant), []
    for card, layout in LAYOUTS:
        for theme in FONTS:
            canvas = measured(card, layout, data, theme, fmt)
            where = f"{card} {layout} {theme}"
            margin, bottom = {"story": (90, 1750), "portrait": (80, 1208), "landscape": (76, 954)}[fmt]
            for i, a in enumerate(canvas.texts):
                # A big number starts a little outside the margin, so that its ink lines up with the text.
                if a.left < margin - a.size * 0.05 - 1 or a.right > canvas.width - margin + 1:
                    wrong.append(f"{where}: {a.text!r} leaves the margin")
                if a.text != "TunesBack" and a.low > bottom + 1:
                    wrong.append(f"{where}: {a.text!r} is too low")
                for b in canvas.texts[i + 1:]:
                    if min(a.right, b.right) - max(a.left, b.left) > 1 and min(a.low, b.low) - max(a.top, b.top) > 1:
                        wrong.append(f"{where}: {a.text!r} is over {b.text!r}")
    assert not wrong, "\n".join(wrong[:40])


@pytest.mark.parametrize("scale", [1.0, 0.5, 0.3])
@pytest.mark.parametrize("fmt", FORMATS)
def test_tunesbacks_mark_has_no_dark_edge(fmt, scale):
    canvas = measured("top_songs", "list", full_data(), fmt=fmt)
    canvas.backdrop = Backdrop(("#808080",))
    x, y, size, _ = canvas.mark
    red = canvas.render(scale).getchannel("R").crop([round(side * scale) for side in (x - 2, y - 2, x + size + 2, y + size + 2)])
    lowest, highest = red.getextrema()
    assert highest == 255, "the icon is there"
    assert lowest >= 0x80 - 1, "it's red and white, so nothing is darker than the grey behind it"


@pytest.mark.parametrize("fmt", FORMATS)
def test_every_card_says_which_period_it_is_about(fmt):
    data = full_data()
    for card, layout in LAYOUTS:
        texts = " ".join(t.text for t in measured(card, layout, data, fmt=fmt).texts).casefold()
        assert ("all time" if card == "listening_age" else "2025") in texts, (card, layout)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("count", [2, 5])
def test_lists_stay_together(fmt, count):
    """A list's rows are never spread out to fill the card."""
    data = full_data()
    data = replace(data, songs=data.songs[:count], albums=data.albums[:count], artists=data.artists[:count])
    covers = measured("top_songs", "list", data, fmt=fmt).pictures[:count]
    gaps = [b[1] - (a[1] + a[3]) for a, b in zip(covers, covers[1:])]
    assert all(0 < gap <= covers[0][3] * 0.3 for gap in gaps), gaps
    for card, layout, names in (("top_songs", "spotlight", data.songs[1:]), ("top_albums", "grid", data.albums),
                                ("top_albums", "stack", data.albums), ("discoveries", "list", None)):
        canvas = measured(card, layout, data, fmt=fmt)
        names = [n.title for n in names] if names else [a["name"] for a in data.timeline["discoveries"]["top"]]
        rows = [canvas.find(name) for name in names]
        steps = [b.top - a.top for a, b in zip(rows, rows[1:])]
        assert all(0 < step <= a.size * 3.4 for a, step in zip(rows, steps)), (card, layout, steps)


def test_a_long_artist_never_hides_the_plays():
    data = full_data("long")
    for fmt in FORMATS:
        for card, layout, items in (("top_songs", "list", data.songs), ("top_songs", "spotlight", data.songs),
                                    ("top_albums", "grid", data.albums), ("top_albums", "stack", data.albums)):
            lines = [t.text for t in measured(card, layout, data, fmt=fmt).texts]
            for item in items[:5]:
                assert any(line.endswith(f"· {data.metric(item)}") and line.startswith(item.subtitle[:4]) for line in lines), (layout, item)


def test_a_title_beside_a_cover_gets_a_second_line():
    title = "The Less I Know the Better"
    data = full_data()
    data = replace(data, songs=[replace(data.songs[0], title=title), *data.songs[1:]])
    for fmt in FORMATS:
        assert measured("top_songs", "list", data, fmt=fmt).find(title)  # in full


def test_a_lists_titles_are_one_size():
    data = full_data("long")
    for card, layout in (("top_songs", "list"), ("top_songs", "receipt"), ("top_albums", "stack"), ("summary", "classic")):
        canvas = measured(card, layout, data)
        names = [a[:12] for a in (i.title.casefold() for i in (data.albums if card == "top_albums" else data.songs)[:5])]
        sizes = {round(t.size, 1) for t in canvas.texts if any(name in t.text.casefold() for name in names if len(name) > 2)}
        assert len(sizes) == 1, (card, layout, sizes)


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_lower_rank_is_never_in_bigger_type(fmt):
    for variant in ("plain", "long"):
        data = full_data(variant)
        for card, layout, items in (("genres", "words", data.genres[:4]), ("top_artists", "billboard", data.artists[:5])):
            for theme in FONTS:
                texts = measured(card, layout, data, theme, fmt).texts
                sizes = [next(t.size for t in texts if t.text.casefold()[:8] == i.title.casefold()[:8]) for i in items]
                assert all(a >= b for a, b in zip(sizes, sizes[1:])), (card, theme, sizes)


def space_around(canvas: Measured, title: str, first: str, last: str, bottom: float) -> tuple[float, float]:
    """The empty space between a card's title and its content, and the space below the content."""
    return canvas.find(first).top - canvas.find(title).low, bottom - canvas.find(last).low


def test_genre_words_leave_room_below_the_title():
    data = full_data()
    for theme in THEMES:
        above, below = space_around(measured("genres", "words", data, theme), "My top genres", "Indie Pop", "Folk", 1750)
        assert above >= 74, (theme, above)  # what Poster has, where it always looked right
        assert above >= below * 0.35, (theme, above, below)
    # Where the words already fill the card, they stay where they were.
    for theme in ("poster", "neon"):
        canvas = measured("genres", "words", data, theme)
        assert canvas.find("Indie Pop").top - canvas.find("My top genres").low == pytest.approx(74.5, abs=1)


def test_billboard_artists_sit_above_the_middle():
    data = full_data()
    for theme in THEMES:
        canvas = measured("top_artists", "billboard", data, theme)
        above, below = space_around(canvas, "My top artists", data.artists[0].title, data.metric(data.artists[4]), 1750)
        assert 60 <= above < below, (theme, above, below)


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_year_in_months_shows_all_of_it(fmt):
    data = full_data()
    for layout in CARD_TYPES["months"].layouts:
        texts = [t.text.casefold() for t in measured("months", layout, data, fmt=fmt).texts]
        assert {"jan", "jun", "dec"} <= set(texts)


def test_one_new_artist_is_an_artist():
    data = full_data()
    found = data.timeline["discoveries"]
    data.timeline = {**data.timeline, "discoveries": {**found, "artists": 1, "top": found["top"][:1]}}
    assert measured("discoveries", "list", data).find("artist I heard for the first time")
    assert measured("discoveries", "big", data).find("new artist")


# ---------- a layout's own options ----------

def test_receipt_can_name_the_artist_and_the_album():
    data = full_data()
    song = data.songs[0]
    def printed(**options):
        return [t.text for t in measured("top_songs", "receipt", data, **options).texts]
    plain = printed()
    assert not any(song.subtitle.upper() in line or song.album.upper() in line for line in plain)
    assert song.subtitle.upper() in printed(artist="on")
    assert song.album.upper() in printed(album="on")
    both = printed(artist="on", album="on")
    assert f"{song.subtitle} · {song.album}".upper() in both
    assert sum(line[:2].isdigit() and line[2:3] == " " for line in both) == 10  # every song still fits


def test_vinyl_cover_has_a_size():
    data = full_data()
    for fmt in FORMATS:
        sizes = [measured("top_song", "vinyl", data, fmt=fmt, **({"cover": size} if size else {})).pictures[0][2]
                 for size in (None, "small", "medium", "large", "full")]
        assert sizes[0] == sizes[1] < sizes[2] < sizes[3] < sizes[4], sizes


def test_album_grid_numbers_can_be_turned_off():
    data = full_data()
    for fmt in FORMATS:
        def on_covers(**options):
            canvas = measured("top_albums", "grid", data, fmt=fmt, **options)
            return [t.text for t in canvas.texts for x, y, w, h in canvas.pictures
                    if x <= t.left and t.right <= x + w and y <= t.top and t.low <= y + h]
        assert on_covers() == ["1", "2", "3", "4", *(["5"] if fmt == "portrait" else [])] and on_covers(numbers="off") == []


def test_options_are_listed_with_their_layout_and_kept_in_the_deck(sample_data):
    layouts = {(c["id"], l["id"]): l["options"] for c in catalog()["cards"] for l in c["layouts"]}
    assert [(o["id"], o["default"]) for o in layouts["top_songs", "receipt"]] == [("artist", "off"), ("album", "off")]
    assert [c["id"] for c in layouts["top_song", "vinyl"][0]["choices"]] == ["small", "medium", "large", "full"]
    assert layouts["top_songs", "list"] == []

    deck = normalize({"cards": {"top_songs": {"layout": "receipt", "options": {"artist": "on", "album": "off", "nope": "on"}},
                                "top_song": {"options": {"cover": "huge"}},
                                "top_albums": {"options": {"numbers": "off"}}}})
    # Only what differs from the default is kept.
    assert deck["cards"] == {"top_songs": {"layout": "receipt", "options": {"artist": "on"}},
                             "top_albums": {"options": {"numbers": "off"}}}
    chosen = {c.type: dict(c.options) for c in plan(sample_data, deck)}
    assert chosen["top_songs"] == {"artist": "on"} and chosen["top_albums"] == {"numbers": "off"}
    # Another layout doesn't have the option, but it's still there when you come back.
    deck["cards"]["top_songs"]["layout"] = "list"
    assert normalize(deck)["cards"]["top_songs"]["options"] == {"artist": "on"}
    assert plan(sample_data, deck)[0].options == ()


def test_a_deck_saved_as_square_is_now_portrait():
    assert normalize({"format": "square"})["format"] == "portrait"
    assert FORMATS["portrait"] == (1080, 1350)  # fills the most of a phone's feed
    assert FORMATS["landscape"] == (1440, 1080)  # like the thumbnail a feed makes of a post's image


def test_a_song_knows_the_album_it_was_played_from_most(library):
    end = load_snapshot(str(library("e.xml", [
        track(1, "Airbag", artist="Radiohead", album="Best Of", plays=2),
        track(2, "Airbag", artist="Radiohead", album="OK Computer", plays=9),
        track(3, "Loose File", artist="Radiohead", album="", plays=1),
    ])))
    songs = {s.title: s.album for s in build_data(build_report(end), load_art=no_art).songs}
    assert songs == {"Airbag": "OK Computer", "Loose File": None}
