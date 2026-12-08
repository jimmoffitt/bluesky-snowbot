"""
Forecast post: the resorts with significant snow in the next few days.

Reads the 7-day forecasts the bot's hourly refresh caches for every resort in
the table (Open-Meteo model forecasts), adds up the next few days' snowfall,
and lists the resorts over a threshold, biggest first, in a thread of
≤300-character posts. Run once a morning by scripts/post_forecast_summary.py.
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


MAX_POSTS = 6     # a thread longer than this ends with "+N more"


def build_forecast_posts(picked: list[ResortForecast], today: date,
                         days: int = DEFAULT_DAYS, min_in: float = DEFAULT_MIN_IN,
                         max_posts: int = MAX_POSTS) -> list[str]:
    """
    The post thread: every resort over the threshold, biggest first, split
    across as many ≤300-character posts as it takes (up to max_posts; past
    that the last post ends with "+N more"). Empty when no resort qualifies.
    """
    if not picked:
        return []
    first, last = today + timedelta(days=1), today + timedelta(days=days)
    span = f"{first:%a %b} {first.day} – {last:%a %b} {last.day}"
    head = ["❄️ Snow on the way", f"{span}, model forecast", ""]
    foot = ["", "DM me a resort for its 7-day forecast."]
    lines = [f'{short_name(r.name)}, {r.state}: {r.total_in:.0f}"' for r in picked]

    def fits(post_lines):
        return len("\n".join(post_lines)) <= BLUESKY_LIMIT

    more_room = [f'+{len(lines)} more over {min_in:.0f}"']   # widest "+N more" line
    posts: list[list[str]] = []
    i = 0
    while i < len(lines):
        n = len(posts) + 1
        last_allowed = n == max_posts
        cur = list(head) if n == 1 else [f"❄️ Snow on the way, continued ({n})", ""]
        # The last allowed post keeps room for "+N more" and the footer
        reserve = more_room + foot if last_allowed else []
        start_i = i
        while i < len(lines) and fits(cur + [lines[i]] + (reserve if i < len(lines) - 1 else [])):
            cur.append(lines[i])
            i += 1
        if i == start_i:                       # can't happen with real resort names
            break
        posts.append(cur)
        if last_allowed and i < len(lines):
            cur.append(f'+{len(lines) - i} more over {min_in:.0f}"')
            break
    # The footer goes on the last post, or a post of its own if it won't fit
    if fits(posts[-1] + foot):
        posts[-1] += foot
    else:
        posts.append(foot[1:])
    return ["\n".join(p) for p in posts]


# Ski seasons, as (month, day) start and end, generous at both ends so early
# openers (October in Colorado) and late closers (June at Mammoth) still count.
# Southern Hemisphere resorts (New Zealand) run roughly June to October.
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
