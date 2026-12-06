"""
Morning summary post: the resorts' own numbers for the resorts that publish them.

One public post with an image of a table (summary_card.render_card): each
resort's new snow and base depth from its daily snow report, and its lifts and
trails open or opening today. The post text is a headline plus a thank-you to
the resorts, whose names link to their own snow-report pages: most resorts
don't publish their numbers, so the ones that do get the credit. The table's
numbers are in the image's alt text too.

Run once a morning by scripts/post_resort_summary.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from snowbot.snow.models import ResortReported
from snowbot.snow.resort_feed_client import FEEDS, LiftTrailStatus, ResortFeedClient

BLUESKY_LIMIT = 300

# Short names for the post, in display order (fixed, so the table reads the same every day)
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
    return len(text) - text.count("️")


@dataclass
class SummaryRow:
    """One resort's line in the table."""
    key: tuple[str, str]                  # (display name, state), as in FEEDS
    name: str                             # short name, e.g. "Copper"
    state: str
    new_in: Optional[float] = None        # 24h new snow
    base_in: Optional[float] = None
    report_note: Optional[str] = None     # None = today's report; else "Friday's report" / "Report from Dec 1"
    lifts: Optional[tuple[int, int]] = None    # (open or opening today, total)
    trails: Optional[tuple[int, int]] = None

    @property
    def closed_today(self) -> bool:
        return self.lifts is not None and self.lifts[0] == 0 and self.trails[0] == 0


def build_rows(reports: dict[tuple[str, str], tuple[Optional[ResortReported], Optional[LiftTrailStatus]]],
               today: date) -> list[SummaryRow]:
    """
    Rows in display order. Empty when no resort has a report from the last few
    days (off-season, or every feed down): nothing worth posting.
    """
    if not any(rr for rr, _ in reports.values()):
        return []
    rows = []
    for key, name in SHORT_NAMES.items():
        rr, lt = reports.get(key, (None, None))
        if rr is None and lt is None:
            continue
        row = SummaryRow(key=key, name=name, state=key[1])
        if rr is not None:
            row.new_in, row.base_in = rr.new_24h_in, rr.base_in
            published = datetime.fromisoformat(rr.published).date()
            if published != today:
                row.report_note = (f"{published:%A}'s report" if (today - published).days < 7
                                   else f"Report from {published:%b} {published.day}")
        if lt is not None:
            row.lifts = (lt.lifts_today, lt.lifts_total)
            row.trails = (lt.trails_today, lt.trails_total)
        rows.append(row)
    return rows


def _inches(value: Optional[float]) -> str:
    return f'{value:.0f}"' if value is not None else "—"


def _names(names: list[str]) -> list[str]:
    """Separators to put after each name: 'A, B, C and D'."""
    if len(names) == 1:
        return [""]
    return [", "] * (len(names) - 2) + [" and ", ""]


def build_post(rows: list[SummaryRow], today: date,
               links: Optional[dict[tuple[str, str], str]] = None):
    """
    The post text as an atproto TextBuilder: headline, the day's leader in new
    snow (if any resort got an inch), and the thank-you with each resort name
    linked to its snow-report page. Under 300 characters (the leader line goes
    first if it isn't).
    """
    from atproto import client_utils

    links = links or {}
    leader = max((r for r in rows if r.new_in is not None and r.report_note is None),
                 key=lambda r: r.new_in, default=None)
    leader_line = (f'❄️ {leader.name} leads with {leader.new_in:.0f}" of new snow.\n'
                   if leader is not None and leader.new_in >= 1 else "")

    def compose(with_leader: bool):
        tb = client_utils.TextBuilder()
        tb.text(f"🏔️ Resort snow reports, {today:%a %b} {today.day}\n")
        if with_leader:
            tb.text(leader_line)
        tb.text("\n🙏 Thanks to ")
        for row, sep in zip(rows, _names([r.name for r in rows])):
            url = links.get(row.key)
            tb.link(row.name, url) if url else tb.text(row.name)
            tb.text(sep)
        tb.text(" for publishing their snow reports openly. Most resorts don't, "
                "so we appreciate the ones that do!")
        return tb

    tb = compose(bool(leader_line))
    if post_length(tb.build_text()) > BLUESKY_LIMIT:
        tb = compose(False)
    return tb


def build_alt_text(rows: list[SummaryRow], today: date) -> str:
    """The table as text, for the image's alt text (screen readers, search)."""
    lines = [f"Resort snow reports for {today:%A, %B} {today.day}, from each resort's own report."]
    for r in rows:
        parts = [f'{_inches(r.new_in)} new snow' if r.new_in is not None else "new snow not reported",
                 f"{_inches(r.base_in)} base"]
        if r.closed_today:
            parts.append("no lifts running today")
        elif r.lifts is not None:
            parts.append(f"{r.lifts[0]} of {r.lifts[1]} lifts and "
                         f"{r.trails[0]} of {r.trails[1]} trails open today")
        note = f" ({r.report_note})" if r.report_note else ""
        lines.append(f"{r.name}{note}: " + ", ".join(parts) + ".")
    return "\n".join(lines)


def fetch_all(client: Optional[ResortFeedClient] = None):
    client = client or ResortFeedClient()
    return {key: (client.fetch(*key), client.fetch_lift_trail(*key)) for key in FEEDS}
