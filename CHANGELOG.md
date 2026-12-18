# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [2.0.0] - 2026-12-19

The project is now **site-lead** (it used to be called obzvin) and is usable in any country.

### Added
- Every setting is available as a command-line option, overriding the config file:
  `--city`, `--country`, `--language`, `--area`, `--no-areas`, `--include-chains`,
  `--max-google-requests`, `--google-pages`, `--slow-seconds`, `--workers`, `--csv-sep`.
- One-off niches straight from the command line: `--osm-tag`, `--query`, `--niche-name`.
  No config file is needed for a quick run.
- `--init`: an interactive wizard that writes `config.json`.
- `--list-niches` and `--version`.
- Country and language support: cities are found by local or English name and only
  inside the given country; Google gets the matching region and language.
- Falls back to `config.example.json` when there is no `config.json`.
- Test suite (pytest) and GitHub Actions CI on Linux and Windows, Python 3.10–3.13.
- Automatic GitHub releases from version tags.

### Changed
- Renamed the script from `leads.py` to `site_lead.py`.
- Everything is in English: console messages, `--help`, spreadsheet columns,
  sheet names and the website-issue texts.
- `config.example.json` now has English niches and the new `country` and `language` keys.
- CSV files use `,` by default; pass `--csv-sep ";"` for Excel in many European locales.
- Phone-based deduplication compares the last 9 digits, so it works for any country.

### Upgrading from 1.0.0
- Run `python site_lead.py` instead of `python leads.py`.
- Add `"country"` and `"language"` to your `config.json`
  (e.g. `"UA"` and `"uk"` to keep the old behaviour).

## [1.0.0] - 2026-12-18

First version (as obzvin, Ukrainian interface).

### Added
- Business collection from OpenStreetMap (Overpass) and the Google Places API (New).
- District-level Google search to get past the 60-results-per-query limit.
- Deduplication by phone, name + website and name + address; chain brands skipped.
- Website check: availability, HTTPS and SSL certificate, mobile viewport,
  load time, optional Google PageSpeed score, issues in plain language.
- Excel report with a summary sheet and "with website" / "no website" sheets per niche;
  CSV export.
- Spending guard for paid Google requests.

[Unreleased]: https://github.com/Cammp3r/site-lead/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/Cammp3r/site-lead/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/Cammp3r/site-lead/releases/tag/v1.0.0
