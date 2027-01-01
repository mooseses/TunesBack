"""What every layout shares: the card's frame, artwork, and ranked rows."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional, Sequence

from PIL import Image

from ..canvas import Canvas
from ..data import CardData, Item
from ..fonts import FontSpec
from ..text import Block, Style, fit, fit_all
from ..themes import MONO, Theme

# For posts: 4:5 fills the most of a phone's feed, and 4:3 is the shape of the thumbnails that feeds make of a post's
# image, so nothing of it is cut off there.
FORMATS = {"story": (1080, 1920), "portrait": (1080, 1350), "landscape": (1440, 1080)}
ICON = Path(__file__).resolve().parent.parent.parent / "assets" / "icon.png"


@lru_cache(maxsize=1)
def _icon() -> Image.Image:
    return Image.open(ICON).convert("RGBA")


def luminance(color: str) -> float:
    """Perceived lightness of a #RRGGBB colour, 0 to 1."""
    r, g, b = (int(color.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def initial(text: str) -> str:
    for char in text or "":
        if char.isalnum():
            return char.upper()
    return "♪"


@dataclass
class Ctx:
    """Everything a layout draws with."""

    canvas: Canvas
    theme: Theme
    data: CardData
    rng: random.Random
    fmt: str
    options: dict[str, str] = field(default_factory=dict)  # the layout's own, every one of them

    def __post_init__(self) -> None:
        self.W, self.H = self.canvas.width, self.canvas.height
        self.wide = self.fmt == "landscape"  # content goes side by side
        self.short = self.fmt == "portrait"  # as narrow as a story, with two thirds of the room
        self.m = self.s(90, 76, 80)  # side margin
        self.top = self.s(150, 84, 96)
        self.inner = self.W - 2 * self.m
        self.mark = self.s(46, 38, 42)  # TunesBack's icon at the bottom
        self.mark_y = self.H - self.s(84, 60, 68) - self.mark
        self.bottom = self.mark_y - self.s(40, 28, 32)  # content stays above this

    # --- shortcuts ---

    @property
    def c(self) -> Canvas:
        return self.canvas

    @property
    def t(self) -> Theme:
        return self.theme

    @property
    def d(self) -> CardData:
        return self.data

    def s(self, story: float, wide: float, short: Optional[float] = None) -> float:
        """Pick a size for the current format: `wide` for 4:3, `short` for 4:5 (the story's when it fits there too)."""
        if self.wide:
            return wide
        return short if self.short and short is not None else story

    def background(self) -> None:
        self.theme.paint_background(self.canvas, self.rng, self.bottom + self.s(20, 12, 15))
        from .. import canvas
        if canvas.GUIDES:  # the content area every layout keeps to
            self.canvas.overlay.append(
                f'<rect x="{self.m}" y="{self.top}" width="{self.inner}" height="{self.bottom - self.top}" '
                'fill="none" stroke="#00E5FF" stroke-width="2" stroke-dasharray="12 8"/>')

    # --- frame ---

    def header(self, title: str, label: Optional[str] = None, y: Optional[float] = None,
               width: Optional[float] = None, align: str = "left") -> float:
        """A small label (the period, by default) above a headline. Returns the y below it."""
        y = self.top if y is None else y
        width = width or self.inner
        x = {"left": self.m, "center": self.W / 2, "right": self.W - self.m}[align]
        label_block = self.c.text(label if label is not None else self.d.period, x, y,
                                  self.t.small(self.s(30, 26, 28)), width, align=align)
        y += label_block.height + self.s(30, 22, 26)
        block = self.c.text(title, x, y, self.t.headline(self.s(104, 80, 92), max_lines=2), width, align=align)
        return y + block.height + block.descent

    def footer(self) -> float:
        """TunesBack's mark at the bottom. Returns the y content should stay above."""
        size, y = self.mark, self.mark_y
        self.c.image(_icon(), self.m, y, size, size, radius=size * 0.22)
        block = fit("TunesBack", self.t.title(self.s(30, 26, 28)), 300)
        self.c.draw_block(block, self.m + size + 16, y + (size - block.cap_height) / 2)
        return self.bottom

    # --- artwork ---

    def art(self, item: Optional[Item], x: float, y: float, w: float, h: Optional[float] = None,
            round: bool = False, radius: Optional[float] = None, shadow: bool = True) -> None:
        """An item's artwork, or a coloured tile with its initial when there is none."""
        h = w if h is None else h
        radius = self.t.radius * (w / 400) if radius is None else radius
        radius = min(radius, w / 2, h / 2)
        if shadow:
            self.c.backdrop.shadow(x, y + h * 0.04, w, h, radius, blur=w * 0.08,
                                   alpha=0.55 if self.t.dark else 0.22, round=round)
        img = self.d.art(item)
        if img is not None:
            self.c.image(img, x, y, w, h, radius=radius, round=round)
            return
        fill = self.c.linear([(0, self.t.accent, 1), (1, self.t.accent2, 1)], 0, 0, 1, 1)
        if round:
            self.c.circle(x + w / 2, y + h / 2, min(w, h) / 2, fill=fill)
        else:
            self.c.rect(x, y, w, h, fill=fill, radius=radius)
        letter = Style(self.t.display, min(w, h) * 0.5, self.t.on_accent, opacity=0.9)
        block = fit(initial(item.title if item else ""), letter, w)
        self.c.draw_block(block, x + w / 2, y + h / 2 - block.cap_height / 2, align="center")

    def pill(self, text: str, x: float, y: float, size: float, align: str = "left",
             fill: Optional[str] = None, color: Optional[str] = None) -> float:
        """Text in a rounded capsule; returns its width."""
        style = Style(self.t.label, size, color or self.t.on_accent, upper=self.t.label_upper,
                      tracking=0.06 if self.t.label_upper else 0)
        block = fit(text, style, self.inner)
        pad_x, height = size * 0.9, size * 2.1
        width = block.width + 2 * pad_x
        left = {"left": x, "center": x - width / 2, "right": x - width}[align]
        self.c.rect(left, y, width, height, fill=fill or self.t.accent, radius=height / 2)
        self.c.draw_block(block, left + pad_x, y + (height - block.cap_height) / 2)
        return width

    def credit(self, item: Item, style: Style, width: float) -> str:
        """Whose it is and how often it was played. A long name is cut short, so that the plays still fit."""
        metric = self.d.metric(item)
        if not item.subtitle:
            return metric
        smallest = style.but(size=style.size * 0.85, min_size=style.size * 0.85)
        full = f"{item.subtitle} · {metric}"
        if len(fit(full, smallest, width).lines[0]) == len(" ".join(full.split())):
            return full
        name = fit(item.subtitle, smallest, width - fit(f" · {metric}", smallest, width).width - smallest.size * 0.3)
        return f"{name.lines[0]} · {metric}"

    # --- lists ---

    def rows(self, items: Sequence[Item], x: float, y: float, w: float, h: float, *, art: bool = True,
             start: int = 1, title_size: float = 0, metric: bool = True, slots: int = 0, share: float = 0.3) -> None:
        """Numbered rows (rank, artwork, title, subtitle, metric), close together, in the box.

        They shrink to fit its height. When it's taller than they need, `share` of the empty room goes
        above them. `slots` leaves room for more rows than there are, to line up with the list beside it.
        """
        if not items:
            return
        slots = max(slots, len(items))
        room = h / slots
        if art:
            art_size = min(room * 0.84, self.s(200, 120, 170))
            row = min(room, art_size * 1.2)
            title_size = title_size or art_size * 0.28
        else:
            art_size, row = 0.0, min(room, title_size * 2.8)
        sub_size = title_size * 0.72
        num_w = title_size * 1.6
        text_x = x + num_w + 6 + (art_size + self.s(30, 24) if art else 0)
        # Beside a cover there's room for a title on two lines.
        titles = fit_all([i.title for i in items], self.t.title(title_size, max_lines=2 if art else 1), x + w - text_x)
        sub_style = self.t.text(sub_size)
        subs = fit_all([self.credit(i, sub_style, x + w - text_x) if metric else i.subtitle or "" for i in items],
                       sub_style, x + w - text_x)
        y = place(y, y + h, row * slots, share)
        for i, (item, title, sub) in enumerate(zip(items, titles, subs)):
            top = y + i * row
            number = fit(str(start + i), self.t.number(title_size * 1.15), num_w)
            self.c.draw_block(number, x, top + row / 2 - number.cap_height / 2)
            if art:
                self.art(item, x + num_w + 6, top + (row - art_size) / 2, art_size, shadow=False)
            lines = [block for block in (title, sub) if block.lines]
            gap = title_size * 0.42
            ty = top + (row - sum(b.height for b in lines) - gap * (len(lines) - 1)) / 2
            for block in lines:
                self.c.draw_block(block, text_x, ty)
                ty += block.height + gap


def place(top: float, bottom: float, height: float, share: float = 0.5) -> float:
    """Where a block of this height starts between `top` and `bottom`, with `share` of the empty room above it."""
    return top + max(0.0, bottom - top - height) * share


class Stack:
    """Lines of text and pills below each other, measured before they're drawn, so they can be centred beside a picture."""

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.height = 0.0  # from the top of the first to the bottom of the last
        self._hang = 0.0  # room for the last line's descenders
        self._parts: list[tuple[float, Callable[[float, float, str], object]]] = []

    def _add(self, gap: float, height: float, hang: float, draw: Callable[[float, float, str], object]) -> "Stack":
        top = self.height + self._hang + gap if self._parts else 0.0
        self._parts.append((top, draw))
        self.height, self._hang = top + height, hang
        return self

    def text(self, text: Optional[str], style: Style, width: float, gap: float = 0.0) -> "Stack":
        block = fit(text or "", style, width)
        if not block.lines:
            return self
        return self._add(gap, block.height, block.descent, lambda x, y, align: self.ctx.c.draw_block(block, x, y, align))

    def name(self, title: str, subtitle: Optional[str], width: float, size: float, lines: int = 2) -> "Stack":
        """A big title (wrapping) and a subtitle below it."""
        self.text(title, self.ctx.t.headline(size, max_lines=lines), width)
        return self.text(subtitle, self.ctx.t.text(size * 0.45, fill=self.ctx.t.fg, opacity=0.85), width, size * 0.25)

    def pill(self, text: str, size: float, gap: float = 0.0) -> "Stack":
        return self._add(gap, size * 2.1, 0.0, lambda x, y, align: self.ctx.pill(text, x, y, size, align))

    def draw(self, x: float, y: float, align: str = "left") -> float:
        """Returns the y below it all."""
        for top, draw in self._parts:
            draw(x, y + top, align)
        return y + self.height + self._hang


# ---------- receipts ----------

def receipt(ctx: Ctx, title: str, sections: Sequence[tuple[str, Sequence[tuple[str, str, str]]]],
            totals: Sequence[tuple[str, str]]) -> None:
    """A till receipt: paper in the theme's text colour, monospaced print in its background colour.

    A section's rows are (text, number, a line of details below it or "").
    """
    c, t = ctx.c, ctx.t
    paper = t.fg
    ink = t.bg[0] if abs(luminance(t.bg[0]) - luminance(paper)) > 0.5 else ("#141414" if luminance(paper) > 0.5 else "#F4F4F4")
    mono, bold = FontSpec(MONO), FontSpec(MONO, 700)
    barcode = ctx.s(110, 60, 70)
    highest = ctx.s(150, 60, 70)
    room = ctx.bottom - highest - ctx.s(40, 24, 24)

    # The largest print that fits every row, within reason; then only as many rows as fit.
    size = ctx.s(30, 25, 28)
    while True:
        line, detail = size * ctx.s(1.62, 1.55, 1.55), size * 1.2
        pad = size * 1.85
        fixed = line * (4.2 + 2 * len(sections) + 1 + len(totals)) + size * 1.6 + barcode + pad
        heights = [[line + (detail if row[2] else 0) for row in rows] for _heading, rows in sections]
        if fixed + sum(map(sum, heights)) <= room or size <= ctx.s(27, 20, 22):
            break
        size -= 0.5
    share = (room - fixed) / max(1, len(sections))
    kept = [(heading, list(rows)[: max(1, sum(sum(h[:n + 1]) <= share for n in range(len(h))))])
            for (heading, rows), h in zip(sections, heights)]
    height = fixed + sum(sum(h[:len(rows)]) for (_heading, rows), h in zip(kept, heights))
    w = ctx.s(ctx.inner - 40, size * 30, size * 30)
    x = (ctx.W - w) / 2
    inner_x, inner_w = x + pad, w - 2 * pad
    top = place(highest, highest + room, height)
    bottom = top + height

    # Paper with a torn (zig-zag) bottom edge.
    teeth = 24
    tooth = w / teeth
    edge = " ".join(f"L{x + w - tooth * (i + 0.5):.1f},{bottom + tooth * 0.5:.1f} L{x + w - tooth * (i + 1):.1f},{bottom:.1f}"
                    for i in range(teeth))
    c.backdrop.shadow(x, top + 12, w, height, 4, blur=50, alpha=0.5 if t.dark else 0.25)
    c.path(f"M{x:.1f},{top:.1f} L{x + w:.1f},{top:.1f} L{x + w:.1f},{bottom:.1f} {edge} Z", fill=paper)

    y = top + pad

    def text(value: str, x0: float, width: float, align: str = "left", font: FontSpec = mono, scale: float = 1.0,
             opacity: float = 1.0) -> Block:
        # A till prints in one size: what's too long is cut short.
        style = Style(font, size * scale, ink, opacity, min_size=size * scale, upper=True)
        return c.text(value, x0, y, style, width, align=align)

    def rule() -> None:
        c.line(inner_x, y + size * 0.4, inner_x + inner_w, y + size * 0.4, ink, 2, dash="10 8", cap="butt")

    text("TunesBack", inner_x + inner_w / 2, inner_w, "center", bold, 1.4)
    y += line * 1.4
    text(title, inner_x + inner_w / 2, inner_w, "center")
    y += line
    text(ctx.d.period_long, inner_x + inner_w / 2, inner_w, "center", scale=0.8)
    y += line
    for heading, rows in kept:
        rule()
        y += line
        text(heading, inner_x, inner_w, font=bold)
        y += line
        for left, right, details in rows:
            right_w = len(right) * size * 0.62 + size
            text(left, inner_x, inner_w - right_w)
            text(right, inner_x + inner_w, right_w, "right")
            if details:
                y += detail
                indent = size * 0.6 * 3  # below the name, past its number
                text(details, inner_x + indent, inner_w - indent - right_w, scale=0.8, opacity=0.75)
            y += line
    rule()
    y += line
    for left, right in totals:
        text(left, inner_x, inner_w * 0.6, font=bold)
        text(right, inner_x + inner_w, inner_w * 0.4, "right", bold)
        y += line
    # A barcode drawn from the period's numbers.
    y += size * 0.6
    rng = random.Random(repr(ctx.d.fingerprint()))
    bx = inner_x
    while bx < inner_x + inner_w - 8:
        bw = rng.choice((3, 3, 5, 8))
        c.rect(bx, y, bw, barcode, fill=ink)
        bx += bw + rng.choice((3, 5, 6))
    y += barcode + size
    text("Thanks for listening", inner_x + inner_w / 2, inner_w, "center", scale=0.8)
