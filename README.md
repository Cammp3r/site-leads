<div align="center">

# 📞 site-lead

**Find local businesses with no website or a weak one, and get a ready-to-use outreach spreadsheet.**

For freelancers and web studios who build websites for small businesses.

[![Tests](https://github.com/Cammp3r/site-lead/actions/workflows/tests.yml/badge.svg)](https://github.com/Cammp3r/site-lead/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/Cammp3r/site-lead)](https://github.com/Cammp3r/site-lead/releases)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![OpenStreetMap](https://img.shields.io/badge/data-OpenStreetMap-7EBC6F?logo=openstreetmap&logoColor=white)](https://www.openstreetmap.org/)
[![Google Places](https://img.shields.io/badge/optional-Google%20Places%20API-4285F4?logo=googlemaps&logoColor=white)](https://developers.google.com/maps/documentation/places/web-service)

**English** · [Українська](README.uk.md)

</div>

---

You pick a city and a niche (dentists, barbershops, cafés…). site-lead then:

1. collects businesses from **OpenStreetMap** (free, no key) and, if you have a key, from the **Google Places API**;
2. removes duplicates and drops chain brands;
3. splits them into **"website"** and **"no website"** (an Instagram or Facebook page instead of a site counts as "no website");
4. **audits every website**: does it load, does it use HTTPS, is it mobile-friendly, how fast it loads, what its Google PageSpeed score is;
5. writes everything to **Excel** or CSV, with the easiest leads at the top.

Works in any country: set the city, the country code and the language from the command line.

> [!NOTE]
> site-lead only collects and checks public data. It never contacts anyone, and it has no bulk-messaging feature on purpose.

## ✨ Features

| | |
|---|---|
| 🗺️ **Two data sources** | OpenStreetMap with no key + Google Places API for fuller coverage |
| 🌍 **Any city, any country** | `--city`, `--country`, `--language` |
| ⌨️ **Fully configurable from the command line** | or with an interactive `--init` wizard, or a JSON config |
| 🏙️ **District-level search** | works around Google's 60-results-per-query cap |
| 🧹 **Deduplication** | by phone, by name + website, or by name + address |
| 🔍 **Website audit** | HTTPS, SSL certificate, meta viewport, load time, PageSpeed |
| 📝 **Plain-language issues** | ready-made phrases to quote in your message |
| 📊 **Excel or CSV** | summary sheet + two sheets per niche, filters, clickable links |
| 💸 **Spending guard** | a cap on paid Google requests per run |
| 🔁 **Resilient** | several Overpass mirrors, automatic retries with backoff |

## 🚀 Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/Cammp3r/site-lead.git
cd site-lead
pip install -r requirements.txt
```

**Option A: one command, no config.** Dentists in Warsaw:

```bash
python site_lead.py --city Warsaw --country PL --osm-tag amenity=dentist --query dentist --limit 30
```

**Option B: the setup wizard.** Answer a few questions (cities, country, language, niches) and it writes `config.json` for you:

```bash
python site_lead.py --init
python site_lead.py --limit 30      # trial run: 30 businesses per niche
python site_lead.py                 # full run
```

The result lands in `output/`, e.g. `output/leads_20261218_1030.xlsx`.

<details>
<summary><b>Step by step for Windows, if you have never run Python</b></summary>

1. Install Python from https://www.python.org/downloads/ and tick **Add Python to PATH** during installation.
2. Open the project folder, type `cmd` in the File Explorer address bar and press Enter.
3. Run:
   ```
   pip install -r requirements.txt
   py site_lead.py --init
   py site_lead.py --limit 30
   ```
4. Open the file from the `output` folder in Excel.

</details>

## ⌨️ Command-line options

Command-line options override the config file. See them all with `python site_lead.py --help`.

**Setup**

| Option | What it does |
|---|---|
| `--init` | interactive setup that writes `config.json` |
| `--config FILE` | settings file (default: `config.json`, else `config.example.json`) |
| `--list-niches` | show the niches from the config and exit |

**Where to search**

| Option | What it does |
|---|---|
| `--city NAME` | city as written on the map, local or English name; repeat or comma-separate for several |
| `--country CODE` | ISO 3166-1 code (`UA`, `PL`, `US`, `DE`…). Recommended: it makes sure the right city is found |
| `--language CODE` | language for business names and Google results (`en`, `uk`, `pl`…) |
| `--area NAME` | a district to search in on Google; repeatable |
| `--no-areas` | ignore districts from the config: one Google query per city |

**What to search**

| Option | What it does |
|---|---|
| `--niche TEXT` | only niches from the config whose name contains TEXT; repeatable |
| `--osm-tag KEY=VALUE` | a one-off niche: an [OpenStreetMap tag](https://wiki.openstreetmap.org/wiki/Map_features), e.g. `amenity=dentist`; repeatable |
| `--query TEXT` | a one-off niche: Google search text, e.g. `"dentist"`; repeatable |
| `--niche-name NAME` | name for the one-off niche |
| `--include-chains` | keep chain brands (skipped by default) |

**Sources, limits, output**

| Option | What it does |
|---|---|
| `--source osm\|google\|both` | where to collect from (default `both`) |
| `--limit N` | only the first N businesses per niche (for testing) |
| `--max-google-requests N` | cap on paid Google requests per run (default 300) |
| `--google-pages 1-3` | Google result pages per query, 20 results each |
| `--no-check` | skip website checks (faster) |
| `--slow-seconds S` | a site loading longer than this is "slow" (default 3) |
| `--workers N` | websites checked in parallel (default 8) |
| `--out DIR` | output folder (default `output`) |
| `--csv` | CSV files instead of Excel |
| `--csv-sep CHAR` | CSV separator; use `";"` for Excel in many European locales |

### Examples

```bash
# Cafés and restaurants from the built-in niche list, Kyiv, OSM only
python site_lead.py --city Kyiv --country UA --niche cafe --niche restaurant --source osm

# Several cities at once
python site_lead.py --city "Berlin, Hamburg" --country DE --language de --niche dent

# Plumbers in Austin via Google, two districts, at most 50 paid requests
python site_lead.py --city Austin --country US --query plumber --area Downtown --area "East Austin" \
  --source google --max-google-requests 50

# Fast run without website checks, CSV for a German Excel
python site_lead.py --no-check --csv --csv-sep ";"
```

## 🛠️ Config file

For repeat runs, keep your settings in `config.json` (created by `--init`, or copied from `config.example.json`):

```jsonc
{
  "cities": ["Kyiv"],                // as on the map, local or English name
  "country": "UA",                   // ISO 3166-1 code
  "language": "en",                  // names and Google results
  "google_areas": { "Kyiv": ["Obolonskyi district", "..."] },
  "niches": [
    {
      "name": "Dentists",            // full niche name
      "short": "Dentists",           // short name for the Excel sheet (up to ~18 chars)
      "google_queries": ["dentist"], // Google search text
      "osm_tags": ["amenity=dentist", "healthcare=dentist"]
    }
  ],
  "skip_chains": true,
  "google_max_pages": 3,
  "google_max_requests": 300,
  "slow_seconds": 3.0,
  "check_workers": 8
}
```

`config.example.json` ships with 18 ready-made niches: beauty salons, barbershops, dentists, clinics, vets, car services, cafés, restaurants, fitness, florists, hotels, lawyers, real estate, schools, tattoo, tech repair, furniture and photo studios. `config.json` is in `.gitignore`, so your settings stay local.

## 📊 What you get

A **Summary** sheet with counts per niche, then two sheets per niche, e.g. **"Dentists · website"** and **"Dentists · no website"**.

**"… · website"**: the sites with the most issues come first:

| Name | Phone | Website | Load time, s | HTTPS | Mobile-friendly | Website issues (for your message) |
|---|---|---|---|---|---|---|
| Example Dental | 044 000 00 00 | example-dental.com | 6.2 | no | no | No HTTPS: browsers mark the site as "Not secure"; Not mobile-friendly…; Slow loading: 6.2 s |

**"… · no website"**: businesses with a phone come first, plus their social links and a **"Find on Google Maps"** link (handy for OpenStreetMap entries without a phone).

<sub>The row above is made up for illustration.</sub>

## 🔑 Google Places API key (optional)

Without a key site-lead uses OpenStreetMap only. OSM coverage varies a lot by country and often lacks phone numbers.

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and attach a billing account (Google requires one even for the free tier).
2. Enable **Places API (New)**. Optionally also enable **PageSpeed Insights API** for speed scores.
3. Create an API key and restrict it to those APIs.
4. Set a daily quota under **Quotas** so you can't overspend. The phone and website fields are billed at a higher tier, so check Google's current pricing.
5. Put the key in an environment variable. Never commit it:

   ```bash
   # macOS / Linux
   export GOOGLE_MAPS_API_KEY="your_key"
   export PAGESPEED_API_KEY="your_key"     # optional

   # Windows (reopen cmd afterwards)
   setx GOOGLE_MAPS_API_KEY "your_key"
   setx PAGESPEED_API_KEY "your_key"
   ```

## ✉️ How to reach out

Write each message yourself, 10–20 a day, each one tailored to the business. Something like:

> Hi! My name is [name], I build websites for businesses in [city]. I had a look at your clinic's website:
> it takes about 6 seconds to load, and on phones the browser marks it as "Not secure".
> That makes some visitors leave for a competitor before they even see your services.
> I'd be happy to show you, for free, what to fix and what it would cost.
> If you're not interested, just reply and I won't bother you again.

For businesses without a website, mention what you saw (a great Instagram, say) and what a site would add: showing up in Google search, online booking, prices in one place.

Map data can be outdated. Open the business's listing from the spreadsheet before you write.

## ⚖️ Responsible use

- **No spam.** Bulk identical messages sent without consent are spam, and accounts get banned for it. Write personally and respect "no". Check your local rules on cold outreach (e.g. GDPR, CAN-SPAM).
- **OpenStreetMap** data is licensed under [ODbL](https://www.openstreetmap.org/copyright): credit "© OpenStreetMap contributors" if you publish it, and don't hammer the free, shared Overpass servers.
- **Google Places** data is subject to the [Google Maps Platform Terms](https://cloud.google.com/maps-platform/terms), including limits on storing data. Staying within them is your responsibility.
- **Personal data.** Sole-trader contacts can be personal data. Use them only for a relevant business offer and delete them on request.

## ❓ FAQ

<details>
<summary><b>"There were problems during collection" at the end</b></summary>

The public Overpass (OpenStreetMap) servers are often overloaded. site-lead waits and retries on several mirrors, but if that still fails, run it again later, or rerun only the affected niches with `--niche`.
</details>

<details>
<summary><b>OSM found 0 businesses for my city</b></summary>

Write the city name the way it is on [openstreetmap.org](https://www.openstreetmap.org/), in the local language or English, and add `--country`. Without `--country`, a city with a common name (Paris, Springfield) may match the wrong place.
</details>

<details>
<summary><b>How much does Google cost?</b></summary>

It depends on the number of cities, niches and districts. Start with `--limit 30` and one niche, watch the "requests used" counter in the console, and keep `--max-google-requests` and your Cloud Console quota low.
</details>

## 🗺️ Roadmap

- [ ] Find emails and social links on the business's own website
- [ ] Flag outdated copyright years and missing booking/contact forms
- [ ] Resume an interrupted long run
- [ ] Translated spreadsheet columns and issue texts
- [ ] A simple web interface

Have an idea? [Open an issue](https://github.com/Cammp3r/site-lead/issues).

## 🤝 Contributing

Pull requests are welcome! For larger changes, please open an issue first to discuss the idea.

1. Fork the repo and create a branch: `git checkout -b feature/my-idea`
2. Test on a small run: `python site_lead.py --city <city> --country <code> --niche cafe --limit 10 --source osm`
3. Run the tests: `pip install -r requirements-dev.txt`, then `python -m pytest`
4. Open a pull request describing what changed and why

See [CHANGELOG.md](CHANGELOG.md) for the version history.

## 📄 License

[MIT](LICENSE). Use it, change it, share it.

If site-lead helped you land a client, a ⭐ helps others find it.
