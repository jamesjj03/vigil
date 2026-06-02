# VIGIL V1 Plan

## What We Are Building First

A local turf radar that helps answer four questions:

1. Which addresses recently became available?
2. Which neighborhoods have layered activation signals?
3. Which turf should reps hit now, watch, or ignore?
4. Which field observations should change the next score?

This is not a cloud platform yet. It is a local loop.

## V1 Inputs

- Address list with latitude, longitude, neighborhood, and property type.
- Availability checks over time.
- Weak signals from permits, PDFs, utility notes, construction, and road closures.
- Rep feedback after knocking.

## V1 Outputs

- `outputs/availability_events.csv`
- `outputs/turf_scores.csv`
- `outputs/neighborhood_scores.csv`
- `outputs/vigil-radar.html`

## First Real Workflow

1. Pick one test market area, probably Dayton.
2. Add 50 to 200 real addresses to `data/addresses.csv`.
3. Run initial availability checks manually and log them in `data/availability_checks.csv`.
4. Add any PDF/permit/construction signals to `data/signals.csv`.
5. Run `powershell -ExecutionPolicy Bypass -File .\scripts\Run-Vigil.ps1`.
6. Send a small team to the top-scored pockets.
7. Log what happened in `data/rep_feedback.csv`.
8. Run it again and see whether the score improves.

## What Not To Build Yet

- Paid APIs
- Cloud hosting
- Proxy rotation
- Real-time scraping
- Big database design
- AI prediction layer
- Rep mobile app

Those only matter after the local scoring loop proves it can find better turf.

## Success Criteria

V1 is useful if it can consistently show:

- A real availability flip.
- A ranked list of addresses or neighborhoods.
- The reasons behind every score.
- Whether reps agreed or disagreed with the ranking after knocking.

The first win is not automation. The first win is measurable signal quality.
