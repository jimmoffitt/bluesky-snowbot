"""Forecast post: resorts with significant snow in the next few days."""

from datetime import date

from snowbot.snow.forecast_summary import (
    ResortForecast, build_forecast_post, load_cached_forecasts, pick_resorts, short_name,
    total_snow_in,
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


def test_short_names():
    assert short_name("Jackson Hole Mountain Resort") == "Jackson Hole"
    assert short_name("Big Sky Resort") == "Big Sky"
    assert short_name("Fernie Alpine Resort") == "Fernie"
    assert short_name("Mt. Bachelor") == "Mt. Bachelor"


def test_post():
    text = build_forecast_post([ResortForecast("Snowbird", "UT", 15.7),
                                ResortForecast("Jackson Hole Mountain Resort", "WY", 9.2)], TODAY)
    assert text == (
        "❄️ Snow on the way\n"
        "Fri Dec 4 – Sun Dec 6, model forecast\n"
        "\n"
        'Snowbird, UT: 16"\n'
        'Jackson Hole, WY: 9"\n'
        "\n"
        "DM me a resort for its 7-day forecast.")


def test_nothing_over_threshold_no_post():
    assert build_forecast_post([], TODAY) is None


def test_long_list_fits_with_more_line():
    picked = [ResortForecast(f"Resort Number {i}", "CO", 30 - i) for i in range(25)]
    text = build_forecast_post(picked, TODAY)
    assert len(text) <= 300
    assert 'more over 6"' in text
    shown = sum(1 for l in text.split("\n") if l.startswith("Resort Number"))
    assert f'+{25 - shown} more over 6"' in text


def test_load_cached_forecasts(db):
    loc = _entry_to_location(_RESORTS[0])
    db.save_cached_snow(lat=loc.lat, lon=loc.lon, display_name=loc.name,
                        report_json={"forecast": _days(10, 10, 10)}, ttl_minutes=90)
    out = load_cached_forecasts(db)
    assert out == [(_RESORTS[0]["display"], _RESORTS[0]["state"], _days(10, 10, 10))]
