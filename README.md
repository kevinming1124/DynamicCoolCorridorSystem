# Dynamic Cool Corridor System

New developers and GPT sessions should begin with [HANDOFF.md](HANDOFF.md).

## Python version

- 3.12

## Java requirement

The MoonLight STREL engine requires Java 21 or newer and a `JAVA_HOME`
environment variable that points to the installed JDK.

## Environment setup

Create and activate a virtual environment, then install the project
dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

The root requirements install pythermalcomfort for UTCI calculations and MoonLight 0.3.1 for STREL.
OSMnx and plotting packages are optional, for rebuilding/running the standalone prototype.

## Project structure

- DynamicCoolCorridorSystem/
    - utils/
        - graph/ (shared nodes, edges, actuators, graph state, and JSON loading)
        - pipeline/ (shared model input and output contracts)
    - models/
        - _template/ (copyable, human-editable model starter)
        - environment/ (weather, generated or scheduled shade, and mist cooling)
        - heat_exposure/ (UTCI, exposure, and unsafe-heat flags)
        - control/ (mister commands and traffic-signal waits)
        - routing/ (heat-weighted route assignment; optional demo/ and osm_build/ tools)
        - pedestrian/ (persistent movement, signal waits, and occupancy)
        - verification/ (final hybrid STREL and Python requirements verifier)
    - dataset/
        - usc_osm_trimmed/ (default: 832 nodes and 930 real-map segments)
        - campus_50/ (50-node fictional grid with a shade schedule)
        - tiny_campus_block/ (9-node fictional test graph)
    - tests/ (automated model and graph utility checks)
    - main.py
    - requirements.txt

## Creating a model

Start with [`models/_template`](models/_template/README.md). Each model keeps
human-tunable values in a small `config.json`, declares zero or more input
and output properties, and exposes the shared Python input/output interface.
Models that only update existing graph state may report no output properties.

Run the template example and checks from the project root:

```powershell
python -m models._template.model
```

## Running the pipeline

Run every configured model stage from the project root:

```powershell
python main.py
```

Select one of the proposed USC misting layouts without copying the map:

```powershell
python main.py --misting-count 4 --debug-dir debug/misting-4
python main.py --misting-count 6 --debug-dir debug/misting-6
python main.py --misting-count 10 --debug-dir debug/misting-10
python main.py --misting-count 0 --debug-dir debug/misting-0
```

The layouts use the first 4, 6, or 10 ordered placements in
`dataset/usc_osm_trimmed/misting_scenarios.json`; zero is the no-misting baseline.
Only misting actuators are replaced in memory. Existing signals, map geometry,
buildings, and shade are shared. Every mister starts off and uses the same 10.8 F
full cooling strength. Walkways are cut where they cross a mister's circle, so
only the piece inside the circle is cooled (17 walkways cut for 4 misters, 49 for 10). Control switches misters
on at 35 C and off below 33 C of uncooled UTCI (see `models/control/README.md`). The environment configuration supplies the shared radius
(currently 10 m); startup rejects overlapping or touching cooling circles and
invalid anchors. Placement names refer to hypothetical locations on the graph.

Omitting `--misting-count` preserves the dataset's original actuators (two
misters on USC). Explicit scenarios require a matching `misting_scenarios.json`
in the selected dataset; these layouts are provided only for USC. Debug outputs
from every stage record `diagnostics.misting_scenario`, including count, radius,
positions, cooling strengths, and preserved non-misting actuator IDs. Keep trips,
weather, rounds, and pedestrian timestep equal when comparing layouts. The zero
baseline retains signal control, so it isolates the effect of adding misting.

Save the complete output of each stage for debugging:

```powershell
python main.py --debug-dir debug
```

The dataset is loaded once. Initialization runs Environment -> Heat Exposure
to supply the controller's inputs. Each round then runs Control -> Environment
-> Heat Exposure -> Routing -> Pedestrian -> Verification, carrying the updated graph into the next round.
One pedestrian simulator is reused for every round. By default,
one round runs after initialization. Choose a positive number of rounds:

```powershell
python main.py --rounds 5 --time 13:00 --scenario hot --debug-dir debug
```

With `--time`, time and scenario stay fixed across rounds. Each round's environment applies
the latest misting commands, then heat exposure is recalculated. Final heat
results reflect the final round's misting state. Signals reflect the control
decision made at the start of that round. Legacy directional LEDs pass through
unchanged; the controller does not update them.

Debug files are grouped under `initialization/` and `round_001/`, `round_002/`,
and so on. The completion output lists final actuator states.

### Simulating a daytime range

`--time-range` advances the clock through the day instead of holding `--time`
fixed. The flag alone simulates 08:00 to 17:00:

```powershell
python main.py --time-range --misting-count 4
python main.py --time-range 11:00-15:00 --trips models/routing/example_trips.json
python main.py --time-range --pedestrian-dt 300 --env-update-min 60
```

Each round advances the clock by `--pedestrian-dt` (default 60 s in this mode),
so the default day is 540 one-minute rounds, about 2 minutes of runtime on USC.
Environment refreshes weather and shade every `--env-update-min` minutes (default 30),
counted from the start time. Rounds between refreshes reuse the latest refresh time.
Control, Heat Exposure, Routing, Pedestrian and Verification still run every round.
`--rounds` is optional here and may stop the run early, but never past the end
time. The range must lie within Environment's sunrise and sunset hours
(06:00-20:00). The scenario stays fixed for the whole day. A full day with
`--debug-dir` writes 540 round folders, so leave that option out unless you need it.

`build_initialization_pipeline()` defines the initialization stages;
`build_pipeline()` defines one round. `run_pipeline()` executes a single pass,
and `run_simulation()` initializes and repeats the rounds. The final output is
the verification audit, preserving pedestrian diagnostics and environmental/heat properties. Each stage receives
the graph produced by the previous stage, including accumulated properties.

## Requirements verification audit

Verification audits every round without changing routes, commands, or movement.
The default `minimum_exposure` policy minimizes total walking-plus-waiting heat
exposure within a departure-time travel budget. The budget is 2.5 times the
fastest available trip at assignment by default; `--max-travel-ratio` changes it.
Elapsed walking and waiting consume the same budget across replanning rounds.
An independent constrained search checks optimality and the budget. If changing
conditions make it impossible, the fastest remaining route is used and the
budget violation is reported explicitly. Heat-threshold safety remains reported
separately. Optional `safe_first` preserves the previous safety-first policy;
`shortest_distance` is checked against its distance-only objective.
All checks use current conditions; there is no heat prediction or forecast input.

Run automated USC audit checks using real upstream model evidence:

```powershell
python -m unittest tests.verification.test_model
```

Per-pedestrian results, actuator checks and round history are in
`diagnostics.verification`, saved as `round_001/06_requirements_verification.json`
when debugging is enabled. Routing replans walking pedestrians using the selected
objective; verification audits it independently and never changes routes. See
[`models/verification/README.md`](models/verification/README.md) for scope,
input evidence, result codes and commands.

## Animations

`tools/make_animations.py` renders six GIFs from real pipeline runs on the USC
map into `docs/animations/`. Walkways are coloured by felt heat (UTCI; 38 C and
above is unsafe, drawn thicker), misters are blue when on, and signals show
their current wait. Buildings and green areas come from the bundled OSM file.

| GIF | What it shows |
| --- | --- |
| `1_day_on_campus.gif` | Warm day 08:00-18:00, 4 misters: heat builds and fades; misters switch on about 12:30 and off at 17:30 |
| `2_ten_trips.gif` | Hot day from 11:00, 10 pedestrians: safe routes (green), coolest fallbacks (orange), replanning and the Verification result |
| `3_with_misters.gif` | Hot day 10:00-17:00 with 10 misters, with a close-up of one mister zone |
| `4_without_misters.gif` | The same day and close-up with no misters, for comparison |
| `5_trip_comparison.gif` | Synchronized identical trips with 0 vs 10 controlled misters, accumulated exposure, and walking-plus-waiting travel time |
| `6_shortest_vs_cooled.gif` | Shortest-distance vs cooling-aware routing with identical misters in both runs; distance, travel time and accumulated exposure |

![A day on campus](docs/animations/1_day_on_campus.gif)
![Ten trips](docs/animations/2_ten_trips.gif)

Install the optional plotting packages once, then render (runtime varies;
the paired comparison adds two complete pedestrian simulations):

```powershell
python -m pip install -r tools/requirements.txt
python tools/make_animations.py all
```

Use `day`, `trips`, `misting`, `comparison` or `route-comparison` instead of `all` to render one set. The script
records a small snapshot each round through `run_simulation(on_round=...)`,
so it writes no debug files. The trips GIF uses `models/routing/example_ten_trips.json`.

### Paired pedestrian experiment

Generate just the synchronized comparison, or customize the experiment:

```powershell
python tools/make_animations.py comparison
python tools/compare_misting.py --misting-count 4 --time 13:00 --duration-min 25 --out debug/paired-4
python tools/compare_misting.py --trips models/routing/example_signal_trips.json --dt 5
```

The default compares the same ten trip requests with zero and ten controlled
misters under hot weather held at 11:00. Origins, destinations, speeds,
preferences, signal controller, timestep (10 seconds), and observation period
(at most 20 minutes) match; each router independently adapts to its conditions.
The elapsed clock advances movement, while weather and shade stay fixed.
Rendering samples every two steps; `--frame-every` and `--fps` control playback.

The shared-scale maps show pedestrian IDs, remaining routes, and misting zones.
A running chart and per-trip table show accumulated exposure and travel time.
Exposure is the integral of `heat_exposure_rate` (UTCI above 26 C) over actual
walking and signal-wait minutes, in degree-minutes, using each traversed edge
and the outgoing edge while waiting. The movement engine reports exact consumed
intervals, including partial edges and multi-edge steps; observations stop at
arrival. Travel time includes both walking and waiting. These are simulated
model outputs, not measured physiological dose or field validation.

Alongside `5_trip_comparison.gif`, the tool saves a final `.png`, a per-trip
`.csv`, and a `.json` with settings, requests, and per-step metrics (including
unsafe time). Completed-pair exposure savings are baseline minus misting;
travel-time change is misting minus baseline. Unfinished or unassigned trips
are labeled and have no completed-pair benefit calculation. Increase
`--duration-min` for unfinished journeys. Physical geometry is shared, but
misting runs split walkways at zone boundaries, so edge counts are not comparable.

Optional experiment checks, with plotting dependencies installed:

```powershell
python -m unittest tools.test_compare_misting -v
```

### Shortest path versus minimum-exposure route

```powershell
python tools/make_animations.py route-comparison
python tools/compare_misting.py --mode routes --dt 20 --max-travel-ratio 2.5
python tools/compare_misting.py --mode routes --max-travel-ratio 1.25 --out debug/tighter-budget
python tools/compare_misting.py --mode routes --routing-strategy safe_first --out debug/safety-first
python main.py --routing-strategy minimum_exposure --max-travel-ratio 1.25
python main.py --routing-strategy safe_first
```

Both runs have identical misting layouts, weather, shade, signal controller,
trip requests and pedestrian speeds. The baseline minimizes distance, ignoring
heat and waiting during selection. The default comparison policy minimizes
actual modeled walking-plus-waiting exposure, with shorter time breaking ties,
subject to a fixed departure-time travel budget. The limit is relative to the
fastest trip including waits, not to the shortest-distance route. Preferences
are retained in input but affect only the optional `safe_first` policy.

Exact constrained routing retains nondominated exposure/time alternatives;
it does not simply reject an overlong coolest route and choose the fastest.
Replanning preserves traveled segments and sampled signal waits, consumes the
original budget, and never switches to safety-first after crossing a heat flag.
The default ratio is 2.5. With changing conditions a budget may become infeasible;
then the fastest route is selected and the failed limit is reported, not hidden.

`6_shortest_vs_cooled` GIF/PNG/CSV/JSON files identify the selected objective and
time limit. The historical `cooled` export prefix is retained; it now denotes
minimum exposure by default. Exports include assignments, fixed time budgets,
final actual routes, distance, exposure, travel time, unsafe heat time, and
`same_initial_route`/`same_final_route`. Exposure saved is baseline minus the
comparison policy; travel-time change is comparison minus baseline.

Verification independently checks each declared objective and keeps heat-safety
flags as separate information. A valid minimum-exposure route may cross 38 C
UTCI; it is not automatically rejected by the old safety-first requirement.
Under fixed conditions it can equal the shortest path, or reduce exposure if an
alternative within the budget helps. No different route or large benefit is
forced. Snapshot optimization does not predict future weather or clinical risk.
The previous safety-first experiment is preserved in `docs/animations/safety_first/`.

### Route-difference figure

After generating the route comparison, render P10, the trip with a route difference in the current experiment:

```powershell
python tools/plot_route_differences.py
python tools/plot_route_differences.py --input docs/animations/6_shortest_vs_cooled.json --out docs/animations
```

The command reads saved results without rerunning the simulation. It writes
`7_route_differences.png`, an editable `.svg`, and a `.csv` of changes. Each panel
enlarges the differing sections and includes a full-trip context map. Shared
walkways are gray, shortest-only sections orange, and cooling-aware-only sections
dashed blue; misting circles show modeled coverage. Tables compare accumulated
exposure, walking-plus-waiting travel time, unsafe heat time and distance.
Changes are cooling-aware minus shortest, calculated before rounding.

The figure uses completed final trajectories, including replanning, and verifies
their lengths against recorded walking distance. Identical routes are explicitly
labeled instead of being presented as a difference. The archived safety-first
experiment retains P9's previous later detour. Both runs must use the same
misting layout, and the current dataset/configuration must reproduce the recorded
geometry. Choose one or more trips with `--pedestrians 10` or `--pedestrians 5 8 9 10`;
the layout adjusts to the number selected. Selection affects only this figure and its CSV;
the full experiment retains all ten trips.

## Automated tests

All automated tests are organized under [`tests/`](tests/README.md). The coverage
guide explains the behaviors checked, datasets, prerequisites, and known gaps.
Run the full suite from the repository root:

```powershell
python -m unittest discover -s tests -t . -v
```

Standalone model demos remain available for inspecting outputs; automated tests
run separately and do not run automatically during the pipeline or demos.

## Datasets

The project runs and tests only on `dataset/usc_osm_trimmed`.
`dataset/campus_50` and `dataset/tiny_campus_block` stay in the repository for
reference and for their schema documentation, but the pipeline, demos and
automated tests no longer use them.

## Routing and pedestrians on the real USC map

The default dataset is now `dataset/usc_osm_trimmed`, exported from routingc's
OSM network. See [map assumptions](dataset/usc_osm_trimmed/README.md): real
walkway geometry, assumed shade/weather, hypothetical misters and signals.

```sh
python main.py --trips models/routing/example_trips.json --rounds 15 --pedestrian-dt 60 --debug-dir debug/real-campus
```

Routingc computes paths before Pedestrian moves. The example requests two
Leavey → SGM trips with preferences 0 and 1; they are assigned once, retain
progress between rounds, and have their remaining route re-checked each round. Without --trips, config requests four trips once.
Routing diagnostics are saved as `round_001/04_routingc_model.json`; movement
snapshots are in `05_pedestrian_simulation.json` each round.

See [routing contract and limitations](models/routing/README.md) and
[pedestrian state/movement](models/pedestrian/README.md). Routing reads the
current Heat Exposure output, converts it to comfort weights, and uses
routingc's shared search/cost functions. The final audit uses STREL for
selected-route safety; routing itself remains unchanged.

In the runner, legacy --routes supplies origin/destination endpoints and
routingc recomputes the intermediate nodes. Use USC node IDs or building names;
the older campus_50 route examples are not used.

With --time, environment time/weather remain fixed; with --time-range they follow the
clock. --pedestrian-dt advances walking and signal waiting.
Pedestrians execute controller-provided signal waits at controlled departures.
See the [routing limitations](models/routing/README.md#verification-policy-and-remaining-limitations)
and [pedestrian limitations](models/pedestrian/README.md#current-limits).

## Signal-wait example

```sh
python main.py --trips models/routing/example_signal_trips.json --rounds 2 --pedestrian-dt 60 --debug-dir debug/signal-waits
```

These Olin ↔ SGM trips cross SIM_S2 and wait before proceeding. The original
Leavey ↔ SGM example bypasses the configured signals. Wait countdowns persist
between rounds; total_travel_time_sec remains walking time and
total_wait_time_sec records actual waiting. See models/pedestrian/README.md
for departure matching, concurrent signals and the fixed-delay assumption.
