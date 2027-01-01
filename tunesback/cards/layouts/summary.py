"""The summary card: a bit of everything."""
from __future__ import annotations

from ..registry import layout
from ..text import fit, fit_all
from .base import Ctx, place, receipt


def _column(ctx: Ctx, heading: str, names: list[str], x: float, y: float, width: float, size: float) -> float:
    c, t = ctx.c, ctx.t
    head = c.text(heading, x, y, t.small(size * 0.62), width)
    y += head.height + size * 0.9
    for i, name in enumerate(fit_all(names, t.title(size), width - size * 1.3)):
        c.draw_block(fit(str(i + 1), t.number(size, fill=t.accent), size * 1.4), x, y)
        c.draw_block(name, x + size * 1.3, y)
        y += size * 1.75
    return y


@layout("summary", "classic", "Classic")
def summary_classic(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    y = ctx.header("My music")
    bottom = ctx.footer()
    hero = d.artists[0] if d.art(d.artists[0] if d.artists else None) else (d.albums[0] if d.albums else d.songs[0])
    artists = [a.title for a in d.artists[:5]]
    songs = [s.title for s in d.songs[:5]]
    top_genre = d.genres[0].title if d.genres else "—"

    def numbers(x: float, y: float, second: float, width: float, size: float, step: float = 0) -> None:
        """Minutes listened and the top genre, in one size (but for a very long genre): side by side, or `step` apart."""
        genre = fit(top_genre, t.headline(size, min_size=size * 0.5), width)
        size = max(genre.size, size * 0.7)
        for x, label, value in ((x, "Minutes listened", f"{d.minutes:,}"), (second, "Top genre", top_genre)):
            head = c.text(label, x, y, t.small(ctx.s(26, 23)), width)
            c.text(value, x, y + head.height + ctx.s(34, 30), t.headline(size, min_size=size * 0.5), width)
            y += step

    if ctx.wide:
        size = 524
        top = y + 34
        ctx.art(hero, ctx.m, top, size)
        half = (size - 40) / 2
        numbers(ctx.m, top + size + 48, ctx.m + half + 40, half, 84)
        x = ctx.m + size + 84
        width = ctx.W - ctx.m - x
        text = 38
        column = text * (0.44 + 0.9 + 4 * 1.75 + 0.7)  # heading and five names
        top = place(ctx.top, bottom, 2 * column + 70)
        _column(ctx, "Top artists", artists, x, top, width, text)
        _column(ctx, "Top songs", songs, x, top + column + 70, width, text)
        return
    if ctx.short:  # the numbers beside the picture, and both lists below
        top, size = y + 36, 420
        ctx.art(hero, ctx.m, top, size)
        x = ctx.m + size + 56
        width = ctx.W - ctx.m - x
        numbers(x, top + size / 2 - 150, x, width, 92, 190)
        top += size + 56
        half = (ctx.inner - 50) / 2
        _column(ctx, "Top artists", artists, ctx.m, top, half, 40)
        _column(ctx, "Top songs", songs, ctx.m + half + 50, top, half, 40)
        return
    size = 620
    ctx.art(hero, (ctx.W - size) / 2, y + 50, size)
    y += 50 + size + 80
    half = (ctx.inner - 50) / 2
    end = max(_column(ctx, "Top artists", artists, ctx.m, y, half, 42),
              _column(ctx, "Top songs", songs, ctx.m + half + 50, y, half, 42))
    numbers(ctx.m, end + 30, ctx.m + half + 50, half, 96)


@layout("summary", "receipt", "Receipt")
def summary_receipt(ctx: Ctx) -> None:
    ctx.background()
    d = ctx.d
    receipt(ctx, "My music", [
        ("Top artists", [(f"{i + 1:02d} {a.title}", d.metric(a, short=True), "") for i, a in enumerate(d.artists[:5])]),
        ("Top songs", [(f"{i + 1:02d} {s.title}", d.metric(s, short=True), "") for i, s in enumerate(d.songs[:5])]),
    ], [("Minutes", f"{d.minutes:,}"), ("Plays", f"{d.total_plays:,}")]
        + ([("Top genre", d.genres[0].title)] if d.genres else []))
