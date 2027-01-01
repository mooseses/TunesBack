"""Top artists."""
from __future__ import annotations

from ..registry import layout
from ..text import fit
from .base import Ctx, Stack, place


@layout("top_artists", "billboard", "Billboard")
def artists_billboard(ctx: Ctx) -> None:
    """Names in big type, getting smaller down the list, stacked closely, a little above the middle of the card."""
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    y = ctx.header("My top artists")
    bottom = ctx.footer()
    artists = d.artists[:5]
    sizes = [150 * k for k in (1, 0.8, 0.68, 0.6, 0.54)]
    indent = 64
    # How often they were played goes below the name, or at the end of its line on a wide card.
    metrics = [fit(d.metric(a), t.text(ctx.s(30, 32)), ctx.inner / 3) for a in artists]
    width = ctx.inner - indent - (max(m.width for m in metrics) + 50 if ctx.wide else 0)
    gap, under = ctx.s(34, 56), 10
    area_top = y + ctx.s(40, 34)
    area = bottom - area_top

    def measure(scale: float) -> list[tuple]:
        rows, limit = [], sizes[0]
        for i, (artist, metric) in enumerate(zip(artists, metrics)):
            # A long name is set smaller, and those after it are never in bigger type.
            limit = min(limit, sizes[i] * scale)
            name = fit(artist.title, t.headline(limit, fill=t.accent if i == 0 else t.fg, min_size=limit * 0.5), width)
            limit = name.size
            rows.append((name, metric, name.height + (0 if ctx.wide else name.descent + under + metric.height + metric.descent)))
        return rows

    rows = measure(1)
    total = sum(r[2] for r in rows) + gap * (len(rows) - 1)
    if total > area:
        rows = measure(max(0.5, area / total * 0.97))
        total = sum(r[2] for r in rows) + gap * (len(rows) - 1)
    top = place(area_top, bottom, total, ctx.s(0.3, 0.45))
    for i, (name, metric, height) in enumerate(rows):
        c.text(f"{i + 1}", ctx.m, top, t.small(30, fill=t.accent), indent - 10)
        c.draw_block(name, ctx.m + indent, top)
        if ctx.wide:
            c.draw_block(metric, ctx.W - ctx.m, top + name.height, align="right", anchor="baseline")
        else:
            c.draw_block(metric, ctx.m + indent, top + name.height + name.descent + under)
        top += height + gap


@layout("top_artists", "spotlight", "Spotlight")
def artists_spotlight(ctx: Ctx) -> None:
    """The #1 artist large, and the next ones in a short list."""
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    first, rest = d.artists[0], d.artists[1:5]
    y = ctx.header("My top artist")
    bottom = ctx.footer()
    if ctx.wide:
        top = y + 34
        size = bottom - top
        ctx.art(first, ctx.m, top, size, round=True)
        x = ctx.m + size + 64
        width = ctx.W - ctx.m - x
        hero = Stack(ctx).text(first.title, t.headline(104, max_lines=2), width).pill(d.metric(first), 28, 24)
        row = 88
        top = place(top, bottom, hero.height + (78 + len(rest) * row if rest else 0))
        hero.draw(x, top)
        if rest:
            top += hero.height + 48
            c.line(x, top, ctx.W - ctx.m, top, t.fg, 2, opacity=0.18)
            ctx.rows(rest, x, top + 30, width, min(len(rest) * row, bottom - top - 30), art=False, start=2, title_size=34)
        return
    title, row = 38, ctx.s(92, 0, 80)
    hero = Stack(ctx).text(first.title, t.headline(ctx.s(120, 0, 104), max_lines=2), ctx.inner).pill(d.metric(first), 28, ctx.s(32, 0, 26))
    columns = [rest[:2], rest[2:4]]
    listed = max(len(col) for col in columns)
    under, over, below = ctx.s(64, 0, 48), ctx.s(60, 0, 44), ctx.s(38, 0, 26)  # the picture, and the line over the list
    words = under + hero.height + (over + below + listed * row if rest else 0)
    above = ctx.s(48, 0, 36)
    size = min(560, bottom - y - above - words)
    top = y + max(above, (bottom - y - size - words) / 2)
    ctx.art(first, (ctx.W - size) / 2, top, size, round=True)
    top = hero.draw(ctx.W / 2, top + size + under, "center")
    if rest:
        top += over
        c.line(ctx.m, top, ctx.W - ctx.m, top, t.fg, 2, opacity=0.18)
        top += below
        half = (ctx.inner - 40) / 2
        for i, col in enumerate(columns):
            ctx.rows(col, ctx.m + i * (half + 40), top, half, listed * row, art=False, start=2 + i * 2, slots=listed,
                     title_size=title, metric=False)
