"""Forecast post: resorts with significant snow in the next few days."""

from datetime import date

from snowbot.snow.forecast_summary import (
    ResortForecast, build_forecast_alt, build_forecast_text, in_season, load_cached_forecasts, pick_resorts,
    short_name, total_snow_in,
)
from snowbot.snow.resolver import _RESORTS, _entry_to_location

TODAY = date(2026, 12, 3)


def _days(*cm, start=4):
    return [{"date": f"2026-12-{start + i:02d}", "snowfall_cm": c} for i, c in enumerate(cm)]


def test_total_counts_from_tomorrow():
    assert total_snow_in(_days(10, 10, 10.48, 99), date(2026, 12, 4), 3) == 30.48 / 2.54


def test_missing_day_gives_none():
    assert total_snow_in(_days(10, 10), date(2026, 12, 4), 3) is None


def test_pick_resorts_threshold_and_order():
    picked = pick_resorts([
        ("Alta", "UT", _days(20, 10, 5)),         # 35 cm = 13.8"
        ("Vail", "CO", _days(5, 5, 5)),           # 15 cm = 5.9": under 6"
        ("Snowbird", "UT", _days(25, 10, 5)),     # 40 cm = 15.7"
    ], TODAY)
    assert [(r.name, round(r.total_in)) for r in picked] == [("Snowbird", 16), ("Alta", 14)]
    assert [round(v, 1) for v in picked[0].days] == [9.8, 3.9, 2.0]


def test_short_names():
    assert short_name("Jackson Hole Mountain Resort") == "Jackson Hole"
    assert short_name("Big Sky Resort") == "Big Sky"
    assert short_name("Fernie Alpine Resort") == "Fernie"
    assert short_name("Mt. Bachelor") == "Mt. Bachelor"


def _picked():
    return [ResortForecast("Snowbird", "UT", 15.7, [9.8, 3.9, 2.0]),
            ResortForecast("Jackson Hole Mountain Resort", "WY", 9.2, [0.2, 4.5, 4.5])]


def test_post_text_is_headline_and_leader():
    assert build_forecast_text(_picked(), TODAY) == (
        "❄️ Snow on the way, Fri Dec 4 – Sun Dec 6\n"
        'Snowbird, UT leads with 16" in the forecast.')


def test_alt_text_lists_every_resort_with_its_days():
    alt = build_forecast_alt(_picked(), TODAY)
    assert alt.startswith('Resorts with 6" or more of snow forecast from Friday, December 4 to Sunday, December 6')
    assert 'Snowbird, UT: 16" (Fri 10", Sat 4", Sun 2").' in alt
    assert 'Jackson Hole, WY: 9" (Fri 0", Sat 4", Sun 4").' in alt


def test_alt_text_stays_under_bluesky_limit():
    picked = [ResortForecast(f"Resort Number {i}", "CO", 200 - i, [50, 50, 100 - i]) for i in range(110)]
    alt = build_forecast_alt(picked, TODAY)
    assert len(alt) <= 2000 and alt.endswith("more.")


def test_forecast_card_caps_rows():
    import io
    from PIL import Image
    from snowbot.snow.summary_card import FC_MAX_ROWS, render_forecast_card
    few, _ = render_forecast_card(_picked(), TODAY)
    many, (w, h) = render_forecast_card([ResortForecast("Hakuba Valley (Happo-One)", "NG", 120 - i, [40, 40, 40 - i])
                                         for i in range(30)], TODAY)
    assert Image.open(io.BytesIO(many)).size == (w, h) == (1600, h)
    assert h - Image.open(io.BytesIO(few)).size[1] == (FC_MAX_ROWS - 2) * 92
    assert len(many) < 950_000


def test_load_cached_forecasts(db):
    loc = _entry_to_location(_RESORTS[0])
    db.save_cached_snow(lat=loc.lat, lon=loc.lon, display_name=loc.name,
                        report_json={"forecast": _days(10, 10, 10)}, ttl_minutes=90)
    out = load_cached_forecasts(db)
    assert out == [(_RESORTS[0]["display"], _RESORTS[0]["state"], _days(10, 10, 10))]


def test_in_season_by_hemisphere():
    vail, treble_cone = 39.64, -44.63
    assert in_season(vail, date(2026, 12, 7)) and not in_season(treble_cone, date(2026, 12, 7))
    assert in_season(treble_cone, date(2026, 7, 15)) and not in_season(vail, date(2026, 7, 15))
    assert in_season(vail, date(2026, 10, 15)) and in_season(vail, date(2027, 6, 15))
    assert not in_season(vail, date(2026, 10, 14)) and not in_season(vail, date(2027, 6, 16))
    assert in_season(treble_cone, date(2026, 6, 1)) and not in_season(treble_cone, date(2026, 11, 1))


def test_load_cached_forecasts_leaves_out_resorts_out_of_season(db):
    north = next(e for e in _RESORTS if e["lat"] > 0)
    south = next(e for e in _RESORTS if e["lat"] < 0)
    for e in (north, south):
        loc = _entry_to_location(e)
        db.save_cached_snow(lat=loc.lat, lon=loc.lon, display_name=loc.name,
                            report_json={"forecast": _days(10, 10, 10)}, ttl_minutes=90)
    names = lambda today: [d for d, _, _ in load_cached_forecasts(db, today=today)]
    assert names(date(2026, 12, 7)) == [north["display"]]
    assert names(date(2026, 8, 1)) == [south["display"]]
    assert {north["display"], south["display"]} <= set(d for d, _, _ in load_cached_forecasts(db))
