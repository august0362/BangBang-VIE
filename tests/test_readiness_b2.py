"""B2 client-server integration and readiness contract tests.

Run from the repository root:

    python3 -m unittest discover -s tests -p "test_readiness_b2.py" -v
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from test_asset_readiness import ROOM_CONFIG, _request, asset_manifest  # noqa: E402
from bangbang.services.room_service import ALL_LOCKED_SECONDS, RoomHub  # noqa: E402


class IntegrationReadinessTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.hub = RoomHub(clock=lambda: self.now[0], code_factory=lambda: 515151)
        self.gen_a = self.hub.register(1, {"name": "A", "tank_id": 10000002}, {})
        self.gen_b = self.hub.register(2, {"name": "B", "tank_id": 10000003}, {})
        self.hub.create(1, self.gen_a, dict(ROOM_CONFIG))
        self.hub.join(2, self.gen_b, "515151")
        self.room_id = 515151
        self._seq = 0

    def _hello(self, profile, generation, protocol=1):
        self._seq += 1
        return self.hub.command(profile, generation,
                                _request(f"h{profile}-{self._seq}", "asset_hello", protocol=protocol))

    def _select_and_lock(self):
        self.hub.command(1, self.gen_a, _request("a-r", "ready", ready=True))
        self.hub.command(2, self.gen_b, _request("b-r", "ready", ready=True))
        self.hub.begin_selection(1, self.gen_a, seconds=30)
        self.hub.lock(1, self.gen_a)
        self.hub.lock(2, self.gen_b)
        # Preparation starts after the final skin selection countdown.
        self.now[0] += ALL_LOCKED_SECONDS

    def _assets(self, profile=1, generation=None):
        return self.hub.snapshot(profile, generation or self.gen_a)["assets"]

    def _ack(self, profile, generation, assets, ready=True):
        self._seq += 1
        return self.hub.command(profile, generation, _request(
            f"ack{profile}-{self._seq}", "battle_ready", manifest=assets["manifest"],
            config=assets["config"], ready=ready))

    def test_mixed_legacy_and_modern_room_waits_only_for_modern(self):
        self._hello(1, self.gen_a)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        assets = self._assets()
        self.assertEqual(sorted(assets["required"]), [1])
        self.assertEqual(self.hub.claim_selection_starts(), [])
        self._ack(1, self.gen_a, assets)
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(self.hub.room_data(self.room_id)["asset_phase"], "ready")

    def test_ready_false_never_satisfies_barrier(self):
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        assets = self._assets()
        self._ack(1, self.gen_a, assets, ready=False)
        self._ack(2, self.gen_b, assets, ready=True)
        self.assertEqual(self.hub.claim_selection_starts(), [])
        self._ack(1, self.gen_a, assets, ready=True)
        self.assertEqual(len(self.hub.claim_selection_starts()), 1)

    def test_preparation_generation_and_deadline_are_exposed(self):
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        assets = self._assets()
        self.assertRegex(assets["prep"], r"^[0-9a-f]{16}$")
        self.assertEqual(assets["deadline_ms"], int(asset_manifest.readiness_timeout() * 1000))
        self.assertRegex(assets["config"], r"^[0-9a-f]{24}$")
        self.assertGreater(assets["deadline_remaining_ms"], 0)
        self.assertFalse(assets["visual_verified"])

    def test_stale_preparation_ack_is_rejected_after_reset(self):
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        old = self._assets()
        # A reconnect during selection drops the prepared generation.
        self.hub.unregister(2, self.gen_b)
        self.gen_b = self.hub.register(2, {"name": "B", "tank_id": 10000003}, {})
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self.hub.claim_selection_starts()
        new = self._assets()
        self.assertNotEqual(old["config"], new["config"])
        stale = self._ack(1, self.gen_a, old)
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["error"]["code"], "stale_asset_readiness")
        self.assertTrue(self._ack(1, self.gen_a, new)["ok"])
        self.assertTrue(self._ack(2, self.gen_b, new)["ok"])
        self.assertEqual(len(self.hub.claim_selection_starts()), 1)

    def test_reconnect_refreshes_loadout_and_requirements(self):
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        before = self._assets()
        self.hub.unregister(2, self.gen_b)
        self.gen_b = self.hub.register(
            2, {"name": "B", "tank_id": 10000004, "external_id": 12345}, {})
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self.hub.claim_selection_starts()
        after = self._assets()
        self.assertNotEqual(before["config"], after["config"])
        actors = {item["tank"]: item for item in after["match"]["actors"]}
        self.assertIn(10000004, actors)
        self.assertEqual(actors[10000004]["skin"], 12345)

    def test_unavailable_assets_do_not_block_room(self):
        self._hello(1, self.gen_a)
        self._select_and_lock()
        with mock.patch.object(asset_manifest.RESOLVER, "requirements",
                               side_effect=RuntimeError("manifest offline")):
            claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(self.hub.room_data(self.room_id)["asset_phase"], "unavailable")

    def test_dynamic_closure_metadata_is_surfaced(self):
        resolver = asset_manifest.AssetResolver()
        family = resolver.requirements({**ROOM_CONFIG, "map_id": 34},
                                       [{"tank_id": 10000002, "external_id": 0}])
        self.assertEqual(family["fallback_class"], "visual_only")
        self.assertFalse(family["visual_verified"])
        self.assertIn("unmapped_runtime_kind", family["unsupported"])
        native = resolver.requirements({**ROOM_CONFIG, "map_id": 19},
                                       [{"tank_id": 10000002, "external_id": 0}])
        self.assertEqual(native["fallback_class"], "canonical")
        self.assertFalse(native["visual_verified"])


    def test_protocol_downgrade_invalidates_old_acknowledgement(self):
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        old = self._assets()
        # Re-negotiating the asset protocol restarts the preparation generation.
        self._hello(2, self.gen_b, protocol=2)
        self.hub.claim_selection_starts()
        new = self._assets()
        self.assertNotEqual(old["config"], new["config"])
        stale = self._ack(1, self.gen_a, old)
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["error"]["code"], "stale_asset_readiness")
        self.assertTrue(self._ack(1, self.gen_a, new)["ok"])
        self.assertTrue(self._ack(2, self.gen_b, new)["ok"])
        self.assertEqual(len(self.hub.claim_selection_starts()), 1)

    def test_revoked_acknowledgement_removes_client_from_barrier(self):
        self._hello(1, self.gen_a)
        self._hello(2, self.gen_b)
        self._select_and_lock()
        self.hub.claim_selection_starts()
        assets = self._assets()
        self._ack(1, self.gen_a, assets)
        self._ack(2, self.gen_b, assets)
        self._ack(1, self.gen_a, assets, ready=False)
        self.assertEqual(self.hub.claim_selection_starts(), [])
        self._ack(1, self.gen_a, assets, ready=True)
        self.assertEqual(len(self.hub.claim_selection_starts()), 1)

    def test_client_sidecar_is_wired_and_stream_resync_safe(self):
        # Guard against a client rebuild silently dropping the B2 bridge, or a
        # revert of the native-stream resync required by the 2-byte keepalive.
        root = Path(__file__).resolve().parents[1]
        index = (root / "client" / "dist" / "index.html").read_text(encoding="utf-8")
        self.assertIn("entry/asset-readiness.js", index)
        sidecar = (root / "client" / "dist" / "entry" / "asset-readiness.js").read_text(
            encoding="utf-8")
        for token in ("asset_hello", "battle_ready", "prepareAndAck"):
            self.assertIn(token, sidecar)
        self.assertIn("length < 8", sidecar)
        self.assertIn("offset += 2", sidecar)

if __name__ == "__main__":
    unittest.main()
