"""Match-level combat rulesets separating PvP Competitive from PvE Progression (M10A Phase 2).

The active ruleset is resolved ONCE before match start from game mode / map_id
and frozen into the arena (`arena.ruleset` and `arena.pk['ruleset']`). It is
never switched dynamically on disconnect, reconnect, or bot swap, and it never
mutates player ownership or progression records in SQLite.

Competitive tank level rationale:
`COMPETITIVE_TANK_LEVEL = 6` is chosen because every playable tank in
`TankUpTemplate_table.xml` has complete Lv1-Lv6 rows and Lv6 is the canonical
full-kit competitive baseline (including native enter-visual buff 15001) with
zero partial-upgrade skew. Both Lv1 and Lv6 reference rows remain intact in
SQLite, and `resolve_ruleset(..., competitive_tank_level=...)` keeps the level
configurable for balance calibration and testing.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Mapping

from bangbang.gameplay.modes.pve.pve_catalog import MAPS as PVE_MAPS

WORLD_BOSS_MAP_ID = 40002
COMPETITIVE_TANK_LEVEL = 6

_PVE_ROOM_TYPES = frozenset((4, 7))
_PVE_MODES = frozenset(("pve", "pve_progression", "world_boss", "campaign"))
_PVP_MODES = frozenset((
    "pvp",
    "pvp_competitive",
    "ranked",
    "pk",
    "occupy",
    "base",
    "escort",
    "death",
    "practice",
))


@dataclass(frozen=True)
class CombatRuleset:
    """Frozen match-wide progression & competitive-parity policy."""

    name: str
    competitive: bool
    standard_tank_level: int | None
    allow_tank_strength: bool
    allow_skin_bonuses: bool
    allow_military_rank: bool
    allow_guild_passives: bool
    allow_pve_boosters: bool
    competitive_crystals: bool
    competitive_supplementary: bool
    allow_battle_levels: bool

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict suitable for arena.pk and checkpoints."""
        return asdict(self)

    @classmethod
    def from_dict(cls, value: CombatRuleset | str | Mapping[str, Any]) -> CombatRuleset:
        """Reconstruct a frozen CombatRuleset from a preset name, dict, or instance."""
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            key = value.strip().lower()
            if key in RULESETS:
                return RULESETS[key]
            raise ValueError(f"Unknown combat ruleset: {value!r}")
        if isinstance(value, Mapping):
            base = RULESETS.get(str(value.get("name", "")).strip().lower(), PVP_COMPETITIVE)
            standard_lvl = value.get("standard_tank_level", base.standard_tank_level)
            return cls(
                name=str(value.get("name", base.name)),
                competitive=bool(value.get("competitive", base.competitive)),
                standard_tank_level=None if standard_lvl is None else int(standard_lvl),
                allow_tank_strength=bool(value.get("allow_tank_strength", base.allow_tank_strength)),
                allow_skin_bonuses=bool(value.get("allow_skin_bonuses", base.allow_skin_bonuses)),
                allow_military_rank=bool(value.get("allow_military_rank", base.allow_military_rank)),
                allow_guild_passives=bool(value.get("allow_guild_passives", base.allow_guild_passives)),
                allow_pve_boosters=bool(value.get("allow_pve_boosters", base.allow_pve_boosters)),
                competitive_crystals=bool(value.get("competitive_crystals", base.competitive_crystals)),
                competitive_supplementary=bool(
                    value.get("competitive_supplementary", base.competitive_supplementary)
                ),
                allow_battle_levels=bool(value.get("allow_battle_levels", base.allow_battle_levels)),
            )
        raise TypeError(f"Unsupported ruleset specification: {type(value).__name__}")


PVP_COMPETITIVE = CombatRuleset(
    name="pvp_competitive",
    competitive=True,
    standard_tank_level=COMPETITIVE_TANK_LEVEL,
    allow_tank_strength=False,
    allow_skin_bonuses=False,
    allow_military_rank=False,
    allow_guild_passives=False,
    allow_pve_boosters=False,
    competitive_crystals=True,
    competitive_supplementary=True,
    allow_battle_levels=True,
)

PVE_PROGRESSION = CombatRuleset(
    name="pve_progression",
    competitive=False,
    standard_tank_level=None,
    allow_tank_strength=True,
    allow_skin_bonuses=True,
    allow_military_rank=True,
    allow_guild_passives=True,
    allow_pve_boosters=True,
    competitive_crystals=False,
    competitive_supplementary=False,
    allow_battle_levels=True,
)

# Lowercase aliases matching specification preset names.
pvp_competitive = PVP_COMPETITIVE
pve_progression = PVE_PROGRESSION

RULESETS: dict[str, CombatRuleset] = {
    "pvp_competitive": PVP_COMPETITIVE,
    "pve_progression": PVE_PROGRESSION,
}


def resolve_ruleset(
    map_id: int | None = None,
    room_type: int | None = None,
    mode: Any = None,
    *,
    competitive_tank_level: int | None = None,
) -> CombatRuleset:
    """Resolve the match ruleset ONCE before match start.

    Rules:
    - Explicit PvE maps (`PVE_MAPS`, World Boss `40002`), PvE room types (4, 7),
      or explicit PvE modes resolve to `pve_progression`.
    - All PvP modes, map 101 bot practice, and headless competitive simulations
      resolve to `pvp_competitive`.
    """
    if isinstance(mode, CombatRuleset):
        rs = mode
    elif isinstance(mode, Mapping):
        rs = CombatRuleset.from_dict(mode)
    else:
        mode_key = str(mode).strip().lower() if isinstance(mode, str) else None
        is_pve = False
        if mode_key in _PVE_MODES:
            is_pve = True
        elif mode_key in _PVP_MODES:
            is_pve = False
        else:
            if map_id is not None:
                mid = int(map_id)
                if mid in PVE_MAPS or mid == WORLD_BOSS_MAP_ID:
                    is_pve = True
            if room_type is not None and int(room_type) in _PVE_ROOM_TYPES:
                is_pve = True
        rs = PVE_PROGRESSION if is_pve else PVP_COMPETITIVE

    if competitive_tank_level is not None and rs.competitive:
        lvl = int(competitive_tank_level)
        if not 1 <= lvl <= 6:
            raise ValueError(f"competitive_tank_level must be in 1..6, got {lvl}")
        rs = replace(rs, standard_tank_level=lvl)
    return rs


def get_arena_ruleset(arena_or_actor: Any) -> CombatRuleset:
    """Return the frozen CombatRuleset for an arena, actor, or room/state dict."""
    if arena_or_actor is None:
        return PVP_COMPETITIVE
    if isinstance(arena_or_actor, CombatRuleset):
        return arena_or_actor
    if isinstance(arena_or_actor, str):
        return CombatRuleset.from_dict(arena_or_actor)

    target = getattr(arena_or_actor, "arena", arena_or_actor)

    frozen = getattr(target, "ruleset", None)
    if isinstance(frozen, CombatRuleset):
        return frozen

    pk = getattr(target, "pk", None)
    if isinstance(pk, Mapping) and pk.get("ruleset") is not None:
        return CombatRuleset.from_dict(pk["ruleset"])

    if isinstance(target, Mapping):
        if "name" in target and "competitive" in target:
            return CombatRuleset.from_dict(target)
        if target.get("ruleset") is not None:
            return CombatRuleset.from_dict(target["ruleset"])
        battle = target.get("battle")
        if isinstance(battle, Mapping) and battle.get("ruleset") is not None:
            return CombatRuleset.from_dict(battle["ruleset"])
        room = target.get("room")
        if isinstance(room, Mapping):
            if room.get("ruleset") is not None:
                return CombatRuleset.from_dict(room["ruleset"])
            return resolve_ruleset(
                room.get("map_id"),
                room_type=room.get("room_type"),
                mode=room.get("mode"),
            )
        if "map_id" in target or "room_type" in target or "mode" in target:
            return resolve_ruleset(
                target.get("map_id"),
                room_type=target.get("room_type"),
                mode=target.get("mode"),
            )

    state = getattr(target, "state", None)
    if isinstance(state, Mapping):
        battle = state.get("battle")
        if isinstance(battle, Mapping) and battle.get("ruleset") is not None:
            return CombatRuleset.from_dict(battle["ruleset"])
        room = state.get("room") or {}
        geom = getattr(target, "geometry", None)
        map_id = getattr(geom, "id", room.get("map_id"))
        return resolve_ruleset(
            map_id,
            room_type=room.get("room_type"),
            mode=room.get("mode"),
        )

    geom = getattr(target, "geometry", None)
    if geom is not None and hasattr(geom, "id"):
        return resolve_ruleset(geom.id)

    return PVP_COMPETITIVE


def is_competitive_arena(arena_or_actor: Any) -> bool:
    """Return True iff the arena, actor, or match context uses competitive rules."""
    return get_arena_ruleset(arena_or_actor).competitive


def normalize_actor_info(
    info: Mapping[str, Any],
    ruleset: CombatRuleset,
    *,
    copy: bool = True,
) -> dict[str, Any]:
    """Return a match-frozen actor info dict normalized for `ruleset`.

    Never mutates SQLite or caller lobby dicts when `copy=True`. Cosmetic
    fields (`tank_ext`) and supplementary active slot `'1'` are always preserved.
    """
    out = dict(info) if copy else info  # type: ignore[assignment]
    if out.get("npc_template"):
        return out

    if out.get('room_bot'):
        out['tank_level'] = 1
    elif ruleset.standard_tank_level is not None:
        out["tank_level"] = int(ruleset.standard_tank_level)

    if not ruleset.allow_tank_strength:
        out["tank_strength"] = 0

    if not ruleset.allow_military_rank:
        out.pop("military", None)
        out.pop("military_star", None)

    if not ruleset.allow_guild_passives:
        guild = out.get("guild")
        if isinstance(guild, Mapping):
            active = guild.get("1")
            if active:
                out["guild"] = {"1": dict(active)}
            else:
                out.pop("guild", None)

    if not ruleset.allow_pve_boosters:
        out.pop("booster", None)

    return out
