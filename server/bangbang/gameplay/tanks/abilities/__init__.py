"""Reusable tank ability composition primitives built on TankActions (M11)."""
from __future__ import annotations

from bangbang.gameplay.tanks.abilities.base import (
    Ability,
    CastPreparation,
    ComposableTankActions,
)
from bangbang.gameplay.tanks.abilities.charges import ChargePool
from bangbang.gameplay.tanks.abilities.primitives import (
    AreaTargetAbility,
    BuffCCAbility,
    DashBlinkAbility,
    ProjectileAttackAbility,
    ShieldHealAbility,
)
from bangbang.gameplay.tanks.abilities.resources import ResourcePool

__all__ = (
    "Ability",
    "AreaTargetAbility",
    "BuffCCAbility",
    "CastPreparation",
    "ChargePool",
    "ComposableTankActions",
    "DashBlinkAbility",
    "ProjectileAttackAbility",
    "ResourcePool",
    "ShieldHealAbility",
)
