"""Top songs, and the #1 song on its own."""
from __future__ import annotations

from ..data import Item
from ..registry import Option, layout
from .base import Ctx, Stack, receipt


@layout("top_songs", "list", "List")
def songs_list(ctx: Ctx) -> None:
    ctx.background()
    top = ctx.header("My top songs") + ctx.s(50, 34, 40)
    bottom = ctx.footer()
    songs = ctx.d.songs
    if ctx.wide and len(songs) > 5:  # the top 10, in two columns
        gap = 56
        width = (ctx.inner - gap) / 2
        ctx.rows(songs[:5], ctx.m, top, width, bottom - top)
        ctx.rows(songs[5:10], ctx.m + width + gap, top, width, bottom - top, start=6, slots=5)
        return
    ctx.rows(songs[:5], ctx.m, top, ctx.inner, bottom - top)


@layout("top_songs", "spotlight", "Spotlight")
def songs_spotlight(ctx: Ctx) -> None:
    """The #1 song large, the next ones in a list below it (beside it, on a landscape card)."""
    c, t, d = ctx.c, ctx.t, ctx.d
    first, rest = d.songs[0], d.songs[1:5]
    ctx.background()
    y = ctx.header("My top songs")
    bottom = ctx.footer()
    if ctx.wide:
        top = y + 34
        size = bottom - top
        ctx.art(first, ctx.m, top, size)
        ctx.pill("#1", ctx.m + 24, top + 24, 26)
        x = ctx.m + size + 60
        width = ctx.W - ctx.m - x
        hero = Stack(ctx).name(first.title, ctx.credit(first, t.text(72 * 0.45), width), width, 72)
        row = 92
        height = hero.height + (76 + len(rest) * row if rest else 0)
        top += max(0, (size - height) / 2)
        hero.draw(x, top)
        if rest:
            top += hero.height + 46
            c.line(x, top, ctx.W - ctx.m, top, t.fg, 2, opacity=0.18)
            ctx.rows(rest, x, top + 30, width, len(rest) * row, art=False, start=2, title_size=33)
        return
    if ctx.short:  # the #1 song's name beside its cover, and the list below both
        top, size = y + 40, 440
        ctx.art(first, ctx.m, top, size)
        ctx.pill("#1", ctx.m + 22, top + 22, 26)
        x = ctx.m + size + 48
        width = ctx.W - ctx.m - x
        hero = Stack(ctx).name(first.title, ctx.credit(first, t.text(72 * 0.45), width), width, 72, lines=3)
        hero.draw(x, top + (size - hero.height) / 2)
        ctx.rows(rest, ctx.m, top + size + 40, ctx.inner, bottom - top - size - 40, art=False, start=2, title_size=38)
        return
    size = 700
    left = (ctx.W - size) / 2
    ctx.art(first, left, y + 50, size)
    ctx.pill("#1", left + 28, y + 78, 28)
    about = ctx.credit(first, t.text(78 * 0.45), ctx.inner)
    y = Stack(ctx).name(first.title, about, ctx.inner, 78).draw(ctx.W / 2, y + 50 + size + 56, "center")
    if rest:
        c.line(ctx.m, y + 24, ctx.W - ctx.m, y + 24, t.fg, 2, opacity=0.18)
        ctx.rows(rest, ctx.m, y + 44, ctx.inner, bottom - y - 44, art=False, start=2, title_size=38)


@layout("top_songs", "receipt", "Receipt", Option("artist", "Artist"), Option("album", "Album"))
def songs_receipt(ctx: Ctx) -> None:
    ctx.background()
    d = ctx.d

    def details(song: Item) -> str:
        return " · ".join(filter(None, [song.subtitle if ctx.options["artist"] == "on" else None,
                                        song.album if ctx.options["album"] == "on" else None]))

    rows = [(f"{i + 1:02d} {s.title}", d.metric(s, short=True), details(s)) for i, s in enumerate(d.songs[:10])]
    receipt(ctx, "My top songs", [("Song" + (" · plays" if d.rank_by == "plays" else " · minutes"), rows)],
            [("Songs played", f"{d.song_count:,}"), ("Minutes", f"{d.minutes:,}")])


@layout("top_song", "cover", "Cover")
def song_cover(ctx: Ctx) -> None:
    d, song = ctx.d, ctx.d.songs[0]
    ctx.background()
    y = ctx.header("My top song")
    bottom = ctx.footer()
    if ctx.wide:
        size = bottom - y - 34
        ctx.art(song, ctx.m, y + 34, size)
        _beside(ctx, song, ctx.m + size + 64, y + 34 + size / 2)
        return
    words = Stack(ctx).name(song.title, song.subtitle, ctx.inner, ctx.s(92, 92, 84)).pill(d.metric(song), 28, 26)
    gap = ctx.s(60, 0, 52)
    size = min(ctx.inner, bottom - y - 40 - gap - words.height)
    ctx.art(song, (ctx.W - size) / 2, y + 40, size)
    if size < ctx.inner:
        words.draw(ctx.W / 2, y + 40 + size + gap, "center")
    else:
        words.draw(ctx.m, y + 40 + size + gap)


def _beside(ctx: Ctx, song: Item, x: float, middle: float) -> None:
    """The song's name and plays to the right of its picture, centred on it."""
    words = Stack(ctx).name(song.title, song.subtitle, ctx.W - ctx.m - x, 92, lines=4).pill(ctx.d.metric(song), 28, 30)
    words.draw(x, middle - words.height / 2)


# How much of the record the cover takes up (of its radius). Real labels are about a third;
# "full" is a picture disc.
COVER_SIZES = {"small": 0.36, "medium": 0.5, "large": 0.68, "full": 0.94}


@layout("top_song", "vinyl", "Vinyl", Option(
    "cover", "Cover size", "small", (("small", "Small"), ("medium", "Medium"), ("large", "Large"), ("full", "Full"))))
def song_vinyl(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    song = d.songs[0]
    cover = COVER_SIZES[ctx.options["cover"]]
    ctx.background()

    def record(cx: float, cy: float, r: float) -> None:
        c.backdrop.shadow(cx - r, cy - r + r * 0.05, 2 * r, 2 * r, blur=r * 0.12, alpha=0.6, round=True)
        c.circle(cx, cy, r, fill="#0E0E10")
        ctx.art(song, cx - r * cover, cy - r * cover, 2 * r * cover, round=True, shadow=False)
        # The grooves are around the label, and in the picture of a picture disc.
        for groove in (0.42 + i * 0.055 for i in range(10)):
            if groove > cover or cover > 0.9:
                c.circle(cx, cy, r * groove, stroke="#FFFFFF", stroke_width=1.5, opacity=0.07 if groove > cover else 0.16)
        c.path(f"M{cx - r * 0.7:.0f},{cy - r * 0.55:.0f} A{r * 0.9:.0f},{r * 0.9:.0f} 0 0 1 {cx + r * 0.2:.0f},{cy - r * 0.88:.0f}",
               stroke="#FFFFFF", width=r * 0.05, opacity=0.08, cap="round")
        c.circle(cx, cy, r * 0.035, fill=t.bg[0])

    y = ctx.header("My top song")
    bottom = ctx.footer()
    if ctx.wide:
        r = (bottom - y - 34) / 2
        record(ctx.m + r, y + 34 + r, r)
        _beside(ctx, song, ctx.m + 2 * r + 64, y + 34 + r)
        return
    words = Stack(ctx).name(song.title, song.subtitle, ctx.inner, ctx.s(88, 88, 84)).pill(d.metric(song), 28, 26)
    above, gap = ctx.s(60, 0, 40), ctx.s(70, 0, 52)
    r = min(430, (bottom - y - above - gap - words.height) / 2)
    record(ctx.W / 2, y + above + r, r)
    words.draw(ctx.W / 2, y + above + 2 * r + gap, "center")
