#!/usr/bin/env python3
"""
Збір контактів бізнесів в Україні з OpenStreetMap і Google Places API,
поділ по категоріях на "з сайтом" / "без сайту" і базова перевірка сайтів.

Скрипт тільки збирає й перевіряє дані. Він нічого нікому не надсилає.

Запуск:  py leads.py
Довідка: py leads.py --help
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

USER_AGENT = "leads-collector/1.1 (python-requests)"

# Перший сервер найстабільніший; решта запасні.
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
PAGESPEED_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

# Посилання, які означають "сайту як такого немає, лише соцмережа/агрегатор"
SOCIAL_HOSTS = (
    "instagram.com", "facebook.com", "fb.com", "t.me", "telegram.me",
    "tiktok.com", "youtube.com", "linktr.ee", "taplink.cc", "taplink.ws",
    "viber.com", "wa.me", "whatsapp.com", "google.com", "goo.gl",
    "maps.app.goo.gl", "booksy.com", "prom.ua", "olx.ua", "2gis.ua",
    "uklon.com.ua", "glovoapp.com", "bolt.eu", "business.site",
)


# --------------------------------------------------------------------------- #
# Модель даних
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
    # заповнюється перевіркою сайту
    site_status: str = ""
    final_url: str = ""
    load_seconds: str = ""
    https: str = ""
    mobile_viewport: str = ""
    pagespeed_mobile: str = ""
    issues: str = ""


COLUMNS_WITH_SITE = [
    ("name", "Назва"), ("category", "Категорія"), ("city", "Місто"),
    ("address", "Адреса"), ("phone", "Телефон"), ("email", "Email"),
    ("website", "Сайт"), ("site_status", "Статус сайту"),
    ("load_seconds", "Завантаження, с"), ("https", "HTTPS"),
    ("mobile_viewport", "Мобільна версія"), ("pagespeed_mobile", "PageSpeed (моб.)"),
    ("issues", "Проблеми сайту (для листа)"), ("socials", "Соцмережі"),
    ("rating", "Рейтинг"), ("reviews", "Відгуків"), ("chain", "Мережа"),
    ("maps_link", "Картка на карті"), ("gmaps_search", "Знайти в Google Maps"),
    ("source", "Джерело"),
]
COLUMNS_NO_SITE = [
    ("name", "Назва"), ("category", "Категорія"), ("city", "Місто"),
    ("address", "Адреса"), ("phone", "Телефон"), ("email", "Email"),
    ("socials", "Соцмережі"), ("rating", "Рейтинг"), ("reviews", "Відгуків"),
    ("chain", "Мережа"), ("maps_link", "Картка на карті"),
    ("gmaps_search", "Знайти в Google Maps"), ("source", "Джерело"),
]


# --------------------------------------------------------------------------- #
# Допоміжне
# --------------------------------------------------------------------------- #

PROBLEMS: list[str] = []   # що пішло не так; друкуємо в кінці, щоб не загубилось


def log(msg: str) -> None:
    print(msg, flush=True)


def problem(msg: str) -> None:
    PROBLEMS.append(msg)
    log("    УВАГА: " + msg)


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    url = url.split(";")[0].strip()  # в OSM буває кілька через ;
    if not re.match(r"^https?://", url, re.I):
        url = "http://" + url
    return url


def is_social(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    return any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)


def phone_digits(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    if d.startswith("380"):
        d = d[2:]          # 380XXXXXXXXX -> 0XXXXXXXXX
    elif d.startswith("80") and len(d) == 11:
        d = d[1:]
    return d[-10:] if len(d) >= 10 else d


def norm_name(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"[«»\"'`’ʼ.,()\-–—]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def split_website(biz: Business) -> None:
    """Якщо в полі "сайт" стоїть соцмережа, переносимо її в socials."""
    if biz.website:
        url = normalize_url(biz.website)
        if is_social(url):
            biz.socials = ", ".join(filter(None, [biz.socials, url]))
            biz.website = ""
        else:
            biz.website = url


def gmaps_search_link(biz: Business) -> str:
    """Посилання, яке відкриває пошук цього бізнесу в Google Maps.
    Корисно для бізнесів з OSM без телефону: там зазвичай видно телефон і Instagram."""
    q = " ".join(p for p in (biz.name, biz.address, biz.city) if p)
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(q)


# --------------------------------------------------------------------------- #
# Джерело 1: OpenStreetMap (Overpass API), ключ не потрібен
# --------------------------------------------------------------------------- #

def build_overpass_query(city: str, tags: list[str]) -> str:
    selectors = []
    for t in tags:
        if "=" in t:
            k, v = t.split("=", 1)
            selectors.append(f'  nwr["{k}"="{v}"]["name"](area.a);')
        else:
            selectors.append(f'  nwr["{t}"]["name"](area.a);')
    city_q = city.replace('"', "")
    return (
        "[out:json][timeout:240];\n"
        f'area["name"="{city_q}"]["boundary"="administrative"]->.a;\n'
        "(\n" + "\n".join(selectors) + "\n);\n"
        "out center tags;"
    )


def osm_element_to_business(el: dict, city: str, niche: str) -> Business | None:
    t = el.get("tags", {})
    name = t.get("name:uk") or t.get("name")
    if not name:
        return None
    addr_parts = [t.get("addr:street", ""), t.get("addr:housenumber", "")]
    address = " ".join(p for p in addr_parts if p).strip()
    socials = [t.get(k) for k in ("contact:instagram", "contact:facebook",
                                   "contact:telegram", "contact:viber",
                                   "contact:tiktok") if t.get(k)]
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
        chain=("так (" + (t.get("brand") or "бренд") + ")") if is_chain else "",
        maps_link=f"https://www.openstreetmap.org/{el.get('type')}/{el.get('id')}",
        source="OSM",
    )
    split_website(biz)
    return biz


def overpass_request(query: str, session: requests.Session) -> list[dict] | None:
    """Overpass часто перевантажений (429/504) або повертає порожню відповідь.
    Пробуємо кілька кіл по всіх серверах із зростаючою паузою."""
    waits = [0, 20, 45, 90]
    last = ""
    for round_no, wait in enumerate(waits, start=1):
        if wait:
            log(f"    Overpass зайнятий, чекаю {wait} с (спроба {round_no}/{len(waits)})...")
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
                last = f"{endpoint}: відповідь не JSON"
                continue
            remark = data.get("remark", "")
            if "runtime error" in remark.lower() or "timed out" in remark.lower():
                last = f"{endpoint}: {remark[:120]}"
                continue
            return data.get("elements", [])
    problem(f"OSM не відповів після всіх спроб ({last})")
    return None


def fetch_osm(city: str, niche: dict, session: requests.Session) -> list[Business]:
    tags = niche.get("osm_tags") or []
    if not tags:
        return []
    elements = overpass_request(build_overpass_query(city, tags), session)
    if elements is None:
        return []
    return [b for el in elements if (b := osm_element_to_business(el, city, niche["name"]))]


# --------------------------------------------------------------------------- #
# Джерело 2: Google Places API (New), Text Search. Потрібен ключ.
# --------------------------------------------------------------------------- #

PLACES_FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber",
    "places.websiteUri", "places.googleMapsUri", "places.businessStatus",
    "places.primaryTypeDisplayName", "places.rating", "places.userRatingCount",
    "nextPageToken",
])


class GoogleBudget:
    """Обмеження кількості платних запитів за один запуск."""
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self.warned = False

    def take(self) -> bool:
        if self.used >= self.limit:
            if not self.warned:
                problem(f"Google: досягнуто ліміт {self.limit} запитів за запуск "
                        "(google_max_requests у config.json). Решту запитів пропущено.")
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


def fetch_google(city: str, niche: dict, api_key: str, max_pages: int, areas: list[str],
                 budget: GoogleBudget, session: requests.Session) -> list[Business]:
    """Google віддає максимум 60 результатів на один запит (3 сторінки по 20).
    Щоб зібрати більше, той самий запит повторюємо для кожного району міста."""
    out: list[Business] = []
    seen: set[str] = set()
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": PLACES_FIELDS,
    }
    for q in niche.get("google_queries") or []:
        for area in (areas or [""]):
            text = " ".join(p for p in (q, area, city) if p)
            body = {"textQuery": text, "languageCode": "uk",
                    "regionCode": "UA", "pageSize": 20}
            for _ in range(max_pages):
                if not budget.take():
                    return out
                try:
                    r = session.post(PLACES_URL, headers=headers, json=body, timeout=30)
                except requests.RequestException as e:
                    problem(f"Google: помилка мережі ({e.__class__.__name__}) на «{text}»")
                    break
                if r.status_code != 200:
                    msg = ""
                    try:
                        msg = r.json().get("error", {}).get("message", "")
                    except ValueError:
                        pass
                    problem(f"Google відповів {r.status_code}: {msg[:200]}")
                    if r.status_code in (400, 401, 403):
                        return out  # ключ/доступ не той, далі пробувати марно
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
                time.sleep(2)  # токен наступної сторінки активується не одразу
    return out


# --------------------------------------------------------------------------- #
# Дедуплікація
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
    """Один бізнес = той самий телефон, або та сама назва + той самий сайт/адреса."""
    result: list[Business] = []
    index: dict[str, Business] = {}
    for b in items:
        keys = []
        pd = phone_digits(b.phone)
        if len(pd) >= 9:
            keys.append("tel:" + pd)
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
# Перевірка сайту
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
    except Exception as e:  # одна дивна сторінка не повинна зупиняти весь запуск
        biz.site_status = "помилка перевірки"
        biz.issues = f"Не вдалося перевірити ({e.__class__.__name__})"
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
        # Справжня проблема сертифіката (прострочений, не той домен, самопідписаний).
        # Якщо сервер просто не вміє HTTPS, це теж SSLError, але іншого типу.
        ssl_broken = "certificate" in str(e).lower() or "hostname" in str(e).lower()
        if ssl_broken:
            # Сертифікат поганий, але сторінку все одно читаємо, щоб перевірити решту.
            # Тут ми лише читаємо публічну сторінку, нічого не надсилаємо.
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
            biz.site_status = "не відкривається"
            biz.issues = f"Сайт не відкривається ({e.__class__.__name__})"
            return biz
    elapsed = time.monotonic() - t0

    biz.final_url = resp.url
    biz.load_seconds = f"{elapsed:.1f}"
    biz.site_status = str(resp.status_code)
    if resp.status_code >= 400:
        issues.append(f"Сервер повертає помилку {resp.status_code}")

    on_https = resp.url.lower().startswith("https://")
    biz.https = "так" if on_https else "ні"
    if ssl_broken:
        issues.append("Помилка SSL-сертифіката: браузер покаже попередження «небезпечно»")
    elif not on_https:
        issues.append("Немає HTTPS: браузер позначає сайт як «не захищений»")

    html = resp.text[:300_000] if "html" in resp.headers.get("Content-Type", "html") else ""
    has_vp = bool(VIEWPORT_RE.search(html))
    biz.mobile_viewport = "так" if has_vp else "ні"
    if html and not has_vp:
        issues.append("Немає мобільної адаптації (meta viewport): на телефоні сайт виглядає дрібним")

    if elapsed > slow_seconds:
        issues.append(f"Повільне завантаження: {elapsed:.1f} с (бажано до {slow_seconds:.0f} с)")

    if psi_key and resp.status_code < 400:
        score = pagespeed_score(resp.url, psi_key)
        biz.pagespeed_mobile = score
        if score and int(score) < 50:
            issues.append(f"Низька оцінка Google PageSpeed на мобільних: {score}/100")

    biz.issues = "; ".join(issues) if issues else "суттєвих проблем не знайдено"
    return biz


# --------------------------------------------------------------------------- #
# Сортування і експорт
# --------------------------------------------------------------------------- #

def lead_sort_key(b: Business) -> tuple:
    """Спершу ті, з ким можна зв'язатися: телефон, email, соцмережі; потім за відгуками."""
    contact = (0 if b.phone else 1, 0 if b.email else 1, 0 if b.socials else 1)
    try:
        reviews = -int(b.reviews or 0)
    except ValueError:
        reviews = 0
    return contact + (reviews, b.name.lower())


def site_sort_key(b: Business) -> tuple:
    """Спершу сайти з найбільшою кількістю проблем: їм найлегше продати покращення."""
    n_issues = 0 if b.issues in ("", "суттєвих проблем не знайдено") else b.issues.count(";") + 1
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
    """Excel обмежує назву аркуша 31 символом і забороняє []:*?/\\"""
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
    summary.title = "Підсумок"
    summary.append(["Категорія", "З сайтом", "Без сайту", "Без сайту, але з телефоном", "Усього"])
    for cell in summary[1]:
        cell.font = Font(bold=True)
    used: set[str] = {"підсумок"}
    for niche, with_site, no_site in groups:
        if not with_site and not no_site:
            summary.append([niche["name"], 0, 0, 0, 0])
            continue
        summary.append([niche["name"], len(with_site), len(no_site),
                        sum(1 for b in no_site if b.phone), len(with_site) + len(no_site)])
        write_sheet(wb.create_sheet(sheet_title(niche, "з сайтом", used)), with_site, COLUMNS_WITH_SITE)
        write_sheet(wb.create_sheet(sheet_title(niche, "без сайту", used)), no_site, COLUMNS_NO_SITE)
    summary.column_dimensions["A"].width = 40
    for col in "BCDE":
        summary.column_dimensions[col].width = 16
    wb.save(path)


def safe_filename(s: str) -> str:
    return re.sub(r'[<>:"/\\|?*\']', "", s).strip().replace(" ", "_")[:60]


def export_csv(folder: Path, groups: list[tuple[dict, list, list]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for niche, with_site, no_site in groups:
        name = safe_filename(niche.get("short") or niche["name"])
        for suffix, rows, cols in [("z_saitom", with_site, COLUMNS_WITH_SITE),
                                   ("bez_saitu", no_site, COLUMNS_NO_SITE)]:
            if not rows:
                continue
            # utf-8-sig, щоб Excel на Windows правильно показав кирилицю
            with (folder / f"{name}__{suffix}.csv").open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow([c[1] for c in cols])
                for b in rows:
                    w.writerow([getattr(b, c[0]) for c in cols])
    return folder


# --------------------------------------------------------------------------- #
# Головна логіка
# --------------------------------------------------------------------------- #

def run(cfg: dict, source: str, do_check: bool, out_dir: Path, as_csv: bool,
        limit: int | None, only_niches: list[str] | None) -> Path:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    google_key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    psi_key = os.environ.get("PAGESPEED_API_KEY", "").strip() or None

    use_osm = source in ("osm", "both")
    use_google = source in ("google", "both")
    if use_google and not google_key:
        if source == "google":
            sys.exit("Не задано GOOGLE_MAPS_API_KEY. Див. README.md, розділ про ключ.")
        log("GOOGLE_MAPS_API_KEY не задано, тож збираю тільки з OpenStreetMap.\n"
            "Щоб додати Google, див. README.md, розділ «Ключ Google Places API».\n")
        use_google = False

    niches = cfg["niches"]
    if only_niches:
        wanted = [n.lower() for n in only_niches]
        niches = [n for n in niches
                  if any(w in n["name"].lower() or w in n.get("short", "").lower() for w in wanted)]
        if not niches:
            sys.exit("Жодна ніша не підійшла під --niche. Перевір назви в config.json.")

    skip_chains = bool(cfg.get("skip_chains", True))
    budget = GoogleBudget(int(cfg.get("google_max_requests", 300)))
    google_areas: dict = cfg.get("google_areas", {})

    all_found: list[Business] = []
    for city in cfg["cities"]:
        for niche in niches:
            log(f"{city} / {niche['name']}")
            collected: list[Business] = []
            if use_osm:
                got = fetch_osm(city, niche, session)
                log(f"    OSM: {len(got)}")
                collected += got
                time.sleep(3)  # не навантажуємо безкоштовний сервер
            if use_google:
                got = fetch_google(city, niche, google_key,
                                   int(cfg.get("google_max_pages", 3)),
                                   google_areas.get(city, []), budget, session)
                log(f"    Google: {len(got)} (запитів використано: {budget.used})")
                collected += got
            if skip_chains:
                before = len(collected)
                collected = [b for b in collected if not b.chain]
                if before != len(collected):
                    log(f"    відкинуто мережевих брендів: {before - len(collected)}")
            if limit:
                collected = collected[:limit]
            all_found += collected

    # спільна дедуплікація: бізнес, знайдений у двох нішах, лишається в першій
    businesses = dedupe(all_found)
    for b in businesses:
        b.gmaps_search = gmaps_search_link(b)
    log(f"\nУнікальних бізнесів: {len(businesses)} (до дедуплікації {len(all_found)})")

    with_site_all = [b for b in businesses if b.website]
    if do_check and with_site_all:
        log(f"Перевіряю {len(with_site_all)} сайтів (це може зайняти кілька хвилин)...")
        slow = float(cfg.get("slow_seconds", 3.0))
        workers = int(cfg.get("check_workers", 8))
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for _ in ex.map(lambda b: check_site(b, slow, psi_key), with_site_all):
                done += 1
                if done % 50 == 0:
                    log(f"    перевірено {done}/{len(with_site_all)}")
        # сайти, що не відкриваються взагалі, все одно лишаємо в "з сайтом":
        # це теж привід для листа ("ваш сайт зараз недоступний")

    groups = group_by_niche(businesses, niches)

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    if as_csv:
        result = export_csv(out_dir / f"leads_{stamp}", groups)
    else:
        result = out_dir / f"leads_{stamp}.xlsx"
        export_xlsx(result, groups)

    log("\nКатегорія                               з сайтом  без сайту")
    for niche, ws, ns in groups:
        log(f"  {niche['name'][:38]:<38} {len(ws):>8} {len(ns):>10}")
    log(f"\nГотово: {result}")
    if PROBLEMS:
        log("\nПід час збору були проблеми (дані по цих місцях можуть бути неповні):")
        for p in PROBLEMS:
            log("  - " + p)
        log("Можна просто запустити ще раз пізніше, Overpass часто буває перевантажений.")
    return result


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Збір і сортування бізнес-контактів (OSM + Google Places)")
    ap.add_argument("--config", default="config.json", help="файл налаштувань (за замовчуванням config.json)")
    ap.add_argument("--source", choices=["osm", "google", "both"], default="both",
                    help="звідки збирати (за замовчуванням both; без ключа Google працює тільки OSM)")
    ap.add_argument("--niche", action="append",
                    help="зібрати лише нішу, що містить цей текст (можна кілька разів), "
                         "напр. --niche стомат --niche кав")
    ap.add_argument("--no-check", action="store_true", help="не перевіряти сайти")
    ap.add_argument("--csv", action="store_true", help="зберегти в CSV (окремий файл на кожну категорію)")
    ap.add_argument("--limit", type=int, default=None,
                    help="взяти лише перші N бізнесів у кожній ніші (для тесту)")
    ap.add_argument("--out", default="output", help="папка для результатів")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        sys.exit(f"Не знайдено {cfg_path}. Скопіюй config.example.json у config.json і відредагуй.")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    run(cfg, args.source, not args.no_check, Path(args.out), args.csv, args.limit, args.niche)


if __name__ == "__main__":
    main()
