# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-01

### Added

- First release of `relseed`, a privacy-safe synthetic test data generator.
- YAML and JSON schemas for one or more tables, with field types for names,
  emails, phones, dates, numbers, enums, free text, addresses, URLs, IPv4,
  constants and foreign keys.
- Deterministic generation from a seed, with unique columns, nullable rates
  and referential integrity across tables.
- `relseed generate`, `relseed profile` and `relseed check` on the command line.
- Writers for CSV, JSON Lines, SQL inserts and, with the optional `parquet`
  extra, Parquet.
- CSV profiler that captures types, ranges, null rates and category
  distributions without copying personal values from the source file.
- Leak check that flags output rows identical to a source row, overlapping
  identifying values, and real-looking emails, phone numbers, Social Security
  numbers, payment-card numbers and public IPv4 addresses.
- A static GitHub Pages demo that generates sample rows in the browser.
