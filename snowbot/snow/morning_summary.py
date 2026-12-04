"""
Morning summary post: the resorts' own numbers for the resorts that publish them.

One public post (≤300 characters) with each resort's new snow and base depth
from its daily snow report, and its lifts and trails open or opening today.
Run once a morning by scripts/post_resort_summary.py.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from snowbot.snow.models import ResortReported
from snowbot.snow.resort_feed_client import FEEDS, LiftTrailStatus, ResortFeedClient

BLUESKY_LIMIT = 300

# Short names for the post, in display order
SHORT_NAMES = {
    ("Copper Mountain", "CO"): "Copper",
    ("Eldora", "CO"):          "Eldora",
    ("Snowbird", "UT"):        "Snowbird",
    ("Mt. Bachelor", "OR"):    "Mt. Bachelor",
}


def _resort_lines(name: str, rr: Optional[ResortReported], lt: Optional[LiftTrailStatus],
                  today: date) -> list[str]:
    if rr is None and lt is None:
        return []
    if rr is not None:
        new = f'{rr.new_24h_in:.0f}" new · ' if rr.new_24h_in is not None else ""
        line = f'{name}: {new}{rr.base_in:.0f}" base'
        published = datetime.fromisoformat(rr.published).date()
        if published != today:
            line += " (yesterday)" if (today - published).days == 1 else f" ({published:%b} {published.day})"
    else:
        line = f"{name}:"
    lines = [line]
    if lt is not None:
        if lt.lifts_today == 0 and lt.trails_today == 0:
            lines.append("  no lifts running today")
        else:
            lines.append(f"  {lt.lifts_today}/{lt.lifts_total} lifts · "
                         f"{lt.trails_today}/{lt.trails_total} trails")
    return lines


def build_summary(reports: dict[tuple[str, str], tuple[Optional[ResortReported], Optional[LiftTrailStatus]]],
                  today: date) -> Optional[str]:
    """
    The post text, or None when no resort has a report from the last few days
    (off-season, or every feed down): nothing worth posting.
    """
    if not any(rr for rr, _ in reports.values()):
        return None
    body: list[str] = []
    for key, name in SHORT_NAMES.items():
        rr, lt = reports.get(key, (None, None))
        lines = _resort_lines(name, rr, lt, today)
        if lines:
            body += lines
    text = "\n".join([
        f"🏔️ Resort snow reports, {today:%a %b} {today.day}",
        "",
        *body,
        "",
        "From the resorts' own reports.",
    ])
    if len(text) > BLUESKY_LIMIT:
        # Drop the footer, then lift lines, before ever cutting text mid-line
        text = text.rsplit("\n\n", 1)[0]
        if len(text) > BLUESKY_LIMIT:
            text = "\n".join(l for l in text.split("\n") if not l.startswith("  "))
    return text[:BLUESKY_LIMIT]


def fetch_all(client: Optional[ResortFeedClient] = None):
    client = client or ResortFeedClient()
    return {key: (client.fetch(*key), client.fetch_lift_trail(*key)) for key in FEEDS}
