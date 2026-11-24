"""Optional animation checks: python -m unittest tools.test_compare_misting -v."""
import unittest

from models.routing.model import TripRequest
from tests.pedestrian import test_movement
from tools.compare_misting import ExposureSimulator, comparison_rows
from utils import ModelInput


class TestExposureExperiment(unittest.TestCase):
    def test_accumulation_matches_traversed_segments_and_freezes_at_arrival(self):
        fixture = test_movement.TestSignalWaiting()
        fixture.setUp()
        graph = fixture.with_signals(fixture.signal())
        graph = graph.with_edge_property("heat_exposure_rate", {"E1": 2.0, "E2": 8.0})
        graph = graph.with_edge_property("unsafe_heat", {"E1": 0.0, "E2": 1.0})
        for dt in (1, 20, 200):
            simulator = ExposureSimulator(graph)
            simulator.add_pedestrian(fixture.pedestrian)
            model_input = ModelInput(graph=graph, context={"pedestrian_dt_sec": dt})
            for _ in range(200 // dt):
                output = simulator.predict(model_input)
            totals = output.diagnostics["accumulated_exposure"][1]
            self.assertAlmostEqual(totals["exposure_degree_min"], (100 * 2 + 60 * 8) / 60)
            self.assertAlmostEqual(totals["unsafe_seconds"], 60)
            self.assertEqual(simulator.get_pedestrian(1).total_wait_time_sec, 10)
            frozen = dict(totals)
            output = simulator.predict(model_input)
            self.assertEqual(output.diagnostics["accumulated_exposure"][1], frozen)

    def test_incomplete_and_unassigned_trips_have_no_completed_benefit(self):
        trips = [TripRequest(1, "A", "C"), TripRequest(2, "A", "C")]
        a = {1: {"state": "arrived", "exposure_degree_min": 20, "travel_seconds": 60}}
        b = {1: {"state": "walking", "exposure_degree_min": 10, "travel_seconds": 40}}
        rows = comparison_rows(trips, a, b)
        self.assertFalse(rows[0]["both_arrived"])
        self.assertIsNone(rows[0]["exposure_saved_degree_min"])
        self.assertEqual(rows[1]["without_state"], "not_assigned")
        b[1]["state"] = "arrived"
        rows = comparison_rows(trips, a, b)
        self.assertEqual(rows[0]["exposure_saved_degree_min"], 10)
        self.assertEqual(rows[0]["travel_time_change_seconds"], -20)

    def test_route_comparison_exports_explicit_strategy_columns(self):
        trip = TripRequest(1, "A", "C")
        baseline = {1: {"state": "arrived", "exposure_degree_min": 20,
                        "travel_seconds": 100, "distance_m": 140}}
        cooled = {1: {"state": "arrived", "exposure_degree_min": 18,
                      "travel_seconds": 110, "distance_m": 154}}
        row = comparison_rows([trip], baseline, cooled, labels=("shortest", "cooled"))[0]
        self.assertEqual(row["shortest_distance_m"], 140)
        self.assertEqual(row["cooled_distance_m"], 154)
        self.assertEqual(row["exposure_saved_degree_min"], 2)
        self.assertEqual(row["travel_time_change_seconds"], 10)
        self.assertNotIn("without_distance_m", row)


if __name__ == "__main__":
    unittest.main()
