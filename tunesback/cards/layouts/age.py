"""Listening age."""
from __future__ import annotations

from datetime import date

from ..registry import layout
from ..text import fit
from .base import Ctx, Stack, place


@layout("listening_age", "big", "Big number")
def age_big(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    age = d.listening_age
    ctx.background()
    y = ctx.header("My listening age", label="All time")
    bottom = ctx.footer()
    number = fit(str(age["age"]), t.number(ctx.s(560, 620)), ctx.s(ctx.inner, ctx.inner * 0.55))
    left = ctx.m - number.size * 0.04
    era = age["era_label"][:1].lower() + age["era_label"][1:]
    x = ctx.s(ctx.m, left + number.width + 80)
    width = ctx.W - ctx.m - x
    words = Stack(ctx).text(f"Into the music of the {era}", t.title(ctx.s(56, 58), max_lines=3), width)
    words.text(f"You played the most music released between {age['era_start']} and {age['era_end']}. "
               "That's how old you'd be if you were 18 back then.",
               t.text(ctx.s(32, 32), max_lines=6, line_height=1.35), width, 30)
    if ctx.wide:  # the words beside the number, centred on it
        top = place(y + 20, bottom, number.height)
        c.draw_block(number, left, top)
        words.draw(x, top + (number.height - words.height) / 2)
        return
    top = place(y + 30, bottom, number.height + 70 + words.height)
    c.draw_block(number, left, top)
    words.draw(ctx.m, top + number.height + 70)


@layout("listening_age", "era", "Timeline")
def age_era(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    age = d.listening_age
    ctx.background()
    y = ctx.header("My listening age", label="All time")
    bottom = ctx.footer()
    head = Stack(ctx).text(age["era_label"], t.headline(ctx.s(200, 170)), ctx.inner)
    head.pill(f"Listening age {age['age']}", ctx.s(30, 28), ctx.s(40, 30))
    note = fit(f"Most of what you played came out between {age['era_start']} and {age['era_end']}.",
               t.text(32, max_lines=3, line_height=1.3), ctx.inner)
    band_h, above, tick, below = ctx.s(220, 130, 180), ctx.s(130, 60, 90), ctx.s(26, 24), ctx.s(80, 44, 60)
    height = head.height + above + band_h + 24 + tick + below + note.height
    top = place(y + ctx.s(70, 34, 40), bottom, height, 0.35)
    top = head.draw(ctx.m, top) + above
    # A ruler of decades with the era marked on it; the years below its ends stay within the margins.
    first = (min(age["era_start"], date.today().year - 40) // 10) * 10
    last = (date.today().year // 10 + 1) * 10
    inset = fit("'00", t.small(tick), 120).width / 2
    ruler_y = top + band_h / 2
    span = last - first
    x_of = lambda year: ctx.m + inset + (year - first) / span * (ctx.inner - 2 * inset)
    c.rect(x_of(age["era_start"]), top, max(12, x_of(age["era_end"] + 1) - x_of(age["era_start"])),
           band_h, fill=t.accent, radius=ctx.s(18, 14))
    c.line(x_of(first), ruler_y, x_of(last), ruler_y, t.fg, 3, opacity=0.5)
    for decade in range(first, last + 1, 10):
        x = x_of(decade)
        c.line(x, ruler_y - 18, x, ruler_y + 18, t.fg, 3, opacity=0.6)
        c.text(f"'{str(decade)[-2:]}", x, top + band_h + 24, t.small(tick), 120, align="center")
    c.draw_block(note, ctx.m, top + band_h + 24 + tick + below)
