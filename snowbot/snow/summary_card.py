"""
The two morning posts as images, in one style:

- render_card: the resort snow reports (8:15), a table of each resort's new
  snow, base, and lifts and trails open today, with the resorts credited.
- render_forecast_card: snow on the way (6:00), the resorts with the most
  forecast snow over the next few days, per day and in total.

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


def _title_band(d: ImageDraw.ImageDraw, title: str, subtitle: str, note: str) -> None:
    d.rectangle((0, 0, WIDTH, TITLE_H), fill=BAND)
    d.text((PAD, 52), "❄", font=_font(64, bold=True), fill=ACCENT)
    d.text((PAD + 84, 50), title, font=_font(64, bold=True), fill=TEXT)
    d.text((PAD + 86, 134), subtitle, font=_font(34), fill=TEXT_2)
    _text_right(d, WIDTH - PAD, 146, note, _font(26), TEXT_2)


def _png(img: Image.Image) -> tuple[bytes, tuple[int, int]]:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), img.size


def render_card(rows: list[SummaryRow], today: date) -> tuple[bytes, tuple[int, int]]:
    """PNG bytes and (width, height)."""
    height = TITLE_H + HEAD_H + ROW_H * len(rows) + FOOT_H
    img = Image.new("RGB", (WIDTH, height), SURFACE)
    d = ImageDraw.Draw(img)
    _title_band(d, "Resort snow reports", f"{today:%A, %B} {today.day}", "Straight from the resorts")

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
    return _png(img)


# ----------------------------------------------------------------------
# Forecast card
# ----------------------------------------------------------------------

FC_MAX_ROWS = 12            # more than this: "+N more" in the footer (all are in the alt text)
FC_ROW_H = 92
FC_DAY_R = (720, 850, 980)  # right edges of the per-day columns
FC_BAR_X = 1060             # total: bar from here, its value just past the bar's end
FC_BAR_MAX = 320            # longest bar (the biggest total); leaves room for a 3-digit label
FC_NAME_W = 530             # room for name + region before the first day column
FAINT = "#b5b5b5"           # a day under half an inch
FC_BAR_H = 22


def render_forecast_card(picked: list, today: date, days: int = 3, min_in: float = 6.0,
                         max_rows: int = FC_MAX_ROWS) -> tuple[bytes, tuple[int, int]]:
    """
    picked: forecast_summary.ResortForecast, biggest first. A row per resort:
    name and region, inches per day, and the total as a bar (one blue, scaled
    to the biggest total) labeled at its end. PNG bytes and (width, height).
    """
    from datetime import timedelta
    shown, extra = picked[:max_rows], len(picked) - max_rows
    first, last = today + timedelta(days=1), today + timedelta(days=days)
    height = TITLE_H + HEAD_H + FC_ROW_H * len(shown) + FOOT_H
    img = Image.new("RGB", (WIDTH, height), SURFACE)
    d = ImageDraw.Draw(img)
    _title_band(d, "Snow on the way", f"{first:%a %b} {first.day} – {last:%a %b} {last.day}",
                f'Resorts with {min_in:.0f}"+ forecast')

    # Column heads: one per day (only for the default 3-day span), then the total
    y = TITLE_H + 28
    head = _font(22, bold=True)
    d.text((PAD, y), "RESORT", font=head, fill=TEXT_2)
    show_days = days == len(FC_DAY_R)
    if show_days:
        for i, x in enumerate(FC_DAY_R):
            _text_right(d, x, y, f"{first + timedelta(days=i):%a}".upper(), head, TEXT_2)
    d.text((FC_BAR_X, y), f"{days}-DAY TOTAL", font=head, fill=TEXT_2)

    top_total = max((r.total_in for r in shown), default=1) or 1
    y = TITLE_H + HEAD_H
    for r in shown:
        d.line((PAD, y, WIDTH - PAD, y), fill=RULE, width=2)
        base_y = y + FC_ROW_H // 2 + 14            # shared baseline for the row
        # Long names ("Hakuba Valley (Happo-One)") step down until they clear the day columns
        for size in (38, 34, 30, 27):
            name_font = _font(size, bold=True)
            w = d.textlength(r.short, font=name_font)
            if w + 14 + d.textlength(r.state, font=_font(26)) <= FC_NAME_W:
                break
        d.text((PAD, base_y), r.short, font=name_font, fill=TEXT, anchor="ls")
        d.text((PAD + w + 14, base_y), r.state, font=_font(26), fill=TEXT_2, anchor="ls")
        if show_days and len(r.days) == days:
            for x, v in zip(FC_DAY_R, r.days):
                if v >= 0.5:
                    d.text((x, base_y), f'{v:.0f}"', font=_font(34), fill=TEXT, anchor="rs")
                else:
                    d.text((x, base_y), "–", font=_font(34), fill=FAINT, anchor="rs")
        bar_w = max(FC_BAR_H, round(FC_BAR_MAX * r.total_in / top_total))
        bar_top = base_y - 13 - FC_BAR_H // 2
        d.rounded_rectangle((FC_BAR_X, bar_top, FC_BAR_X + bar_w, bar_top + FC_BAR_H),
                            radius=4, fill=ACCENT)
        d.text((FC_BAR_X + bar_w + 16, base_y), f'{r.total_in:.0f}"', font=_font(40, bold=True),
               fill=TEXT, anchor="ls")
        y += FC_ROW_H
    d.line((PAD, y, WIDTH - PAD, y), fill=RULE, width=2)

    more = f'  ·  +{extra} more resorts over {min_in:.0f}"' if extra > 0 else ""
    d.text((PAD, y + 40), f"DM me a resort for its 7-day forecast{more}", font=_font(28, bold=True), fill=TEXT)
    d.text((PAD, y + 84), "Model forecast: NOAA's National Blend of Models in the US, Open-Meteo elsewhere.",
           font=_font(24), fill=TEXT_2)
    _text_right(d, WIDTH - PAD, y + 84, "@snowbot.bsky.social", _font(24, bold=True), ACCENT)
    return _png(img)
