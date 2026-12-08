"""Forecast post: resorts with significant snow in the next few days."""

from datetime import date

from snowbot.snow.forecast_summary import (
    MAX_POSTS, ResortForecast, build_forecast_posts, in_season, load_cached_forecasts, pick_resorts, short_name,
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


def test_short_list_is_one_post():
    posts = build_forecast_posts([ResortForecast("Snowbird", "UT", 15.7),
                                  ResortForecast("Jackson Hole Mountain Resort", "WY", 9.2)], TODAY)
    assert posts == [(
        "❄️ Snow on the way\n"
        "Fri Dec 4 – Sun Dec 6, model forecast\n"
        "\n"
        'Snowbird, UT: 16"\n'
        'Jackson Hole, WY: 9"\n'
        "\n"
        "DM me a resort for its 7-day forecast.")]


def test_nothing_over_threshold_no_post():
    assert build_forecast_posts([], TODAY) == []


def _names(posts):
    return [l for p in posts for l in p.split("\n") if l.startswith("Resort Number")]


def test_long_list_becomes_a_thread_with_every_resort():
    picked = [ResortForecast(f"Resort Number {i}", "CO", 40 - i) for i in range(30)]
    posts = build_forecast_posts(picked, TODAY)
    assert len(posts) > 1
    assert all(len(p) <= 300 for p in posts)
    assert _names(posts) == [f'Resort Number {i}, CO: {40 - i}"' for i in range(30)]
    assert posts[1].startswith("❄️ Snow on the way, continued (2)\n\n")
    assert posts[-1].endswith("DM me a resort for its 7-day forecast.")
    assert not any("DM me" in p for p in posts[:-1])
    assert not any("more over" in p for p in posts)


def test_every_resort_at_once_is_capped():
    picked = [ResortForecast(f"Resort Number {i}", "CO", 200 - i) for i in range(110)]
    posts = build_forecast_posts(picked, TODAY)
    assert len(posts) == MAX_POSTS
    assert all(len(p) <= 300 for p in posts)
    shown = len(_names(posts))
    assert posts[-1].endswith(f'+{110 - shown} more over 6"\n\nDM me a resort for its 7-day forecast.')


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
