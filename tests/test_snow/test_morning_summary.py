"""Morning summary post and lift/trail counts from the resorts' lift-trail reports."""

from datetime import date

from snowbot.snow.models import ResortReported
from snowbot.snow.morning_summary import build_summary, post_length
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


FOUR = [("Copper Mountain", "CO"), ("Eldora", "CO"), ("Snowbird", "UT"), ("Mt. Bachelor", "OR")]


def _busy(stale=0, base=60, trails=(120, 157)):
    """Four resorts, all running; the last `stale` resorts' reports are from yesterday."""
    return {k: (_rr(base, 10, day="2026-12-02" if i >= 4 - stale else "2026-12-03"),
                LiftTrailStatus(12, 14, *trails))
            for i, k in enumerate(FOUR)}


def test_post_length_counts_emoji_as_one():
    assert post_length("🏔️") == 1
    assert post_length("❄️ a") == 3


def test_busy_day_drops_footer_first():
    text = build_summary(_busy(), today=TODAY)
    assert post_length(text) <= 300
    assert "From the resorts' own reports." not in text
    assert text.count("lifts ·") == 4 and "(yesterday)" not in text


def test_stale_reports_get_short_day_names_before_losing_lifts():
    text = build_summary(_busy(stale=2, base=100), today=TODAY)
    assert post_length(text) <= 300
    assert text.count("(Wed)") == 2 and "(yesterday)" not in text
    assert text.count("lifts ·") == 4


def test_lift_lines_go_from_the_bottom_up():
    text = build_summary(_busy(stale=4, base=100, trails=(120, 1570)), today=TODAY)
    assert post_length(text) <= 300
    assert text.count("base") == 4                  # every snow line stays
    lift_lines = [l for l in text.split("\n") if "lifts ·" in l]
    assert 0 < len(lift_lines) < 4
    assert text.index("Copper") < text.index(lift_lines[0]) < text.index("Eldora")


def test_summary_stays_under_limit():
    big = LiftTrailStatus(888, 999, 888, 999)
    reports = {k: (_rr(888, 888), big) for k in FOUR}
    text = build_summary(reports, today=TODAY)
    assert post_length(text) <= 300
    assert text.count('base') == 4      # every resort's snow line survives
