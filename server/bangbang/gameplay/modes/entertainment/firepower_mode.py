"""Firepower Competition rules (BuffTemplate 10400234-10400237 & RuleDescription #2)."""
from __future__ import annotations

from bangbang.engine.combat_math import D

FIREPOWER_CDR_FACTOR = D("0.20")       # -80% cooldown (Buff 10400234)
FIREPOWER_MIN_CD_MS = 250
FIREPOWER_HP_MULT = D("1.50")          # +50% Max HP (Buff 10400235)
FIREPOWER_ATK_SPEED_MULT = D("1.50")   # +50% Attack Speed (Buff 10400236)
FIREPOWER_CC_MULT = D("0.50")          # -50% CC duration (Buff 10400237)
FIREPOWER_MIN_CC_MS = 100
FIREPOWER_MIN_RESPAWN_MS = 2000


def apply_spawn_stats(actor) -> None:
    """Apply +50% Max HP on tank spawn/respawn when Firepower mode is active."""
    if actor.info.get("npc_template"):
        return
    base_hp = D(actor.stats.get("iHp") or actor.max_hp or 1000)
    actor.max_hp = base_hp * FIREPOWER_HP_MULT
    actor.hp = actor.max_hp
    actor.info["hp"] = actor.info["max_hp"] = int(actor.max_hp)


def cooldown_override(duration: int, slot: int | None = None) -> int:
    """Apply -80% CDR (including Guild/Space slot 4), overriding standard 45% PvP cap."""
    if duration <= 0:
        return 0
    if slot == 0:
        return int(duration)
    return max(FIREPOWER_MIN_CD_MS, round(int(duration) * float(FIREPOWER_CDR_FACTOR)))


def fire_interval_override(base_fire: int) -> int:
    """Apply +50% attack speed (fire interval / 1.5), allowing Firepower speed."""
    if base_fire <= 0:
        return 1
    return max(120, round(int(base_fire) / float(FIREPOWER_ATK_SPEED_MULT)))


def cc_duration_override(duration: int) -> int:
    """Reduce incoming CC duration by 50%."""
    if duration <= 0:
        return duration
    return max(FIREPOWER_MIN_CC_MS, round(int(duration) * float(FIREPOWER_CC_MULT)))


def respawn_delay_override(delay_ms: int) -> int:
    """Significantly reduce respawn wait time (50% faster, min 2s)."""
    return max(FIREPOWER_MIN_RESPAWN_MS, int(delay_ms) // 2)
