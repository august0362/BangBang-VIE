"""Action implementation for dev-only fixture tank Aegis Vanguard (10000991, M11)."""
from __future__ import annotations

from bangbang.gameplay.tanks.abilities import (
    AreaTargetAbility,
    ComposableTankActions,
    DashBlinkAbility,
    ProjectileAttackAbility,
    ResourcePool,
)

# Shared reusable E ability imported & cloned with different parameters by Volt Striker.
AEGIS_PULSE_BURST = ProjectileAttackAbility(
    skill_id=951011,
    slot=1,
    cooldown_ms=6000,
    cost=15,
    school="physical",
    stat_key="iAttack",
    damage_ratio="1.20",
    pierce=True,
    max_charges=2,
    recharge_ms=6000,
    use_gap_ms=400,
    on_hit_buff_id=951020,
    on_hit_buff_duration_ms=2500,
)


class AegisVanguardActions(ComposableTankActions):
    """Frontline custom tank exercising charges, piercing, dash+shield, windup AoE, and passives."""

    RESOURCE_POOL = ResourcePool(maximum=100, initial=100, regen_per_sec=8.0)

    ABILITIES = {
        0: ProjectileAttackAbility(
            skill_id=951010,
            slot=0,
            school="physical",
            stat_key="iAttack",
            damage_ratio="1.0",
        ),
        1: AEGIS_PULSE_BURST,
        2: DashBlinkAbility(
            skill_id=951012,
            slot=2,
            cooldown_ms=8000,
            cost=20,
            mode="dash",
            distance=240,
            speed=920,
            school="physical",
            stat_key="iAttack",
            damage_ratio="0.80",
            shield_buff_id=951021,
            shield_hp_ratio="0.12",
            shield_duration_ms=3000,
        ),
        10: AreaTargetAbility(
            skill_id=951013,
            slot=10,
            cooldown_ms=16000,
            cost=30,
            shape="circle",
            radius=220,
            range_px=420,
            windup_ms=350,
            break_cd_ms=2500,
            school="physical",
            stat_key="iAttack",
            damage_ratio="1.75",
            on_hit_buff_id=951020,
            on_hit_buff_duration_ms=2500,
        ),
    }

    def modify_incoming_damage(self, source, raw, school, basic, now):
        # 15% Vanguard Bulwark DR while energy >= 50 (subject to 80% global mitigation cap; stripped on BorrowedE).
        if float(getattr(self, "mp", 0)) >= 50:
            return ("0.15",)
        return ()

    def on_damage_dealt(self, target, hit, now, *, school, basic, reflected):
        if reflected or getattr(self.arena, "disable_passives", False) or (hit.hp_loss + hit.shield_absorbed) <= 0:
            return []
        return self._resource(10)
