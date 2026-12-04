"""Morning summary post and lift/trail counts from the resorts' lift-trail reports."""

from datetime import date

from snowbot.snow.models import ResortReported
from snowbot.snow.morning_summary import build_summary
from snowbot.snow.resort_feed_client import LiftTrailStatus, parse_lift_trail

TODAY = date(2026, 12, 3)


def _rr(base, new, day="2026-12-03"):
    return ResortReported(published=f"{day}T06:00", base_in=base, new_24h_in=new)


def test_parse_lift_trail_counts_winter_lifts_and_alpine_trails():
    data = {
        "lift": [{"season": "winter", "status": "open"}, {"season": "all", "status": "expected"},
                 {"season": "winter", "status": "closed"}, {"season": "summer", "status": "open"}],
        "trail": [{"season": "winter", "type": "alpine_trail", "include": True, "status": "open"},
                  {"season": "winter", "type": "alpine_trail", "include": True, "status": "closed"},
                  {"season": "winter", "type": "alpine_trail", "include": False, "status": "open"},
                  {"season": "winter", "type": "uphill_trail", "include": True, "status": "open"}],
    }
    assert parse_lift_trail(data) == LiftTrailStatus(lifts_today=2, lifts_total=3,
                                                     trails_today=1, trails_total=2)


def test_parse_lift_trail_rejects_other_shapes():
    assert parse_lift_trail({"lifts": []}) is None
    assert parse_lift_trail({"lift": [], "trail": []}) is None


def test_summary():
    text = build_summary({
        ("Copper Mountain", "CO"): (_rr(18, 4), LiftTrailStatus(6, 23, 11, 157)),
        ("Snowbird", "UT"):        (_rr(40, 1), None),
        ("Mt. Bachelor", "OR"):    (_rr(8, 1, day="2026-12-02"), LiftTrailStatus(0, 14, 0, 123)),
    }, today=TODAY)
    assert text == (
        "🏔️ Resort snow reports, Thu Dec 3\n"
        "\n"
        'Copper: 4" new · 18" base\n'
        "  6/23 lifts · 11/157 trails\n"
        'Snowbird: 1" new · 40" base\n'
        'Mt. Bachelor: 1" new · 8" base (yesterday)\n'
        "  no lifts running today\n"
        "\n"
        "From the resorts' own reports.")


def test_nothing_to_post_without_snow_reports():
    assert build_summary({("Eldora", "CO"): (None, LiftTrailStatus(0, 10, 0, 63))}, today=TODAY) is None
    assert build_summary({}, today=TODAY) is None


def test_summary_stays_under_limit():
    big = LiftTrailStatus(888, 999, 888, 999)
    reports = {k: (_rr(888, 888), big) for k in
               [("Copper Mountain", "CO"), ("Eldora", "CO"), ("Snowbird", "UT"), ("Mt. Bachelor", "OR")]}
    text = build_summary(reports, today=TODAY)
    assert len(text) <= 300
    assert text.count('base') == 4      # every resort's snow line survives
