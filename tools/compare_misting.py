"""Paired pedestrian experiment: python tools/compare_misting.py --help."""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import math
import sys
from dataclasses import asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from matplotlib.collections import LineCollection
from matplotlib.patches import Circle

from main import load_simulation_graph, minutes_from_text, run_simulation
from models.pedestrian.model import PedestrianSimulator
from models.pedestrian.movement import move_pedestrian
from models.routing import load_trip_requests
from tools.make_animations import (
    DEFAULT_OUT, HEAT_CMAP, HEAT_NORM, MIST_OFF, MIST_ON, TRIPS_FILE, USC,
    Recorder, bounds_of, campus_context, draw_base, pedestrian_xy,
    remaining_segments, save, style_walkways,
)


class ExposureSimulator(PedestrianSimulator):
    """Observe real movement intervals without changing pipeline decisions.

    Replay each pre-movement agent using the same movement engine and graph.
    Assert agreement with the committed state; count every traversed segment and
    signal wait, including journeys crossing several segments within one step.
    """

    def __init__(self, graph):
        super().__init__(graph)
        self.totals = {}

    def predict(self, model_input):
        before = [self.get_pedestrian(pid) for pid in self.pedestrians]
        output = super().predict(model_input)
        dt = model_input.context.get("pedestrian_dt_sec", 1.0)
        for person in before:
            total = self.totals.setdefault(person.pedestrian_id, {
                "exposure_degree_min": 0.0, "unsafe_seconds": 0.0,
            })

            def observe(edge, seconds):
                total["exposure_degree_min"] += edge.properties["heat_exposure_rate"] * seconds / 60
                total["unsafe_seconds"] += seconds if edge.properties["unsafe_heat"] else 0.0

            move_pedestrian(person, model_input.graph, dt, on_interval=observe)
            if person != self.get_pedestrian(person.pedestrian_id):
                raise RuntimeError("Exposure replay disagrees with pipeline movement")
        return replace(output, diagnostics={
            **output.diagnostics,
            "accumulated_exposure": {pid: dict(total) for pid, total in self.totals.items()},
        })


def run_case(count, trips, *, time, scenario, dt, rounds, strategy="minimum_exposure", max_travel_ratio=2.5):
    graph, layout, _ = load_simulation_graph(USC, count)
    recorder = Recorder(graph)
    metrics = []
    assignments = {}
    console = sys.stdout

    def record(round_number, environment_time, output, reports):
        recorder(round_number, environment_time, output, reports)
        # Keep earlier safety failures visible after every agent has arrived.
        audit = output.diagnostics["verification"]
        recorder.frames[-1].verification = audit.get("simulation_status", audit["status"])
        exposure = reports["pedestrian_simulation"]["accumulated_exposure"]
        for route in reports["routingc_model"]["routes"]:
            assignments[route["pedestrian_id"]] = route
        metrics.append({p["pedestrian_id"]: {
            **exposure[p["pedestrian_id"]],
            "travel_seconds": p["total_elapsed_time_sec"],
            "walking_seconds": p["total_travel_time_sec"],
            "waiting_seconds": p["total_wait_time_sec"],
            "distance_m": p["total_travel_time_sec"] * p["walking_speed_mps"],
            "state": p["state"],
        } for p in output.diagnostics["pedestrian_state"]["pedestrians"]})
        if round_number % 30 == 0 or round_number == rounds:
            print(f"  {count} misters, {strategy}: round {round_number}/{rounds}", file=console, flush=True)

    with contextlib.redirect_stdout(io.StringIO()):
        run_simulation(
            graph, rounds=rounds, pedestrians=ExposureSimulator(graph), trip_requests=trips,
            dataset_directory=USC,
            context={"time": time, "scenario": scenario, "pedestrian_dt_sec": dt,
                     "misting_scenario": layout, "routing_strategy": strategy,
                     "maximum_arrival_ratio": max_travel_ratio}, on_round=record,
        )
    return graph, recorder.frames, metrics, assignments


def comparison_rows(trips, baseline, controlled, labels=("without", "with")):
    rows = []
    for trip in trips:
        pid = trip.pedestrian_id
        row = {"pedestrian_id": pid, "origin": trip.origin, "destination": trip.destination}
        for label, case in zip(labels, (baseline, controlled)):
            values = case.get(pid)
            row.update({f"{label}_{key}": value for key, value in
                        (values or {"state": "not_assigned"}).items()})
        a, b = baseline.get(pid), controlled.get(pid)
        complete = a is not None and b is not None and a["state"] == b["state"] == "arrived"
        row["both_arrived"] = complete
        row["exposure_saved_degree_min"] = (
            a["exposure_degree_min"] - b["exposure_degree_min"] if complete else None)
        row["travel_time_change_seconds"] = (
            b["travel_seconds"] - a["travel_seconds"] if complete else None)
        rows.append(row)
    return rows


def make_comparison(out=DEFAULT_OUT, *, trips_file=TRIPS_FILE, misting_count=10,
                    time="11:00", scenario="hot", dt=10.0, duration_min=20.0,
                    frame_every=2, fps=6, mode="misting", routing_strategy="minimum_exposure",
                    max_travel_ratio=2.5):
    minutes_from_text(time)
    for name, value in (("dt", dt), ("duration_min", duration_min), ("fps", fps)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    if frame_every < 1:
        raise ValueError("frame_every must be positive")
    if mode not in ("misting", "routes"):
        raise ValueError(f"Unknown comparison mode: {mode}")
    if routing_strategy not in ("minimum_exposure", "safe_first"):
        raise ValueError("Comparison routing strategy must be minimum_exposure or safe_first")
    if not math.isfinite(max_travel_ratio) or max_travel_ratio < 1:
        raise ValueError("max_travel_ratio must be finite and at least 1")
    route_comparison = mode == "routes"
    cooled_label = "Minimum exposure" if routing_strategy == "minimum_exposure" else "Safety-first"
    keys = ("shortest", "cooled") if route_comparison else ("without", "with")
    case_labels = ("Shortest distance", cooled_label) if route_comparison else ("Without", "With")
    title = f"Shortest vs {cooled_label.lower()} routes" if route_comparison else "Paired pedestrian experiment"
    stem = "6_shortest_vs_cooled" if route_comparison else "5_trip_comparison"
    configurations = ((misting_count, "shortest_distance"), (misting_count, routing_strategy)) if route_comparison else (
        (0, routing_strategy), (misting_count, routing_strategy))
    trips = load_trip_requests(trips_file)
    if not trips:
        raise ValueError("Comparison requires at least one pedestrian trip")
    rounds = math.ceil(duration_min * 60 / dt)
    cases = []
    for count, strategy in configurations:
        print(f"Simulating identical trips: {strategy}, {count} misters ({rounds} rounds)...", flush=True)
        cases.append(run_case(count, trips, time=time, scenario=scenario, dt=dt, rounds=rounds,
                              strategy=strategy, max_travel_ratio=max_travel_ratio))

    # Stop the presentation when both runs have completed every requested trip.
    ids = {t.pedestrian_id for t in trips}
    end = rounds - 1
    for i in range(rounds):
        if all(set(case[2][i]) == ids and all(p["state"] == "arrived" for p in case[2][i].values())
               for case in cases):
            end = i
            break
    rows = comparison_rows(trips, cases[0][2][end], cases[1][2][end], labels=keys)
    if route_comparison:
        final_routes = [{p["pedestrian_id"]: p["route"] for p in case[1][end].pedestrians}
                        for case in cases]
        for row in rows:
            pid = row["pedestrian_id"]
            a, b = cases[0][3].get(pid), cases[1][3].get(pid)
            row["same_initial_route"] = a["nodes"] == b["nodes"] if a and b else None
            a, b = (routes.get(pid) for routes in final_routes)
            row["same_final_route"] = a == b if a is not None and b is not None else None
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with (out / f"{stem}.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    metadata = {
        "comparison_mode": mode,
        "cooled_strategy": routing_strategy,
        "maximum_travel_ratio": max_travel_ratio,
        "travel_budget_definition": "For minimum_exposure: fixed at assignment as ratio times fastest walking-plus-waiting trip; elapsed walking and waiting reduce the remaining budget.",
        "cases": [{"key": key, "label": label, "misting_count": count, "routing_strategy": strategy}
                  for key, label, (count, strategy) in zip(keys, case_labels, configurations)],
        "environment_time_held_fixed": time, "scenario": scenario,
        "misting_count": misting_count, "dt_seconds": dt,
        "observed_seconds": (end + 1) * dt,
        "exposure_definition": "Integral of heat_exposure_rate over actual walking and signal-wait minutes; outgoing edge used for waits; stops at arrival.",
        "travel_time_definition": "Walking plus signal waiting, stopped at arrival; partial for unfinished trips.",
        "conditions": "Simulated weather and cooling. Same trip requests and signal controller in both runs; routing adapts independently. Environment time held fixed.",
        "routing_note": (f"Shortest-distance ignores heat and signal waits for selection. The comparison policy is {routing_strategy}. Verification checks each declared objective; heat flags remain informational for minimum exposure."
                         if route_comparison else f"Both runs use {routing_strategy}."),
        "assigned_routes": {key: case[3] for key, case in zip(keys, cases)},
        "final_pedestrian_states": {key: case[1][end].pedestrians for key, case in zip(keys, cases)},
        "audit_status_over_observation": {key: case[1][end].verification for key, case in zip(keys, cases)},
        "trips": [asdict(t) for t in trips], "results": rows,
        "series": [{"elapsed_seconds": (i + 1) * dt,
                    keys[0]: cases[0][2][i], keys[1]: cases[1][2][i]}
                   for i in range(end + 1)],
    }
    (out / f"{stem}.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    buildings, greens = campus_context()
    fig = plt.figure(figsize=(16, 11), facecolor="white")
    heading = fig.suptitle("", fontsize=16, weight="bold", y=0.985)
    fig.text(0.5, 0.949,
             f"Same trips and speeds | {scenario} weather held at {time} | " +
             (f"same {misting_count} misters | time budget {max_travel_ratio:g}× fastest" if route_comparison else "routes adapt in each run"),
             ha="center", fontsize=10)
    bounds = bounds_of(cases[0][0])
    colors = {t.pedestrian_id: plt.get_cmap("tab20")(j % 20) for j, t in enumerate(trips)}
    artists = []
    for j, (graph, frames, metrics, assignments) in enumerate(cases):
        ax = fig.add_axes([0.035 + j * 0.5, 0.455, 0.43, 0.45])
        ax.set_title(case_labels[j] if route_comparison else
                     ("WITHOUT misters" if j == 0 else f"WITH {misting_count} controlled misters"), fontsize=12)
        walkways = draw_base(ax, graph, buildings, greens, bounds)
        # Thin, purple dashed remaining routes leave the heat colors visible.
        routes = LineCollection([], colors="#54278f", linewidths=1.2, linestyles="dashed", alpha=0.8, zorder=3)
        ax.add_collection(routes)
        full_route = LineCollection([], colors=("#d95f02", "#2171b5")[j],
                                    linewidths=2.4, alpha=0.65, zorder=2.5)
        ax.add_collection(full_route)
        dots = ax.scatter([], [], s=40, edgecolors="black", linewidths=0.6, zorder=7)
        labels = {t.pedestrian_id: ax.text(0, 0, f"P{t.pedestrian_id}", fontsize=7, weight="bold", zorder=9)
                  for t in trips}
        circles = {}
        for a in graph.actuators.values():
            if a.actuator_type == "misting_point":
                circle = Circle((a.x_m, a.y_m), 10, facecolor=MIST_OFF,
                                edgecolor="#08519c", alpha=0.7, zorder=5)
                ax.add_patch(circle)
                circles[a.actuator_id] = circle
        lengths = {frozenset((e.from_node, e.to_node)): e.distance_m for e in graph.edges}
        status = fig.text(0.035 + j * 0.5, 0.413, "", fontsize=10)
        artists.append((walkways, routes, dots, labels, circles, lengths, status, full_route))

    cax = fig.add_axes([0.24, 0.385, 0.52, 0.013])
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=HEAT_NORM, cmap=HEAT_CMAP), cax=cax, orientation="horizontal")
    bar.set_label("Walkway UTCI (°C); >=38°C unsafe | dashed purple: remaining route | blue circles: misters on", fontsize=9)
    bar.ax.axvline(38, color="black", linewidth=1)
    chart = fig.add_axes([0.065, 0.10, 0.39, 0.205])
    chart.set_title("Mean accumulated exposure per requested pedestrian", fontsize=10)
    chart.set_xlabel("Elapsed simulation time (minutes)", fontsize=9)
    chart.set_ylabel("Exposure (°C·min above 26°C)", fontsize=9)
    chart.grid(alpha=0.2)
    chart.set_xlim(0, max(dt / 60, (end + 1) * dt / 60))
    series = [[sum(p["exposure_degree_min"] for p in case[2][i].values()) / len(trips)
               for i in range(end + 1)] for case in cases]
    chart.set_ylim(0, max(1, max(max(s) for s in series) * 1.1))
    lines = [chart.plot([], [], color=color, lw=2, label=label)[0]
             for color, label in zip(("#d95f02", "#2171b5"),
                                     case_labels)]
    chart.legend(loc="upper left", fontsize=9)
    table_ax = fig.add_axes([0.51, 0.07, 0.47, 0.245])
    table_ax.axis("off")
    table_ax.set_title(f"Per trip: shortest / {cooled_label.lower()}" if route_comparison else "Per trip: without / with misters", fontsize=10)
    table = table_ax.table(cellText=[[f"P{t.pedestrian_id}", "", "", "", ""] for t in trips],
                           colLabels=["Trip", "Exposure °C·min", "Travel min", "Distance m", "State"],
                           colWidths=[0.08, 0.29, 0.20, 0.20, 0.23], loc="center", cellLoc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(max(5, min(8, 80 / len(trips))))
    table.scale(1, min(1.2, 12 / (len(trips) + 1)))
    fig.text(0.5, 0.026,
             "Exposure includes actual walking + signal waits and freezes at arrival. Travel includes waiting. "
             "Unfinished trips are partial. Simulated results.", ha="center", fontsize=9)

    def update(i):
        heading.set_text(f"{title} | elapsed {(i + 1) * dt / 60:.1f} min")
        for j, (graph, frames, metrics, assignments) in enumerate(cases):
            frame = frames[i]
            walkways, routes, dots, labels, circles, lengths, status, full_route = artists[j]
            style_walkways(walkways, frame, base_width=0.8, unsafe_width=1.4)
            segments, positions, dot_colors, full_segments = [], [], [], []
            for label in labels.values():
                label.set_visible(False)
            for p in frame.pedestrians:
                pid = p["pedestrian_id"]
                xy = pedestrian_xy(graph, lengths, p)
                points = [(graph.nodes[n].x_m, graph.nodes[n].y_m) for n in p["route"]]
                full_segments.extend(zip(points, points[1:]))
                positions.append(xy)
                dot_colors.append("white" if p["state"] == "arrived" else colors[pid])
                label = labels[pid]
                label.set_visible(True)
                label.set_position((xy[0] + 7, xy[1] + 7 + 12 * (pid % 2)))
                label.set_text(f"P{pid}" + (" done" if p["state"] == "arrived" else ""))
                if p["state"] != "arrived":
                    segments.extend(remaining_segments(graph, p, xy))
            routes.set_segments(segments)
            full_route.set_segments(full_segments)
            dots.set_offsets(positions or [[math.nan, math.nan]])
            dots.set_facecolors(dot_colors or ["white"])
            for mid, circle in circles.items():
                circle.set_facecolor(MIST_ON if frame.misters[mid] == "on" else MIST_OFF)
            arrived = sum(p["state"] == "arrived" for p in metrics[i].values())
            on = sum(s == "on" for s in frame.misters.values())
            audit_label = "Policy audit"
            status.set_text(f"Arrived {arrived}/{len(trips)} | Misters on {on} | {audit_label}: {frame.verification}")
            lines[j].set_data([(k + 1) * dt / 60 for k in range(i + 1)], series[j][:i + 1])
        for r, trip in enumerate(trips, 1):
            values = [case[2][i].get(trip.pedestrian_id) for case in cases]
            def pair(key, divisor=1):
                return " / ".join(f"{v[key] / divisor:.2f}" if v else "--" for v in values)
            table[r, 1].get_text().set_text(pair("exposure_degree_min"))
            table[r, 2].get_text().set_text(pair("travel_seconds", 60))
            table[r, 3].get_text().set_text(pair("distance_m"))
            table[r, 4].get_text().set_text(" / ".join(
                "done" if v and v["state"] == "arrived" else "active" if v else "pending" for v in values))
        return []

    selected = sorted({0, end, *range(0, end + 1, frame_every)})
    update(end)
    fig.savefig(out / f"{stem}.png", dpi=120)
    save(FuncAnimation(fig, update, frames=selected, interval=1000 / fps, repeat=True),
         out / f"{stem}.gif", fps=fps)
    complete = sum(r["both_arrived"] for r in rows)
    print(f"Completed pairs: {complete}/{len(trips)}. CSV, JSON and final PNG saved in {out}")
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--trips", type=Path, default=TRIPS_FILE)
    parser.add_argument("--misting-count", type=int, choices=(4, 6, 10), default=10)
    parser.add_argument("--time", default="11:00", help="Fixed environment time, HH:MM")
    parser.add_argument("--scenario", default="hot")
    parser.add_argument("--dt", type=float, default=10, help="Simulation timestep in seconds")
    parser.add_argument("--duration-min", type=float, default=20, help="Maximum observation period")
    parser.add_argument("--frame-every", type=int, default=2, help="Render every N simulation steps")
    parser.add_argument("--fps", type=float, default=6)
    parser.add_argument("--mode", choices=("misting", "routes"), default="misting",
                        help="Compare misting on/off, or shortest vs cooling-aware routes with the same misters")
    parser.add_argument("--routing-strategy", choices=("minimum_exposure", "safe_first"), default="minimum_exposure")
    parser.add_argument("--max-travel-ratio", type=float, default=2.5)
    args = parser.parse_args(argv)
    make_comparison(args.out, trips_file=args.trips, misting_count=args.misting_count,
                    time=args.time, scenario=args.scenario, dt=args.dt,
                    duration_min=args.duration_min, frame_every=args.frame_every, fps=args.fps, mode=args.mode,
                    routing_strategy=args.routing_strategy, max_travel_ratio=args.max_travel_ratio)


if __name__ == "__main__":
    main()
