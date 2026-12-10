"""The resort table's areas: every code has a name and a region, aliases are unique."""

from collections import Counter

from snowbot.menu import STATE_NAMES, area_resorts, format_trail_map, resolve_area, trail_map_line
from snowbot.content import TrailMap
from snowbot.snow.resolver import REGION_GROUPS, SnowResolver, _RESORTS


def test_every_area_code_has_a_name_and_a_region():
    codes = {e["state"] for e in _RESORTS}
    assert codes - set(STATE_NAMES) == set()
    assert codes - {c for cs in REGION_GROUPS.values() for c in cs} == set()


def test_no_alias_points_at_two_resorts():
    counts = Counter(a for e in _RESORTS for a in e["names"])
    assert [a for a, n in counts.items() if n > 1] == []


def test_new_regions_and_countries_resolve():
    assert resolve_area("South America") == "South America"
    assert resolve_area("andes") == "South America"
    assert resolve_area("Other") == "Other"
    assert resolve_area("middle east") == "Other"
    assert resolve_area("Chile") == "CL"
    assert resolve_area("Iran") == "IR"
    assert resolve_area("turkey") == "TR"           # shown as Türkiye
    assert resolve_area("georgia") == "GE"          # shown as Georgia (country)
    assert len(area_resorts("Japan")) >= 20
    # Grouped by prefecture / country: numbered picks follow that order
    japan = area_resorts("Japan")
    names = [STATE_NAMES[e["state"]] for e in japan]
    assert names == sorted(names)


def test_accented_names_sort_with_their_letter():
    austria = [e["display"] for e in area_resorts("AT")]
    assert austria.index("Sölden") < austria.index("St. Anton am Arlberg") < austria.index("Stubai Glacier")
    france = [e["display"] for e in area_resorts("FR")]
    assert france.index("Val d'Isère") < france.index("Val Thorens")


def test_reply_words_are_not_resorts_or_areas():
    r = SnowResolver()
    for text in ("how are you?", "what resorts are open", "no"):
        assert r.match_known(text) is None
    assert resolve_area("no") is None


def test_new_resorts_resolve_by_name():
    r = SnowResolver()
    assert r.match_known("how's dizin?").name == "Dizin"
    assert r.match_known("las lenas").name == "Las Leñas"
    assert r.match_known("Palandoken").name == "Palandöken"
    assert r.match_known("alts bandai").name == "Nekoma Mountain (Alts Bandai)"
    assert r.match_known("gala dinner tonight") is None
    assert r.match_known("castor oil") is None


def test_southern_and_northern_seasons():
    from datetime import date
    from snowbot.snow.forecast_summary import in_season
    by = {e["display"]: e for e in _RESORTS}
    assert not in_season(by["Valle Nevado"]["lat"], date(2026, 12, 10))
    assert in_season(by["Valle Nevado"]["lat"], date(2026, 7, 10))
    assert in_season(by["Dizin"]["lat"], date(2026, 12, 10))


def test_wikipedia_link_is_not_called_the_resort_site():
    tm = TrailMap("Dizin", "IR", "", "https://en.wikipedia.org/wiki/Dizin")
    assert trail_map_line(tm) == "📖 About: https://en.wikipedia.org/wiki/Dizin"
    assert "Wikipedia page" in format_trail_map(tm, "Dizin")
    tm = TrailMap("Perisher", "AU", "", "https://www.perisher.com.au/")
    assert trail_map_line(tm) == "🌐 Resort site: https://www.perisher.com.au/"
