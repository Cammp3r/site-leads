#!/usr/bin/env python3
"""
site-lead: find local businesses with no website or a weak one.

Collects businesses from OpenStreetMap and (optionally) the Google Places API,
splits each niche into "has website" / "no website", audits the websites and
writes an Excel or CSV report. It only collects and checks public data:
it never contacts anyone.

Usage:  python site_lead.py --help
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, quote_plus

import requests

__version__ = "2.0.0"

USER_AGENT = f"site-lead/{__version__} (+https://github.com/Cammp3r/site-lead)"

# The first server is the most stable; the rest are fallbacks.
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
PAGESPEED_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

SCRIPT_DIR = Path(__file__).resolve().parent
EXAMPLE_CONFIG = SCRIPT_DIR / "config.example.json"

# Links that mean "no real website, only a social profile / marketplace page".
SOCIAL_HOSTS = (
    "instagram.com", "facebook.com", "fb.com", "t.me", "telegram.me",
    "tiktok.com", "youtube.com", "linktr.ee", "taplink.cc", "taplink.ws",
    "viber.com", "wa.me", "whatsapp.com", "google.com", "goo.gl",
    "maps.app.goo.gl", "business.site", "booksy.com", "fresha.com",
    "linkedin.com", "x.com", "twitter.com", "vk.com", "ok.ru",
    "yelp.com", "tripadvisor.com", "foursquare.com",
    "prom.ua", "olx.ua", "2gis.ua", "uklon.com.ua", "glovoapp.com", "bolt.eu",
)

# Settings used when neither the config file nor the command line sets them.
DEFAULTS: dict = {
    "cities": [],
    "country": "",            # ISO 3166-1 alpha-2, e.g. "UA", "PL", "US"
    "language": "en",         # e.g. "en", "uk", "pl"
    "google_areas": {},
    "niches": [],
    "skip_chains": True,
    "google_max_pages": 3,
    "google_max_requests": 300,
    "slow_seconds": 3.0,
    "check_workers": 8,
}

NO_ISSUES = "no significant issues found"


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass
class Business:
    name: str
    niche: str = ""
    category: str = ""
    city: str = ""
    address: str = ""
    phone: str = ""
    email: str = ""
    website: str = ""
    socials: str = ""
    rating: str = ""
    reviews: str = ""
    chain: str = ""
    maps_link: str = ""
    gmaps_search: str = ""
    source: str = ""
    # filled in by the website check
    site_status: str = ""
    final_url: str = ""
    load_seconds: str = ""
    https: str = ""
    mobile_viewport: str = ""
    pagespeed_mobile: str = ""
    issues: str = ""


COLUMNS_WITH_SITE = [
    ("name", "Name"), ("category", "Category"), ("city", "City"),
    ("address", "Address"), ("phone", "Phone"), ("email", "Email"),
    ("website", "Website"), ("site_status", "Site status"),
    ("load_seconds", "Load time, s"), ("https", "HTTPS"),
    ("mobile_viewport", "Mobile-friendly"), ("pagespeed_mobile", "PageSpeed (mobile)"),
    ("issues", "Website issues (for your message)"), ("socials", "Social links"),
    ("rating", "Rating"), ("reviews", "Reviews"), ("chain", "Chain"),
    ("maps_link", "Map listing"), ("gmaps_search", "Find on Google Maps"),
    ("source", "Source"),
]
COLUMNS_NO_SITE = [
    ("name", "Name"), ("category", "Category"), ("city", "City"),
    ("address", "Address"), ("phone", "Phone"), ("email", "Email"),
    ("socials", "Social links"), ("rating", "Rating"), ("reviews", "Reviews"),
    ("chain", "Chain"), ("maps_link", "Map listing"),
    ("gmaps_search", "Find on Google Maps"), ("source", "Source"),
]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

PROBLEMS: list[str] = []   # what went wrong; printed at the end so it isn't lost


def log(msg: str) -> None:
    print(msg, flush=True)


def problem(msg: str) -> None:
    PROBLEMS.append(msg)
    log("    WARNING: " + msg)


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    url = url.split(";")[0].strip()  # OSM sometimes stores several, separated by ;
    if not re.match(r"^https?://", url, re.I):
        url = "http://" + url
    return url


def is_social(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    return any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)


def phone_key(phone: str) -> str:
    """Last 9 digits: the same number written as +380 44..., 044... or 44... matches."""
    d = re.sub(r"\D", "", phone or "")
    return d[-9:] if len(d) >= 9 else ""


def norm_name(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"[«»\"'`’ʼ.,()\-–—]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def split_website(biz: Business) -> None:
    """If the "website" field holds a social profile, move it to socials."""
    if biz.website:
        url = normalize_url(biz.website)
        if is_social(url):
            biz.socials = ", ".join(filter(None, [biz.socials, url]))
            biz.website = ""
        else:
            biz.website = url


def gmaps_search_link(biz: Business) -> str:
    """A link that searches for this business on Google Maps.
    Handy for OSM results without a phone: Google usually shows the phone and socials."""
    q = " ".join(p for p in (biz.name, biz.address, biz.city) if p)
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(q)


def split_list(text: str) -> list[str]:
    return [p.strip() for p in (text or "").split(",") if p.strip()]


# --------------------------------------------------------------------------- #
# Source 1: OpenStreetMap (Overpass API), no key needed
# --------------------------------------------------------------------------- #

def build_overpass_query(city: str, tags: list[str], country: str) -> str:
    selectors = []
    for t in tags:
        if "=" in t:
            k, v = t.split("=", 1)
            selectors.append(f'  nwr["{k}"="{v}"]["name"](area.a);')
        else:
            selectors.append(f'  nwr["{t}"]["name"](area.a);')
    city_q = city.replace('"', "")
    if country:
        # Look for the city only inside the given country, by local or English name.
        cc = re.sub(r"[^A-Za-z]", "", country).upper()
        area = (
            f'area["ISO3166-1"="{cc}"]["admin_level"="2"]->.country;\n'
            "(\n"
            f'  rel["boundary"="administrative"]["name"="{city_q}"](area.country);\n'
            f'  rel["boundary"="administrative"]["name:en"="{city_q}"](area.country);\n'
            ");\n"
            "map_to_area->.a;\n"
        )
    else:
        area = (
            "(\n"
            f'  area["boundary"="administrative"]["name"="{city_q}"];\n'
            f'  area["boundary"="administrative"]["name:en"="{city_q}"];\n'
            ")->.a;\n"
        )
    return (
        "[out:json][timeout:240];\n"
        + area
        + "(\n" + "\n".join(selectors) + "\n);\n"
        "out center tags;"
    )


def osm_element_to_business(el: dict, city: str, niche: str, language: str) -> Business | None:
    t = el.get("tags", {})
    name = t.get(f"name:{language}") or t.get("name")
    if not name:
        return None
    addr_parts = [t.get("addr:street", ""), t.get("addr:housenumber", "")]
    address = " ".join(p for p in addr_parts if p).strip()
    socials = [t.get(k) for k in ("contact:instagram", "contact:facebook",
                                   "contact:telegram", "contact:viber",
                                   "contact:tiktok", "contact:whatsapp") if t.get(k)]
    category = next((f"{k}={t[k]}" for k in ("shop", "amenity", "craft", "office",
                     "healthcare", "tourism", "leisure") if k in t), "")
    is_chain = bool(t.get("brand") or t.get("brand:wikidata"))
    biz = Business(
        name=name,
        niche=niche,
        category=category,
        city=city,
        address=address,
        phone=(t.get("phone") or t.get("contact:phone") or t.get("contact:mobile")
               or "").split(";")[0].strip(),
        email=(t.get("email") or t.get("contact:email") or "").split(";")[0].strip(),
        website=t.get("website") or t.get("contact:website") or t.get("url") or "",
        socials=", ".join(socials),
        chain=("yes (" + (t.get("brand") or "brand") + ")") if is_chain else "",
        maps_link=f"https://www.openstreetmap.org/{el.get('type')}/{el.get('id')}",
        source="OSM",
    )
    split_website(biz)
    return biz


def overpass_request(query: str, session: requests.Session) -> list[dict] | None:
    """Overpass is often overloaded (429/504) or returns an empty answer.
    Try all servers several times with a growing pause."""
    waits = [0, 20, 45, 90]
    last = ""
    for round_no, wait in enumerate(waits, start=1):
        if wait:
            log(f"    Overpass is busy, waiting {wait} s (attempt {round_no}/{len(waits)})...")
            time.sleep(wait)
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                r = session.post(endpoint, data={"data": query}, timeout=300)
            except requests.RequestException as e:
                last = f"{endpoint}: {e.__class__.__name__}"
                continue
            if r.status_code != 200:
                last = f"{endpoint}: HTTP {r.status_code}"
                continue
            try:
                data = r.json()
            except ValueError:
                last = f"{endpoint}: response is not JSON"
                continue
            remark = data.get("remark", "")
            if "runtime error" in remark.lower() or "timed out" in remark.lower():
                last = f"{endpoint}: {remark[:120]}"
                continue
            return data.get("elements", [])
    problem(f"OSM did not respond after all attempts ({last})")
    return None


def fetch_osm(city: str, niche: dict, country: str, language: str,
              session: requests.Session) -> list[Business]:
    tags = niche.get("osm_tags") or []
    if not tags:
        return []
    elements = overpass_request(build_overpass_query(city, tags, country), session)
    if elements is None:
        return []
    return [b for el in elements
            if (b := osm_element_to_business(el, city, niche["name"], language))]


# --------------------------------------------------------------------------- #
# Source 2: Google Places API (New), Text Search. Needs a key.
# --------------------------------------------------------------------------- #

PLACES_FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber",
    "places.websiteUri", "places.googleMapsUri", "places.businessStatus",
    "places.primaryTypeDisplayName", "places.rating", "places.userRatingCount",
    "nextPageToken",
])


class GoogleBudget:
    """Caps the number of paid requests in one run."""
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self.warned = False

    def take(self) -> bool:
        if self.used >= self.limit:
            if not self.warned:
                problem(f"Google: reached the limit of {self.limit} requests per run "
                        "(--max-google-requests / google_max_requests). "
                        "The remaining requests were skipped.")
                self.warned = True
            return False
        self.used += 1
        return True


def place_to_business(p: dict, city: str, niche: str) -> Business:
    biz = Business(
        name=(p.get("displayName") or {}).get("text", ""),
        niche=niche,
        category=(p.get("primaryTypeDisplayName") or {}).get("text", ""),
        city=city,
        address=p.get("formattedAddress", ""),
        phone=p.get("nationalPhoneNumber") or p.get("internationalPhoneNumber") or "",
        website=p.get("websiteUri", ""),
        rating=str(p.get("rating", "") or ""),
        reviews=str(p.get("userRatingCount", "") or ""),
        maps_link=p.get("googleMapsUri", ""),
        source="Google",
    )
    split_website(biz)
    return biz


def fetch_google(city: str, niche: dict, api_key: str, cfg: dict, areas: list[str],
                 budget: GoogleBudget, session: requests.Session) -> list[Business]:
    """Google returns at most 60 results per query (3 pages of 20).
    To get more, the same query is repeated for every district of the city."""
    out: list[Business] = []
    seen: set[str] = set()
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": PLACES_FIELDS,
    }
    max_pages = int(cfg["google_max_pages"])
    for q in niche.get("google_queries") or []:
        for area in (areas or [""]):
            text = " ".join(p for p in (q, area, city) if p)
            body = {"textQuery": text, "pageSize": 20}
            if cfg["language"]:
                body["languageCode"] = cfg["language"]
            if cfg["country"]:
                body["regionCode"] = cfg["country"]
            for _ in range(max_pages):
                if not budget.take():
                    return out
                try:
                    r = session.post(PLACES_URL, headers=headers, json=body, timeout=30)
                except requests.RequestException as e:
                    problem(f"Google: network error ({e.__class__.__name__}) for \"{text}\"")
                    break
                if r.status_code != 200:
                    msg = ""
                    try:
                        msg = r.json().get("error", {}).get("message", "")
                    except ValueError:
                        pass
                    problem(f"Google returned {r.status_code}: {msg[:200]}")
                    if r.status_code in (400, 401, 403):
                        return out  # wrong key or no access: no point in retrying
                    break
                data = r.json()
                for p in data.get("places", []):
                    if p.get("businessStatus") == "CLOSED_PERMANENTLY":
                        continue
                    if p.get("id") in seen:
                        continue
                    seen.add(p.get("id"))
                    out.append(place_to_business(p, city, niche["name"]))
                token = data.get("nextPageToken")
                if not token:
                    break
                body["pageToken"] = token
                time.sleep(2)  # the next-page token takes a moment to activate
    return out


# --------------------------------------------------------------------------- #
# Deduplication
# --------------------------------------------------------------------------- #

def merge(a: Business, b: Business) -> Business:
    for f in ("category", "address", "phone", "email", "website", "rating",
              "reviews", "maps_link"):
        if not getattr(a, f) and getattr(b, f):
            setattr(a, f, getattr(b, f))
    if b.socials:
        merged = {s.strip() for s in (a.socials + "," + b.socials).split(",") if s.strip()}
        a.socials = ", ".join(sorted(merged))
    if b.source not in a.source:
        a.source = f"{a.source}+{b.source}"
    return a


def dedupe(items: list[Business]) -> list[Business]:
    """Same business = same phone, or same name + same website / address."""
    result: list[Business] = []
    index: dict[str, Business] = {}
    for b in items:
        keys = []
        pk = phone_key(b.phone)
        if pk:
            keys.append("tel:" + pk)
        nn = norm_name(b.name)
        if b.website:
            keys.append("web:" + nn + "|" + urlparse(b.website).netloc.lower().removeprefix("www."))
        street = norm_name(b.address.split(",")[0]) if b.address else ""
        if street:
            keys.append("addr:" + nn + "|" + street)
        if not keys:
            keys.append("name:" + nn + "|" + b.city.lower())
        existing = next((index[k] for k in keys if k in index), None)
        if existing:
            merge(existing, b)
            target = existing
        else:
            result.append(b)
            target = b
        for k in keys:
            index.setdefault(k, target)
    return result


# --------------------------------------------------------------------------- #
# Website check
# --------------------------------------------------------------------------- #

VIEWPORT_RE = re.compile(r'<meta[^>]+name\s*=\s*["\']?viewport', re.I)


def pagespeed_score(url: str, key: str) -> str:
    try:
        r = requests.get(PAGESPEED_URL, params={"url": url, "strategy": "mobile",
                         "category": "performance", "key": key}, timeout=90)
        if r.status_code != 200:
            return ""
        score = r.json()["lighthouseResult"]["categories"]["performance"]["score"]
        return str(round(score * 100)) if score is not None else ""
    except Exception:
        return ""


def check_site(biz: Business, slow_seconds: float, psi_key: str | None) -> Business:
    try:
        return _check_site(biz, slow_seconds, psi_key)
    except Exception as e:  # one odd page must not stop the whole run
        biz.site_status = "check failed"
        biz.issues = f"Could not check the site ({e.__class__.__name__})"
        return biz


def _check_site(biz: Business, slow_seconds: float, psi_key: str | None) -> Business:
    url = biz.website
    if not url:
        return biz
    issues: list[str] = []
    sess = requests.Session()
    sess.headers["User-Agent"] = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36")
    https_url = "https://" + url.split("://", 1)[1]
    resp = None
    ssl_broken = False
    t0 = time.monotonic()
    try:
        resp = sess.get(https_url, timeout=20, allow_redirects=True)
    except requests.exceptions.SSLError as e:
        # A real certificate problem (expired, wrong domain, self-signed).
        # A server that simply doesn't speak HTTPS also raises SSLError, of a different kind.
        ssl_broken = "certificate" in str(e).lower() or "hostname" in str(e).lower()
        if ssl_broken:
            # The certificate is bad, but we still read the page to check the rest.
            # We only read a public page here and send nothing.
            try:
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                t0 = time.monotonic()
                resp = sess.get(https_url, timeout=20, allow_redirects=True, verify=False)
            except requests.RequestException:
                resp = None
    except requests.RequestException:
        pass
    if resp is None:
        t0 = time.monotonic()
        try:
            resp = sess.get("http://" + url.split("://", 1)[1], timeout=20,
                            allow_redirects=True)
        except requests.RequestException as e:
            biz.site_status = "not reachable"
            biz.issues = f"The website does not open ({e.__class__.__name__})"
            return biz
    elapsed = time.monotonic() - t0

    biz.final_url = resp.url
    biz.load_seconds = f"{elapsed:.1f}"
    biz.site_status = str(resp.status_code)
    if resp.status_code >= 400:
        issues.append(f"The server returns error {resp.status_code}")

    on_https = resp.url.lower().startswith("https://")
    biz.https = "yes" if on_https else "no"
    if ssl_broken:
        issues.append("SSL certificate error: browsers show a \"Not secure\" warning")
    elif not on_https:
        issues.append("No HTTPS: browsers mark the site as \"Not secure\"")

    html = resp.text[:300_000] if "html" in resp.headers.get("Content-Type", "html") else ""
    has_vp = bool(VIEWPORT_RE.search(html))
    biz.mobile_viewport = "yes" if has_vp else "no"
    if html and not has_vp:
        issues.append("Not mobile-friendly (no meta viewport): the site looks tiny on phones")

    if elapsed > slow_seconds:
        issues.append(f"Slow loading: {elapsed:.1f} s (should be under {slow_seconds:.0f} s)")

    if psi_key and resp.status_code < 400:
        score = pagespeed_score(resp.url, psi_key)
        biz.pagespeed_mobile = score
        if score and int(score) < 50:
            issues.append(f"Low Google PageSpeed score on mobile: {score}/100")

    biz.issues = "; ".join(issues) if issues else NO_ISSUES
    return biz


# --------------------------------------------------------------------------- #
# Sorting and export
# --------------------------------------------------------------------------- #

def lead_sort_key(b: Business) -> tuple:
    """Reachable first: phone, email, socials; then by number of reviews."""
    contact = (0 if b.phone else 1, 0 if b.email else 1, 0 if b.socials else 1)
    try:
        reviews = -int(b.reviews or 0)
    except ValueError:
        reviews = 0
    return contact + (reviews, b.name.lower())


def site_sort_key(b: Business) -> tuple:
    """Sites with the most issues first: they are the easiest to pitch an upgrade to."""
    n_issues = 0 if b.issues in ("", NO_ISSUES) else b.issues.count(";") + 1
    return (-n_issues,) + lead_sort_key(b)


def group_by_niche(businesses: list[Business], niches: list[dict]) -> list[tuple[dict, list, list]]:
    groups = []
    for niche in niches:
        items = [b for b in businesses if b.niche == niche["name"]]
        with_site = sorted((b for b in items if b.website), key=site_sort_key)
        no_site = sorted((b for b in items if not b.website), key=lead_sort_key)
        groups.append((niche, with_site, no_site))
    return groups


def sheet_title(niche: dict, suffix: str, used: set[str]) -> str:
    """Excel limits sheet names to 31 characters and forbids []:*?/\\"""
    short = niche.get("short") or niche["name"]
    short = re.sub(r"[\[\]:*?/\\]", " ", short).strip()
    room = 31 - len(suffix) - 3
    title = f"{short[:room].rstrip()} · {suffix}"
    base, n = title, 2
    while title.lower() in used:
        title = f"{base[:28]}~{n}"
        n += 1
    used.add(title.lower())
    return title


def write_sheet(ws, rows: list[Business], cols: list[tuple[str, str]]) -> None:
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    ws.append([c[1] for c in cols])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    link_cols = {i for i, (k, _) in enumerate(cols, 1) if k in ("maps_link", "gmaps_search", "website")}
    for r_i, b in enumerate(rows, start=2):
        ws.append([getattr(b, c[0]) for c in cols])
        for c_i in link_cols:
            cell = ws.cell(row=r_i, column=c_i)
            if cell.value:
                cell.hyperlink = cell.value
                cell.font = Font(color="0563C1", underline="single")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for i, (key, head) in enumerate(cols, start=1):
        width = max([len(head)] + [len(str(getattr(b, key))) for b in rows[:200]])
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 50)


def export_xlsx(path: Path, groups: list[tuple[dict, list, list]]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Niche", "With website", "No website", "No website, has phone", "Total"])
    for cell in summary[1]:
        cell.font = Font(bold=True)
    used: set[str] = {"summary"}
    for niche, with_site, no_site in groups:
        if not with_site and not no_site:
            summary.append([niche["name"], 0, 0, 0, 0])
            continue
        summary.append([niche["name"], len(with_site), len(no_site),
                        sum(1 for b in no_site if b.phone), len(with_site) + len(no_site)])
        write_sheet(wb.create_sheet(sheet_title(niche, "website", used)), with_site, COLUMNS_WITH_SITE)
        write_sheet(wb.create_sheet(sheet_title(niche, "no website", used)), no_site, COLUMNS_NO_SITE)
    summary.column_dimensions["A"].width = 40
    for col in "BCDE":
        summary.column_dimensions[col].width = 22
    wb.save(path)


def safe_filename(s: str) -> str:
    return re.sub(r'[<>:"/\\|?*\']', "", s).strip().replace(" ", "_")[:60]


def export_csv(folder: Path, groups: list[tuple[dict, list, list]], sep: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for niche, with_site, no_site in groups:
        name = safe_filename(niche.get("short") or niche["name"])
        for suffix, rows, cols in [("with_website", with_site, COLUMNS_WITH_SITE),
                                   ("no_website", no_site, COLUMNS_NO_SITE)]:
            if not rows:
                continue
            # utf-8-sig so that Excel on Windows shows non-Latin text correctly
            with (folder / f"{name}__{suffix}.csv").open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=sep)
                w.writerow([c[1] for c in cols])
                for b in rows:
                    w.writerow([getattr(b, c[0]) for c in cols])
    return folder


# --------------------------------------------------------------------------- #
# Main logic
# --------------------------------------------------------------------------- #

def run(cfg: dict, source: str, do_check: bool, out_dir: Path, as_csv: bool,
        csv_sep: str, limit: int | None) -> Path:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    google_key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    psi_key = os.environ.get("PAGESPEED_API_KEY", "").strip() or None

    use_osm = source in ("osm", "both")
    use_google = source in ("google", "both")
    if use_google and not google_key:
        if source == "google":
            sys.exit("GOOGLE_MAPS_API_KEY is not set. See the \"Google Places API key\" "
                     "section in README.md.")
        log("GOOGLE_MAPS_API_KEY is not set, so only OpenStreetMap will be used.\n"
            "To add Google, see the \"Google Places API key\" section in README.md.\n")
        use_google = False

    niches = cfg["niches"]
    budget = GoogleBudget(int(cfg["google_max_requests"]))
    google_areas: dict = cfg["google_areas"]

    all_found: list[Business] = []
    for city in cfg["cities"]:
        for niche in niches:
            log(f"{city} / {niche['name']}")
            collected: list[Business] = []
            if use_osm:
                got = fetch_osm(city, niche, cfg["country"], cfg["language"], session)
                log(f"    OSM: {len(got)}")
                collected += got
                time.sleep(3)  # be gentle with the free public server
            if use_google:
                got = fetch_google(city, niche, google_key, cfg,
                                   google_areas.get(city, []), budget, session)
                log(f"    Google: {len(got)} (requests used: {budget.used})")
                collected += got
            if cfg["skip_chains"]:
                before = len(collected)
                collected = [b for b in collected if not b.chain]
                if before != len(collected):
                    log(f"    chain brands skipped: {before - len(collected)}")
            if limit:
                collected = collected[:limit]
            all_found += collected

    # shared deduplication: a business found in two niches stays in the first one
    businesses = dedupe(all_found)
    for b in businesses:
        b.gmaps_search = gmaps_search_link(b)
    log(f"\nUnique businesses: {len(businesses)} (before deduplication: {len(all_found)})")

    with_site_all = [b for b in businesses if b.website]
    if do_check and with_site_all:
        log(f"Checking {len(with_site_all)} websites (this can take a few minutes)...")
        slow = float(cfg["slow_seconds"])
        workers = int(cfg["check_workers"])
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for _ in ex.map(lambda b: check_site(b, slow, psi_key), with_site_all):
                done += 1
                if done % 50 == 0:
                    log(f"    checked {done}/{len(with_site_all)}")
        # sites that don't open at all stay in "website":
        # that is a reason to reach out too ("your site is down right now")

    groups = group_by_niche(businesses, niches)

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    if as_csv:
        result = export_csv(out_dir / f"leads_{stamp}", groups, csv_sep)
    else:
        result = out_dir / f"leads_{stamp}.xlsx"
        export_xlsx(result, groups)

    log(f"\n{'Niche':<40} {'website':>8} {'no website':>11}")
    for niche, ws, ns in groups:
        log(f"  {niche['name'][:38]:<38} {len(ws):>8} {len(ns):>11}")
    log(f"\nDone: {result}")
    if PROBLEMS:
        log("\nThere were problems during collection (data for these may be incomplete):")
        for p in PROBLEMS:
            log("  - " + p)
        log("You can simply run it again later: Overpass is often overloaded.")
    return result


# --------------------------------------------------------------------------- #
# Configuration: file + command line
# --------------------------------------------------------------------------- #

def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"{path} is not valid JSON: {e}")


def load_config_file(path_arg: str | None) -> tuple[dict, str]:
    """An explicit --config must exist. Otherwise use config.json, then config.example.json."""
    if path_arg:
        path = Path(path_arg)
        if not path.exists():
            sys.exit(f"Config file not found: {path}")
        return load_json(path), str(path)
    for path in (Path("config.json"), EXAMPLE_CONFIG):
        if path.exists():
            return load_json(path), str(path)
    return {}, ""


def build_config(args: argparse.Namespace) -> dict:
    file_cfg, used_path = load_config_file(args.config)
    cfg = {**DEFAULTS, **{k: v for k, v in file_cfg.items() if not k.startswith("_")}}

    # command-line values override the file
    if args.city:
        cfg["cities"] = [c for item in args.city for c in split_list(item)]
    if args.country is not None:
        cfg["country"] = args.country
    if args.language is not None:
        cfg["language"] = args.language
    if args.area:
        areas = [a for item in args.area for a in split_list(item)]
        cfg["google_areas"] = {c: areas for c in cfg["cities"]}
    if args.no_areas:
        cfg["google_areas"] = {}
    if args.include_chains:
        cfg["skip_chains"] = False
    if args.max_google_requests is not None:
        cfg["google_max_requests"] = args.max_google_requests
    if args.google_pages is not None:
        cfg["google_max_pages"] = args.google_pages
    if args.slow_seconds is not None:
        cfg["slow_seconds"] = args.slow_seconds
    if args.workers is not None:
        cfg["check_workers"] = args.workers
    cfg["country"] = (cfg["country"] or "").strip().upper()
    cfg["language"] = (cfg["language"] or "").strip().lower()

    # a one-off niche straight from the command line replaces the niches from the file
    if args.osm_tag or args.query:
        name = args.niche_name or (args.query or args.osm_tag)[0]
        cfg["niches"] = [{
            "name": name,
            "short": name[:18],
            "google_queries": args.query or [],
            "osm_tags": args.osm_tag or [],
        }]
    elif args.niche:
        wanted = [n.lower() for n in args.niche]
        cfg["niches"] = [n for n in cfg["niches"]
                         if any(w in n["name"].lower() or w in n.get("short", "").lower()
                                for w in wanted)]
        if not cfg["niches"]:
            sys.exit("No niche matches --niche. Run with --list-niches to see the names.")

    if used_path and not args.config:
        log(f"Using settings from {used_path}")
    if not cfg["cities"]:
        sys.exit("No city given. Add --city \"Your City\" or run: python site_lead.py --init")
    if not cfg["niches"]:
        sys.exit("No niches given. Add --osm-tag / --query, or run: python site_lead.py --init")
    return cfg


def ask(prompt: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{hint}: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def init_wizard(path: Path) -> None:
    """Interactive setup that writes config.json."""
    template = load_json(EXAMPLE_CONFIG) if EXAMPLE_CONFIG.exists() else {}
    print(f"site-lead setup: this creates {path}. Press Enter to accept the value in [brackets].\n")
    if path.exists() and ask(f"{path} already exists. Overwrite? (y/N)", "n").lower() != "y":
        print("Nothing changed.")
        return

    cities = split_list(ask("Cities, comma-separated, as written on the map (e.g. Kyiv, Lviv)"))
    while not cities:
        cities = split_list(ask("At least one city is needed"))
    country = ask("Country code, ISO 3166-1 (e.g. UA, PL, US, DE). Recommended", "").upper()
    language = ask("Language code for names and Google results (e.g. en, uk, pl)", "en").lower()

    all_niches = template.get("niches", [])
    niches = all_niches
    if all_niches:
        print("\nAvailable niches:")
        for i, n in enumerate(all_niches, 1):
            print(f"  {i:>2}. {n['name']}")
        picked = ask("Niche numbers, comma-separated (Enter = all)", "")
        if picked:
            nums = [int(x) for x in re.findall(r"\d+", picked)]
            niches = [all_niches[i - 1] for i in nums if 1 <= i <= len(all_niches)] or all_niches

    areas: dict[str, list[str]] = {}
    print("\nGoogle returns at most 60 results per query. Listing districts gives more results,\n"
          "but costs more paid requests. Skip this if you don't use Google.")
    for city in cities:
        a = split_list(ask(f"Districts of {city}, comma-separated (Enter = none)", ""))
        if a:
            areas[city] = a
    max_req = ask("Max paid Google requests per run", str(DEFAULTS["google_max_requests"]))

    cfg = {
        "cities": cities,
        "country": country,
        "language": language,
        "google_areas": areas,
        "niches": niches,
        "skip_chains": True,
        "google_max_pages": DEFAULTS["google_max_pages"],
        "google_max_requests": int(max_req) if max_req.isdigit() else DEFAULTS["google_max_requests"],
        "slow_seconds": DEFAULTS["slow_seconds"],
        "check_workers": DEFAULTS["check_workers"],
    }
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved {path}. Try a quick run:  python site_lead.py --limit 30")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="site_lead.py",
        description="Find local businesses with no website or a weak one "
                    "(OpenStreetMap + Google Places) and export them to Excel/CSV.",
        epilog="Examples:\n"
               "  python site_lead.py --init\n"
               "  python site_lead.py --city Kyiv --country UA --limit 30\n"
               "  python site_lead.py --city Warsaw --country PL --language pl "
               "--osm-tag amenity=dentist --query dentysta\n"
               "  python site_lead.py --niche dent --niche cafe --no-check\n\n"
               "Command-line options override the values in the config file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"site-lead {__version__}")

    g = ap.add_argument_group("setup")
    g.add_argument("--init", action="store_true",
                   help="interactive setup: asks a few questions and writes config.json")
    g.add_argument("--config", metavar="FILE",
                   help="settings file (default: config.json, else config.example.json)")
    g.add_argument("--list-niches", action="store_true",
                   help="show the niches from the config and exit")

    g = ap.add_argument_group("where to search")
    g.add_argument("--city", action="append", metavar="NAME",
                   help="city as written on the map; repeat or comma-separate for several")
    g.add_argument("--country", metavar="CODE",
                   help="ISO 3166-1 country code, e.g. UA, PL, US. Helps find the right city")
    g.add_argument("--language", metavar="CODE",
                   help="language for business names and Google results, e.g. en, uk, pl")
    g.add_argument("--area", action="append", metavar="NAME",
                   help="district to search in on Google (applies to every city); repeatable")
    g.add_argument("--no-areas", action="store_true",
                   help="ignore districts from the config: one Google query per city")

    g = ap.add_argument_group("what to search")
    g.add_argument("--niche", action="append", metavar="TEXT",
                   help="only niches whose name contains TEXT; repeatable")
    g.add_argument("--osm-tag", action="append", metavar="KEY=VALUE",
                   help="one-off niche: OpenStreetMap tag, e.g. amenity=dentist; repeatable")
    g.add_argument("--query", action="append", metavar="TEXT",
                   help="one-off niche: Google search text, e.g. \"dentist\"; repeatable")
    g.add_argument("--niche-name", metavar="NAME",
                   help="name for the one-off niche (default: the first query or tag)")
    g.add_argument("--include-chains", action="store_true",
                   help="keep chain brands (they are skipped by default)")

    g = ap.add_argument_group("sources and limits")
    g.add_argument("--source", choices=["osm", "google", "both"], default="both",
                   help="where to collect from (default: both; without a Google key only OSM)")
    g.add_argument("--limit", type=int, metavar="N",
                   help="take only the first N businesses per niche (for testing)")
    g.add_argument("--max-google-requests", type=int, metavar="N",
                   help="cap on paid Google requests per run (default 300)")
    g.add_argument("--google-pages", type=int, choices=[1, 2, 3], metavar="N",
                   help="Google result pages per query, 20 results each (1-3, default 3)")

    g = ap.add_argument_group("website check")
    g.add_argument("--no-check", action="store_true", help="don't check websites (faster)")
    g.add_argument("--slow-seconds", type=float, metavar="S",
                   help="a site loading longer than this is \"slow\" (default 3)")
    g.add_argument("--workers", type=int, metavar="N",
                   help="websites checked in parallel (default 8)")

    g = ap.add_argument_group("output")
    g.add_argument("--out", default="output", metavar="DIR",
                   help="folder for results (default: output)")
    g.add_argument("--csv", action="store_true",
                   help="write CSV files (one per niche and type) instead of Excel")
    g.add_argument("--csv-sep", default=",", metavar="CHAR",
                   help="CSV separator (default \",\"; use \";\" for Excel in many European locales)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)

    if args.init:
        init_wizard(Path(args.config or "config.json"))
        return
    if args.list_niches:
        file_cfg, used_path = load_config_file(args.config)
        if not file_cfg.get("niches"):
            sys.exit("No niches found. Run: python site_lead.py --init")
        print(f"Niches in {used_path}:")
        for n in file_cfg["niches"]:
            print(f"  - {n['name']}  (osm: {', '.join(n.get('osm_tags') or []) or '-'}; "
                  f"google: {', '.join(n.get('google_queries') or []) or '-'})")
        return

    cfg = build_config(args)
    run(cfg, args.source, not args.no_check, Path(args.out), args.csv, args.csv_sep, args.limit)


if __name__ == "__main__":
    main()
