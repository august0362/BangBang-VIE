"""Verification tests for dev-only fixture tank Aegis Vanguard (10000991)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

PKG_DIR = Path(__file__).resolve().parent
SERVER_DIR = PKG_DIR.parents[4]
if SERVER_DIR.name == "server" and str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld
from bangbang.gameplay.tanks.custom_assets import build_custom_catalogs, validate_asset_manifest
from bangbang.gameplay.tanks.registry import REGISTRY
from bangbang.persistence import battle_persistence


def _enable_fixtures(monkeypatch) -> None:
    monkeypatch.setenv("BB_ENABLE_CUSTOM_TANKS", "aegis_vanguard")
    monkeypatch.setenv("BB_ENABLE_DEV_FIXTURES", "1")
    REGISTRY.reload_custom_tanks()


def test_aegis_vanguard_assets_and_catalogs(monkeypatch) -> None:
    _enable_fixtures(monkeypatch)
    try:
        defn = REGISTRY.get(10000991)
        assert defn is not None and defn.dev_only is True and defn.acquirable is False
        tm = json.loads((PKG_DIR / "tank_manifest.json").read_text(encoding="utf-8"))
        am = json.loads((PKG_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
        assert validate_asset_manifest(PKG_DIR, tm, am) == []
        battle_cat, ui_cat = build_custom_catalogs([PKG_DIR])
        assert "10000991" in battle_cat["tanks"] and "10000991" in ui_cat["tanks"]
        assert battle_cat["bindings"]["appearances"]["951000"]["body"]["format"] == "png-sheet"
    finally:
        monkeypatch.delenv("BB_ENABLE_CUSTOM_TANKS", raising=False)
        monkeypatch.delenv("BB_ENABLE_DEV_FIXTURES", raising=False)
        REGISTRY.reload_custom_tanks()


def test_aegis_vanguard_abilities_windup_interrupt_and_checkpoint(monkeypatch) -> None:
    _enable_fixtures(monkeypatch)
    try:
        world = SimulationWorld()
        world.reset(
            HeadlessMatchConfig(
                map_id=14,
                team_size=1,
                rl_actors_camp1=1,
                rl_actors_camp2=1,
                camp1_tanks=(10000991,),
                camp2_tanks=(10000019,),
                ruleset="pvp_competitive",
            ),
            seed=42,
        )
        arena = world.arena
        p = arena.actors[1]
        bot = arena.actors[2]
        p.position = (500, 500)
        bot.position = (620, 500)
        p.motion = None
        bot.motion = None

        # Slot 1 charge E piercing + debuff + passive energy gain
        assert p.ability_state[1]["available"] == 2
        pkts = p.cast(1, p.position, bot.position, bot.id, arena.clock())
        assert pkts and p.ability_state[1]["available"] == 1
        assert p.mp < 100
        mp_after_cost = p.mp
        for _ in range(10):
            world.step(None)
        assert bot.hp < bot.max_hp
        assert bot.has_buff(951020, arena.clock())
        assert p.mp > mp_after_cost  # Passive +10 energy restored on hit

        # Passive 15% DR when mp >= 50
        assert p.modify_incoming_damage(bot, 100, "physical", True, arena.clock()) == ("0.15",)

        # Slot 2 dash + shield
        for _ in range(25):
            world.step(None)
        p.position = (500, 500)
        bot.position = (620, 500)
        r_pkts = p.cast(2, p.position, bot.position, 0, arena.clock())
        assert r_pkts and p.has_buff(951021, arena.clock())
        for _ in range(25):
            world.step(None)

        # Slot 10 windup & interrupt
        s_pkts = p.cast(10, p.position, bot.position, 0, arena.clock())
        assert s_pkts and p.ready is not None
        int_pkts = p.interrupt(arena.clock())
        assert int_pkts and p.ready is None
        assert p.cooldowns[10] > arena.clock()

        # Checkpoint round-trip + resume_packets (with HAS_MP_BAR)
        saved = battle_persistence.dump_arena(arena)
        restored = battle_persistence.restore_arena(arena.state, saved, arena.clock)
        assert restored.actors[1].info["tank_id"] == 10000991
        assert restored.actors[1].ability_state[1]["available"] in (1, 2)
        resumed = battle_persistence.resume_packets(restored)
        assert resumed and any(code in (1572, 1579) for code, _ in resumed)
    finally:
        monkeypatch.delenv("BB_ENABLE_CUSTOM_TANKS", raising=False)
        monkeypatch.delenv("BB_ENABLE_DEV_FIXTURES", raising=False)
        REGISTRY.reload_custom_tanks()


def test_aegis_vanguard_kakashi_borrowing_isolation(monkeypatch) -> None:
    _enable_fixtures(monkeypatch)
    try:
        world = SimulationWorld()
        world.reset(
            HeadlessMatchConfig(
                map_id=14,
                team_size=1,
                rl_actors_camp1=1,
                rl_actors_camp2=1,
                camp1_tanks=(10000055,),
                camp2_tanks=(10000991,),
                ruleset="pvp_competitive",
            ),
            seed=43,
        )
        arena = world.arena
        k = arena.actors[1]
        aegis = arena.actors[2]
        k.position = (500, 500)
        aegis.position = (650, 500)
        k.motion = None
        aegis.motion = None

        # Copy Aegis E (slot 1 skill 330201 on Kakashi when borrowed is None)
        copy_pkts = k.cast(1, k.position, aegis.position, aegis.id, arena.clock())
        assert copy_pkts and k.borrowed is not None
        assert k.borrowed in k.borrow_sessions

        # Cast borrowed E on slot 1 — must fire Aegis Pulse without leaking passive energy restore or DR
        k_mp_before = k.mp
        e_pkts = k.cast(1, k.position, aegis.position, aegis.id, arena.clock())
        assert e_pkts
        for _ in range(12):
            world.step(None)
        assert aegis.hp < aegis.max_hp
        from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
        borrowed_view = executor(k, next(iter(k.borrow_sessions)))
        assert borrowed_view.modify_incoming_damage(aegis, 100, "physical", True, arena.clock()) == ()
        assert k.mp <= k_mp_before
    finally:
        monkeypatch.delenv("BB_ENABLE_CUSTOM_TANKS", raising=False)
        monkeypatch.delenv("BB_ENABLE_DEV_FIXTURES", raising=False)
        REGISTRY.reload_custom_tanks()
