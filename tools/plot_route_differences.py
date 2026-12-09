"""Plot actual shortest/cooled route differences from a saved paired experiment.

    python tools/plot_route_differences.py

Uses saved results; does not rerun the simulation. No extra dependencies beyond
tools/requirements.txt. Final completed routes retain walked prefixes/replanning.
Shows P10 by default; --pedestrians accepts one or more IDs.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Patch, Rectangle

from main import load_simulation_graph
from tools.make_animations import DEFAULT_OUT, USC, campus_context, draw_base

SHARED = "#747d85"
SHORTEST = "#d87512"
COOLED = "#1767ad"
MIST = "#259fa6"
DEFAULT_INPUT = DEFAULT_OUT / "6_shortest_vs_cooled.json"


def bounds_for(graph, nodes, pad):
    points = [graph.nodes[node] for node in nodes]
    return (min(p.x_m for p in points) - pad, min(p.y_m for p in points) - pad,
            max(p.x_m for p in points) + pad, max(p.y_m for p in points) + pad)


def route_edges(graph, nodes):
    """Resolve node chains against the identical split geometry used in the run."""
    by_pair = {frozenset((e.from_node, e.to_node)): e for e in graph.edges}
    if len(by_pair) != len(graph.edges):
        raise ValueError("Route overlays require unambiguous walkway node pairs")
    return [by_pair[frozenset((a, b))] for a, b in zip(nodes, nodes[1:])]


def prepare_panels(data, graph, pedestrians):
    """Validate completed trajectories and classify physical walkway segments."""
    states = {key: {p["pedestrian_id"]: p for p in data["final_pedestrian_states"][key]}
              for key in ("shortest", "cooled")}
    records = {r["pedestrian_id"]: r for r in data["results"]}
    panels = []
    for pid in pedestrians:
        row = records[pid]
        routes, edges = {}, {}
        for key in ("shortest", "cooled"):
            person = states[key][pid]
            if person["state"] != "arrived" or not row["both_arrived"]:
                raise ValueError(f"P{pid}: requires a completed trip in both runs")
            routes[key] = person["route"]
            edges[key] = route_edges(graph, routes[key])
            walked = sum(edge.distance_m for edge in edges[key])
            if not math.isclose(walked, row[f"{key}_distance_m"], rel_tol=1e-8, abs_tol=1e-5):
                raise ValueError(f"P{pid}: route geometry does not match recorded distance; "
                                 "use the dataset/configuration used by the experiment")
        a, b = ({e.edge_id for e in edges[key]} for key in ("shortest", "cooled"))
        panels.append({"pid": pid, "record": row, "routes": routes,
                       "shared": a & b, "shortest_only": a - b, "cooled_only": b - a})
    return panels


def plot_differences(source=DEFAULT_INPUT, out=DEFAULT_OUT, pedestrians=(10,)):
    if not pedestrians or len(set(pedestrians)) != len(pedestrians):
        raise ValueError("Choose one or more distinct pedestrian IDs")
    source, out = Path(source), Path(out)
    data = json.loads(source.read_text(encoding="utf-8"))
    minimum = data.get("cooled_strategy") == "minimum_exposure"
    policy_label = "Minimum exposure" if minimum else "Cooling-aware"
    policy_lower = policy_label.lower()
    if data.get("comparison_mode") != "routes":
        raise ValueError("Input must be a shortest-versus-cooled route comparison")
    missing = set(pedestrians) - {row["pedestrian_id"] for row in data["results"]}
    if missing:
        raise ValueError(f"Pedestrian IDs absent from experiment: {sorted(missing)}")
    counts = {case["misting_count"] for case in data["cases"]}
    if len(counts) != 1:
        raise ValueError("Both routing strategies must use the same misting layout")
    graph, layout, _ = load_simulation_graph(USC, counts.pop())
    panels = prepare_panels(data, graph, pedestrians)
    buildings, greens = campus_context()
    by_id = {e.edge_id: e for e in graph.edges}
    radius = layout["mist_range_m"]

    def coordinates(edge):
        a, b = graph.nodes[edge.from_node], graph.nodes[edge.to_node]
        return [(a.x_m, a.y_m), (b.x_m, b.y_m)]

    def draw_map(ax, panel, bounds, detail):
        background = draw_base(ax, graph, buildings, greens, bounds)
        background.set_color("#d8dcde")
        background.set_linewidth(0.5)
        for polygon in ax.collections[:2]:
            polygon.set_alpha(0.45)
        for actuator in graph.actuators.values():
            if actuator.actuator_type == "misting_point":
                ax.add_patch(Circle((actuator.x_m, actuator.y_m), radius,
                                    facecolor=MIST, edgecolor=MIST, alpha=0.17,
                                    linewidth=0.8, zorder=2))
        for ids, color, width, style in (
            (panel["shared"], SHARED, 2.5 if detail else 1.5, "solid"),
            (panel["shortest_only"], SHORTEST, 4 if detail else 2, "solid"),
            (panel["cooled_only"], COOLED, 3.5 if detail else 2, "dashed"),
        ):
            lines = LineCollection([coordinates(by_id[eid]) for eid in sorted(ids)],
                                   colors=color, linewidths=width, linestyles=style,
                                   capstyle="round", zorder=4)
            lines.set_path_effects([pe.Stroke(linewidth=width + 1.8, foreground="white"), pe.Normal()])
            ax.add_collection(lines)
        if detail:
            # Direction arrows follow the actual traversal, rather than the
            # canonical edge orientation (walkways are bidirectional).
            for key, color in (("shortest", SHORTEST), ("cooled", COOLED)):
                route = panel["routes"][key]
                candidates = [(a, b) for a, b, e in zip(route, route[1:], route_edges(graph, route))
                              if e.edge_id in panel[f"{key}_only"]]
                if candidates:
                    a, b = max(candidates, key=lambda pair:
                               (graph.nodes[pair[0]].x_m - graph.nodes[pair[1]].x_m) ** 2 +
                               (graph.nodes[pair[0]].y_m - graph.nodes[pair[1]].y_m) ** 2)
                    a, b = graph.nodes[a], graph.nodes[b]
                    start = (a.x_m + 0.30 * (b.x_m - a.x_m), a.y_m + 0.30 * (b.y_m - a.y_m))
                    end = (a.x_m + 0.72 * (b.x_m - a.x_m), a.y_m + 0.72 * (b.y_m - a.y_m))
                    ax.annotate("", xy=end, xytext=start,
                                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.5,
                                                mutation_scale=14), zorder=6)
        else:
            for key, marker, text in (("start", "o", "S"), ("end", "s", "D")):
                index = 0 if key == "start" else -1
                # Different inferred destination entrances, if present, are
                # both shown; do not assume the strategies end at one node.
                ids = {route[index] for route in panel["routes"].values()}
                for node in ids:
                    p = graph.nodes[node]
                    ax.scatter([p.x_m], [p.y_m], s=24, marker=marker, facecolor="white",
                               edgecolor="#252525", linewidth=1, zorder=8)
                    ax.annotate(text, (p.x_m, p.y_m), xytext=(5, 5),
                                textcoords="offset points", fontsize=8, weight="bold", zorder=9)
        for spine in ax.spines.values():
            spine.set_color("#d3d9dd")

    columns = 1 if len(panels) == 1 else 2
    rows = math.ceil(len(panels) / columns)
    fig = plt.figure(figsize=(16, 9 if rows == 1 else 6.5 * rows), facecolor="white")
    fig.suptitle(f"Shortest vs {policy_lower}: paths and exposure", x=0.055, ha="left",
                 y=0.975, fontsize=22, weight="bold", color="#182b3a")
    fig.text(0.055, 0.925 if rows == 1 else 0.941,
             f"Actual completed paths, including replanning  |  {data['scenario']} weather at "
             f"{data['environment_time_held_fixed']}  |  same {data['misting_count']} misters in both runs" +
             (f"  |  time limit {data['maximum_travel_ratio']:g}× fastest" if minimum else ""),
             fontsize=11, color="#52616b")
    fig.legend(handles=[
        Line2D([], [], color=SHARED, lw=3, label="Shared walkway"),
        Line2D([], [], color=SHORTEST, lw=4, label="Shortest route only"),
        Line2D([], [], color=COOLED, lw=3, ls="--", label=f"{policy_label} route only"),
        Patch(facecolor=MIST, alpha=0.25, label=f"Misting zone ({radius:g} m radius)"),
    ], loc="upper left", bbox_to_anchor=(0.05, 0.90 if rows == 1 else 0.925), ncol=4, frameon=False, fontsize=10)
    outer = fig.add_gridspec(rows, columns, left=0.055, right=0.965, bottom=0.13 if len(panels) == 1 else 0.095,
                             top=0.83 if rows == 1 else 0.872, hspace=0.18, wspace=0.13)
    summaries = []
    for position, panel in enumerate(panels):
        row = panel["record"]
        sub = outer[position // columns, position % columns].subgridspec(
            3, 2, height_ratios=(0.45, 3.2, 1.1),
            width_ratios=(2.5, 2) if len(panels) == 1 else (3.5, 1.5), hspace=0.10, wspace=0.08)
        header = fig.add_subplot(sub[0, :])
        header.axis("off")
        header.text(0, 1, f"P{panel['pid']}", fontsize=14, weight="bold", color="#182b3a", va="top")
        header.text(0.08, 1, textwrap.fill(f"{row['origin']} → {row['destination']}", 67),
                    fontsize=10, va="top", color="#354650")
        unique = panel["shortest_only"] | panel["cooled_only"]
        focus_nodes = {node for eid in unique for node in (by_id[eid].from_node, by_id[eid].to_node)}
        all_nodes = set().union(*panel["routes"].values())
        focus = bounds_for(graph, focus_nodes or all_nodes, 22)
        full = bounds_for(graph, all_nodes, 35)
        detail = fig.add_subplot(sub[1, 0])
        draw_map(detail, panel, focus, True)
        detail.set_title("Diverging sections · enlarged" if unique else "Identical routes · no detour",
                         fontsize=9, loc="left", color="#52616b", pad=5)
        context = fig.add_subplot(sub[1, 1])
        draw_map(context, panel, full, False)
        context.add_patch(Rectangle((focus[0], focus[1]), focus[2] - focus[0], focus[3] - focus[1],
                                    fill=False, edgecolor="#394b59", linestyle=":", linewidth=1))
        context.set_title("Full trip\nS: origin · D: destination", fontsize=8, color="#52616b", pad=5)

        values, changes = [], {}
        for name, key, divisor, precision, unit in (
            ("Heat exposure", "exposure_degree_min", 1, 2, "°C·min"),
            ("Travel time", "travel_seconds", 60, 2, "min"),
            ("Unsafe heat time", "unsafe_seconds", 1, 1, "s"),
            ("Distance", "distance_m", 1, 1, "m"),
        ):
            a, b = row[f"shortest_{key}"] / divisor, row[f"cooled_{key}"] / divisor
            delta = b - a
            # Do not print a tiny floating-point difference as "-0.0 s".
            if abs(delta) < 0.5 * 10 ** -precision:
                delta = 0.0
            change_text = f"{delta:+.{precision}f}" if delta else f"{delta:.{precision}f}"
            values.append([name, f"{a:.{precision}f} {unit}", f"{b:.{precision}f} {unit}",
                           f"{change_text} {unit}"])
            changes[f"change_{key}"] = row[f"cooled_{key}"] - row[f"shortest_{key}"]
        metrics = fig.add_subplot(sub[2, :])
        metrics.axis("off")
        table = metrics.table(cellText=values,
                              colLabels=["Simulated outcome", "Shortest", policy_label, "Change"],
                              colWidths=[0.28, 0.23, 0.25, 0.24], cellLoc="left", loc="center")
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        table.scale(1, 1.16)
        for (r, c), cell in table.get_celld().items():
            cell.set_edgecolor("white")
            cell.set_facecolor("#e9eef2" if r == 0 else "#f6f8fa" if r % 2 else "white")
            if r == 0:
                cell.get_text().set_weight("bold")
            elif c == 3:
                cell.get_text().set_weight("bold")
                value = float(values[r - 1][3].split()[0])
                cell.get_text().set_color("#ad402c" if value > 0 else "#24734e" if value < 0 else "#354650")
        summaries.append({"pedestrian_id": panel["pid"], "origin": row["origin"],
                          "destination": row["destination"], **changes,
                          "shared_segments": len(panel["shared"]),
                          "shortest_only_segments": len(panel["shortest_only"]),
                          "cooled_only_segments": len(panel["cooled_only"])})
    fig.text(0.055, 0.059,
             f"Change = {policy_lower} − shortest, calculated before rounding. "
             "Positive means more; negative means less. Exposure includes walking and signal waits.", fontsize=9, color="#52616b")
    fig.text(0.055, 0.040,
             "Exposure integrates UTCI excess above 26°C over time (°C·min). "
             "Unsafe heat time counts seconds with UTCI ≥38°C.", fontsize=9, color="#52616b")
    fig.text(0.055, 0.021,
             ("Routing minimizes total exposure within a fixed trip-time budget; heat thresholds are reported separately. " if minimum else
              "Cooling-aware routing prioritizes heat safety; a safer detour can increase total exposure. ") +
             "Misting circles show modeled coverage. Simulation results, not field measurements.", fontsize=9, color="#52616b")
    out.mkdir(parents=True, exist_ok=True)
    stem = out / "7_route_differences"
    for extension in ("png", "svg"):
        path = stem.with_suffix(f".{extension}")
        fig.savefig(path, dpi=200, facecolor="white")
        print(f"Saved {path}")
    plt.close(fig)
    with stem.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)
    return panels


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--pedestrians", type=int, nargs="+", default=(10,),
                        help="One or more pedestrian IDs to show (default: 10)")
    args = parser.parse_args(argv)
    plot_differences(args.input, args.out, tuple(args.pedestrians))


if __name__ == "__main__":
    main()
