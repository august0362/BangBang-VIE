"""Headless deterministic simulation harness for BangBang (M8).

Provides VirtualClock, HeadlessMatchConfig, StepResult, and SimulationWorld for
zero-I/O, deterministic, multi-agent simulation on top of the authoritative
BattleArena engine without sockets or SQLite runtime queries.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import os
from pathlib import Path
import random
import time
from typing import Any, Iterable, Mapping, Sequence

INTRO_LOCK_MAPS: tuple[int, ...] = (
    1, 4, 9, 10, 12, 14, 17, 21, 30, 40, 34, 35, 36, 37, 50, 70, 169, 170, 174,
)

_MAP_MODES: dict[int, int] = {
    7: 2, 9: 2, 10: 2, 37: 2, 170: 2,       # Occupy / Flag
    12: 1, 14: 1, 50: 1, 169: 1, 174: 1, 70: 1,     # Base / Escort
    30: 4, 40: 4,                            # Death / Survival
}


class VirtualClock:
    """Deterministic integer-millisecond clock matching BattleArena's convention."""

    __slots__ = ("_now_ms",)

    def __init__(self, start_ms: int = 10_000) -> None:
        self._now_ms = int(start_ms)

    def __call__(self) -> int:
        return self._now_ms

    @property
    def now(self) -> int:
        return self._now_ms

    def advance(self, delta_ms: int) -> int:
        delta = int(delta_ms)
        if delta < 0:
            raise ValueError(f"VirtualClock cannot move backwards: {delta}")
        self._now_ms += delta
        return self._now_ms

    def set(self, time_ms: int) -> int:
        self._now_ms = int(time_ms)
        return self._now_ms


@dataclass(frozen=True)
class HeadlessMatchConfig:
    """Configuration for a deterministic headless PvP / hybrid RL match."""

    map_id: int = 19
    team_size: int = 5
    rl_actors_camp1: int | None = None
    rl_actors_camp2: int | None = None
    camp1_tanks: tuple[int, ...] = ()
    camp2_tanks: tuple[int, ...] = ()
    tank_level: int = 5
    tank_strength: int = 0
    bot_ai: str = "legacy"
    bot_ai_camp1: str | None = None
    bot_ai_camp2: str | None = None
    bot_guild: bool = False
    bot_crystals: bool = False
    bot_military: bool = False
    rl_guild: bool = False
    rl_crystals: bool = False
    rl_military: bool = False
    bot_attacks: bool | None = None
    step_ms: int = 20
    max_steps: int = 12_000
    start_time_ms: int = 10_000
    scene_id: int = 99_001
    ruleset: Any = "pvp_competitive"
    disable_skills: bool = False
    disabled_slots: tuple[int, ...] = ()
    disable_passives: bool = False
    disable_map_buffs: bool = False
    custom_base_stats: Mapping[Any, Mapping[str, Any]] | None = None


@dataclass
class StepResult:
    """Authoritative result of a single headless simulation step."""

    tick: int
    time_ms: int
    done: bool
    winner: int
    scores: dict[int, int]
    packets: list[tuple[int, bytes]] = field(default_factory=list)
    truncated: bool = False


class SimulationWorld:
    """Zero-I/O headless wrapper around BattleArena for RL and evaluation."""

    def __init__(self) -> None:
        self.clock: VirtualClock = VirtualClock()
        self.arena: Any = None
        self.state: dict[str, Any] | None = None
        self.config: HeadlessMatchConfig | None = None
        self._tick: int = 0
        self._rl_actor_ids: tuple[int, ...] = ()
        self._bot_actor_ids: tuple[int, ...] = ()
        self._actor_camps: dict[int, int] = {}

    @property
    def tick_count(self) -> int:
        return self._tick

    @property
    def rl_actor_ids(self) -> tuple[int, ...]:
        return self._rl_actor_ids

    @property
    def bot_actor_ids(self) -> tuple[int, ...]:
        return self._bot_actor_ids

    @property
    def actor_camps(self) -> dict[int, int]:
        return dict(self._actor_camps)

    @classmethod
    def warmup(
        cls,
        map_ids: Iterable[int] = (19,),
        db_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Preload all native, template, geometry, cosmetic, and loadout caches.

        After warmup(), SimulationWorld.reset() and SimulationWorld.step()
        perform zero SQLite connections and zero socket operations.
        """
        t0 = time.perf_counter()

        from bangbang.persistence import storage
        if db_path is not None:
            resolved = str(Path(db_path).resolve())
            os.environ["BB_DATABASE"] = resolved
            storage._resolved_database.cache_clear()

        from bangbang.native import accel
        accel_status = accel.initialize()

        db_str = str(storage.database_path())

        from bangbang.persistence import template_repo
        template_repo.preload()
        template_repo._rows("NpcTemplate_table.xml", db_str)
        template_repo._rows("BattleExpTemplate_table.xml", db_str)

        from bangbang.gameplay.modifiers import skin_effects
        with storage.connection() as db:
            skin_effects.preload(db)

        from bangbang.engine.battle_runtime import tank_action_classes
        classes = tank_action_classes()

        from bangbang.engine.geometry import BattleMap
        warmed_maps: list[int] = []
        for mid in map_ids:
            BattleMap(int(mid))
            warmed_maps.append(int(mid))

        from bangbang.ai import cosmetics as bot_cosmetics
        from bangbang.ai import loadouts as bot_loadouts
        from bangbang.services import crystal_service
        from bangbang.services import military_rank
        bot_cosmetics.catalog()
        bot_loadouts.catalog()
        if hasattr(crystal_service, "competitive_catalog"):
            crystal_service.competitive_catalog()
        military_rank._catalog(db_str)

        # Pre-import hot simulation and persistence modules so first step has no import stall.
        import bangbang.ai.legacy_policy  # noqa: F401
        import bangbang.ai.elite.elite_policy  # noqa: F401
        import bangbang.gameplay.maps.map_objects  # noqa: F401
        import bangbang.gameplay.modes.pvp.pk_rules  # noqa: F401
        import bangbang.gameplay.tanks.borrowing.quanvu_hint  # noqa: F401
        import bangbang.persistence.battle_persistence  # noqa: F401

        # Close pooled SQLite connections so zero open DB handles remain at runtime.
        storage.close_cached_connections()

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "db_path": db_str,
            "map_ids": warmed_maps,
            "accel": accel_status,
            "tank_classes": len(classes),
            "warmup_ms": elapsed_ms,
        }

    def reset(
        self,
        config: HeadlessMatchConfig | None = None,
        *,
        seed: int = 0,
    ) -> StepResult:
        """Instantiate a fresh seeded BattleArena and clear any intro lock."""
        cfg = config or HeadlessMatchConfig()
        from bangbang.ai import cosmetics as bot_cosmetics
        from bangbang.ai import loadouts as bot_loadouts
        from bangbang.ai import policy as ai_policy
        from bangbang.engine.battle_runtime import BattleArena, SUPPORTED_TANKS
        from bangbang.services.bot_setup_service import AI_EXTERNALS, AI_TANKS, BOT_MAPS
        from bangbang.services import military_rank

        if cfg.map_id not in BOT_MAPS:
            raise ValueError(f"Unsupported headless PvP map_id: {cfg.map_id}")
        if not 1 <= cfg.team_size <= 5:
            raise ValueError(f"team_size must be in 1..5, got {cfg.team_size}")
        if cfg.step_ms <= 0:
            raise ValueError(f"step_ms must be positive, got {cfg.step_ms}")

        rl_c1 = cfg.team_size if cfg.rl_actors_camp1 is None else int(cfg.rl_actors_camp1)
        rl_c2 = cfg.team_size if cfg.rl_actors_camp2 is None else int(cfg.rl_actors_camp2)
        if not (0 <= rl_c1 <= cfg.team_size and 0 <= rl_c2 <= cfg.team_size):
            raise ValueError(
                f"RL actor counts ({rl_c1}, {rl_c2}) must be within 0..{cfg.team_size}"
            )
        if rl_c1 + rl_c2 < 1:
            raise ValueError("Headless match requires at least 1 RL actor (slot 1)")

        ai_policy.validate(cfg.bot_ai)
        ai_c1 = ai_policy.validate(cfg.bot_ai_camp1 or cfg.bot_ai)
        ai_c2 = ai_policy.validate(cfg.bot_ai_camp2 or cfg.bot_ai)

        setup_rng = random.Random(seed)
        arena_rng = random.Random(seed + 0x9E3779B9)
        pool = sorted(AI_TANKS.keys())

        from bangbang.gameplay.tanks.registry import REGISTRY
        from bangbang.persistence.roster_policy import is_retired_tank

        def pick_team_tanks(explicit: Sequence[int]) -> list[int]:
            chosen: list[int] = []
            for tid in explicit[: cfg.team_size]:
                tid_int = int(tid)
                if is_retired_tank(tid_int) or not REGISTRY.is_supported(tid_int):
                    raise ValueError(f"Unsupported or retired tank_id: {tid_int}")
                chosen.append(tid_int)
            if len(chosen) < cfg.team_size:
                remaining = [t for t in pool if t not in chosen]
                chosen.extend(setup_rng.sample(remaining, cfg.team_size - len(chosen)))
            return chosen

        camp1_tanks = pick_team_tanks(cfg.camp1_tanks)
        camp2_tanks = pick_team_tanks(cfg.camp2_tanks)

        mode = _MAP_MODES.get(cfg.map_id, 3)
        slot1_camp = 1 if rl_c1 > 0 else 2

        from bangbang.engine.ruleset import CombatRuleset, resolve_ruleset
        if cfg.ruleset is None:
            rs = resolve_ruleset(cfg.map_id, room_type=2, mode=mode)
        else:
            rs = CombatRuleset.from_dict(cfg.ruleset)
        ruleset_dict = rs.to_dict()

        ablations: dict[str, Any] = {}
        if cfg.disable_skills:
            ablations["disable_skills"] = True
        if cfg.disabled_slots:
            ablations["disabled_slots"] = [int(s) for s in cfg.disabled_slots]
        if cfg.disable_passives:
            ablations["disable_passives"] = True
        if cfg.disable_map_buffs:
            ablations["disable_map_buffs"] = True
        if cfg.custom_base_stats:
            ablations["custom_base_stats"] = {
                (k if isinstance(k, (int, str)) else str(k)): {
                    str(sk): str(sv) for sk, sv in spec.items()
                }
                for k, spec in cfg.custom_base_stats.items()
            }

        eff_tank_level = (
            int(rs.standard_tank_level)
            if rs.standard_tank_level is not None
            else int(cfg.tank_level)
        )
        eff_tank_strength = 0 if not rs.allow_tank_strength else int(cfg.tank_strength)

        room: dict[str, Any] = {
            "room_id": 1001,
            "map_id": cfg.map_id,
            "mode": mode,
            "room_type": 2,
            "camp": slot1_camp,
            "name": f"HeadlessMap{cfg.map_id}",
            "max_num": 10,
            "min_num": 2,
            "ob_num": 0,
            "state": 1,
            "tank_test": False,
            "quanvu_execute_hint": False,
            "bot_guild": bool(cfg.bot_guild),
            "bot_crystals": bool(cfg.bot_crystals),
            "bot_military": bool(cfg.bot_military),
            "bot_ai_camps": {"1": ai_c1, "2": ai_c2},
            "ruleset": ruleset_dict,
        }
        if cfg.bot_ai == ai_policy.ELITE:
            room["bot_ai"] = ai_policy.ELITE

        rl_builds_catalog = None
        rl_military_build = None
        if cfg.rl_guild or cfg.rl_crystals:
            rl_builds_catalog = bot_loadouts.catalog()[0]
        if cfg.rl_military and rs.allow_military_rank:
            rl_military_build = military_rank.maximum_build()

        def attach_rl_loadout(target_state: dict[str, Any], tank_id: int) -> None:
            if rl_builds_catalog is not None and tank_id in rl_builds_catalog:
                build = rl_builds_catalog[tank_id]
                if cfg.rl_guild:
                    if rs.allow_guild_passives:
                        target_state["guild_build"] = deepcopy(build["guild"])
                    elif "1" in build["guild"]:
                        target_state["guild_build"] = {"1": deepcopy(build["guild"]["1"])}
                if cfg.rl_crystals:
                    board = list(build["board"])
                    crystal_attrs = deepcopy(build["crystals"])
                    if rs.competitive_crystals:
                        from bangbang.services import crystal_service
                        converter = getattr(crystal_service, "competitive_build_from_legacy_board", None)
                        if callable(converter):
                            crystal_attrs = converter(board)
                    target_state["crystal_build"] = crystal_attrs
            if rl_military_build is not None:
                target_state["military_build"] = deepcopy(rl_military_build)

        # Assign deterministic object_ids 1..2*team_size.
        # Slot 1 is always an RL actor on slot1_camp.
        rl_entries: list[tuple[int, int, int]] = []   # (object_id, camp, tank_id)
        bot_entries: list[tuple[int, int, int]] = []  # (object_id, camp, tank_id)

        next_oid = 1
        if slot1_camp == 1:
            for idx, tid in enumerate(camp1_tanks):
                if idx < rl_c1:
                    rl_entries.append((next_oid, 1, tid))
                else:
                    bot_entries.append((next_oid, 1, tid))
                next_oid += 1
            for idx, tid in enumerate(camp2_tanks):
                if idx < rl_c2:
                    rl_entries.append((next_oid, 2, tid))
                else:
                    bot_entries.append((next_oid, 2, tid))
                next_oid += 1
        else:
            # rl_c1 == 0 and rl_c2 > 0: place slot 1 on camp 2.
            for idx, tid in enumerate(camp2_tanks):
                if idx < rl_c2:
                    rl_entries.append((next_oid, 2, tid))
                else:
                    bot_entries.append((next_oid, 2, tid))
                next_oid += 1
            for tid in camp1_tanks:
                bot_entries.append((next_oid, 1, tid))
                next_oid += 1

        slot1_oid, slot1_side, slot1_tank = rl_entries[0]
        assert slot1_oid == 1

        battle_dict: dict[str, Any] = {
            "scene_id": int(cfg.scene_id),
            "map_id": cfg.map_id,
            "mode": mode,
            "room_type": 2,
            "entered": True,
            "loaded": 100,
            "entered_at": int(cfg.start_time_ms),
            "ruleset": ruleset_dict,
        }
        if ablations:
            battle_dict["ablations"] = ablations

        state: dict[str, Any] = {
            "char_id": 100_001,
            "name": "RL_C{}_1".format(slot1_side),
            "tank_id": slot1_tank,
            "tank_level": eff_tank_level,
            "tank_strength": eff_tank_strength,
            "tank_ext": AI_EXTERNALS.get(slot1_tank, 0),
            "multiplayer_left": False,
            "room": room,
            "battle": battle_dict,
        }
        attach_rl_loadout(state, slot1_tank)

        mp_players: list[dict[str, Any]] = []
        for oid, side, tid in rl_entries[1:]:
            member_room = dict(room, camp=side)
            member_state: dict[str, Any] = {
                "char_id": 100_000 + oid,
                "name": f"RL_C{side}_{oid}",
                "tank_id": tid,
                "tank_level": eff_tank_level,
                "tank_strength": eff_tank_strength,
                "tank_ext": AI_EXTERNALS.get(tid, 0),
                "multiplayer_left": False,
                "room": member_room,
            }
            attach_rl_loadout(member_state, tid)
            mp_players.append(
                {
                    "object_id": oid,
                    "camp": side,
                    "state": member_state,
                }
            )
        state["multiplayer_players"] = mp_players

        bot_setup_flags = {
            "ranked": False,
            "map_id": cfg.map_id,
            "room_type": 2,
            "mode": mode,
            "ruleset": ruleset_dict,
            "bot_guild": bool(cfg.bot_guild),
            "bot_crystals": bool(cfg.bot_crystals),
            "bot_military": bool(cfg.bot_military),
        }
        bots: list[dict[str, Any]] = []
        for oid, side, tid in bot_entries:
            bot_side = "allies" if side == slot1_camp else "enemies"
            bot_dict: dict[str, Any] = {
                "object_id": oid,
                "acct_id": 88_888_886 + oid,
                "char_uuid": f"headless-bot-{oid}",
                "name": f"{AI_TANKS.get(tid, 'Bot')} {oid}",
                "tank_id": tid,
                "tank_level": eff_tank_level,
                "tank_ext": AI_EXTERNALS.get(tid, 0),
                "tank_strength": eff_tank_strength,
                "side": bot_side,
                "camp": side,
                "ready": 1,
                "in_room": True,
            }
            bot_cosmetics.roll(bot_dict, setup_rng)
            bot_loadouts.apply(bot_dict, bot_setup_flags, ruleset=rs)
            bots.append(bot_dict)
        state["bots"] = bots

        ai_policy.prepare_match(state)

        bot_attacks = bool(bots) if cfg.bot_attacks is None else bool(cfg.bot_attacks)

        self.clock = VirtualClock(cfg.start_time_ms)
        self.arena = BattleArena(
            state,
            clock=self.clock,
            rng=arena_rng,
            bot_attacks=bot_attacks,
        )
        self.state = state
        self.config = cfg
        self._tick = 0
        self._rl_actor_ids = tuple(sorted(oid for oid, _, _ in rl_entries))
        self._bot_actor_ids = tuple(sorted(oid for oid, _, _ in bot_entries))
        self._actor_camps = {
            **{oid: side for oid, side, _ in rl_entries},
            **{oid: side for oid, side, _ in bot_entries},
        }

        # Advance past intro_until + 1 tick for intro-locked maps so inputs are
        # immediately open on the very first step().
        if self.arena.pk and self.arena.pk.get("intro_until", 0) > self.clock.now:
            self.clock.set(int(self.arena.pk["intro_until"]) + cfg.step_ms)
            init_packets = self.arena.tick(self.clock.now)
        else:
            # Execute initial on_spawn events queued at start_time_ms.
            init_packets = self.arena.tick(self.clock.now)

        return self._make_step_result(init_packets, truncated=False)

    def step(
        self,
        commands_by_actor: Mapping[int, Sequence[tuple[int, bytes]]] | None = None,
        *,
        dt_ms: int | None = None,
    ) -> StepResult:
        """Advance virtual clock, tick arena ONCE, and dispatch sorted actor commands."""
        if self.arena is None or self.config is None:
            raise RuntimeError("SimulationWorld.reset() must be called before step()")

        pk = self.arena.pk
        if pk and pk.get("finished"):
            return self._make_step_result([], truncated=False)

        delta = self.config.step_ms if dt_ms is None else int(dt_ms)
        now = self.clock.advance(delta)
        self._tick += 1

        packets = self.arena.tick(now)

        if commands_by_actor and not (pk and pk.get("finished")):
            self.arena._shared_input_dispatch = True
            try:
                for actor_id in sorted(commands_by_actor):
                    for mid, payload in commands_by_actor[actor_id]:
                        packets.extend(self.arena.handle_for(actor_id, mid, payload))
            finally:
                self.arena._shared_input_dispatch = False

        finished = bool(pk and pk.get("finished"))
        truncated = (
            not finished
            and self.config.max_steps > 0
            and self._tick >= self.config.max_steps
        )
        return self._make_step_result(packets, truncated=truncated)

    def snapshot(self) -> dict[str, Any]:
        """Capture a complete deterministic checkpoint via battle_persistence.dump_arena."""
        if self.arena is None or self.state is None or self.config is None:
            raise RuntimeError("SimulationWorld has no active match to snapshot")
        from bangbang.persistence.battle_persistence import dump_arena

        return {
            "arena_json": dump_arena(self.arena, now=self.clock.now),
            "state": deepcopy(self.state),
            "time_ms": self.clock.now,
            "tick": self._tick,
            "rl_actor_ids": self._rl_actor_ids,
            "bot_actor_ids": self._bot_actor_ids,
            "actor_camps": dict(self._actor_camps),
            "config": self.config,
        }

    def restore_snapshot(self, snapshot: Mapping[str, Any]) -> None:
        """Restore match state, virtual clock, and BattleArena from a snapshot."""
        from bangbang.persistence.battle_persistence import restore_arena

        restored_state = deepcopy(snapshot["state"])
        self.clock = VirtualClock(int(snapshot["time_ms"]))
        self.arena = restore_arena(
            restored_state,
            snapshot["arena_json"],
            clock=self.clock,
        )
        self.state = restored_state
        self.config = snapshot["config"]
        self._tick = int(snapshot["tick"])
        self._rl_actor_ids = tuple(snapshot["rl_actor_ids"])
        self._bot_actor_ids = tuple(snapshot["bot_actor_ids"])
        self._actor_camps = dict(snapshot["actor_camps"])

    def _make_step_result(
        self,
        packets: list[tuple[int, bytes]],
        *,
        truncated: bool,
    ) -> StepResult:
        pk = self.arena.pk if self.arena is not None else None
        finished = bool(pk and pk.get("finished"))
        winner = int(pk.get("winner", 0)) if pk else 0
        scores = dict(pk.get("scores", {1: 0, 2: 0})) if pk else {1: 0, 2: 0}
        return StepResult(
            tick=self._tick,
            time_ms=self.clock.now,
            done=finished or truncated,
            winner=winner,
            scores=scores,
            packets=packets,
            truncated=truncated,
        )
