# Selected route-pair experiment

**Selected examples, not an unbiased estimate of campus-wide improvement.**

## How pairs were chosen

- Screened all 506 ordered origin-destination pairs among 23 mapped buildings.
- Used the first origin entrance and any reachable destination entrance, matching normal routing.
- Held conditions equal to the original ten-trip routing experiment: hot weather at 11:00, ten controlled misters, 1.4 m/s walking speed, and a fixed departure-time budget of 2.5 times the fastest trip.
- Ranked snapshot plans by absolute exposure saved, then percentage saved, then names for deterministic ties.
- Selected the top four positive-saving pairs, excluding reverse-direction duplicates. All four are new pairs relative to the original ten trips.
- All four selected trips lead to Engemann Student Health Center and share portions of their routes. They illustrate favorable route alternatives and are not independent geographic samples.
- 66 of the 506 screened ordered pairs had positive exposure savings; all candidate results are retained in candidate_search.csv and candidate_search.json.

## Full simulation results

- Ran both strategies through Control, Environment, Heat Exposure, Routing, Pedestrian and Verification.
- Timestep: 20 seconds; maximum observation: 20 minutes; all four pairs arrived.
- Weather and shade held fixed; walking, signal waiting and replanning advance normally.
- Each strategy uses the identical misting layout, commands, trip requests and walking speeds.
- Both cumulative audits PASS. All travel budgets were met. Every selected pair has different completed routes.
- Actual accumulated exposure savings match the screening estimates within 0.000001 degree-minutes.

| Origin (all destinations: Engemann Student Health Center) | Shortest exposure | Minimum exposure | Exposure saved | Travel-time change |
| --- | ---: | ---: | ---: | ---: |
| Salvatori Computer Science Center | 150.05 | 131.96 | 12.06% | -12.77 s |
| Hughes Aircraft Electrical Engineering Center | 138.02 | 127.31 | 7.76% | +11.23 s |
| Olin Hall of Engineering | 122.37 | 112.83 | 7.80% | +20.68 s |
| Ronald Tutor Hall | 134.73 | 125.19 | 7.08% | +20.68 s |

Exposure units: degree-minutes (UTCI excess above 26 C integrated over actual walking and waiting time). Travel-time change = minimum exposure minus shortest distance.

**Aggregate exposure: 545.18 to 497.29 degree-minutes, a 8.78% reduction across the four selected trips.**

- The strongest pair saves 18.10 degree-minutes (12.06%); total travel time is also 12.77 seconds shorter despite a slightly longer physical route, because it avoids more signal waiting.
- The other three pairs add approximately 11-21 seconds while reducing exposure by approximately 7-8%.
- Unsafe-threshold time decreases on all four trips; an audit PASS still does not mean that all segments are below the heat threshold.
- Original ten-trip results remain unchanged in the parent folder. Report the 8.78% as a selected-case result, separately from the original 0.065% ten-trip routing result.

## Files

- 6_shortest_vs_cooled.gif: animated side-by-side comparison.
- 6_shortest_vs_cooled.png: final side-by-side map, exposure chart and per-trip table.
- 6_shortest_vs_cooled.csv / .json: full experimental results, settings, assignments, final trajectories, time series and audit statuses.
- 7_route_differences.png / .svg: detailed route overlays for all four selected pairs.
- 7_route_differences.csv: route differences and outcome changes.
- experiment_summary.csv / .json: savings, percentages, time and distance changes.
- candidate_search.csv / .json: every screened pair and explicit selection procedure.
- selected_trips.json: requests used in this separate simulation.

## Reproduce

From the project root:

```powershell
.\.venv\Scripts\python.exe tools/find_exposure_pairs.py --out presentation/selected_routes --count 4
.\.venv\Scripts\python.exe tools/compare_misting.py --mode routes --trips presentation/selected_routes/selected_trips.json --routing-strategy minimum_exposure --misting-count 10 --time 11:00 --scenario hot --dt 20 --duration-min 20 --max-travel-ratio 2.5 --out presentation/selected_routes
.\.venv\Scripts\python.exe tools/plot_route_differences.py --input presentation/selected_routes/6_shortest_vs_cooled.json --out presentation/selected_routes --pedestrians 1 2 3 4
```

Three experiment-accounting tests also pass (python -m unittest tools.test_compare_misting).
