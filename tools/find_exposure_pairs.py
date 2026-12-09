"""Screen building pairs for a separately labeled selected-route experiment."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from main import build_initialization_pipeline, load_simulation_graph, run_pipeline
from models.control import ControlModel
from models.routing.policy import PolicyRouter


def find_pairs(out: Path, count: int = 4):
    """Use unchanged original experiment settings; rank snapshot exposure savings."""
    if count < 1:
        raise ValueError("count must be positive")
    dataset = ROOT / "dataset/usc_osm_trimmed"
    graph, _, _ = load_simulation_graph(dataset, misting_count=10)
    context = {"dataset_dir": str(dataset), "time": "11:00", "scenario": "hot"}
    graph = run_pipeline(graph, build_initialization_pipeline(), context=context).graph
    graph = run_pipeline(graph, [ControlModel.from_config(),
                                *build_initialization_pipeline()], context=context).graph
    router = PolicyRouter(graph, {}, 2.5)
    walkability = {edge.edge_id: 1 - min(1, edge.properties["heat_exposure_rate"] / 20)
                   for edge in graph.edges}
    buildings = json.loads((dataset / "buildings.json").read_text(encoding="utf-8"))
    rows, unreachable = [], []
    for origin, starts in buildings.items():
        for destination, targets in buildings.items():
            if origin == destination:
                continue
            baseline = router.plan(starts[0], targets, 1.4, 0, walkability,
                                   strategy="shortest_distance")
            comparison = router.plan(starts[0], targets, 1.4, 0, walkability,
                                     strategy="minimum_exposure")
            if baseline is None or comparison is None:
                unreachable.append({"origin": origin, "destination": destination})
                continue
            saved = baseline.cumulative_exposure_degree_min - comparison.cumulative_exposure_degree_min
            rows.append({
                "origin": origin, "destination": destination,
                "exposure_saved_degree_min": saved,
                "exposure_reduction_percent": 100 * saved / baseline.cumulative_exposure_degree_min
                if baseline.cumulative_exposure_degree_min else 0,
                "shortest_exposure_degree_min": baseline.cumulative_exposure_degree_min,
                "minimum_exposure_degree_min": comparison.cumulative_exposure_degree_min,
                "shortest_seconds": baseline.travel_time_s,
                "minimum_seconds": comparison.travel_time_s,
                "different_route": baseline.steps != comparison.steps,
            })
    rows.sort(key=lambda row: (-row["exposure_saved_degree_min"],
                              -row["exposure_reduction_percent"], row["origin"], row["destination"]))
    selected, seen = [], set()
    for row in rows:
        pair = frozenset((row["origin"], row["destination"]))
        if pair in seen or row["exposure_saved_degree_min"] <= 1e-6:
            continue
        selected.append(row)
        seen.add(pair)
        if len(selected) == count:
            break
    if len(selected) != count:
        raise ValueError(f"Only {len(selected)} distinct beneficial pairs found")
    metadata = {
        "selection_note": "Selected examples ranked using the same model; not an unbiased campus benefit estimate.",
        "settings": {"time": "11:00", "scenario": "hot", "misting_count": 10,
                     "maximum_travel_ratio": 2.5, "walking_speed_mps": 1.4},
        "ranking": "Descending absolute exposure savings, then percentage; origin/destination names break ties.",
        "selection_rule": f"Top {count} positive-saving pairs, excluding reverse-direction duplicates.",
        "endpoint_rule": "First origin entrance; any destination entrance, matching the pipeline.",
        "pairs_evaluated": len(rows), "unreachable_pairs": unreachable,
        "different_route_pairs": sum(row["different_route"] for row in rows),
        "selected": selected, "candidates": rows,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "candidate_search.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    with (out / "candidate_search.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    requests = {"selection_note": metadata["selection_note"], "pedestrians": [
        {"pedestrian_id": i, "origin": row["origin"], "destination": row["destination"],
         "walking_speed_mps": 1.4, "preference": 0.0}
        for i, row in enumerate(selected, 1)]}
    (out / "selected_trips.json").write_text(json.dumps(requests, indent=2), encoding="utf-8")
    print(f"Screened {len(rows)} ordered pairs; {metadata['different_route_pairs']} differ.")
    for row in selected:
        print(f"{row['origin']} -> {row['destination']}: {row['exposure_reduction_percent']:.2f}%")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "presentation/selected_routes")
    parser.add_argument("--count", type=int, default=4)
    args = parser.parse_args()
    find_pairs(args.out, args.count)
