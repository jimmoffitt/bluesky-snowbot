"""
Forecast post: the resorts with significant snow in the next few days.

Reads the 7-day forecasts the bot's hourly refresh caches for every resort in
the table (Open-Meteo model forecasts), adds up the next few days' snowfall,
and lists the resorts over a threshold, biggest first, in one ≤300-character
post. Run once a morning by scripts/post_forecast_summary.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

BLUESKY_LIMIT = 300
CM_PER_IN = 2.54

DEFAULT_DAYS = 3          # tomorrow and the two days after
DEFAULT_MIN_IN = 6.0      # "significant": 6" or more over those days


@dataclass
class ResortForecast:
    name: str
    state: str
    total_in: float


def short_name(display: str) -> str:
    """'Jackson Hole Mountain Resort' → 'Jackson Hole', 'Big Sky Resort' → 'Big Sky'."""
    return re.sub(r"\s+(Mountain Resort|Ski Resort|Alpine Resort|Resort)$", "", display)


def total_snow_in(forecast: list[dict], start: date, days: int) -> Optional[float]:
    """Forecast snowfall (inches) over `days` days from `start`, or None if any day is missing."""
    by_date = {d["date"]: d.get("snowfall_cm") or 0.0 for d in forecast}
    wanted = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    if not all(w in by_date for w in wanted):
        return None
    return sum(by_date[w] for w in wanted) / CM_PER_IN


def pick_resorts(forecasts: list[tuple[str, str, list[dict]]], today: date,
                 days: int = DEFAULT_DAYS, min_in: float = DEFAULT_MIN_IN) -> list[ResortForecast]:
    """Resorts at or over min_in in the next `days` days (from tomorrow), biggest first."""
    out = []
    for name, state, forecast in forecasts:
        total = total_snow_in(forecast, today + timedelta(days=1), days)
        if total is not None and total >= min_in:
            out.append(ResortForecast(name, state, total))
    return sorted(out, key=lambda r: -r.total_in)


def build_forecast_post(picked: list[ResortForecast], today: date,
                        days: int = DEFAULT_DAYS, min_in: float = DEFAULT_MIN_IN) -> Optional[str]:
    """The post text, or None when no resort is over the threshold."""
    if not picked:
        return None
    first, last = today + timedelta(days=1), today + timedelta(days=days)
    head = [
        "❄️ Snow on the way",
        f"{first:%a %b} {first.day} – {last:%a %b} {last.day}, model forecast",
        "",
    ]
    foot = ["", "DM me a resort for its 7-day forecast."]
    lines: list[str] = []
    for i, r in enumerate(picked):
        line = f'{short_name(r.name)}, {r.state}: {r.total_in:.0f}"'
        rest = len(picked) - i - 1
        more = [f'+{rest} more over {min_in:.0f}"'] if rest else []
        if len("\n".join(head + lines + [line] + more + foot)) > BLUESKY_LIMIT:
            lines.append(f'+{len(picked) - i} more over {min_in:.0f}"')
            break
        lines.append(line)
    return "\n".join(head + lines + foot)


def load_cached_forecasts(db, max_age_hours: float = 6) -> list[tuple[str, str, list[dict]]]:
    """(display, state, forecast days) for every resort with a recent cached report."""
    from snowbot.snow.resolver import _RESORTS, _entry_to_location
    out = []
    for entry in _RESORTS:
        loc = _entry_to_location(entry)
        cached = db.get_latest_snow(loc.lat, loc.lon, max_age_hours=max_age_hours)
        if cached:
            out.append((entry["display"], entry["state"], cached["report_json"].get("forecast", [])))
    return out
