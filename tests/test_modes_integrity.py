"""Mode integrity tests: Ranked map pool (BUG-1), set_map reset (BUG-2),
Firepower duplicate check including bots (BUG-3), and entertainment routing.
"""
from __future__ import annotations

import random
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from bangbang.gameplay.modes.entertainment.catalog import (
    ENTERTAINMENT_MAP_IDS,
    get_entertainment_catalog,
)
from bangbang.persistence import storage
from bangbang.services import bot_setup_service as bot_setup
from bangbang.services import ranked_service
from bangbang.services.room_service import RoomError, RoomHub


def _req(request_id: str, action: str, **fields):
    return {"v": 1, "request_id": request_id, "action": action, **fields}


def _base_config(**overrides):
    cfg = {
        "map_id": 19,
        "mode": 3,
        "mode_key": "pk_robo",
        "room_type": 2,
        "name": "Test room",
        "team_size": 5,
        "bot_ai_camps": {"1": "legacy", "2": "legacy"},
    }
    cfg.update(overrides)
    return cfg


class TestModesIntegrity(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.hub = RoomHub(clock=lambda: self.now, code_factory=lambda: 555666)
        self.seq = 0
        self.gens = {}

    def _register(self, pid: int, tank_id: int = 10000019):
        gen = self.hub.register(
            pid,
            {"name": f"P{pid}", "tank_id": tank_id, "level": 1, "tank_level": 1},
            {"state": {"tank_id": tank_id, "tank_level": 1}},
        )
        self.gens[pid] = gen
        return gen

    def _cmd(self, pid: int, action: str, **kwargs):
        self.seq += 1
        bot = kwargs.pop("_bot", None)
        return self.hub.command(pid, self.gens[pid], _req(f"r{self.seq}", action, **kwargs), bot=bot)

    def _rev(self, pid: int) -> int:
        return self.hub.snapshot(pid, self.gens[pid])["room"]["revision"]

    def test_bug1_ranked_prepare_room_excludes_entertainment_maps(self):
        """BUG-1: Local solo Ranked must only roll PVP_MULTIPLAYER_MODES (never 80/81/130)."""
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        with storage.connection() as live:
            live.backup(db)

        allowed_modes = set(bot_setup.PVP_MULTIPLAYER_MODES)
        chosen_modes = set()
        for seed in range(200):
            rng = random.Random(seed)
            state = {"char_id": 999999, "tank_id": 10000019, "level": 1, "room": None, "battle": None}
            fake_context = {"elo": 1000, "elo_section": 1, "pre_elo_section": 1, "season_id": 1}
            with mock.patch.object(ranked_service, "brief", return_value=fake_context), \
                 mock.patch.object(storage, "connection") as mock_conn:
                mock_conn.return_value.__enter__.return_value = db
                ok = ranked_service.prepare_room(state, db, now=1_800_000_000, rng=rng)
            self.assertTrue(ok)
            room = state["room"]
            self.assertNotIn(
                room["map_id"],
                ENTERTAINMENT_MAP_IDS,
                f"Ranked rolled entertainment map {room['map_id']} (mode={room['mode_key']})",
            )
            self.assertIn(room["mode_key"], allowed_modes)
            chosen_modes.add(room["mode_key"])

        self.assertGreater(len(chosen_modes), 5, "Expected varied PvP modes across 200 seeds")

    def test_bug2_set_map_clears_stale_entertainment_mode(self):
        """BUG-2: Switching from an entertainment room to a PvP map clears entertainment_mode."""
        self._register(1, tank_id=10000019)
        for start_mode, start_map, start_ent in (
            ("happy_farm", 80, "happy"),
            ("fireball_lava", 130, "fireball"),
            ("pk_robo", 19, "firepower"),
            ("pk_robo", 19, "clone"),
        ):
            with self.subTest(start_ent=start_ent):
                hub = RoomHub(clock=lambda: self.now, code_factory=lambda: 555666)
                gen = hub.register(1, {"name": "P1", "tank_id": 10000019, "level": 1, "tank_level": 1}, {})
                hub.create(1, gen, _base_config(map_id=start_map, mode_key=start_mode, entertainment_mode=start_ent))

                # Switch to regular PvP map without specifying entertainment_mode
                rev = hub.snapshot(1, gen)["room"]["revision"]
                res = hub.command(1, gen, _req("s1", "set_map", mode="pk_snow", revision=rev))
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["room"]["map_id"], 4)
                self.assertIsNone(res["room"]["entertainment_mode"])

                # Switching directly to Happy map auto-assigns 'happy'
                rev = res["room"]["revision"]
                res = hub.command(1, gen, _req("s2", "set_map", mode="happy_christmas", revision=rev))
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["room"]["map_id"], 81)
                self.assertEqual(res["room"]["entertainment_mode"], "happy")

                # Switching directly to Fireball map auto-assigns 'fireball'
                rev = res["room"]["revision"]
                res = hub.command(1, gen, _req("s3", "set_map", mode="fireball_lava", revision=rev))
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["room"]["map_id"], 130)
                self.assertEqual(res["room"]["entertainment_mode"], "fireball")

                # Explicitly requesting an entertainment modifier on a PvP map preserves it
                rev = res["room"]["revision"]
                res = hub.command(
                    1, gen, _req("s4", "set_map", mode="pk_robo", entertainment_mode="firepower", revision=rev)
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["room"]["map_id"], 19)
                self.assertEqual(res["room"]["entertainment_mode"], "firepower")

                # Switching away again without entertainment_mode clears 'firepower'
                rev = res["room"]["revision"]
                res = hub.command(1, gen, _req("s5", "set_map", mode="occupy_desert", revision=rev))
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["room"]["map_id"], 7)
                self.assertIsNone(res["room"]["entertainment_mode"])

    def test_bug3_firepower_blocks_duplicate_with_camp_bot_and_human(self):
        """BUG-3: In firepower mode, humans cannot pick the same tank as a same-camp bot or teammate."""
        self._register(1, tank_id=10000019)
        self._register(2, tank_id=10000031)
        self.hub.create(1, self.gens[1], _base_config(entertainment_mode="firepower"))
        self.hub.join(2, self.gens[2], "555666", camp=2)

        # Same-camp bot uses tank 10000034; enemy-camp bot uses tank 10000042.
        res = self._cmd(
            1, "add_bot", camp=1, level=1, revision=self._rev(1),
            _bot={"tank_id": 10000034, "tank_level": 1, "name": "Ally Bot"},
        )
        self.assertTrue(res["ok"], res)
        res = self._cmd(
            1, "add_bot", camp=2, level=1, revision=self._rev(1),
            _bot={"tank_id": 10000042, "tank_level": 1, "name": "Enemy Bot"},
        )
        self.assertTrue(res["ok"], res)

        self.assertTrue(self._cmd(2, "ready", ready=True)["ok"])
        self.hub.begin_selection(1, self.gens[1], seconds=30)

        # Picking the same tank as a same-camp bot MUST fail with duplicate_tank
        with self.assertRaises(RoomError) as ctx:
            self.hub.select(
                1, self.gens[1],
                public={"tank_id": 10000034},
                private={"state": {"tank_id": 10000034}},
            )
        self.assertEqual(ctx.exception.code, "duplicate_tank")

        # Picking the same tank as an enemy-camp bot MUST be allowed
        self.hub.select(
            1, self.gens[1],
            public={"tank_id": 10000042},
            private={"state": {"tank_id": 10000042}},
        )

        # Picking the same tank as a same-camp human teammate MUST also fail
        self.hub.select(
            2, self.gens[2],
            public={"tank_id": 10000031},
            private={"state": {"tank_id": 10000031}},
        )
        with self.assertRaises(RoomError) as ctx:
            self.hub.select(
                2, self.gens[2],
                public={"tank_id": 10000042},
                private={"state": {"tank_id": 10000042}},
            )
        self.assertEqual(ctx.exception.code, "duplicate_tank")

    def test_entertainment_catalog_and_routing_invariants(self):
        """Ensure entertainment maps stay out of PVP_MULTIPLAYER_MODES and catalog matches registry."""
        cat = get_entertainment_catalog()
        enabled_ids = {m["id"] for m in cat["modes"] if m.get("enabled")}
        self.assertEqual(enabled_ids, {"happy", "fireball", "firepower", "clone"})
        for mode_key in bot_setup.PVP_MULTIPLAYER_MODES:
            self.assertNotIn(bot_setup.MAP_REGISTRY[mode_key]["map_id"], ENTERTAINMENT_MAP_IDS)
        for rand_key, pool in bot_setup.RANDOM_POOLS.items():
            for mode_key in pool:
                self.assertNotIn(
                    bot_setup.MAP_REGISTRY[mode_key]["map_id"],
                    ENTERTAINMENT_MAP_IDS,
                    f"RANDOM_POOLS[{rand_key}] leaked entertainment map {mode_key}",
                )


if __name__ == "__main__":
    unittest.main()
