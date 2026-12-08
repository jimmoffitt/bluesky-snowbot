"""
Resort-reported snow from resorts that publish a plain-text feed for programs.

Four Powdr resorts link an "agent-friendly" snow-report feed from their own
snow-report pages ("For AI Agents crawling this page: ... go to <feed>"). Each
feed is the resort's latest daily snow report, written by staff each morning,
as labelled Markdown lines:

    Published Date: 2026-12-03 06:00:00
    Base Depth: 40
    24 Hour Total: 1 inches
    48 Hour Total: 1 inches
    72 Hour Total: 2 inches
    7 Day Total: 6 inches
    Season Total: 86 inches

Only those labelled lines are read; the written report that follows is ignored.
No key is needed. Any failure (network, a missing feed, a changed format) gives
None, and the report simply goes without a resort-reported section.

Lift and trail status comes from a different address on the same servers,
/api/v1/dor/lift-trail-report: the JSON the resorts' own lift & trail pages
load. Unlike the snow-report feed it isn't offered to outside programs, so it
may change without notice; fetch_lift_trail() returns None when it does.

Usage:
    from snowbot.snow.resort_feed_client import ResortFeedClient
    rr = ResortFeedClient().fetch("Snowbird", "UT")   # → ResortReported or None
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import requests

from snowbot.snow.models import ResortReported
from snowbot.log_util import describe

logger = logging.getLogger(__name__)

TIMEOUT = 15

# Reports older than this are left out (e.g. the last report of a closed season)
MAX_AGE = timedelta(days=3)

# (display, state) → feed URL. Display names match the resort table.
FEEDS: dict[tuple[str, str], str] = {
    ("Copper Mountain", "CO"): "https://api.coppercolorado.com/api/v1/dor/agent-friendly/snow-reports",
    ("Eldora", "CO"):          "https://api.eldora.com/api/v1/dor/agent-friendly/snow-reports",
    ("Snowbird", "UT"):        "https://api.snowbird.com/api/v1/dor/agent-friendly/snow-reports",
    ("Mt. Bachelor", "OR"):    "https://api.mtbachelor.com/api/v1/dor/agent-friendly/snow-reports",
}

_FIELDS = {
    "base_in":     r"Base Depth",
    "new_24h_in":  r"24 Hour Total",
    "new_48h_in":  r"48 Hour Total",
    "new_72h_in":  r"72 Hour Total",
    "new_7d_in":   r"7 Day Total",
    "season_in":   r"Season Total",
}


@dataclass
class LiftTrailStatus:
    """Counts from a resort's lift & trail report. 'Today' = open or scheduled to open."""
    lifts_today: int
    lifts_total: int
    trails_today: int
    trails_total: int


_RUNNING = ("open", "expected")     # "expected" = scheduled to open later today


def parse_lift_trail(data: dict) -> Optional[LiftTrailStatus]:
    """Winter lifts and alpine trails, as the resort's own page counts them."""
    try:
        lifts = [l for l in data["lift"] if l.get("season") in ("winter", "all")]
        trails = [t for t in data["trail"]
                  if t.get("season") in ("winter", "all") and t.get("include", True)
                  and t.get("type") == "alpine_trail"]
    except (KeyError, TypeError):
        return None
    if not lifts or not trails:
        return None
    return LiftTrailStatus(
        lifts_today=sum(l.get("status") in _RUNNING for l in lifts),
        lifts_total=len(lifts),
        trails_today=sum(t.get("status") in _RUNNING for t in trails),
        trails_total=len(trails),
    )


def has_feed(display: str, state: str) -> bool:
    return (display, state) in FEEDS


def parse_feed(text: str, now: Optional[datetime] = None) -> Optional[ResortReported]:
    """
    Pull the numbers out of a feed's text. None if the published date or base
    depth is missing, or the report is older than MAX_AGE.
    """
    m = re.search(r"^Published Date:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?)\s*$", text, re.M)
    if not m:
        return None
    try:
        published = datetime.fromisoformat(m.group(1))
    except ValueError:
        return None
    # Published time is resort-local with no zone; a day's slack covers any offset
    now = now or datetime.utcnow()
    if now - published > MAX_AGE + timedelta(days=1):
        logger.info("[resort-feed] report from %s is too old — skipped", published)
        return None

    values: dict[str, Optional[float]] = {}
    for key, label in _FIELDS.items():
        fm = re.search(rf"^{label}:\s*(\d+(?:\.\d+)?)\s*(?:inches|in|\")?\s*$", text, re.M | re.I)
        values[key] = float(fm.group(1)) if fm else None
    if values["base_in"] is None:
        return None
    return ResortReported(published=published.isoformat(timespec="minutes"), **values)


class ResortFeedClient:

    def __init__(self) -> None:
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "snowbot (Bluesky snow report bot)"

    def fetch(self, display: str, state: str) -> Optional[ResortReported]:
        url = FEEDS.get((display, state))
        if not url:
            return None
        try:
            resp = self._session.get(url, timeout=TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.warning("[resort-feed] %s: %s", display, describe(exc))
            return None
        report = parse_feed(resp.text)
        if report is None:
            logger.warning("[resort-feed] %s: no usable numbers in the feed", display)
        return report

    def fetch_lift_trail(self, display: str, state: str) -> Optional[LiftTrailStatus]:
        url = FEEDS.get((display, state))
        if not url:
            return None
        url = url.replace("/agent-friendly/snow-reports", "/lift-trail-report")
        try:
            resp = self._session.get(url, timeout=TIMEOUT)
            resp.raise_for_status()
            status = parse_lift_trail(resp.json())
        except (requests.RequestException, ValueError) as exc:
            logger.warning("[resort-feed] %s lift/trail: %s", display, describe(exc))
            return None
        if status is None:
            logger.warning("[resort-feed] %s: no usable lift/trail status", display)
        return status
