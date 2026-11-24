# Presentation experiment results

Generated: 2026-11-24T14:41:23-08:00

Fresh runs of the current working copy; existing source changes were preserved.

A separate [selected route-pair experiment](selected_routes/README.md) screens
all 506 ordered building pairs and simulates four favorable examples. It achieves
8.78% aggregate exposure reduction across those selected trips; the original
ten-trip results below are unchanged.

## Shared settings

- Dataset: USC OSM trimmed campus graph.
- Ten trip requests from models/routing/example_ten_trips.json; speeds and requests identical across cases.
- Hot scenario; weather and shade held at 11:00 while movement advances.
- Timestep: 20 seconds. Maximum simulated duration: 20 minutes.
- Minimum-exposure travel budget: fixed at departure, 2.5 times the fastest walking-plus-waiting trip.
- Exposure: integral of max(0, UTCI - 26 C) over walking and signal-wait minutes, stopped at arrival.
- Unsafe time: time with UTCI >= 38 C; waiting uses the outgoing walkway condition.
- All outputs are software simulation results.

## Aggregate results

| Experiment | Baseline exposure (degree-min) | Comparison exposure (degree-min) | Reduction | Total travel-time change |
| --- | ---: | ---: | ---: | ---: |
| Zero versus ten controlled misters | 870.9533 | 837.8632 | 3.7993% | -9.5935 s |
| Shortest distance versus minimum exposure | 838.4083 | 837.8632 | 0.0650% | +3.8092 s |

Both experiments completed all ten pairs. Every case reports a cumulative audit PASS. A PASS checks implemented requirements; it does not mean that every route stays below the unsafe heat threshold.

## Points to mention in the speech

- Misting experiment: both runs use minimum-exposure routing; compare zero versus ten controlled misters. This measures the combined outcome with independently adapting routes.
- Routing experiment: both runs use the same ten misters; compare shortest-distance routing against minimum-exposure routing.
- Routing experiment: 9 of ten final routes are identical.
- P10: exposure 199.10 to 198.55 degree-min; travel time changes by +3.81 seconds and distance by +5.33 meters.
- Interpret the routing benefit as small under this tested setting. These runs do not establish performance across other times, weather scenarios, or demand patterns.

## Files to present

- 6_shortest_vs_cooled.gif: animated routing comparison.
- 6_shortest_vs_cooled.png: final routing comparison, charts and per-trip table.
- 7_route_differences.png: P10 route detail, showing its changed route. This selected example does not change the ten-trip experiment or aggregate results.
- 7_route_differences.svg: editable vector version.
- 5_trip_comparison.gif / .png: animated and final with/without-misting comparison.
- Matching CSV files contain per-trip results; JSON files include settings, assignments, final states, audit status and time series.
- experiment_summary.json: aggregate values calculated from the fresh results.

## Reproduce

Run from the project root with the project Python environment:

```powershell
.\.venv\Scripts\python.exe tools/compare_misting.py --mode routes --routing-strategy minimum_exposure --misting-count 10 --time 11:00 --scenario hot --dt 20 --duration-min 20 --max-travel-ratio 2.5 --out presentation
.\.venv\Scripts\python.exe tools/compare_misting.py --mode misting --routing-strategy minimum_exposure --misting-count 10 --time 11:00 --scenario hot --dt 20 --duration-min 20 --max-travel-ratio 2.5 --out presentation
.\.venv\Scripts\python.exe tools/plot_route_differences.py --input presentation/6_shortest_vs_cooled.json --out presentation
```

## Validation

- All ten trip pairs arrived in each experiment.
- All four case audits PASS across the observation.
- Three experiment-accounting tests passed: python -m unittest tools.test_compare_misting.
- Route-detail plotting validates reconstructed trajectory distances against recorded movement.
- Route-detail figure visually inspected.
