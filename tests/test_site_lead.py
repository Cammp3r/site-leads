"""Tests for site_lead.py. They never touch the network: HTTP calls are faked."""

from __future__ import annotations

import csv
import json

import pytest
import requests

import site_lead as sl
from site_lead import Business


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    sl.PROBLEMS.clear()
    monkeypatch.setattr(sl.time, "sleep", lambda *_: None)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    monkeypatch.delenv("PAGESPEED_API_KEY", raising=False)
    yield
    sl.PROBLEMS.clear()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("raw, expected", [
    ("", ""),
    ("example.com", "http://example.com"),
    ("https://example.com", "https://example.com"),
    ("HTTP://Example.com", "HTTP://Example.com"),
    ("  a.com ; b.com ", "http://a.com"),
])
def test_normalize_url(raw, expected):
    assert sl.normalize_url(raw) == expected


@pytest.mark.parametrize("url, expected", [
    ("https://instagram.com/shop", True),
    ("https://www.instagram.com/shop", True),
    ("https://m.facebook.com/page", True),
    ("https://t.me/channel", True),
    ("https://example.com", False),
    ("https://notinstagram.com", False),
])
def test_is_social(url, expected):
    assert sl.is_social(url) is expected


def test_phone_key_matches_different_formats():
    assert sl.phone_key("+380 44 123 45 67") == sl.phone_key("044-123-45-67") == "441234567"
    assert sl.phone_key("(415) 555-0132") == "155550132"
    assert sl.phone_key("12345") == ""
    assert sl.phone_key("") == ""


def test_norm_name():
    assert sl.norm_name("  «Кава-Бар»  ") == "кава бар"
    assert sl.norm_name("Joe's Café, Inc.") == "joe s café inc"


def test_split_website_moves_social_links():
    biz = Business(name="A", website="instagram.com/a", socials="https://t.me/a")
    sl.split_website(biz)
    assert biz.website == ""
    assert biz.socials == "https://t.me/a, http://instagram.com/a"

    biz = Business(name="B", website="b.com")
    sl.split_website(biz)
    assert biz.website == "http://b.com"


def test_split_list():
    assert sl.split_list(" Kyiv, Lviv ,,") == ["Kyiv", "Lviv"]
    assert sl.split_list("") == []


def test_gmaps_search_link():
    link = sl.gmaps_search_link(Business(name="Cafe One", address="Main St 1", city="Kyiv"))
    assert link == "https://www.google.com/maps/search/?api=1&query=Cafe+One+Main+St+1+Kyiv"


# --------------------------------------------------------------------------- #
# OpenStreetMap
# --------------------------------------------------------------------------- #

def test_overpass_query_with_country():
    q = sl.build_overpass_query("Kyiv", ["amenity=dentist", "craft"], "ua")
    assert 'area["ISO3166-1"="UA"]["admin_level"="2"]->.country;' in q
    assert '["name:en"="Kyiv"](area.country)' in q
    assert "map_to_area->.a;" in q
    assert 'nwr["amenity"="dentist"]["name"](area.a);' in q
    assert 'nwr["craft"]["name"](area.a);' in q


def test_overpass_query_without_country_strips_quotes():
    q = sl.build_overpass_query('Ky"iv', ["shop=florist"], "")
    assert "ISO3166-1" not in q
    assert 'area["boundary"="administrative"]["name"="Kyiv"];' in q


def test_osm_element_to_business():
    el = {
        "type": "node", "id": 42,
        "tags": {
            "name": "Стоматологія", "name:en": "Dental Clinic",
            "amenity": "dentist", "addr:street": "Main St", "addr:housenumber": "5",
            "phone": "+380441234567;+380501234567",
            "website": "https://facebook.com/dental",
            "contact:instagram": "https://instagram.com/dental",
        },
    }
    biz = sl.osm_element_to_business(el, "Kyiv", "Dentists", "en")
    assert biz.name == "Dental Clinic"
    assert biz.category == "amenity=dentist"
    assert biz.address == "Main St 5"
    assert biz.phone == "+380441234567"
    assert biz.website == ""  # facebook is not a real website
    assert "facebook.com/dental" in biz.socials and "instagram.com/dental" in biz.socials
    assert biz.maps_link == "https://www.openstreetmap.org/node/42"
    assert biz.chain == ""

    uk = sl.osm_element_to_business(el, "Kyiv", "Dentists", "uk")
    assert uk.name == "Стоматологія"  # no name:uk, falls back to name


def test_osm_element_chain_and_no_name():
    assert sl.osm_element_to_business({"tags": {"shop": "x"}}, "C", "N", "en") is None
    biz = sl.osm_element_to_business(
        {"type": "way", "id": 1, "tags": {"name": "Big", "brand": "BigBrand"}}, "C", "N", "en")
    assert biz.chain == "yes (BigBrand)"


class FakeResponse:
    def __init__(self, status=200, payload=None, url="", text="", headers=None):
        self.status_code = status
        self._payload = payload
        self.url = url
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def test_overpass_request_falls_back_to_next_server():
    calls = []

    class Session:
        def post(self, endpoint, data, timeout):
            calls.append(endpoint)
            if len(calls) == 1:
                return FakeResponse(status=429)
            return FakeResponse(payload={"elements": [{"id": 1}]})

    assert sl.overpass_request("q", Session()) == [{"id": 1}]
    assert calls == sl.OVERPASS_ENDPOINTS[:2]


def test_overpass_request_reports_problem_after_all_attempts():
    class Session:
        def post(self, endpoint, data, timeout):
            raise requests.ConnectionError()

    assert sl.overpass_request("q", Session()) is None
    assert len(sl.PROBLEMS) == 1 and "OSM did not respond" in sl.PROBLEMS[0]


# --------------------------------------------------------------------------- #
# Google Places
# --------------------------------------------------------------------------- #

GOOGLE_CFG = {"google_max_pages": 3, "language": "en", "country": "US"}


def test_fetch_google_pages_and_skips_closed():
    bodies = []
    pages = [
        {"places": [
            {"id": "1", "displayName": {"text": "Open"}, "websiteUri": "https://open.com",
             "nationalPhoneNumber": "(415) 555-0132", "rating": 4.5, "userRatingCount": 10},
            {"id": "2", "displayName": {"text": "Closed"}, "businessStatus": "CLOSED_PERMANENTLY"},
        ], "nextPageToken": "next"},
        {"places": [
            {"id": "1", "displayName": {"text": "Open"}},  # duplicate across pages
            {"id": "3", "displayName": {"text": "Insta"}, "websiteUri": "https://instagram.com/x"},
        ]},
    ]

    class Session:
        def post(self, url, headers, json, timeout):
            bodies.append(dict(json))
            return FakeResponse(payload=pages[len(bodies) - 1])

    budget = sl.GoogleBudget(10)
    niche = {"name": "Plumbers", "google_queries": ["plumber"]}
    out = sl.fetch_google("Austin", niche, "KEY", GOOGLE_CFG, [], budget, Session())

    assert [b.name for b in out] == ["Open", "Insta"]
    assert out[0].rating == "4.5" and out[0].reviews == "10" and out[0].source == "Google"
    assert out[1].website == "" and "instagram.com/x" in out[1].socials
    assert bodies[0]["textQuery"] == "plumber Austin"
    assert bodies[0]["languageCode"] == "en" and bodies[0]["regionCode"] == "US"
    assert bodies[1]["pageToken"] == "next"
    assert budget.used == 2


def test_fetch_google_one_query_per_area_and_budget_limit():
    queries = []

    class Session:
        def post(self, url, headers, json, timeout):
            queries.append(json["textQuery"])
            return FakeResponse(payload={"places": []})

    budget = sl.GoogleBudget(2)
    niche = {"name": "N", "google_queries": ["cafe"]}
    sl.fetch_google("Kyiv", niche, "KEY", GOOGLE_CFG, ["Podil", "Obolon", "Pechersk"],
                    budget, Session())
    assert queries == ["cafe Podil Kyiv", "cafe Obolon Kyiv"]
    assert any("reached the limit of 2" in p for p in sl.PROBLEMS)


def test_fetch_google_stops_on_bad_key():
    class Session:
        def post(self, url, headers, json, timeout):
            return FakeResponse(status=403, payload={"error": {"message": "API key not valid"}})

    niche = {"name": "N", "google_queries": ["a", "b"]}
    out = sl.fetch_google("X", niche, "BAD", GOOGLE_CFG, [], sl.GoogleBudget(10), Session())
    assert out == []
    assert len(sl.PROBLEMS) == 1 and "API key not valid" in sl.PROBLEMS[0]


# --------------------------------------------------------------------------- #
# Deduplication
# --------------------------------------------------------------------------- #

def test_dedupe_by_phone_merges_fields_and_sources():
    a = Business(name="Cafe", phone="+380 44 123 45 67", source="OSM",
                 socials="https://t.me/cafe")
    b = Business(name="Cafe Kyiv", phone="044 123 45 67", website="http://cafe.com",
                 rating="4.8", source="Google", socials="https://instagram.com/cafe")
    out = sl.dedupe([a, b])
    assert len(out) == 1
    m = out[0]
    assert m.website == "http://cafe.com" and m.rating == "4.8"
    assert m.source == "OSM+Google"
    assert m.socials == "https://instagram.com/cafe, https://t.me/cafe"


def test_dedupe_by_name_and_address_or_website():
    items = [
        Business(name="Барбершоп «Борода»", address="Main St 1, Kyiv"),
        Business(name="барбершоп борода", address="Main St 1"),
        Business(name="Shop", website="http://www.shop.com"),
        Business(name="shop", website="https://shop.com/about"),
        Business(name="Other", address="Elm St 2"),
    ]
    assert len(sl.dedupe(items)) == 3


def test_dedupe_keeps_same_name_in_different_cities():
    items = [Business(name="Cafe", city="Kyiv"), Business(name="Cafe", city="Lviv")]
    assert len(sl.dedupe(items)) == 2


# --------------------------------------------------------------------------- #
# Website check
# --------------------------------------------------------------------------- #

def fake_get(responses):
    """Returns a Session.get replacement that answers by URL scheme."""
    def get(self, url, **kwargs):
        result = responses[url.split("://")[0]]
        if isinstance(result, Exception):
            raise result
        return result
    return get


def test_check_site_http_only_not_mobile_and_slow(monkeypatch):
    monkeypatch.setattr(requests.Session, "get", fake_get({
        "https": requests.ConnectionError(),
        "http": FakeResponse(url="http://old.com/", text="<html><head></head></html>",
                             headers={"Content-Type": "text/html"}),
    }))
    biz = sl.check_site(Business(name="Old", website="http://old.com"), -1, None)
    assert biz.site_status == "200"
    assert biz.https == "no" and biz.mobile_viewport == "no"
    assert "No HTTPS" in biz.issues
    assert "Not mobile-friendly" in biz.issues
    assert "Slow loading" in biz.issues


def test_check_site_good_site(monkeypatch):
    html = '<html><head><meta name="viewport" content="width=device-width"></head></html>'
    monkeypatch.setattr(requests.Session, "get", fake_get({
        "https": FakeResponse(url="https://good.com/", text=html,
                              headers={"Content-Type": "text/html; charset=utf-8"}),
    }))
    biz = sl.check_site(Business(name="Good", website="http://good.com"), 60, None)
    assert biz.https == "yes" and biz.mobile_viewport == "yes"
    assert biz.issues == sl.NO_ISSUES


def test_check_site_server_error(monkeypatch):
    monkeypatch.setattr(requests.Session, "get", fake_get({
        "https": FakeResponse(status=500, url="https://broken.com/", text="<html></html>",
                              headers={"Content-Type": "text/html"}),
    }))
    biz = sl.check_site(Business(name="B", website="https://broken.com"), 60, None)
    assert "The server returns error 500" in biz.issues


def test_check_site_unreachable(monkeypatch):
    monkeypatch.setattr(requests.Session, "get", fake_get({
        "https": requests.ConnectionError(), "http": requests.ConnectionError(),
    }))
    biz = sl.check_site(Business(name="Gone", website="http://gone.com"), 3, None)
    assert biz.site_status == "not reachable"
    assert biz.issues.startswith("The website does not open")


def test_check_site_never_raises(monkeypatch):
    def boom(self, url, **kwargs):
        raise RuntimeError("unexpected")
    monkeypatch.setattr(requests.Session, "get", boom)
    biz = sl.check_site(Business(name="X", website="http://x.com"), 3, None)
    assert biz.site_status == "check failed"


def test_check_site_without_website_does_nothing():
    biz = sl.check_site(Business(name="X"), 3, None)
    assert biz.site_status == "" and biz.issues == ""


# --------------------------------------------------------------------------- #
# Sorting and export
# --------------------------------------------------------------------------- #

def test_sorting():
    no_phone = Business(name="A")
    phone = Business(name="B", phone="1")
    popular = Business(name="C", phone="1", reviews="100")
    assert sorted([no_phone, phone, popular], key=sl.lead_sort_key) == [popular, phone, no_phone]

    fine = Business(name="Fine", website="x", issues=sl.NO_ISSUES)
    bad = Business(name="Bad", website="y", issues="one; two")
    assert sorted([fine, bad], key=sl.site_sort_key) == [bad, fine]


def test_sheet_title_limits_and_unique():
    used = {"summary"}
    long_niche = {"name": "A very long niche name that never ends"}
    t1 = sl.sheet_title(long_niche, "no website", used)
    t2 = sl.sheet_title(long_niche, "no website", used)
    assert len(t1) <= 31 and len(t2) <= 31
    assert t1 != t2
    assert sl.sheet_title({"name": "a/b:c"}, "website", used) == "a b c · website"


def _groups():
    niches = [{"name": "Dentists", "short": "Dentists"}, {"name": "Empty"}]
    items = [
        Business(name="Has site", niche="Dentists", website="http://a.com", issues="x"),
        Business(name="No site", niche="Dentists", phone="1"),
    ]
    return sl.group_by_niche(items, niches)


def test_export_xlsx(tmp_path):
    from openpyxl import load_workbook

    path = tmp_path / "out.xlsx"
    sl.export_xlsx(path, _groups())
    wb = load_workbook(path)
    assert wb.sheetnames == ["Summary", "Dentists · website", "Dentists · no website"]
    summary = list(wb["Summary"].iter_rows(values_only=True))
    assert summary[1] == ("Dentists", 1, 1, 1, 2)
    assert summary[2] == ("Empty", 0, 0, 0, 0)
    site_sheet = wb["Dentists · website"]
    assert site_sheet["A1"].value == "Name" and site_sheet["A2"].value == "Has site"
    assert site_sheet["G2"].hyperlink.target == "http://a.com"


def test_export_csv(tmp_path):
    folder = sl.export_csv(tmp_path / "csv", _groups(), ";")
    files = sorted(p.name for p in folder.iterdir())
    assert files == ["Dentists__no_website.csv", "Dentists__with_website.csv"]
    with (folder / "Dentists__no_website.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))
    assert rows[0][0] == "Name" and rows[1][0] == "No site"


# --------------------------------------------------------------------------- #
# Configuration and command line
# --------------------------------------------------------------------------- #

def write_config(tmp_path, **values):
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return str(path)


NICHES = [
    {"name": "Dentists", "short": "Dent", "osm_tags": ["amenity=dentist"]},
    {"name": "Cafes", "short": "Cafes", "osm_tags": ["amenity=cafe"]},
]


def test_cli_overrides_config(tmp_path):
    cfg_path = write_config(tmp_path, cities=["Kyiv"], country="UA", language="uk",
                            niches=NICHES, google_areas={"Kyiv": ["Podil"]})
    args = sl.parse_args(["--config", cfg_path, "--city", "Berlin, Hamburg", "--country", "de",
                          "--language", "DE", "--area", "Mitte", "--include-chains",
                          "--max-google-requests", "5", "--slow-seconds", "2.5",
                          "--workers", "3", "--google-pages", "1"])
    cfg = sl.build_config(args)
    assert cfg["cities"] == ["Berlin", "Hamburg"]
    assert cfg["country"] == "DE" and cfg["language"] == "de"
    assert cfg["google_areas"] == {"Berlin": ["Mitte"], "Hamburg": ["Mitte"]}
    assert cfg["skip_chains"] is False
    assert cfg["google_max_requests"] == 5 and cfg["google_max_pages"] == 1
    assert cfg["slow_seconds"] == 2.5 and cfg["check_workers"] == 3


def test_config_values_and_defaults(tmp_path):
    cfg = sl.build_config(sl.parse_args(["--config", write_config(
        tmp_path, cities=["Kyiv"], niches=NICHES, _comment="ignored")]))
    assert cfg["language"] == "en" and cfg["country"] == ""
    assert cfg["google_max_requests"] == 300 and cfg["skip_chains"] is True
    assert "_comment" not in cfg


def test_niche_filter(tmp_path):
    cfg_path = write_config(tmp_path, cities=["Kyiv"], niches=NICHES)
    cfg = sl.build_config(sl.parse_args(["--config", cfg_path, "--niche", "CAF"]))
    assert [n["name"] for n in cfg["niches"]] == ["Cafes"]
    with pytest.raises(SystemExit):
        sl.build_config(sl.parse_args(["--config", cfg_path, "--niche", "zzz"]))


def test_one_off_niche_replaces_config_niches(tmp_path):
    cfg_path = write_config(tmp_path, cities=["Kyiv"], niches=NICHES)
    cfg = sl.build_config(sl.parse_args(["--config", cfg_path, "--osm-tag", "shop=florist",
                                         "--query", "florist", "--query", "flowers"]))
    assert cfg["niches"] == [{"name": "florist", "short": "florist",
                              "google_queries": ["florist", "flowers"],
                              "osm_tags": ["shop=florist"]}]


def test_no_config_file_at_all(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sl, "EXAMPLE_CONFIG", tmp_path / "missing.json")
    cfg = sl.build_config(sl.parse_args(["--city", "Lviv", "--osm-tag", "shop=bakery",
                                         "--niche-name", "Bakeries"]))
    assert cfg["cities"] == ["Lviv"] and cfg["niches"][0]["name"] == "Bakeries"
    with pytest.raises(SystemExit, match="No city given"):
        sl.build_config(sl.parse_args(["--osm-tag", "shop=bakery"]))


def test_missing_explicit_config_exits(tmp_path):
    with pytest.raises(SystemExit, match="Config file not found"):
        sl.build_config(sl.parse_args(["--config", str(tmp_path / "nope.json")]))


def test_falls_back_to_example_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = sl.build_config(sl.parse_args([]))
    assert cfg["cities"] and len(cfg["niches"]) > 10


def test_init_wizard(tmp_path, monkeypatch):
    answers = iter(["Warsaw, Krakow", "pl", "PL", "2, 99", "Mokotow, Wola", "", "50"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    path = tmp_path / "config.json"
    sl.init_wizard(path)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    assert cfg["cities"] == ["Warsaw", "Krakow"]
    assert cfg["country"] == "PL" and cfg["language"] == "pl"
    assert len(cfg["niches"]) == 1
    assert cfg["google_areas"] == {"Warsaw": ["Mokotow", "Wola"]}
    assert cfg["google_max_requests"] == 50


def test_example_config_is_valid():
    cfg = json.loads(sl.EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    for key in ("cities", "country", "language", "niches"):
        assert key in cfg
    for n in cfg["niches"]:
        assert n["name"] and n["short"] and len(n["short"]) <= 18
        assert n["osm_tags"] or n["google_queries"]


def test_version_flag(capsys):
    with pytest.raises(SystemExit):
        sl.parse_args(["--version"])
    assert sl.__version__ in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# End to end, with the data sources faked
# --------------------------------------------------------------------------- #

def test_run_end_to_end(tmp_path, monkeypatch):
    def fake_osm(city, niche, country, language, session):
        return [
            Business(name="Site", niche=niche["name"], city=city, website="http://s.com"),
            Business(name="No site", niche=niche["name"], city=city, phone="0441234567"),
            Business(name="Chain", niche=niche["name"], city=city, chain="yes (X)"),
        ]

    monkeypatch.setattr(sl, "fetch_osm", fake_osm)
    monkeypatch.setattr(sl, "check_site",
                        lambda b, slow, key: setattr(b, "issues", "checked") or b)
    cfg = {**sl.DEFAULTS, "cities": ["Kyiv"], "niches": [{"name": "Dentists"}]}
    result = sl.run(cfg, "both", True, tmp_path, False, ",", None)

    from openpyxl import load_workbook
    wb = load_workbook(result)
    assert list(wb["Summary"].iter_rows(values_only=True))[1] == ("Dentists", 1, 1, 1, 2)
    assert wb["Dentists · website"]["M2"].value == "checked"


def test_run_google_only_without_key_exits(tmp_path):
    cfg = {**sl.DEFAULTS, "cities": ["Kyiv"], "niches": [{"name": "N"}]}
    with pytest.raises(SystemExit, match="GOOGLE_MAPS_API_KEY"):
        sl.run(cfg, "google", False, tmp_path, False, ",", None)
