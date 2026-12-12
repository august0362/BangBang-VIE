"""Verification tests for dev-only fixture tank Volt Striker (10000992)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

PKG_DIR = Path(__file__).resolve().parent
SERVER_DIR = PKG_DIR.parents[4]
if SERVER_DIR.name == "server" and str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from bangbang.engine.combat_math import D
from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld
from bangbang.gameplay.tanks.custom.aegis_vanguard.actions import AEGIS_PULSE_BURST
from bangbang.gameplay.tanks.custom.volt_striker.actions import VoltStrikerActions
from bangbang.gameplay.tanks.custom_assets import build_custom_catalogs, validate_asset_manifest
from bangbang.gameplay.tanks.registry import REGISTRY
from bangbang.persistence import battle_persistence


def _enable_fixtures(monkeypatch) -> None:
    monkeypatch.setenv("BB_ENABLE_DEV_FIXTURES", "1")
    REGISTRY.reload_custom_tanks()


def test_volt_striker_reuses_aegis_ability_via_clone(monkeypatch) -> None:
    _enable_fixtures(monkeypatch)
    try:
        volt_e = VoltStrikerActions.ABILITIES[1]
        assert volt_e is not AEGIS_PULSE_BURST
        assert volt_e.skill_id == 951061
        assert AEGIS_PULSE_BURST.skill_id == 951011
        assert volt_e.params["count"] == 3 and AEGIS_PULSE_BURST.params["count"] == 1
        assert volt_e.params["school"] == "energy" and AEGIS_PULSE_BURST.params["school"] == "physical"
        assert volt_e.charge_pool.maximum == 3 and AEGIS_PULSE_BURST.charge_pool.maximum == 2

        tm = json.loads((PKG_DIR / "tank_manifest.json").read_text(encoding="utf-8"))
        am = json.loads((PKG_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
        assert validate_asset_manifest(PKG_DIR, tm, am) == []
        battle_cat, ui_cat = build_custom_catalogs([PKG_DIR])
        assert "10000992" in battle_cat["tanks"] and "10000992" in ui_cat["tanks"]
    finally:
        monkeypatch.delenv("BB_ENABLE_DEV_FIXTURES", raising=False)
        REGISTRY.reload_custom_tanks()


def test_volt_striker_fan_blink_heal_and_checkpoint(monkeypatch) -> None:
    _enable_fixtures(monkeypatch)
    try:
        world = SimulationWorld()
        world.reset(
            HeadlessMatchConfig(
                map_id=14,
                team_size=1,
                rl_actors_camp1=1,
                rl_actors_camp2=1,
                camp1_tanks=(10000992,),
                camp2_tanks=(10000019,),
                ruleset="pvp_competitive",
            ),
            seed=44,
        )
        arena = world.arena
        v = arena.actors[1]
        bot = arena.actors[2]
        v.position = (500, 500)
        bot.position = (650, 500)
        v.motion = None
        bot.motion = None

        # Cloned E fires 3-pellet fan with 3 charges max
        assert v.ability_state[1]["available"] == 3
        pkts = v.cast(1, v.position, bot.position, bot.id, arena.clock())
        assert pkts and v.ability_state[1]["available"] == 2
        for _ in range(10):
            world.step(None)
        assert bot.hp < bot.max_hp

        # Blink R moves immediately without dash duration
        pos_before = v.position
        r_pkts = v.cast(2, v.position, (700, 500), 0, arena.clock())
        assert r_pkts and v.position != pos_before and v.dash is None

        # Space heal + shield + cleanse
        v.hp = v.max_hp * D("0.5")
        s_pkts = v.cast(10, v.position, v.position, v.id, arena.clock())
        assert s_pkts and v.hp > v.max_hp * D("0.5") and v.has_buff(951071, arena.clock())

        saved = battle_persistence.dump_arena(arena)
        restored = battle_persistence.restore_arena(arena.state, saved, arena.clock)
        assert restored.actors[1].info["tank_id"] == 10000992
        assert battle_persistence.resume_packets(restored)
    finally:
        monkeypatch.delenv("BB_ENABLE_DEV_FIXTURES", raising=False)
        REGISTRY.reload_custom_tanks()
