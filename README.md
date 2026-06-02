# VIGIL

VIGIL is a local-first field intelligence engine for finding and prioritizing door-to-door turf.

Version 1 is intentionally small:

- CSV inputs
- availability-change detection
- layered signal scoring
- neighborhood rollups
- self-contained radar-style HTML output
- bounded public-source scanning
- lead-readiness blockers for sample rows, commercial rows, HOA/access restrictions, and unavailable addresses

No cloud database, paid APIs, proxy systems, or mapping vendors are required.

## Current Truth

The control room and pipeline run locally, but VIGIL should only dispatch from:

```text
outputs/qualified_lead_packages.csv
```

If that file only has headers, the system is doing the right thing: it has not found a verified residential lead that passed blockers yet.

For the honest source inventory, open:

```text
outputs/source-coverage.html
outputs/source_coverage.csv
```

Current source coverage is intentionally explicit:

- pulling: data lanes producing rows now
- partial_data: configured with some rows but not enough to trust alone
- configured: wired but empty or waiting on data
- needs_user_data: requires a manual export, account, provider session, or field input
- missing: not implemented yet

Current real intake includes:

- Dayton public pages, permit links, construction pages, PDF links, and GIS metadata via `scripts/Scan-PublicSourcesFast.ps1`
- Dayton public City Fiber serviceable-location GIS layer via `scripts/Import-CityFiberServiceable.ps1`
- Overture Maps address points in the local SQLite warehouse at `data/vigil.db`
- Manual/provider availability queue via `outputs/availability_check_queue.csv`

The City Fiber layer is useful as infrastructure evidence, but the public rows currently seen are commercial/city-facility style rows. VIGIL blocks those instead of packaging them as residential D2D leads.

The highest-value missing inputs are:

- real parcel/address exports for the operating counties
- owner-occupied/property-type fields from those parcel exports
- provider availability results from actual provider checks or approved exports
- permit records tied to addresses/projects, not just generic permit pages
- field feedback and outcome rows from reps

Those are the lanes that turn VIGIL from "scanner" into "qualified lead engine."

## Quick Start

From this folder on Windows, run the full local pipeline:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-All.ps1
```

That pulls configured public sources, appends new signals, scores turf, renders the radar, and builds an availability-check queue.

For normal interactive work, use local refresh:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-LocalRefresh.ps1
```

For emergency dispatch prep after importing addresses, use the lean refresh:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-DispatchRefresh.ps1
```

That exports the SQLite warehouse to `data/addresses.csv`, runs the native SQLite/Python scoring brain, rebuilds lead readiness, creates the provider queue, and splits the top probe batch across 10 rep slots.

For the max-data spine, run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Build-DataSpine.ps1 -RadiusMi 250
```

Open:

```text
outputs/data-spine.html
outputs/territory_coverage.csv
outputs/source_registry.csv
outputs/source_snapshots.csv
outputs/source_diff_events.csv
outputs/max_data_jobs.csv
outputs/coverage_gaps.csv
```

This builds the 250-mile territory fabric, source registry, local snapshot/diff ledger, and max-data job queue. Blank cells are included on purpose: they show where the address universe is still missing instead of pretending the uncovered area does not exist.

For a heavier emergency cycle that backfills addresses, scans public sources, refreshes dispatch outputs, and rebuilds the data spine:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-MaxDataRefresh.ps1 -RadiusMi 250
```

To gate the max-data queue into executable work versus blocked operator actions:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-MaxDataJobs.ps1
```

Open:

```text
outputs/operator-actions.html
outputs/operator_actions.csv
outputs/max_data_job_runs.csv
outputs/max_data_worker_summary.csv
```

Run with `-Execute` only after the required key/export files are present. The worker runs safe import lanes and marks missing-key/export/provider/field lanes as blocked instead of pretending they completed.

To run only the native intelligence brain:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Build-Intelligence.ps1 -RadiusMi 250 -ExportLimit 500000 -DispatchStrategy coverage_random
```

To keep expanding the real address universe from Overture Maps:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-OvertureTiles.ps1 -RadiusMi 180 -TileDeg 0.10 -MaxTiles 100 -MaxNewRows 50000 -ExportCsv -ExportLimit 100000
```

This is resumable. Run it repeatedly to keep filling the 3-hour Dayton radius. A full 180-mile all-address pull can become very large, so do it in bounded chunks instead of one giant fragile run.

For less babysitting, run the address backfill wrapper:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-AddressUniverseBackfill.ps1 -RadiusMi 250 -TileOrder random -MaxHours 3 -MaxBatches 10 -BatchTiles 100 -BatchNewRows 50000 -ExportLimit 250000
```

Each batch runs as a bounded child process with a timeout so one slow tile cannot freeze the loop forever.

For an always-on local worker loop:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-VigilLoop.ps1 -RadiusMi 250 -AddressBatchMinutes 90 -DispatchRefreshMinutes 180 -SourceScanMinutes 360
```

Use a desktop/VPS for this worker. Vercel is appropriate for a dashboard, not for long-running crawl jobs.

For the new lane-based stream runner:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-DataStreams.ps1 -Loop
```

That runs the fast automatic lanes continuously: provider queues, provider result intake, parcel result intake, City Fiber/GIS discovery, evidence, source coverage, and the operator dashboard. Heavy full-universe rebuilds are skipped by default so the loop does not freeze. Run one heavy pass intentionally with:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-DataStreams.ps1 -Once -Force -IncludeHeavy
```

Open:

```text
outputs/data-streams.html
outputs/data_stream_summary.csv
outputs/data_stream_runs.csv
```

Buyer-quality ZIP data is pulled from Census ACS. If Census requires a key on this machine, set it before running:

```powershell
$env:CENSUS_API_KEY = "your-key-here"
powershell -ExecutionPolicy Bypass -File .\scripts\Import-MarketQuality.ps1
```

County parcel exports go in:

```text
data/parcel_exports/
```

Then run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-ParcelCsv.ps1
```

The importer is column-flexible and looks for common parcel fields like parcel ID, site address, owner name, mailing address, land use, owner-occupied/homestead, units, year built, and assessed value.

Provider result exports go in:

```text
data/provider_exports/
```

Then run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-ProviderResults.ps1
```

For Supabase mirroring, first run `docs/supabase_schema.sql` in Supabase SQL editor, then set:

```powershell
$env:SUPABASE_URL = "https://your-project.supabase.co"
$env:SUPABASE_SERVICE_ROLE_KEY = "your-service-role-key"
powershell -ExecutionPolicy Bypass -File .\scripts\Sync-Supabase.ps1
```

Build the Magic Machine acquisition console:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Build-MagicMachine.ps1
```

Open:

```text
outputs/magic-machine.html
outputs/acquisition_targets.csv
outputs/provider_result_template.csv
```

This is the operating checklist. It ranks ZIPs by what data is missing and tells the team whether the next move is Census buyer-quality, county parcels, provider results, field feedback, or dispatch.

Build whole-neighborhood clearance:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Build-NeighborhoodClearance.ps1
```

Open:

```text
outputs/neighborhood-clearance.html
outputs/neighborhood_clearance.csv
outputs/cleared_neighborhoods.csv
outputs/pipeline_jobs.csv
```

This is the final product shape: each route-cell neighborhood gets a clearance status, data completeness, provider/parcel/buyer gaps, and the next action needed to turn it into usable turf.

Open the local command center:

```powershell
npm.cmd run dev
```

Then go to:

```text
http://localhost:3000
```

If Next reports that port 3000 is busy, use the printed fallback URL. In this workspace it has been running on `http://localhost:3001`.

To only run scoring:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Run-Vigil.ps1
```

If you have Python installed, this works too:

```powershell
python -m vigil.cli init
python -m vigil.cli run
```

Open:

```text
outputs/vigil-operator.html
outputs/vigil-radar.html
```

Generated outputs:

- `outputs/availability_events.csv`
- `outputs/source_coverage.csv`
- `outputs/source-coverage.html`
- `outputs/lead_readiness.csv`
- `outputs/qualified_lead_packages.csv`
- `outputs/lead-readiness.html`
- `outputs/city_fiber_serviceable.csv`
- `outputs/vigil-operator.html`
- `outputs/turf_scores.csv`
- `outputs/neighborhood_scores.csv`
- `outputs/vigil-radar.html`
- `outputs/turf_packages.csv`
- `outputs/turf-packages.html`
- `outputs/predicted_activation_zones.csv`
- `outputs/prediction-dashboard.html`
- `outputs/latest_source_hits.csv`
- `outputs/source_runs.csv`
- `outputs/source-dashboard.html`
- `outputs/evidence-dashboard.html`
- `outputs/evidence_review_queue.csv`
- `outputs/availability_check_queue.csv`
- `outputs/availability-checker.html`
- `outputs/rep_outcome_template.csv`
- `outputs/field-dashboard.html`
- `outputs/score_calibration.csv`
- `outputs/qualification_gaps.csv`
- `outputs/acquisition_targets.csv`
- `outputs/magic_summary.csv`
- `outputs/magic-machine.html`
- `outputs/data_spine_summary.csv`
- `outputs/data-spine.html`
- `outputs/source_registry.csv`
- `outputs/source_snapshots.csv`
- `outputs/source_diff_events.csv`
- `outputs/territory_fabric.csv`
- `outputs/territory_coverage.csv`
- `outputs/max_data_jobs.csv`
- `outputs/max_data_job_runs.csv`
- `outputs/operator_actions.csv`
- `outputs/max_data_worker_summary.csv`
- `outputs/operator-actions.html`
- `outputs/coverage_gaps.csv`
- `outputs/provider_result_template.csv`
- `outputs/neighborhood_clearance.csv`
- `outputs/cleared_neighborhoods.csv`
- `outputs/neighborhood-clearance.html`
- `outputs/pipeline_jobs.csv`

## Input Files

Seed files live in `data/`. Replace the sample rows with real field data.

Source config lives in `config/`.

### `data/addresses.csv`

The address universe VIGIL should score.

Important columns:

- `address_id`
- `address`
- `lat`
- `lon`
- `neighborhood`
- `property_type`

### `data/availability_checks.csv`

Availability observations over time.

Useful status values:

- `yes`
- `no`
- `unknown`

The strongest early event is a provider changing from `no` or `unknown` to `yes`.

### `data/signals.csv`

Weak-to-strong supporting evidence.

Example signal types:

- `permit`
- `pdf_mention`
- `construction`
- `utility_work`
- `road_closure`

### `data/rep_feedback.csv`

Field observations from reps.

Example feedback types:

- `easy_closes`
- `high_interest`
- `no_answer`
- `renter_heavy`
- `hoa_issue`
- `already_locked`

## V1 Operating Loop

1. Run `powershell -ExecutionPolicy Bypass -File .\scripts\Import-OvertureTiles.ps1 -RadiusMi 180 -MaxTiles 100 -MaxNewRows 50000 -ExportCsv -ExportLimit 100000`.
2. Run `powershell -ExecutionPolicy Bypass -File .\scripts\Run-DispatchRefresh.ps1`.
3. Use `outputs\rep_probe_batches.csv` for fast human/provider verification batches.
4. Use `outputs\provider_check_batches.csv` for provider availability checking.
5. Import provider results with `scripts\Import-AvailabilityQueueResults.ps1`.
6. Add parcel/property/HOA/owner-occupied exports as soon as they are available.
7. Add rep feedback after field work.
8. Dispatch only from `outputs/qualified_lead_packages.csv` once rows pass the blockers.

`outputs\rep_probe_batches.csv` is a probe list, not a verified knock list. It exists so the team can quickly verify provider availability and property quality without drowning in the full address universe.

## Field Outcomes

After knocking, add results to:

```text
data/rep_outcomes.csv
```

Or generate a starter template from the current top turf:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\New-RepOutcomeTemplate.ps1
```

Analyze outcomes:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Analyze-FieldOutcomes.ps1
```

The goal is not to be perfect. The goal is to start measuring what actually predicts good turf.

## Public Source Pulling

Configured sources are in `config/sources.csv`. The puller:

- downloads each source
- saves raw snapshots in `data/raw/`
- crawls matching child links
- scans for keywords in `config/keywords.csv`
- dedupes by content hash
- normalizes hits into `data/evidence.csv`
- writes scored signal rows into `data/evidence_signals.csv`

Run bounded source intake:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Scan-PublicSourcesFast.ps1
```

Run deeper source intake:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Update-VigilSources.ps1
```

The fast scanner is meant for daily use. The deeper scanner can take much longer because some public pages and PDFs are slow. PDF body extraction is optional. If `pdftotext` from Poppler is installed, VIGIL uses it. Otherwise it still scans PDF links/titles/URLs.

## Lead Readiness

`scripts\Build-LeadReadiness.ps1` combines score, availability, public evidence, City Fiber serviceability, and field feedback.

It blocks rows when it sees:

- sample, seed, demo, or test data
- latest availability is `no`
- commercial/business rows
- HOA, gated access, no-soliciting, property-manager, or similar restriction language
- negative field feedback like HOA issue, already locked, renter-heavy, or security/access issue

This avoids sending reps to weak, fake, or obviously bad turf.

## Import Provider Check Results

After filling `result_status` in `outputs/availability_check_queue.csv`, import those results:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-AvailabilityQueueResults.ps1
```

Valid statuses are `yes`, `no`, and `unknown`.

## Import FCC Baseline CSV

Download or export an FCC broadband CSV extract, then import it:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-FccBroadbandCsv.ps1 -CsvPath .\data\fcc\your-fcc-file.csv
```

If the file has VIGIL `address_id` values or nearby coordinates, it can feed baseline signals into scoring. Add `-AppendAvailability` only when the rows are address-level enough to treat as availability observations.
