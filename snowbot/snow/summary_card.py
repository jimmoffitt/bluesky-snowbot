"""
The morning summary as an image: a table of each resort's new snow, base, and
lifts and trails open today, with the resorts credited at the bottom.

Rendered with Pillow at 1600 px wide (Bluesky shows it at ~600, so it stays
sharp), using DejaVu Sans bundled in snowbot/data/fonts (the Pi has no system
fonts). Light surface, text in two inks, one blue: the meters, and new snow of
6" or more.
"""

from __future__ import annotations

import io
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from snowbot.snow.morning_summary import SummaryRow

_FONTS = Path(__file__).resolve().parent.parent / "data" / "fonts"

WIDTH = 1600
PAD = 80

SURFACE = "#ffffff"
TEXT = "#191919"
TEXT_2 = "#666666"
RULE = "#e3e3e3"
ACCENT = "#257de0"          # blue: meter fill, big new snow
TRACK = "#dbe8f8"           # lighter step of the same blue: meter track
BAND = "#f3f7fc"            # header band

BIG_SNOW_IN = 6             # new snow at or above this is drawn in the accent

# Column anchors (x, at 1600 wide)
X_NEW_R = 760               # right edge of new snow
X_BASE_R = 980              # right edge of base
X_LIFTS = 1060              # left edge of lifts meter
X_TRAILS = 1320             # left edge of trails meter
METER_W = 200

TITLE_H = 210
HEAD_H = 70
ROW_H = 140
FOOT_H = 150


@lru_cache(maxsize=None)
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(_FONTS / name), size)


def _text_right(draw: ImageDraw.ImageDraw, x_right: int, y: int, text: str, font, fill) -> None:
    draw.text((x_right, y), text, font=font, fill=fill, anchor="ra")


def _meter(draw: ImageDraw.ImageDraw, x: int, y: int, count: tuple[int, int]) -> None:
    """'8 of 23' over a thin bar, fill on a lighter track of the same blue."""
    n, total = count
    draw.text((x, y), f"{n}", font=_font(40, bold=True), fill=TEXT)
    w = draw.textlength(f"{n}", font=_font(40, bold=True))
    draw.text((x + w + 10, y + 12), f"of {total}", font=_font(26), fill=TEXT_2)
    bar_y = y + 62
    draw.rounded_rectangle((x, bar_y, x + METER_W, bar_y + 10), radius=5, fill=TRACK)
    if total and n:
        fill_w = max(10, round(METER_W * min(n, total) / total))
        draw.rounded_rectangle((x, bar_y, x + fill_w, bar_y + 10), radius=5, fill=ACCENT)


def render_card(rows: list[SummaryRow], today: date) -> tuple[bytes, tuple[int, int]]:
    """PNG bytes and (width, height)."""
    height = TITLE_H + HEAD_H + ROW_H * len(rows) + FOOT_H
    img = Image.new("RGB", (WIDTH, height), SURFACE)
    d = ImageDraw.Draw(img)

    # Title band
    d.rectangle((0, 0, WIDTH, TITLE_H), fill=BAND)
    d.text((PAD, 52), "❄", font=_font(64, bold=True), fill=ACCENT)
    d.text((PAD + 84, 50), "Resort snow reports", font=_font(64, bold=True), fill=TEXT)
    d.text((PAD + 86, 134), f"{today:%A, %B} {today.day}", font=_font(34), fill=TEXT_2)
    _text_right(d, WIDTH - PAD, 146, "Straight from the resorts", _font(26), TEXT_2)

    # Column heads
    y = TITLE_H + 28
    head = _font(22, bold=True)
    d.text((PAD, y), "RESORT", font=head, fill=TEXT_2)
    _text_right(d, X_NEW_R, y, "NEW SNOW", head, TEXT_2)
    _text_right(d, X_BASE_R, y, "BASE", head, TEXT_2)
    d.text((X_LIFTS, y), "LIFTS TODAY", font=head, fill=TEXT_2)
    d.text((X_TRAILS, y), "TRAILS TODAY", font=head, fill=TEXT_2)

    # Rows
    y = TITLE_H + HEAD_H
    for row in rows:
        d.line((PAD, y, WIDTH - PAD, y), fill=RULE, width=2)
        top = y + 30
        d.text((PAD, top + 40), row.name, font=_font(44, bold=True), fill=TEXT, anchor="ls")
        sub = row.report_note or row.state
        d.text((PAD, top + 52), sub, font=_font(24), fill=TEXT_2)

        base_y = top + 44           # shared baseline for the row's numbers
        if row.new_in is None:
            d.text((X_NEW_R, base_y), "—", font=_font(52), fill=TEXT_2, anchor="rs")
        else:
            big = row.new_in >= BIG_SNOW_IN
            d.text((X_NEW_R, base_y), f'{row.new_in:.0f}"', font=_font(60 if big else 52, bold=True),
                   fill=ACCENT if big else (TEXT if row.new_in >= 1 else TEXT_2), anchor="rs")
        d.text((X_BASE_R, base_y), f'{row.base_in:.0f}"' if row.base_in is not None else "—",
               font=_font(52), fill=TEXT, anchor="rs")

        if row.closed_today:
            d.text((X_LIFTS, top + 10), "No lifts running today", font=_font(32), fill=TEXT_2)
        elif row.lifts is not None:
            _meter(d, X_LIFTS, top, row.lifts)
            _meter(d, X_TRAILS, top, row.trails)
        else:
            d.text((X_LIFTS, top + 10), "—", font=_font(32), fill=TEXT_2)
        y += ROW_H
    d.line((PAD, y, WIDTH - PAD, y), fill=RULE, width=2)

    # Credit
    names = [r.name for r in rows]
    names_str = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " & " + names[-1]
    d.text((PAD, y + 40), f"Thank you, {names_str}, for publishing your snow reports!",
           font=_font(28, bold=True), fill=TEXT)
    d.text((PAD, y + 84), "Numbers as each resort reported them. Most resorts don't share theirs.",
           font=_font(24), fill=TEXT_2)
    _text_right(d, WIDTH - PAD, y + 84, "@snowbot.bsky.social", _font(24, bold=True), ACCENT)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), (WIDTH, height)
