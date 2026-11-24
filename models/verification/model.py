"""Final audit of current-condition routes and implemented actuator responses."""
from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from utils import ModelInput, ModelOutput
from .actuators import audit_actuators
from .checks import (CODES, FAIL, INCONCLUSIVE, NA, PASS, POLICY_VIOLATION_MESSAGE, RouteNetwork,
                     aggregate, audit_route, number)
from .strel_adapter import RouteSafetyMonitor

DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.json")
OUTPUTS = ("verification_route_selection_valid", "verification_bounded_arrival_valid",
           "verification_fallback_valid", "verification_actuator_response_valid",
           "verification_overall_valid")
INPUTS = ("utci_c", "unsafe_heat", "heat_exposure_rate", "air_temp_f", "humidity_pct", "mist_cooling_f",
          "uncooled_air_temp_f", "uncooled_humidity_pct", "local_temp_offset_f")


@dataclass(frozen=True)
class VerificationConfig:
    model_name: str
    enabled: bool
    maximum_arrival_ratio: float
    comparison_tolerance: float
    formula_path: Path
    formula_name: str

    @classmethod
    def from_file(cls, path=DEFAULT_CONFIG_PATH):
        path = Path(path)
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw.get("model_name"), str) or not raw["model_name"].strip():
            raise ValueError("Verification config requires a model_name")
        if not isinstance(raw.get("enabled"), bool):
            raise ValueError("Verification enabled must be Boolean")
        if (raw.get("property_target") != "edge" or tuple(raw.get("output_properties", ())) != OUTPUTS
                or tuple(raw.get("input_properties", ())) != INPUTS):
            raise ValueError("Verification config must declare the current-condition input/output contract")
        parameters = raw["parameters"]
        ratio = number(parameters["maximum_arrival_ratio"], "maximum_arrival_ratio", minimum=1)
        tolerance = number(parameters["comparison_tolerance"], "comparison_tolerance", minimum=0)
        metadata = raw["metadata"]
        for key in ("formula_file", "formula_name"):
            if not isinstance(metadata.get(key), str) or not metadata[key].strip():
                raise ValueError(f"metadata.{key} must be a nonempty string")
        return cls(raw["model_name"].strip(), raw["enabled"], ratio, tolerance,
                   path.parent / metadata["formula_file"], metadata["formula_name"])


def evidence(reports, key):
    matches = [report for report in reports.values() if key in report]
    if len(matches) != 1:
        raise ValueError(f"Verification needs exactly one same-round producer of '{key}'")
    return matches[0]


def validate_snapshot(snapshot, name):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("pedestrians"), list):
        raise ValueError(f"Missing {name} pedestrian snapshot")
    number(snapshot.get("simulation_time_sec"), f"{name}.simulation_time_sec", minimum=0)
    required = {"pedestrian_id", "origin", "destination", "route", "current_edge_index", "position_m",
                "walking_speed_mps", "state", "signal_wait_remaining_sec", "signal_wait_edge_index",
                "waiting_signal_ids", "total_travel_time_sec", "total_wait_time_sec"}
    ids = set()
    for person in snapshot["pedestrians"]:
        if not isinstance(person, dict) or required - person.keys():
            raise ValueError(f"{name}: incomplete pedestrian evidence")
        pid = person["pedestrian_id"]
        if isinstance(pid, bool) or not isinstance(pid, int) or pid in ids:
            raise ValueError(f"{name}: invalid or duplicate pedestrian_id")
        ids.add(pid)
        if person["state"] not in ("walking", "waiting", "arrived"):
            raise ValueError(f"P{pid}: invalid pedestrian state")
        for key in ("total_travel_time_sec", "total_wait_time_sec", "signal_wait_remaining_sec", "position_m"):
            number(person[key], f"P{pid}.{key}", minimum=0)


class VerificationModel:
    """Observe and report; never assign routes, move agents, or change commands."""
    def __init__(self, config, route_monitor):
        self.config = config
        self.route_monitor = route_monitor
        self.round_number = 0
        self.history = []
        self.departure_budgets = {}

    @classmethod
    def from_config(cls, path=DEFAULT_CONFIG_PATH):
        config = VerificationConfig.from_file(path)
        return cls(config, RouteSafetyMonitor(config.formula_path, config.formula_name))

    def predict(self, model_input: ModelInput) -> ModelOutput:
        if not self.config.enabled:
            raise RuntimeError("Verification model is disabled")
        graph, context = model_input.graph, model_input.context
        reports = context.get("stage_diagnostics")
        if not isinstance(reports, dict):
            raise ValueError("Verification requires explicit same-round stage_diagnostics")
        environment = evidence(reports, "base_air_temp_f")
        heat = evidence(reports, "unsafe_utci_c")
        movement = evidence(reports, "pedestrian_state")
        routing = evidence(reports, "pending_trip_ids")
        strategy = context.get("routing_strategy", routing.get("routing_strategy", "safe_first"))
        if strategy not in ("minimum_exposure", "safe_first", "shortest_distance"):
            raise ValueError("Unknown routing strategy for verification")
        if routing.get("routing_strategy", strategy) != strategy:
            raise ValueError("Routing diagnostics disagree with the requested strategy")
        ratio = number(context.get("maximum_arrival_ratio", routing.get(
            "maximum_arrival_ratio", self.config.maximum_arrival_ratio)), "maximum_arrival_ratio", minimum=1)
        before = context.get("pedestrian_before_movement")
        after = movement["pedestrian_state"]
        validate_snapshot(before, "before_movement")
        validate_snapshot(after, "after_movement")
        threshold = number(heat["unsafe_utci_c"], "unsafe_utci_c")
        reference = number(heat["reference_utci_c"], "reference_utci_c")
        tolerance = self.config.comparison_tolerance
        # These are rounded model outputs. The original unsafe flag uses the
        # unrounded UTCI, so values rounding onto the threshold can have either flag.
        for edge in graph.edges:
            for name in INPUTS:
                number(edge.properties.get(name), f"{edge.edge_id}.{name}")
            unsafe = edge.properties["unsafe_heat"]
            utci, rate = edge.properties["utci_c"], edge.properties["heat_exposure_rate"]
            if unsafe not in (0.0, 1.0) or rate < 0:
                raise ValueError(f"{edge.edge_id}: invalid heat flags or rate")
            if abs(utci - threshold) > 0.005 + tolerance and unsafe != float(utci >= threshold):
                raise ValueError(f"{edge.edge_id}: unsafe_heat disagrees with Heat Exposure threshold")
            if not math.isclose(rate, max(0.0, utci - reference), rel_tol=0.0, abs_tol=0.011 + tolerance):
                raise ValueError(f"{edge.edge_id}: exposure rate disagrees with UTCI")
            blocked = edge.properties.get("blocked", 0.0)
            if isinstance(blocked, bool) or blocked not in (0.0, 1.0):
                raise ValueError(f"{edge.edge_id}: blocked must be numeric 0 or 1")
        network = RouteNetwork(graph)
        plans = {p["pedestrian_id"]: p for p in routing["all_assigned_routes"]}
        if strategy == "minimum_exposure":
            before_by_id = {p["pedestrian_id"]: p for p in before["pedestrians"]}
            for pid, plan in plans.items():
                budget = number(plan.get("time_budget_s"), "time_budget_s", minimum=0)
                reference_time = number(plan.get("fastest_minutes"), "fastest_minutes", minimum=0) * 60
                if not math.isclose(budget, ratio * reference_time, abs_tol=tolerance):
                    raise ValueError("Departure budget disagrees with the fastest reference and ratio")
                if pid in self.departure_budgets and not math.isclose(
                        self.departure_budgets[pid], budget, abs_tol=tolerance):
                    raise ValueError("Departure-time budget changed during the trip")
                person = before_by_id.get(pid)
                if person and person["total_travel_time_sec"] + person["total_wait_time_sec"] == 0:
                    path = network.search(person["origin"], plan["destination_nodes"],
                                          person["walking_speed_mps"], mode="time")
                    actual = sum(segment.duration_s for segment in path) if path is not None else math.inf
                    if not math.isclose(actual, reference_time, abs_tol=tolerance):
                        raise ValueError("Departure fastest-time evidence disagrees with independent search")
                self.departure_budgets[pid] = budget
        phases = {}
        for phase, snapshot in (("before_movement", before), ("remaining_routes", after)):
            phases[phase] = [audit_route(
                network, person, self.route_monitor, ratio, tolerance,
                plans.get(person["pedestrian_id"], {}).get("destination_nodes"), strategy=strategy,
                time_budget_s=self.departure_budgets.get(person["pedestrian_id"]))
                for person in snapshot["pedestrians"]]
        # A post-movement policy miss lies beyond the committed prefix, so it is
        # not yet walked: Routing replans it before the next movement, and the
        # next round's before-movement audit enforces that replan.
        replan_required = []
        for record in phases["remaining_routes"]:
            if record.get("route_policy_outcome") != "POLICY_VIOLATION" or any(
                    "inaccessible or blocked" in v for v in record["violations"]):
                continue
            record["violations"] = [v for v in record["violations"] if v != POLICY_VIOLATION_MESSAGE]
            record.update(route_policy_outcome="REPLAN_REQUIRED", route_selection_status=NA,
                          fallback_status=NA if record["fallback_status"] == FAIL else record["fallback_status"],
                          replan_note="Not yet walked; Routing must replan before the next movement, "
                                      "enforced by the next round's before-movement audit")
            record["status"] = aggregate([record["bounded_arrival_status"]])
            replan_required.append(record["pedestrian_id"])
        pending = []
        for request in routing["pending_requests"]:
            path = network.search(request["origin_node"], request["destination_nodes"],
                                  request["walking_speed_mps"], mode="time")
            pending.append({"pedestrian_id": request["pedestrian_id"],
                            "status": FAIL if path is not None else NA,
                            "reason": "reachable_request_not_assigned" if path is not None else "no_available_path"})
        dt = number(context.get("pedestrian_dt_sec", 1.0), "pedestrian_dt_sec", minimum=0)
        actuators = audit_actuators(network, environment, before, after, dt, tolerance)
        records = phases["before_movement"] + phases["remaining_routes"]
        selection_status = aggregate([r["route_selection_status"] for r in records] + [r["status"] for r in pending])
        arrival_status = aggregate(r["bounded_arrival_status"] for r in records)
        fallback_status = aggregate(r["fallback_status"] for r in records)
        status = aggregate((selection_status, arrival_status, actuators["status"]))
        round_number = self.round_number + 1
        # Keep compact history so later arrivals cannot erase earlier violations.
        summary = {"round": round_number, "status": status, "replan_required_ids": replan_required,
                   "route_selection_status": selection_status, "bounded_arrival_status": arrival_status,
                   "actuator_response_status": actuators["status"],
                   "route_audit_counts": dict(Counter(r["status"] for r in records)),
                   "pedestrian_statuses": [
                       {"phase": phase, **{key: record[key] for key in (
                           "pedestrian_id", "status", "route_selection_status", "bounded_arrival_status")}}
                       for phase, assessments in phases.items() for record in assessments]}
        history = self.history + [summary]
        audit = {**summary, "simulation_status": aggregate(r["status"] for r in history),
                 "fallback_status": fallback_status, "mode": "audit_only",
                 "conditions": "current_round_snapshot", "unsafe_utci_c": threshold,
                 "heat_safety_source": "Heat Exposure unsafe_heat (UTCI >= threshold before rounding)",
                 "routing_strategy": strategy,
                 "maximum_arrival_ratio": ratio,
                 "arrival_bound_affects_route_selection": strategy == "minimum_exposure",
                 "fallback_heat_ceiling_enforced": False,
                 "waiting_exposure_assumption": "outgoing edge current heat_exposure_rate",
                 "before_movement": phases["before_movement"],
                 "remaining_routes": phases["remaining_routes"], "pending_requests": pending,
                 "already_at_destination_ids": routing["already_at_destination_ids"],
                 "actuator_response": actuators, "round_history": history,
                 "engines": {"selected_route_safety": "moonlight_strel",
                             "minimum_exposure": "independent exact exposure/time Pareto-label search under a fixed departure budget",
                             "safe_route_existence": "safe-subgraph Dijkstra",
                             "fallback": "additive exposure/time Dijkstra; ranking cumulative "
                                         "exposure, then hottest segment, then travel time",
                             "arrival": "fixed departure budget for minimum_exposure; remaining-time ratio for legacy policies; same committed prefix/countdown"}}
        statuses = (selection_status, arrival_status, fallback_status, actuators["status"], status)
        values = {name: {edge.edge_id: CODES[result] for edge in graph.edges}
                  for name, result in zip(OUTPUTS, statuses)}
        updated = graph
        for name, mapping in values.items():
            updated = updated.with_edge_property(name, mapping)
        output = ModelOutput(self.config.model_name, "edge", OUTPUTS, values, updated,
                             {"pedestrian_state": after,
                              "signal_wait_consumed_sec": movement["signal_wait_consumed_sec"],
                              "verification": audit})
        self.round_number, self.history = round_number, history
        print(f"Verification: {status}; route selection {selection_status}; arrival {arrival_status}; "
              f"actuators {actuators['status']}")
        return output
