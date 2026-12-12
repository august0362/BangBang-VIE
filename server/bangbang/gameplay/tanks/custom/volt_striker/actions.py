"""Action implementation for dev-only fixture tank Volt Striker (10000992, M11).

Demonstrates cross-tank ability reuse without code duplication by importing
``AEGIS_PULSE_BURST`` from ``aegis_vanguard`` and cloning it with different parameters.
"""
from __future__ import annotations

from bangbang.gameplay.tanks.abilities import (
    ComposableTankActions,
    DashBlinkAbility,
    ProjectileAttackAbility,
    ResourcePool,
    ShieldHealAbility,
)
from bangbang.gameplay.tanks.custom.aegis_vanguard.actions import AEGIS_PULSE_BURST


class VoltStrikerActions(ComposableTankActions):
    """Artillery energy tank reusing Aegis Vanguard's E ability via ``.clone(...)``."""

    RESOURCE_POOL = ResourcePool(maximum=100, initial=100, regen_per_sec=10.0)

    ABILITIES = {
        0: ProjectileAttackAbility(
            skill_id=951060,
            slot=0,
            school="energy",
            stat_key="iEgAtk",
            damage_ratio="0.95",
            speed_multiplier=1.15,
        ),
        1: AEGIS_PULSE_BURST.clone(
            skill_id=951061,
            cooldown_ms=5000,
            cost=12,
            school="energy",
            stat_key="iEgAtk",
            damage_ratio="0.72",
            count=3,
            spread_deg=14.0,
            pierce=False,
            max_charges=3,
            recharge_ms=5000,
            use_gap_ms=350,
            on_hit_buff_id=951070,
            on_hit_buff_duration_ms=2500,
        ),
        2: DashBlinkAbility(
            skill_id=951062,
            slot=2,
            cooldown_ms=9000,
            cost=15,
            mode="blink",
            distance=260,
            through_walls=False,
        ),
        10: ShieldHealAbility(
            skill_id=951063,
            slot=10,
            cooldown_ms=14000,
            cost=25,
            heal_max_hp_ratio="0.10",
            shield_buff_id=951071,
            shield_max_hp_ratio="0.15",
            shield_duration_ms=4000,
            cleanse=True,
        ),
    }
