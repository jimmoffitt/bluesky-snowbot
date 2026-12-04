"""Resort-reported snow from the resorts' own plain-text feeds (Copper, Eldora, Snowbird, Mt. Bachelor)."""

from datetime import datetime

import requests

from snowbot.snow.formatter import SnowFormatter
from snowbot.snow.models import ResortReported
from snowbot.snow.resolver import _RESORTS
from snowbot.snow.resort_feed_client import FEEDS, ResortFeedClient, parse_feed
from snowbot.snow.service import _deserialize_report, _serialize_report

FEED = """Snow reports are manually written by employees of Snowbird on a daily basis.

Report title: Snow Report 2026-12-03 06:00:00
Published Date: 2026-12-03 06:00:00
Author: Someone

**Snow Report Measurements:**
Reported snow amount: 1
Overnight snow amount: 0
Base Depth: 40

**Snowbird's Snow Totals:**
24 Hour Total: 1 inches
48 Hour Total: 1 inches
72 Hour Total: 2 inches
7 Day Total: 6 inches
30 Day Total: 50 inches
Season Total: 86 inches

Written Report Information:
Base Depth: 99 (prose later in the report is not read)
"""

NOW = datetime(2026, 12, 3, 20, 0)


def test_every_feed_resort_is_in_the_table():
    table = {(e["display"], e["state"]) for e in _RESORTS}
    assert set(FEEDS) <= table


def test_parse_feed():
    rr = parse_feed(FEED, now=NOW)
    assert rr == ResortReported(published="2026-12-03T06:00", base_in=40, new_24h_in=1,
                                new_48h_in=1, new_72h_in=2, new_7d_in=6, season_in=86)


def test_old_report_is_skipped():
    assert parse_feed(FEED, now=datetime(2026, 12, 9)) is None


def test_missing_base_or_date_is_skipped():
    assert parse_feed(FEED.replace("Base Depth: 40\n", ""), now=NOW) is None
    assert parse_feed(FEED.replace("Published Date", "Posted"), now=NOW) is None


def test_missing_totals_are_none():
    rr = parse_feed(FEED.replace("Season Total: 86 inches\n", ""), now=NOW)
    assert rr.season_in is None and rr.base_in == 40


def test_fetch_failure_gives_none(monkeypatch):
    client = ResortFeedClient()

    def boom(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(client._session, "get", boom)
    assert client.fetch("Snowbird", "UT") is None
    assert client.fetch("Vail", "CO") is None     # no feed: no request at all


def _with_resort(report):
    report.resort = ResortReported(published="2026-12-03T06:00", base_in=40, new_24h_in=1,
                                   new_72h_in=2, new_7d_in=6, season_in=86)
    return report


def test_formatter_puts_resort_report_second(sample_snow_report):
    posts = SnowFormatter().format_thread(_with_resort(sample_snow_report))
    assert posts[1] == (
        "🏔️ Resort's own report\n"
        "   Thu Dec 3, 6:00 AM\n"
        "\n"
        '   Base depth:  40"\n'
        '   New (24h):   1"\n'
        '   New (72h):   2"\n'
        '   Last 7 days: 6"\n'
        '   Season:      86"')


def test_no_resort_report_no_post(sample_snow_report):
    posts = SnowFormatter().format_thread(sample_snow_report)
    assert not any("Resort's own report" in p for p in posts)


def test_cache_round_trip(sample_snow_report):
    report = _with_resort(sample_snow_report)
    back = _deserialize_report(_serialize_report(report), report.location)
    assert back.resort == report.resort
    sample_snow_report.resort = None
    assert _deserialize_report(_serialize_report(sample_snow_report), report.location).resort is None
