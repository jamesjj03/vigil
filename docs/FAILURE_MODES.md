# VIGIL Failure Modes

## Provider Availability Fails

Provider sites may block automation, change flows, use captchas, or show different results by session.

Mitigation:

- Keep provider checks browser-assisted unless there is an approved feed or stable API.
- Log every result into `data/availability_checks.csv`.
- Treat `no -> yes` flips as high value, but track the source.

## PDF Extraction Misses Signals

Some PDFs are scanned images, not text. `pdftotext` will miss those.

Mitigation:

- Save raw PDFs in `data/raw/`.
- Use `pdftotext` when installed.
- Add OCR later for scanned packets.
- Keep `outputs/evidence_review_queue.csv` for manual inspection.

## Public Documents Create False Positives

Words like fiber, utility, construction, permit, or broadband can appear in policy documents that do not indicate neighborhood activation.

Mitigation:

- Weight broad documents lower.
- Raise confidence only when a hit has neighborhood, address, coordinates, layer evidence, or repeated source agreement.
- Review low-confidence rows in `outputs/evidence-dashboard.html`.

## GIS Layers Use Weird Coordinates

ArcGIS layers may use Web Mercator, state-plane coordinates, missing geometry, pagination, or hidden fields.

Mitigation:

- Convert common Web Mercator coordinates.
- Store raw layer discovery in `outputs/arcgis_layers.csv`.
- Keep address imports as candidates before merging.

## Address Base Layer Is Incomplete

The radar is only as complete as `data/addresses.csv`.

Mitigation:

- Run `scripts/Import-AddressBaseLayer.ps1`.
- Review `outputs/address_import_candidates.csv`.
- Append only after checking the import quality.

## Scores Look Smart But Do Not Sell

A strong infrastructure signal does not guarantee good D2D turf.

Mitigation:

- Log field outcomes in `data/rep_outcomes.csv`.
- Watch `outputs/score_calibration.csv`.
- Penalize signals that repeatedly produce low contact or sales rates.

## Saturation Decay Is Wrong

The best activation window may vary by provider, neighborhood, team, and season.

Mitigation:

- Track activation age.
- Compare day 1-7, week 2, month 1, and older turf.
- Use experiments in `data/experiments.csv`.

## Prediction Becomes Fake

Prediction mode is weak until there is enough history linking pre-activation signals to actual availability flips and rep outcomes.

Mitigation:

- Treat `outputs/predicted_activation_zones.csv` as a pre-knock/watch queue.
- Do not confuse predictions with confirmed availability.
- Backtest predictions once enough history exists.
