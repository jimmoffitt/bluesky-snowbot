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


def post_length(text: str) -> int:
    """
    Length as Bluesky counts it (graphemes), close enough for this post: an
    emoji's variation selector (the U+FE0F in 🏔️) isn't a character of its own.
    """
    return len(text) - text.count("\ufe0f")


def _resort_lines(name: str, rr: Optional[ResortReported], lt: Optional[LiftTrailStatus],
                  today: date, compact: bool = False) -> list[str]:
    """Snow line, then an indented lift/trail line. compact = shorter wording, same facts."""
    if rr is None and lt is None:
        return []
    if rr is not None:
        new = f'{rr.new_24h_in:.0f}" new · ' if rr.new_24h_in is not None else ""
        line = f'{name}: {new}{rr.base_in:.0f}" base'
        published = datetime.fromisoformat(rr.published).date()
        if published != today:
            if (today - published).days == 1:
                line += f" ({published:%a})" if compact else " (yesterday)"
            else:
                line += f" ({published:%b} {published.day})"
    else:
        line = f"{name}:"
    lines = [line]
    if lt is not None:
        if lt.lifts_today == 0 and lt.trails_today == 0:
            lines.append("  no lifts today" if compact else "  no lifts running today")
        else:
            lines.append(f"  {lt.lifts_today}/{lt.lifts_total} lifts · "
                         f"{lt.trails_today}/{lt.trails_total} trails")
    return lines


FOOTER = "From the resorts' own reports."


def build_summary(reports: dict[tuple[str, str], tuple[Optional[ResortReported], Optional[LiftTrailStatus]]],
                  today: date) -> Optional[str]:
    """
    The post text, or None when no resort has a report from the last few days
    (off-season, or every feed down): nothing worth posting.

    Busy days (big numbers, stale reports) can run past 300 characters. The post
    then gives up the least important parts first, stopping as soon as it fits:
    the footer, then wordier phrasing ("(yesterday)" → "(Thu)", "no lifts
    running today" → "no lifts today"), then lift/trail lines from the bottom
    resort up. Every resort's snow line stays.
    """
    if not any(rr for rr, _ in reports.values()):
        return None
    header = f"🏔️ Resort snow reports, {today:%a %b} {today.day}"
    present = [(name, *reports[key]) for key, name in SHORT_NAMES.items()
               if key in reports and any(reports[key])]

    def compose(footer: bool, compact: bool, lifts_kept: int) -> str:
        body: list[str] = []
        for i, (name, rr, lt) in enumerate(present):
            lines = _resort_lines(name, rr, lt if i < lifts_kept else None, today, compact)
            body += lines
        return "\n".join([header, "", *body] + (["", FOOTER] if footer else []))

    n = len(present)
    attempts = [(True, False, n), (False, False, n), (False, True, n)]
    attempts += [(False, True, kept) for kept in range(n - 1, -1, -1)]
    for footer, compact, kept in attempts:
        text = compose(footer, compact, kept)
        if post_length(text) <= BLUESKY_LIMIT:
            return text
    # Still too long (shouldn't happen with four resorts): cut at a line break
    lines = text.split("\n")
    while len(lines) > 1 and post_length("\n".join(lines)) > BLUESKY_LIMIT:
        lines.pop()
    return "\n".join(lines)


def fetch_all(client: Optional[ResortFeedClient] = None):
    client = client or ResortFeedClient()
    return {key: (client.fetch(*key), client.fetch_lift_trail(*key)) for key in FEEDS}
