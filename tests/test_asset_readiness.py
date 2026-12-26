"""Battle asset readiness contract tests.

Run from the repository root:

    python3 -m unittest discover -s tests -p "test_asset_readiness.py" -v
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from bangbang.services import asset_manifest  # noqa: E402
from bangbang.services.room_service import ALL_LOCKED_SECONDS, RoomHub, decode_request, validate_request  # noqa: E402


ROOM_CONFIG = {
    "map_id": 19,
    "mode": 3,
    "mode_key": "pk_robo",
    "team_size": 1,
    "room_type": 2,
    "name": "asset-test",
    "bot_ai": "legacy",
    "bot_ai_camps": {"1": "legacy", "2": "legacy"},
}


def _request(ident, action, **fields):
    payload = {"v": 1, "request_id": ident, "action": action}
    payload.update(fields)
    return payload


class ProtocolTests(unittest.TestCase):
    def test_asset_hello_and_battle_ready_validate(self):
        hello = validate_request({"v": 1, "request_id": "h1", "action": "asset_hello",
                                  "protocol": 1})
        self.assertEqual(hello["protocol"], 1)
        ack = validate_request({"v": 1, "request_id": "a1", "action": "battle_ready",
                                "ready": True, "manifest": "a" * 64, "config": "b" * 24})
        self.assertTrue(ack["ready"])
        with self.assertRaises(ValueError):
            validate_request({"v": 1, "request_id": "a2", "action": "battle_ready",
                              "ready": True, "manifest": "bad!", "config": "b" * 24})
        with self.assertRaises(ValueError):
            validate_request({"v": 1, "request_id": "h2", "action": "asset_hello",
                              "protocol": 0})

    def test_decode_request_envelope(self):
        import struct
        import json
        body = json.dumps({"v": 1, "request_id": "h3", "action": "asset_hello",
                           "protocol": 1}).encode("utf-8")
        decoded = decode_request(struct.pack("<H", len(body)) + body)
        self.assertEqual(decoded["action"], "asset_hello")


class ResolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (asset_manifest.DEFAULT_DIR / "index.json").is_file():
            raise unittest.SkipTest("asset index not built")

    def test_requirements_are_compact_and_deterministic(self):
        resolver = asset_manifest.AssetResolver()
        participants = [
            {"tank_id": 10000002, "external_id": 0, "camp": 1, "object_id": 1},
            {"tank_id": 10000003, "external_id": 0, "camp": 2, "object_id": 2},
        ]
        first = resolver.requirements(ROOM_CONFIG, participants)
        second = resolver.requirements(ROOM_CONFIG, participants)
        self.assertEqual(first["config"], second["config"])
        self.assertGreater(first["count"], 0)
        self.assertEqual(set(first["groups"]), {"tank", "map", "mode"})
        self.assertEqual(first["match"]["map"], 19)
        self.assertEqual(len(first["match"]["actors"]), 2)
        for ids in first["groups"].values():
            for asset_id in ids:
                self.assertRegex(asset_id, r"^[0-9a-f]{16,64}$")
        encoded = json.dumps(first, separators=(",", ":"))
        self.assertLess(len(encoded), 50000)

    def test_unknown_skin_falls_back_to_default(self):
        resolver = asset_manifest.AssetResolver()
        base = resolver.requirements(ROOM_CONFIG, [{"tank_id": 10000002, "external_id": 0}])
        fallback = resolver.requirements(ROOM_CONFIG, [{"tank_id": 10000002, "external_id": 99999999}])
        self.assertEqual(sorted(base["groups"]["tank"]), sorted(fallback["groups"]["tank"]))

    def test_every_indexed_object_exists(self):
        resolver = asset_manifest.AssetResolver()
        info = resolver.verify()
        self.assertGreater(info["assets"], 0)
        self.assertEqual(info["missing"], [])


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.hub = RoomHub(clock=lambda: self.now[0], code_factory=lambda: 424242)
        self.gen_a = self.hub.register(1, {"name": "A", "tank_id": 10000002}, {})
        self.gen_b = self.hub.register(2, {"name": "B", "tank_id": 10000003}, {})
        self.hub.create(1, self.gen_a, dict(ROOM_CONFIG))
        self.hub.join(2, self.gen_b, "424242")
        self.room_id = 424242

    def _negotiate(self):
        self.hub.command(1, self.gen_a, _request("a-h", "asset_hello", protocol=1))
        self.hub.command(2, self.gen_b, _request("b-h", "asset_hello", protocol=1))

    def _select_and_lock(self):
        self.hub.command(1, self.gen_a, _request("a-r", "ready", ready=True))
        self.hub.command(2, self.gen_b, _request("b-r", "ready", ready=True))
        self.hub.begin_selection(1, self.gen_a, seconds=30)
        self.hub.lock(1, self.gen_a)
        self.hub.lock(2, self.gen_b)
        # Players can still select skins during the final countdown.
        self.now[0] += ALL_LOCKED_SECONDS

    def test_readiness_gates_start_and_is_idempotent(self):
        self._negotiate()
        self._select_and_lock()
        self.assertEqual(self.hub.claim_selection_starts(), [])
        room = self.hub.room_data(self.room_id)
        self.assertIn(room["asset_phase"], ("preparing", "ready_check"))
        assets = self.hub.snapshot(1, self.gen_a)["assets"]
        self.assertGreater(assets["count"], 0)
        self.assertEqual(sorted(assets["required"]), [1, 2])

        self.hub.command(1, self.gen_a, _request("a-ack", "battle_ready",
                        manifest=assets["manifest"], config=assets["config"], ready=True))
        self.hub.command(1, self.gen_a, _request("a-ack", "battle_ready",
                        manifest=assets["manifest"], config=assets["config"], ready=True))
        self.assertEqual(self.hub.claim_selection_starts(), [])
        self.hub.command(2, self.gen_b, _request("b-ack", "battle_ready",
                        manifest=assets["manifest"], config=assets["config"], ready=True))
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["room_id"], self.room_id)

    def test_simultaneous_acknowledgments(self):
        import threading
        self._negotiate()
        self._select_and_lock()
        self.hub.claim_selection_starts()
        assets = self.hub.snapshot(1, self.gen_a)["assets"]
        results = []

        def ack(profile, generation, ident):
            results.append(self.hub.command(profile, generation, _request(
                ident, "battle_ready", manifest=assets["manifest"],
                config=assets["config"], ready=True))["ok"])

        threads = [threading.Thread(target=ack, args=(1, self.gen_a, "a-c")),
                   threading.Thread(target=ack, args=(2, self.gen_b, "b-c"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, [True, True])
        self.assertEqual(len(self.hub.claim_selection_starts()), 1)

    def test_stale_readiness_is_rejected(self):
        self._negotiate()
        self._select_and_lock()
        self.hub.claim_selection_starts()
        result = self.hub.command(1, self.gen_a, _request("a-stale", "battle_ready",
                                 manifest="0" * 64, config="0" * 24, ready=True))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "stale_asset_readiness")

    def test_timeout_does_not_block_room(self):
        self._negotiate()
        self._select_and_lock()
        self.hub.claim_selection_starts()
        self.hub.command(1, self.gen_a, _request("a-ack", "battle_ready",
                        manifest=self.hub.snapshot(1, self.gen_a)["assets"]["manifest"],
                        config=self.hub.snapshot(1, self.gen_a)["assets"]["config"], ready=True))
        self.now[0] += asset_manifest.readiness_timeout() + 1
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(self.hub.room_data(self.room_id)["asset_phase"], "timed_out")

    def test_legacy_clients_skip_readiness(self):
        self._select_and_lock()
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)
        self.assertEqual(self.hub.room_data(self.room_id)["asset_phase"], "skipped")

    def test_disconnect_does_not_block(self):
        self._negotiate()
        self._select_and_lock()
        self.hub.claim_selection_starts()
        self.hub.unregister(2, self.gen_b)
        self.hub.command(1, self.gen_a, _request("a-ack", "battle_ready",
                        manifest=self.hub.snapshot(1, self.gen_a)["assets"]["manifest"],
                        config=self.hub.snapshot(1, self.gen_a)["assets"]["config"], ready=True))
        claims = self.hub.claim_selection_starts()
        self.assertEqual(len(claims), 1)


if __name__ == "__main__":
    unittest.main()
