"""Cards from listening times: the clock, the months, streaks and discoveries."""
from __future__ import annotations

import math
from datetime import date, timedelta

from ..registry import layout
from ..text import fit, fit_all
from .base import Ctx, Stack, place

HOUR_LABELS = {0: "12am", 6: "6am", 12: "12pm", 18: "6pm"}
WEEKDAYS = ("M", "T", "W", "T", "F", "S", "S")
WEEKDAY_NAMES = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")


def _hour_name(hour: int) -> str:
    return f"{(hour % 12) or 12}{'am' if hour < 12 else 'pm'}"


def persona(hour: int) -> tuple[str, str]:
    """A name for when someone listens most, and a line about it."""
    if 5 <= hour < 11:
        return "Early bird", f"Your music peaks at {_hour_name(hour)}."
    if 11 <= hour < 17:
        return "Daytime listener", f"Your music peaks at {_hour_name(hour)}."
    if 17 <= hour < 22:
        return "Evening listener", f"Your music peaks at {_hour_name(hour)}."
    return "Night owl", f"Your music peaks at {_hour_name(hour)}."


def _values(ctx: Ctx, key: str) -> list[int]:
    data = ctx.d.timeline[key]
    return data["ms"] if ctx.d.rank_by == "time" else data["plays"]


def _week(ctx: Ctx, x: float, y: float, w: float, h: float) -> None:
    """Seven bars, Monday to Sunday, with the busiest one in the accent colour."""
    c, t = ctx.c, ctx.t
    values = _values(ctx, "weekdays")
    top = max(values) or 1
    slot = w / 7
    bar_w = slot * 0.56
    label = ctx.s(26, 20)
    peak = values.index(max(values))
    for i, value in enumerate(values):
        bx = x + i * slot + (slot - bar_w) / 2
        bh = max(bar_w * 0.4, (h - label * 2) * value / top)
        c.rect(bx, y + h - label * 2 - bh, bar_w, bh, fill=t.accent if i == peak else t.fg,
               opacity=1 if i == peak else 0.25, radius=bar_w * 0.3)
        c.text(WEEKDAYS[i], bx + bar_w / 2, y + h - label, t.small(label, fill=t.fg if i == peak else t.muted),
               slot, align="center")


def _peaks(ctx: Ctx, x: float, y: float, h: float) -> None:
    """Beside a wide card's chart: when the music peaks, the busiest day, and the week."""
    t = ctx.t
    week = _values(ctx, "weekdays")
    width = ctx.W - ctx.m - x
    words = Stack(ctx).text(persona(ctx.d.timeline["peak_hour"])[1], t.title(40), width)
    words.text(f"And {WEEKDAY_NAMES[week.index(max(week))]} are your busiest days.", t.text(28, max_lines=2, line_height=1.25),
               width, 14)
    chart = min(340, h - words.height - 60)
    top = place(y, y + h, words.height + 60 + chart)
    words.draw(x, top)
    _week(ctx, x, top + words.height + 60, width, chart)


@layout("clock", "dial", "Dial")
def clock_dial(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    peak = d.timeline["peak_hour"]
    name, line = persona(peak)
    y = ctx.header(name, label=f"When I listen · {d.period}")
    bottom = ctx.footer()
    values = _values(ctx, "hours")
    top = max(values) or 1
    label, away = ctx.s(26, 22), ctx.s(48, 42)  # the hours around the dial, and how far from it they are
    if ctx.wide:
        r = (bottom - y - 34) / 2 - away - label * 0.4
        cx, cy = ctx.m + 36 + away + r, y + 34 + (bottom - y - 34) / 2
    else:
        r = ctx.s(350, 0, 265)
        cx, cy = ctx.W / 2, y + ctx.s(100, 0, 84) + r
    inner = r * 0.36
    c.circle(cx, cy, r, fill=t.fg, opacity=0.06)
    for hour, value in enumerate(values):
        angle = (hour / 24) * math.tau - math.pi / 2
        length = inner + (r - inner) * (0.08 + 0.92 * value / top)
        width = math.tau * inner / 24 * 0.7
        x1, y1 = cx + math.cos(angle) * (inner + 8), cy + math.sin(angle) * (inner + 8)
        x2, y2 = cx + math.cos(angle) * length, cy + math.sin(angle) * length
        c.line(x1, y1, x2, y2, t.accent if hour == peak else t.fg, width, opacity=1 if hour == peak else 0.55)
    for hour, text in HOUR_LABELS.items():
        angle = (hour / 24) * math.tau - math.pi / 2
        block = fit(text, t.small(label), 120)
        c.draw_block(block, cx + math.cos(angle) * (r + away), cy + math.sin(angle) * (r + away) - block.cap_height / 2,
                     align="center")
    peak_block = fit(_hour_name(peak), t.number(inner * 0.62), inner * 1.6)
    c.draw_block(peak_block, cx, cy - peak_block.cap_height / 2, align="center")
    if ctx.wide:
        _peaks(ctx, cx + r + away + 90, y + 34, bottom - y - 34)
        return
    below = cy + r + ctx.s(120, 0, 92)
    c.text(line, ctx.m, below, t.text(40, fill=t.fg), ctx.inner)
    below += ctx.s(90, 0, 62)
    _week(ctx, ctx.m, below, ctx.inner, bottom - below)


@layout("clock", "bars", "Bars")
def clock_bars(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    peak = d.timeline["peak_hour"]
    name, line = persona(peak)
    y = ctx.header(name, label=f"When I listen · {d.period}")
    bottom = ctx.footer()
    values = _values(ctx, "hours")
    top = max(values) or 1
    chart_y = y + ctx.s(70, 50, 44)
    chart_h = ctx.s(560, bottom - chart_y - 50, 380)
    chart_w = ctx.s(ctx.inner, 740)
    slot = chart_w / 24
    for hour, value in enumerate(values):
        bh = max(6, chart_h * value / top)
        c.rect(ctx.m + hour * slot + slot * 0.15, chart_y + chart_h - bh, slot * 0.7, bh,
               fill=t.accent if hour == peak else t.fg, opacity=1 if hour == peak else 0.3, radius=slot * 0.2)
    for hour, label in HOUR_LABELS.items():
        c.text(label, ctx.m + hour * slot + slot * 0.15, chart_y + chart_h + 24, t.small(ctx.s(24, 22)), 120)
    if ctx.wide:
        _peaks(ctx, ctx.m + chart_w + 80, chart_y, bottom - chart_y)
        return
    y = chart_y + chart_h + ctx.s(110, 0, 92)
    c.text(line, ctx.m, y, t.title(44), ctx.inner)
    week = _values(ctx, "weekdays")
    day = WEEKDAY_NAMES[week.index(max(week))]
    c.text(f"And {day} are your busiest days.", ctx.m, y + 70, t.text(34), ctx.inner)
    y += ctx.s(170, 0, 134)
    _week(ctx, ctx.m, y, ctx.inner, bottom - y)


def _months(ctx: Ctx) -> list[dict]:
    return ctx.d.timeline["months"][-12:]


def _month_label(month: str, short: bool = True) -> str:
    year, number = month.split("-")
    return date(int(year), int(number), 1).strftime("%b" if short else "%B")


@layout("months", "rows", "Rows")
def months_rows(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    y = ctx.header("My year in months")
    bottom = ctx.footer()
    months = _months(ctx)
    key = "ms" if d.rank_by == "time" else "plays"
    top = max((m[key] for m in months), default=1) or 1
    row = (bottom - y - 20) / len(months)
    size = min(ctx.s(34, 28), row * ctx.s(0.42, 0.46))
    label_w = size * 2.6
    bar_x = ctx.m + label_w
    peak = max(months, key=lambda m: m[key])["month"]
    for i, month in enumerate(months):
        ry = y + 20 + i * row
        c.text(_month_label(month["month"]), ctx.m, ry + (row - size * 0.7) / 2, t.small(size * 0.8), label_w)
        bar_w = max(row * 0.2, (ctx.inner - label_w) * ctx.s(0.55, 0.7) * month[key] / top)
        bar_h = row * 0.56
        c.rect(bar_x, ry + (row - bar_h) / 2, bar_w, bar_h, fill=t.accent if month["month"] == peak else t.fg,
               opacity=1 if month["month"] == peak else 0.22, radius=bar_h / 3)
        if month.get("top_artist"):
            c.text(month["top_artist"], bar_x + bar_w + 18, ry + (row - size * 0.72) / 2,
                   t.title(size * 0.9, min_size=size * 0.9), ctx.W - ctx.m - (bar_x + bar_w + 18))


@layout("months", "grid", "Calendar")
def months_grid(ctx: Ctx) -> None:
    c, t, d = ctx.c, ctx.t, ctx.d
    ctx.background()
    y = ctx.header("My year in months")
    bottom = ctx.footer()
    months = _months(ctx)
    cols = ctx.s(3, 4)
    rows = math.ceil(len(months) / cols)
    gap = ctx.s(18, 14)
    cell_w = (ctx.inner - gap * (cols - 1)) / cols
    cell_h = min(cell_w * 1.15, (bottom - y - 30 - gap * (rows - 1)) / max(rows, 1))
    key = "ms" if d.rank_by == "time" else "plays"
    top = max((m[key] for m in months), default=1) or 1
    for i, month in enumerate(months):
        x = ctx.m + (i % cols) * (cell_w + gap)
        cy = y + 30 + (i // cols) * (cell_h + gap)
        share = month[key] / top
        c.rect(x, cy, cell_w, cell_h, fill=t.accent, opacity=0.12 + 0.88 * share, radius=ctx.s(22, 14))
        ink = t.on_accent if share > 0.55 else t.fg
        pad = 22
        c.text(_month_label(month["month"]), x + pad, cy + pad, t.small(24, fill=ink), cell_w - 2 * pad)
        if month.get("top_artist"):
            # From the bottom up: the plays, and above them the artist, on one line or two.
            base = cy + cell_h - pad
            plays = c.text(f"{month['plays']:,} play" + ("" if month["plays"] == 1 else "s"), x + pad, base,
                           t.text(22, fill=ink, opacity=0.8), cell_w - 2 * pad, anchor="bottom")
            artist = fit(month["top_artist"], t.title(ctx.s(34, 36), fill=ink, max_lines=2, min_size=26), cell_w - 2 * pad)
            c.draw_block(artist, x + pad, base - plays.height - 24, anchor="bottom")


def _streak_facts(ctx: Ctx) -> tuple[dict, str]:
    tl = ctx.d.timeline
    streak = tl["longest_streak"]
    start, end = date.fromisoformat(streak["start"]), date.fromisoformat(streak["end"])
    span = f"{start.day} {start:%b} – {end.day} {end:%b %Y}" if start != end else f"{start.day} {start:%b %Y}"
    return streak, span


def _streak_details(ctx: Ctx) -> list[tuple[str, str]]:
    """Days with music, and the busiest day."""
    tl = ctx.d.timeline
    busiest = date.fromisoformat(tl["busiest_day"]["date"])
    return [(f"{tl['days_active']:,}", f"of {tl['days']:,} days with music"),
            (f"{tl['busiest_day']['plays']:,}", f"plays on {busiest.day} {busiest:%b}, your busiest day")]


DETAILS_HEIGHT = 170  # of both, one below the other


def _draw_details(ctx: Ctx, top: float) -> None:
    c, t = ctx.c, ctx.t
    for value, label in _streak_details(ctx):
        v = c.text(value, ctx.m, top, t.headline(64, fill=t.accent), 300)
        c.text(label, ctx.m + v.width + 20, top + v.cap_height - 30 * 0.7, t.text(30), ctx.inner - v.width - 20)
        top += v.height + 50


@layout("streak", "big", "Big number")
def streak_big(ctx: Ctx) -> None:
    c, t = ctx.c, ctx.t
    streak, span = _streak_facts(ctx)
    ctx.background()
    y = ctx.header("My longest streak")
    bottom = ctx.footer()
    number = fit(f"{streak['days']}", t.number(ctx.s(480, 440)), ctx.inner * ctx.s(0.75, 0.56))
    words = Stack(ctx).text("days in a row", t.title(ctx.s(56, 54)), ctx.inner).text(span, t.text(ctx.s(34, 32)), ctx.inner, 24)
    block = number.height + 54 + words.height
    left = ctx.m - number.size * 0.03
    if ctx.wide:  # the details beside the number
        top = place(y + 20, bottom, block)
        c.draw_block(number, left, top)
        words.draw(ctx.m, top + number.height + 54)
        x = ctx.m + ctx.inner * 0.62
        details = Stack(ctx)
        for i, (value, label) in enumerate(_streak_details(ctx)):
            details.text(value, t.headline(100, fill=t.accent), ctx.W - ctx.m - x, 64 if i else 0)
            details.text(label, t.text(32, max_lines=2, line_height=1.25), ctx.W - ctx.m - x, 4)
        details.draw(x, top + (block - details.height) / 2)
        return
    top = place(y + 60, bottom, block + 90 + DETAILS_HEIGHT)
    c.draw_block(number, left, top)
    words.draw(ctx.m, top + number.height + 54)
    _draw_details(ctx, top + block + 90)


@layout("streak", "calendar", "Calendar")
def streak_calendar(ctx: Ctx) -> None:
    """Every day of the period as a square, filled in when there was music."""
    c, t, d = ctx.c, ctx.t, ctx.d
    tl = d.timeline
    streak, span = _streak_facts(ctx)
    ctx.background()
    y = ctx.header(f"{streak['days']} days in a row", label=f"My longest streak · {d.period}")
    bottom = ctx.footer()
    daily = tl["daily"]
    first = date.fromisoformat(min(daily))
    last = date.fromisoformat(max(daily))
    start = first - timedelta(days=first.weekday())
    weeks = (last - start).days // 7 + 1
    s_start, s_end = date.fromisoformat(streak["start"]), date.fromisoformat(streak["end"])
    peak = max(daily.values()) or 1
    # Weeks run across in bands of up to half a year, so the squares stay big enough to see.
    per_band = min(weeks, 27)
    bands = math.ceil(weeks / per_band)
    band_gap = ctx.s(50, 30)
    room_h = bottom - y - ctx.s(50, 34, 40) - ctx.s(450, 76, 340)  # the dates and details go below
    cell = min(ctx.inner / per_band, (room_h - band_gap * (bands - 1)) / (7 * bands))
    gap = cell * 0.18
    x0 = ctx.m
    calendar_h = bands * 7 * cell + (bands - 1) * band_gap
    after = ctx.s(50 + 24 + 90 + DETAILS_HEIGHT, 76)
    y0 = place(y + ctx.s(50, 34, 40), bottom, calendar_h + after, 0.3)
    day = start
    while day <= last:
        week, weekday = (day - start).days // 7, day.weekday()
        band, col = divmod(week, per_band)
        plays = daily.get(day.isoformat(), 0)
        in_streak = s_start <= day <= s_end
        opacity = 1 if in_streak else (0.12 + 0.55 * min(1, plays / peak) if plays else 0.06)
        c.rect(x0 + col * cell, y0 + band * (7 * cell + band_gap) + weekday * cell, cell - gap, cell - gap,
               fill=t.accent if in_streak else t.fg, opacity=opacity, radius=cell * 0.2)
        day += timedelta(days=1)
    below = y0 + calendar_h + ctx.s(50, 40)
    c.text(span, ctx.m, below, t.text(ctx.s(34, 30), fill=t.fg), ctx.inner / 2)
    if ctx.wide:
        value, label = _streak_details(ctx)[0]
        c.text(f"{value} {label}", ctx.m + per_band * cell - gap, below, t.text(30), ctx.inner / 2, align="right")
    else:
        _draw_details(ctx, below + 24 + 90)


def _found(ctx: Ctx) -> tuple[int, str]:
    """How many artists were new, and the word for them."""
    count = ctx.d.timeline["discoveries"]["artists"]
    return count, "artist" if count == 1 else "artists"


@layout("discoveries", "list", "List")
def discoveries_list(ctx: Ctx) -> None:
    c, t = ctx.c, ctx.t
    count, artists = _found(ctx)
    top_artists = ctx.d.timeline["discoveries"]["top"][:5]
    ctx.background()
    y = ctx.header("New to me")
    bottom = ctx.footer()
    left = ctx.s(ctx.inner, 480)
    words = Stack(ctx).text(f"{count:,}", t.number(ctx.s(220, 300, 190)), left)
    words.text(f"{artists} I heard for the first time", t.title(ctx.s(44, 42), max_lines=2, line_height=1.2), left, ctx.s(6, 0))
    size, row = ctx.s(56, 54, 50), ctx.s(146, 132, 118)
    x = ctx.s(ctx.m, ctx.m + left + 80)
    indent = size * 1.3
    names = fit_all([a["name"] for a in top_artists], t.headline(size), ctx.W - ctx.m - x - indent)
    list_h = len(names) * row - row * 0.4 if names else 0
    if ctx.wide:  # the list beside the number
        words.draw(ctx.m, place(y + 34, bottom, words.height))
        top = place(y + 34, bottom, list_h)
    else:
        gap = ctx.s(110, 0, 76)
        top = place(y + ctx.s(50, 0, 36), bottom, words.height + gap + list_h, 0.3)
        words.draw(ctx.m, top)
        top += words.height + gap
    for i, (artist, name) in enumerate(zip(top_artists, names)):
        c.text(f"{i + 1}", x, top, t.small(size * 0.55, fill=t.accent), 60)
        c.draw_block(name, x + indent, top)
        c.text(f"{artist['plays']:,} play" + ("" if artist["plays"] == 1 else "s"), x + indent,
               top + name.height + name.descent * 0.75 + size * 0.2, t.text(size * 0.5), ctx.W - ctx.m - x - indent)
        top += row


@layout("discoveries", "big", "Big number")
def discoveries_big(ctx: Ctx) -> None:
    t, found = ctx.t, ctx.d.timeline["discoveries"]
    count, artists = _found(ctx)
    ctx.background()
    y = ctx.header("New to me")
    bottom = ctx.footer()
    number = fit(f"{count:,}", t.number(ctx.s(460, 420)), ctx.inner)
    words = Stack(ctx).text(f"new {artists}", t.title(ctx.s(56, 54)), ctx.inner)
    if found["top"]:
        words.text(f"The one you played most: {found['top'][0]['name']}", t.text(34, fill=t.fg, max_lines=2), ctx.inner, 30)
    top = place(y + ctx.s(40, 20), bottom, number.height + 60 + words.height)
    ctx.c.draw_block(number, ctx.m - number.size * 0.03, top)
    words.draw(ctx.m, top + number.height + 60)
