"""
Forecast post: the resorts with significant snow in the next few days.

Reads the 7-day forecasts the bot's hourly refresh caches for every resort in
the table (Open-Meteo model forecasts), adds up the next few days' snowfall,
and lists the resorts over a threshold, biggest first: a table image
(summary_card.render_forecast_card) with every resort in its alt text, and a
short headline as the post text. Run once a morning by
scripts/post_forecast_summary.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

CM_PER_IN = 2.54

DEFAULT_DAYS = 3          # tomorrow and the two days after
DEFAULT_MIN_IN = 6.0      # "significant": 6" or more over those days


@dataclass
class ResortForecast:
    name: str
    state: str
    total_in: float
    days: list[float] = field(default_factory=list)    # inches per day, from tomorrow

    @property
    def short(self) -> str:
        return short_name(self.name)


def short_name(display: str) -> str:
    """'Jackson Hole Mountain Resort' → 'Jackson Hole', 'Big Sky Resort' → 'Big Sky'."""
    return re.sub(r"\s+(Mountain Resort|Ski Resort|Alpine Resort|Resort)$", "", display)


def daily_snow_in(forecast: list[dict], start: date, days: int) -> Optional[list[float]]:
    """Forecast snowfall (inches) for each of `days` days from `start`, or None if any day is missing."""
    by_date = {d["date"]: d.get("snowfall_cm") or 0.0 for d in forecast}
    wanted = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    if not all(w in by_date for w in wanted):
        return None
    return [by_date[w] / CM_PER_IN for w in wanted]


def total_snow_in(forecast: list[dict], start: date, days: int) -> Optional[float]:
    """Forecast snowfall (inches) over `days` days from `start`, or None if any day is missing."""
    per_day = daily_snow_in(forecast, start, days)
    return sum(per_day) if per_day is not None else None


def pick_resorts(forecasts: list[tuple[str, str, list[dict]]], today: date,
                 days: int = DEFAULT_DAYS, min_in: float = DEFAULT_MIN_IN) -> list[ResortForecast]:
    """Resorts at or over min_in in the next `days` days (from tomorrow), biggest first."""
    out = []
    for name, state, forecast in forecasts:
        per_day = daily_snow_in(forecast, today + timedelta(days=1), days)
        if per_day is not None and sum(per_day) >= min_in:
            out.append(ResortForecast(name, state, sum(per_day), per_day))
    return sorted(out, key=lambda r: -r.total_in)


def build_forecast_text(picked: list[ResortForecast], today: date, days: int = DEFAULT_DAYS) -> str:
    """The post text: a headline and the leader. The table is in the image."""
    first, last = today + timedelta(days=1), today + timedelta(days=days)
    text = f"❄️ Snow on the way, {first:%a %b} {first.day} – {last:%a %b} {last.day}"
    if picked:
        top = picked[0]
        text += f'\n{top.short}, {top.state} leads with {top.total_in:.0f}" in the forecast.'
    return text


def build_forecast_alt(picked: list[ResortForecast], today: date, days: int = DEFAULT_DAYS,
                       min_in: float = DEFAULT_MIN_IN) -> str:
    """Every resort over the threshold as text, for the image's alt text (≤2000 characters)."""
    first, last = today + timedelta(days=1), today + timedelta(days=days)
    lines = [f'Resorts with {min_in:.0f}" or more of snow forecast from {first:%A, %B} {first.day} '
             f'to {last:%A, %B} {last.day} (model forecast), biggest first.']
    for r in picked:
        per_day = ", ".join(f'{d:%a} {v:.0f}"' for d, v in
                            zip((first + timedelta(days=i) for i in range(days)), r.days))
        line = f'{r.short}, {r.state}: {r.total_in:.0f}"' + (f" ({per_day})" if per_day else "") + "."
        if len("\n".join(lines + [line])) > 1950:
            lines.append(f"And {len(picked) - (len(lines) - 1)} more.")
            break
        lines.append(line)
    return "\n".join(lines)


# Ski seasons, as (month, day) start and end, generous at both ends so early
# openers (October in Colorado) and late closers (June at Mammoth) still count.
# Southern Hemisphere resorts (New Zealand, Australia, South America) run roughly June to October.
NORTH_SEASON = ((10, 15), (6, 15))     # Oct 15 – Jun 15, across the new year
SOUTH_SEASON = ((6, 1), (10, 31))      # Jun 1 – Oct 31


def in_season(lat: float, day: date) -> bool:
    """
    Whether a resort at this latitude is in its ski season on `day`. A summer
    storm can drop real snow on a closed resort (Treble Cone, Dec 2026), but a
    "snow on the way" post for skiers shouldn't list it.
    """
    md = (day.month, day.day)
    if lat < 0:
        start, end = SOUTH_SEASON
        return start <= md <= end
    start, end = NORTH_SEASON
    return md >= start or md <= end


def load_cached_forecasts(db, today: Optional[date] = None,
                          max_age_hours: float = 6) -> list[tuple[str, str, list[dict]]]:
    """
    (display, state, forecast days) for every resort with a recent cached
    report. Given today, resorts out of season (see in_season) are left out.
    """
    from snowbot.snow.resolver import _RESORTS, _entry_to_location
    out = []
    for entry in _RESORTS:
        loc = _entry_to_location(entry)
        if today is not None and not in_season(loc.lat, today):
            continue
        cached = db.get_latest_snow(loc.lat, loc.lon, max_age_hours=max_age_hours)
        if cached:
            out.append((entry["display"], entry["state"], cached["report_json"].get("forecast", [])))
    return out
