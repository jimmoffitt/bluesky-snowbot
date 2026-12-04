"""Resort snow-report links at the end of DM reports."""

from snowbot.content import TrailMap, load_snow_reports
from snowbot.menu import resort_links_posts, snow_report_line
from snowbot.snow.resolver import _RESORTS
from tests.test_admin_alerts import make_bot, _send  # noqa: F401  (fixture + helper)


def test_every_resort_is_listed():
    """Every resort has a row in snow_reports.csv (blank URL allowed), and most have a link."""
    rows = set()
    with open("snowbot/data/snow_reports.csv", encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                display, state, _ = line.rstrip("\n").split(";")
                rows.add((display, state))
    assert [(e["display"], e["state"]) for e in _RESORTS if (e["display"], e["state"]) not in rows] == []
    reports = load_snow_reports()
    assert all(u.startswith("https://") for u in reports.values())
    assert len(reports) >= 100


def test_line_with_report():
    tm = TrailMap("Vail", "CO", "https://www.vail.com/map", "https://www.vail.com")
    assert snow_report_line("https://www.vail.com/snow", tm) == "📊 Resort snow report: https://www.vail.com/snow"


def test_no_report_falls_back_to_site_when_map_line_lacks_it():
    tm = TrailMap("Killington Resort", "VT", "https://www.killington.com/winter-trail-map",
                  "https://www.killington.com/")
    assert resort_links_posts(None, tm) == [
        "🌐 Resort site: https://www.killington.com/\n"
        "🗺️ Trail map: https://www.killington.com/winter-trail-map"]


def test_no_report_and_no_map_gives_site_once():
    tm = TrailMap("Giants Ridge", "MN", "", "https://www.giantsridge.com/")
    assert resort_links_posts(None, tm) == ["🌐 Resort site: https://www.giantsridge.com/"]


def test_long_links_split_into_two_posts():
    tm = TrailMap("X", "CO", "https://x.com/" + "m" * 150, "https://x.com")
    posts = resort_links_posts("https://x.com/" + "s" * 150, tm)
    assert len(posts) == 2 and all(len(p) <= 300 for p in posts)


def test_dm_report_ends_with_snow_report_and_map(make_bot, sample_snow_report):
    b = make_bot(lookup=lambda raw: sample_snow_report)   # a Vail report
    _send(b, "Vail")
    posts = b.dm.payloads[-1].post_thread
    links = next(p for p in posts if "📊 Resort snow report:" in p)
    assert "vail.com/the-mountain/mountain-conditions/snow-and-weather-report.aspx" in links
    assert "\n🗺️ Trail map: https://www.vail.com/" in links
