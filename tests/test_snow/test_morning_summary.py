"""Morning summary post and lift/trail counts from the resorts' lift-trail reports."""

from datetime import date

from snowbot.snow.models import ResortReported
from snowbot.snow.morning_summary import build_alt_text, build_post, build_rows, post_length
from snowbot.snow.summary_card import render_card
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


FOUR = [("Copper Mountain", "CO"), ("Eldora", "CO"), ("Snowbird", "UT"), ("Mt. Bachelor", "OR")]

LINKS = {k: f"https://example.com/{k[0].split()[0].lower()}" for k in FOUR}


def _reports():
    return {
        ("Copper Mountain", "CO"): (_rr(18, 4), LiftTrailStatus(6, 23, 11, 157)),
        ("Snowbird", "UT"):        (_rr(40, 9), None),
        ("Mt. Bachelor", "OR"):    (_rr(8, 12, day="2026-12-02"), LiftTrailStatus(0, 14, 0, 123)),
    }


def test_rows_in_display_order_with_stale_note():
    rows = build_rows(_reports(), today=TODAY)
    assert [r.name for r in rows] == ["Copper", "Snowbird", "Mt. Bachelor"]
    copper, snowbird, bachelor = rows
    assert (copper.new_in, copper.base_in, copper.lifts, copper.trails) == (4, 18, (6, 23), (11, 157))
    assert copper.report_note is None and not copper.closed_today
    assert snowbird.lifts is None
    assert bachelor.report_note == "Wednesday's report" and bachelor.closed_today


def test_old_report_is_dated():
    rows = build_rows({("Eldora", "CO"): (_rr(20, 0, day="2026-11-20"), None)}, today=TODAY)
    assert rows[0].report_note == "Report from Nov 20"


def test_nothing_to_post_without_snow_reports():
    assert build_rows({("Eldora", "CO"): (None, LiftTrailStatus(0, 10, 0, 63))}, today=TODAY) == []
    assert build_rows({}, today=TODAY) == []


def test_post_thanks_resorts_with_links():
    rows = build_rows(_reports(), today=TODAY)
    tb = build_post(rows, TODAY, LINKS)
    text = tb.build_text()
    # Leader is today's biggest: Bachelor's 12" is from yesterday's report
    assert text.startswith('🏔️ Resort snow reports, Thu Dec 3\n❄️ Snowbird leads with 9" of new snow.\n')
    assert "Thanks to Copper, Snowbird and Mt. Bachelor for publishing" in text
    assert "Most resorts don't" in text
    assert post_length(text) <= 300
    uris = [f.features[0].uri for f in tb.build_facets()]
    assert uris == [LINKS[("Copper Mountain", "CO")], LINKS[("Snowbird", "UT")], LINKS[("Mt. Bachelor", "OR")]]
    linked = [text.encode()[f.index.byte_start:f.index.byte_end].decode() for f in tb.build_facets()]
    assert linked == ["Copper", "Snowbird", "Mt. Bachelor"]


def test_no_leader_line_on_a_dry_day_and_missing_link_is_plain_text():
    rows = build_rows({("Eldora", "CO"): (_rr(20, 0), None)}, today=TODAY)
    tb = build_post(rows, TODAY, {})
    assert "leads" not in tb.build_text()
    assert "Thanks to Eldora for publishing" in tb.build_text()
    assert tb.build_facets() == []


def test_alt_text_has_every_number():
    alt = build_alt_text(build_rows(_reports(), today=TODAY), today=TODAY)
    assert "Thursday, December 3" in alt
    assert 'Copper: 4" new snow, 18" base, 6 of 23 lifts and 11 of 157 trails open today.' in alt
    assert 'Snowbird: 9" new snow, 40" base.' in alt
    assert "Mt. Bachelor (Wednesday's report): 12\" new snow, 8\" base, no lifts running today." in alt


def test_post_length_counts_emoji_as_one():
    assert post_length("🏔️") == 1
    assert post_length("❄️ a") == 3


def test_card_renders_a_png_sized_to_the_rows():
    import io
    from PIL import Image
    big = LiftTrailStatus(888, 999, 888, 999)
    for reports in (_reports(), {k: (_rr(888, 888), big) for k in FOUR}):
        rows = build_rows(reports, today=TODAY)
        png, (w, h) = render_card(rows, TODAY)
        img = Image.open(io.BytesIO(png))
        assert img.format == "PNG" and img.size == (w, h) == (1600, h)
        assert len(png) < 950_000          # Bluesky's image blob limit is ~1 MB
