# Source Strategy

VIGIL should pull from real public surfaces first, then layer provider checks and field feedback on top.

## Current Real Sources

Configured in `config/sources.csv`:

- Dayton Agenda Center: agendas, packets, and PDFs.
- Dayton Public Works pages: road, construction, engineering, and utility clues.
- Dayton Online Permit System page: permit portal discovery and page-change monitoring.
- Dayton ArcGIS REST services root: live GIS service discovery.
- Dayton Fiber Optics MapServer: public GIS fiber layer metadata/features when queryable.
- Dayton Address Search MapServer: public address/GIS context.

## Why This Shape

The public source puller is intentionally generic:

- Download the source.
- Save a raw snapshot.
- Crawl matching child links.
- Extract text from HTML.
- Use `pdftotext` if installed for PDF body text.
- Scan configured keywords.
- Deduplicate hits by content hash.
- Append compatible rows into `data/signals.csv`.

That gives us real intake without locking VIGIL to one brittle scraper.

## Provider Availability

Provider availability pages are the strongest signal, but many provider sites use session state, anti-bot systems, captchas, and terms that can change. VIGIL starts with a browser-assisted queue:

- `outputs/availability_check_queue.csv`
- `outputs/availability-checker.html`

The operator checks each provider/address and logs the result in `data/availability_checks.csv`.

Later, if a provider exposes a clean API or approved partner feed, add it as a dedicated connector.

## Next Connectors

High-value additions:

- FCC fixed broadband data download import.
- ODOT and county construction feeds.
- City council packet PDF text extraction with Poppler installed.
- Address geocoding/import from county GIS.
- Permit portal exports if the portal provides CSV or public query endpoints.
- Rep mobile form for feedback entry.
