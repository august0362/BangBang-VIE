"""Reusable resource/energy bar helper for custom and composable tanks."""
from __future__ import annotations

import math
import struct
from typing import Any

from bangbang.network.combat_codecs import scene


class ResourcePool:
    """Manages integer/float MP-style resources, passive regen ticks, and Noel-box guard."""

    def __init__(
        self,
        maximum: int = 100,
        *,
        initial: int | None = None,
        regen_per_sec: float = 0.0,
        allow_noel_box_guard: bool = True,
    ) -> None:
        if maximum <= 0:
            raise ValueError("ResourcePool maximum must be positive")
        self.maximum = int(maximum)
        self.initial = int(maximum if initial is None else initial)
        self.regen_per_sec = float(regen_per_sec)
        self.allow_noel_box_guard = bool(allow_noel_box_guard)

    def init_actor(self, actor: Any, now: int | None = None) -> None:
        actor.mp = self.initial
        actor.next_tick_at = (actor.clock() if now is None else now) + 1000

    def modify(self, actor: Any, delta: float, *, force: bool = False) -> list[tuple[int, bytes]]:
        if not force and self.allow_noel_box_guard and delta < 0 and getattr(actor, "noel_box", False):
            return []
        current = float(getattr(actor, "mp", 0))
        new_val = max(0.0, min(float(self.maximum), current + float(delta)))
        actor.mp = int(new_val) if new_val.is_integer() else new_val
        if actor.mp == current:
            return []
        return [scene(mp=(struct.pack("<Ii", actor.id, math.ceil(actor.mp)),))]

    def can_afford(self, actor: Any, cost: float) -> bool:
        return float(getattr(actor, "mp", 0)) >= float(cost)

    def tick(self, actor: Any, now: int) -> list[tuple[int, bytes]]:
        if self.regen_per_sec <= 0 or not actor.alive:
            return []
        next_at = int(getattr(actor, "next_tick_at", 0) or 0)
        if next_at <= 0:
            actor.next_tick_at = now + 1000
            return []
        if now < next_at:
            return []
        ticks = 1 + (now - next_at) // 1000
        actor.next_tick_at = next_at + ticks * 1000
        return self.modify(actor, self.regen_per_sec * ticks)
