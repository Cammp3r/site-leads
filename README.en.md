<div align="center">

# 📞 obzvin

**Finds local businesses with no website or a weak one, and turns them into a ready-to-use outreach spreadsheet.**

For freelancers and web studios who build websites for small businesses.

[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![OpenStreetMap](https://img.shields.io/badge/data-OpenStreetMap-7EBC6F?logo=openstreetmap&logoColor=white)](https://www.openstreetmap.org/)
[![Google Places](https://img.shields.io/badge/optional-Google%20Places%20API-4285F4?logo=googlemaps&logoColor=white)](https://developers.google.com/maps/documentation/places/web-service)

[Українська](README.md) · **English**

</div>

---

You pick a city and a set of niches (dentists, barbershops, cafés…). obzvin then:

1. collects businesses from **OpenStreetMap** (free, no key) and, if you have a key, from the **Google Places API**;
2. removes duplicates and drops chain brands;
3. splits businesses into **"has a website"** and **"no website"** (an Instagram or Facebook page instead of a site counts as "no website");
4. **audits every website**: does it load, does it use HTTPS, is it mobile-friendly, how fast it loads, what its Google PageSpeed score is;
5. writes everything to **Excel**, with the easiest leads at the top.

> [!NOTE]
> obzvin only collects and checks data. It never contacts anyone, and it has no bulk-messaging feature on purpose.

> [!IMPORTANT]
> obzvin currently targets **Ukraine**: Google queries use `regionCode: UA` and Ukrainian, phone normalization expects +380 numbers, and the spreadsheet columns and the "issues" text are in Ukrainian. OpenStreetMap collection works for any city. Support for other countries is the top item on the roadmap, and PRs are welcome.

## ✨ Features

| | |
|---|---|
| 🗺️ **Two data sources** | OpenStreetMap with no key + Google Places API for fuller coverage |
| 🏙️ **District-level search** | works around Google's 60-results-per-query cap |
| 🧹 **Deduplication** | by phone, by name + website, or by name + address |
| 🔍 **Website audit** | HTTPS, SSL certificate, meta viewport, load time, PageSpeed |
| 📝 **Plain-language issues** | ready-made phrases you can quote in your message |
| 📊 **Excel or CSV** | summary sheet + two sheets per niche, filters, clickable links |
| 💸 **Spending guard** | a cap on paid Google requests per run |
| 🔁 **Resilient** | several Overpass mirrors, automatic retries with backoff |

## 🚀 Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/<your-username>/obzvin.git
cd obzvin
pip install -r requirements.txt
cp config.example.json config.json      # Windows: copy config.example.json config.json
python leads.py --limit 30              # trial run: 30 businesses per niche
python leads.py                         # full run
```

The result lands in `output/`, e.g. `output/leads_20261218_1030.xlsx`.

## ⚙️ Options

| Flag | What it does |
|---|---|
| `--limit N` | take only the first N businesses per niche (for testing) |
| `--niche TEXT` | only niches whose name contains TEXT; repeatable |
| `--source osm\|google\|both` | where to collect from (default `both`) |
| `--no-check` | skip website checks (faster) |
| `--csv` | CSV instead of Excel: one file per niche and type |
| `--config FILE` | use another config file |
| `--out DIR` | output folder (default `output`) |

## 🛠️ Configuration

Edit `config.json`: `cities`, `niches` (each with `name`, `short`, `google_queries`, `osm_tags`), `google_areas` (districts per city), `skip_chains`, `google_max_pages`, `google_max_requests`, `slow_seconds`, `check_workers`. `config.example.json` ships with 18 ready-made niches. OSM tags are listed on the [OpenStreetMap wiki](https://wiki.openstreetmap.org/wiki/Map_features).

## 🔑 Google Places API key (optional)

Without a key obzvin uses OpenStreetMap only. To add Google, enable **Places API (New)** (and optionally **PageSpeed Insights API**) in Google Cloud Console, create a key restricted to those APIs, set a daily quota, and export it:

```bash
export GOOGLE_MAPS_API_KEY="your_key"
export PAGESPEED_API_KEY="your_key"   # optional
```

Never commit your key.

## ⚖️ Responsible use

- **No spam.** Write personal messages, a few a day, and respect "no".
- **OpenStreetMap** data is licensed under [ODbL](https://www.openstreetmap.org/copyright): credit "© OpenStreetMap contributors" if you publish it, and don't hammer the public Overpass servers.
- **Google Places** data is subject to the [Google Maps Platform Terms](https://cloud.google.com/maps-platform/terms), including limits on storing data. Staying within them is your responsibility.
- **Personal data.** Sole-trader contacts can be personal data. Use them only for a relevant business offer and delete them on request.

## 🤝 Contributing

PRs are welcome! For larger changes, open an issue first. Test with a small run: `python leads.py --limit 10 --niche <niche>`.

## 📄 License

[MIT](LICENSE)

If obzvin helped you land a client, a ⭐ helps others find it.
