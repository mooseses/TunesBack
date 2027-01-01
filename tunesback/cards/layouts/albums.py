"""Top albums."""
from __future__ import annotations

from ..registry import Option, layout
from .base import Ctx, place


@layout("top_albums", "grid", "Grid", Option("numbers", "Numbers on the covers", "on"))
def albums_grid(ctx: Ctx) -> None:
    """Four covers, and the top five in a list below them (beside them, on a wide card)."""
    ctx.background()
    y = ctx.header("My top albums")
    bottom = ctx.footer()
    albums = ctx.d.albums[:5]
    if ctx.short:
        _short_grid(ctx, y, bottom)
        return
    covers = albums[:4]
    columns = min(2, len(covers))
    lines = -(-len(covers) // columns)
    top = y + ctx.s(50, 34)
    gap = ctx.s(30, 24)
    across = ctx.s(ctx.inner, bottom - top)  # on a wide card the covers are a square block on the left
    size = (across - gap * (columns - 1)) / columns
    height = lines * size + gap * (lines - 1)
    top = ctx.s(top, place(top, bottom, height))
    for i, album in enumerate(covers):
        x, ay = ctx.m + (i % columns) * (size + gap), top + (i // columns) * (size + gap)
        ctx.art(album, x, ay, size)
        if ctx.options["numbers"] == "on":
            ctx.pill(str(i + 1), x + ctx.s(22, 18), ay + ctx.s(22, 18), ctx.s(26, 23))
    if ctx.wide:
        x = ctx.m + across + 60
        ctx.rows(albums, x, y + 34, ctx.W - ctx.m - x, bottom - y - 34, art=False, title_size=36, share=0.5)
    else:
        top += height + gap + 20
        ctx.rows(albums, ctx.m, top, ctx.inner, bottom - top, art=False, title_size=36)


def _short_grid(ctx: Ctx, y: float, bottom: float) -> None:
    """In 4:5, all five covers over the list: #1 large, and the others in a square beside it."""
    albums = ctx.d.albums[:5]
    gap, top = 20, y + 40
    half = (ctx.inner - gap) / 2
    if len(albums) == 5:
        small = (half - gap) / 2
        spots = [(ctx.m, top, half)] + [(ctx.m + half + gap + column * (small + gap), top + row * (small + gap), small)
                                        for row in (0, 1) for column in (0, 1)]
    else:  # too few for the square: a row of them
        size = min(half, (ctx.inner - gap * (len(albums) - 1)) / len(albums))
        spots = [(ctx.m + i * (size + gap), top, size) for i in range(len(albums))]
    for i, (album, (x, ay, size)) in enumerate(zip(albums, spots)):
        ctx.art(album, x, ay, size)
        if ctx.options["numbers"] == "on":
            ctx.pill(str(i + 1), x + 16, ay + 16, 26 if size == half else 21)
    top += spots[0][2] + 36
    ctx.rows(albums, ctx.m, top, ctx.inner, bottom - top, art=False, title_size=36)


@layout("top_albums", "stack", "Stack")
def albums_stack(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    y = ctx.header("My top albums")
    bottom = ctx.footer()
    albums = d.albums[:5]
    n = len(albums)
    if ctx.wide:
        size, dx, dy = 480, 56, 48
        x0, y0 = ctx.m, place(y + 34, bottom, size + dy * (n - 1))
    else:
        size, dx, dy = (372, 137, 20) if ctx.short else (560, 80, 60)
        x0, y0 = ctx.m + (ctx.inner - size - dx * (n - 1)) / 2, y + ctx.s(60, 0, 40)
    # Back to front: the last album is drawn first, #1 ends up on top.
    for i in range(n - 1, -1, -1):
        album = albums[i]
        ax, ay = x0 + dx * (n - 1 - i), y0 + dy * (n - 1 - i)
        img = d.art(album)
        if img is not None:
            c.image(img, ax, ay, size, size, radius=t.radius * size / 400, shadow=0.55 if t.dark else 0.3)
        else:
            ctx.art(album, ax, ay, size, shadow=False)
    if ctx.wide:
        x = x0 + size + dx * (n - 1) + 60
        ctx.rows(albums, x, y + 34, ctx.W - ctx.m - x, bottom - y - 34, art=False, title_size=36, share=0.5)
    else:
        list_top = y0 + size + dy * (n - 1) + ctx.s(50, 0, 36)
        ctx.rows(albums, ctx.m, list_top, ctx.inner, bottom - list_top, art=False, title_size=36)
