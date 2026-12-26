"""B5 acceptance tests for unready-client timeout policy and telemetry.

Run from the repository root:

    python3 -m unittest discover -s tests -p "test_readiness_b5.py" -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from test_asset_readiness import ROOM_CONFIG, _request, asset_manifest  # noqa: E402
from bangbang.services.room_service import ALL_LOCKED_SECONDS, RoomHub  # noqa: E402
from bangbang.services import perf_metrics  # noqa: E402


class ReadinessTimeoutPolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.hub = RoomHub(clock=lambda: self.now[0], code_factory=lambda: 525252)
        self.gen_a = self.hub.register(1, {"name": "A", "tank_id": 10000002}, {})
        self.gen_b = self.hub.register(2, {"name": "B", "tank_id": 10000003}, {})
        self.hub.create(1, self.gen_a, dict(ROOM_CONFIG))
        self.hub.join(2, self.gen_b, "525252")
        self.room_id = 525252

    def _ready_room(self):
        for profile, generation in ((1, self.gen_a), (2, self.gen_b)):
            self.hub.command(profile, generation,
                             _request(f"h{profile}", "asset_hello", protocol=1))
        for profile, generation in ((1, self.gen_a), (2, self.gen_b)):
            self.hub.command(profile, generation,
                             _request(f"r{profile}", "ready", ready=True))
        self.hub.begin_selection(1, self.gen_a, seconds=30)
        self.hub.lock(1, self.gen_a)
        self.hub.lock(2, self.gen_b)
        self.assertFalse(self.hub.claim_selection_starts())
        self.assertIn("warmup", self.hub.snapshot(1, self.gen_a))
        self.now[0] += ALL_LOCKED_SECONDS

    def test_unready_client_blocks_until_deadline_then_continues(self):
        self._ready_room()
        # First claim prepares requirements but must not start before acks.
        self.assertEqual(self.hub.claim_selection_starts(), [])
        assets = self.hub.snapshot(1, self.gen_a)["assets"]
        self.assertEqual(sorted(assets["required"]), [1, 2])
        self.assertEqual(self.hub.claim_selection_starts(), [])
        self.assertEqual(self.hub.room_data(self.room_id)["phase"], "selecting")

        self.now[0] += asset_manifest.readiness_timeout() + 0.5
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1, "timed-out room must be startable")
        room = self.hub.room_data(self.room_id)
        self.assertEqual(room["asset_phase"], "timed_out")
        # The timeout is explicit and counted once, not a silent readiness pass.
        events = self.hub.drain(1, self.gen_a)
        self.assertTrue(any(e["kind"] == "assets_timed_out" for e in events))
        self.assertEqual(self.hub.asset_metrics()["timed_out"], 1)
        self.hub.claim_selection_starts()
        self.assertEqual(self.hub.asset_metrics()["timed_out"], 1)

    def test_ack_before_deadline_still_starts_normally(self):
        self._ready_room()
        self.assertEqual(self.hub.claim_selection_starts(), [])
        assets = self.hub.snapshot(1, self.gen_a)["assets"]
        for profile, generation in ((1, self.gen_a), (2, self.gen_b)):
            self.hub.command(profile, generation, _request(
                f"a{profile}", "battle_ready", manifest=assets["manifest"],
                config=assets["config"], ready=True))
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(self.hub.room_data(self.room_id)["asset_phase"], "ready")
        self.assertEqual(self.hub.asset_metrics()["timed_out"], 0)

    def test_disconnect_removes_required_client_without_timeout(self):
        self._ready_room()
        self.hub.claim_selection_starts()
        assets = self.hub.snapshot(1, self.gen_a)["assets"]
        self.hub.command(1, self.gen_a, _request(
            "a1", "battle_ready", manifest=assets["manifest"],
            config=assets["config"], ready=True))
        # A vanished client is removed from the blocking set, not timed out.
        self.hub.unregister(2, self.gen_b)
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(self.hub.room_data(self.room_id)["asset_phase"], "ready")


class TelemetryTests(unittest.TestCase):
    def test_snapshot_is_bounded_and_serializable(self):
        for value in range(5000):
            perf_metrics.observe('b5.test_ms', value % 17)
        snap = perf_metrics.snapshot()
        self.assertIn('histograms', snap)
        self.assertLessEqual(snap['histograms']['b5.test_ms']['samples'], perf_metrics.MAX_SAMPLES)
        self.assertIn('p99', snap['histograms']['b5.test_ms'])
        self.assertGreaterEqual(snap['rss_mb'], 0)


if __name__ == '__main__':
    unittest.main()
