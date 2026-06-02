# VIGIL Buildout Roadmap

## Layer 1: Public Source Intake

Status: started with public-source crawler, ArcGIS discovery, raw snapshots, source dashboard, and evidence normalization.

Purpose:

- Pull public webpages.
- Crawl relevant PDF/document links.
- Query public ArcGIS services.
- Snapshot raw data.
- Extract keyword-based infrastructure signals.
- Deduplicate hits.

Main files:

- `config/sources.csv`
- `config/keywords.csv`
- `scripts/Update-VigilSources.ps1`
- `scripts/Discover-ArcGisLayers.ps1`
- `scripts/Build-Evidence.ps1`
- `data/source_hits.csv`
- `outputs/source-dashboard.html`
- `outputs/evidence-dashboard.html`

## Layer 2: Availability Truth

Status: started with browser-assisted queue, queue importer, and FCC CSV baseline hook.

Purpose:

- Track provider availability by address over time.
- Detect `no -> yes` flips.
- Treat activation flips as the highest-confidence signal.

Main files:

- `data/availability_checks.csv`
- `outputs/availability_check_queue.csv`
- `outputs/availability-checker.html`
- `scripts/New-AvailabilityQueue.ps1`
- `scripts/Import-AvailabilityQueueResults.ps1`
- `scripts/Import-FccBroadbandCsv.ps1`

Next:

- Add clean provider feeds where available.
- Add FCC broadband data import as a slow baseline.
- Keep blocked/captcha provider checks manual unless an approved endpoint exists.

## Layer 3: Scoring Engine

Status: started with signal weights, confidence-fed evidence signals, activation freshness bonuses, and stale availability decay.

Purpose:

- Combine availability, public-source signals, property traits, and rep feedback.
- Rank addresses and neighborhoods.
- Explain every score.

Main files:

- `scripts/Run-Vigil.ps1`
- `vigil/scoring.py`
- `outputs/turf_scores.csv`
- `outputs/neighborhood_scores.csv`

Next:

- Add saturation decay by activation age.
- Add confidence score separate from turf score.
- Add source reliability weights.
- Add negative signals like heavy renters, bad access, locked buildings, and HOA issues.

## Layer 4: Radar and Operator UI

Status: started with radar, source dashboard, evidence dashboard, prediction queue, turf packages, provider checker, field outcomes, and operator home.

Purpose:

- Show where the system sees movement.
- Keep the operator out of raw spreadsheets when possible.

Main files:

- `outputs/vigil-radar.html`
- `outputs/source-dashboard.html`
- `outputs/evidence-dashboard.html`
- `outputs/prediction-dashboard.html`
- `outputs/turf-packages.html`
- `outputs/availability-checker.html`
- `outputs/vigil-operator.html`

Next:

- Add map tiles or static basemap.
- Add filters by signal type, age, provider, and confidence.
- Add click-through evidence panels.
- Add turf package export for reps.

## Layer 5: Rep Feedback Loop

Status: started with outcome CSV, template generator, field dashboard, and score calibration.

Purpose:

- Turn field observations into training data.
- Learn what good turf actually looks like.

Main files:

- `data/rep_feedback.csv`
- `data/rep_outcomes.csv`
- `scripts/New-RepOutcomeTemplate.ps1`
- `scripts/Analyze-FieldOutcomes.ps1`

Next:

- Add a local feedback form.
- Add outcome fields: doors knocked, contacts, pitches, sales, callbacks, no-answer rate.
- Add experiment labels so split tests are measurable.

## Layer 6: Experiments

Status: started with `data/experiments.csv` and outcome summaries grouped by experiment.

Purpose:

- Compare turf hypotheses instead of guessing.

Examples:

- activation age: day 1-3 vs week 2 vs month 2
- housing age
- density
- neighborhood income bands
- provider mix
- morning vs evening windows
- pre-knock vs no pre-knock

## Layer 7: Prediction

Status: first heuristic queue added.

Purpose:

- Predict likely activation before availability flips.

Do this only after enough history exists:

- public signals before activation
- availability changes
- rep outcomes
- source reliability
- neighborhood response curves

The prediction layer starts as `scripts/Predict-ActivationZones.ps1`, which builds `outputs/predicted_activation_zones.csv`. It is a pre-knock/watch queue, not a confirmed activation feed.
