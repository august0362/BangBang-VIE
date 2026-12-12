"""Charge-pool helper backed by combat_math.Charges and checkpoint-safe dict state."""
from __future__ import annotations

import struct
from typing import Any

from bangbang.engine.combat_math import Charges
from bangbang.engine.viewers import human
from bangbang.network.combat_codecs import props


class ChargePool:
    """Reusable charge counter respecting 45% CDR cap and checkpoint timestamp rebasing.

    Mutable state lives in a plain dictionary under ``actor.ability_state[slot]``
    using keys ``available``, ``next_charge_at``, and ``gap_until`` (all in
    ``battle_persistence.TIMES``).
    """

    def __init__(self, slot: int, maximum: int, recharge_ms: int, use_gap_ms: int = 0) -> None:
        if maximum < 1 or recharge_ms <= 0 or use_gap_ms < 0:
            raise ValueError("Invalid ChargePool configuration")
        self.slot = int(slot)
        self.maximum = int(maximum)
        self.recharge_ms = int(recharge_ms)
        self.use_gap_ms = int(use_gap_ms)

    def initial_state(self) -> dict[str, int]:
        return {
            "available": self.maximum,
            "next_charge_at": 0,
            "gap_until": 0,
        }

    def _effective_recharge_ms(self, actor: Any) -> int:
        return max(1, int(actor.skill_cooldown(self.recharge_ms, self.slot)))

    def _to_charges(self, state: dict[str, Any], now: int, recharge_ms: int) -> Charges:
        available = max(0, min(self.maximum, int(state.get("available", self.maximum))))
        next_charge_at = int(state.get("next_charge_at", 0))
        gap_until = int(state.get("gap_until", 0))
        gap_rem = max(0, gap_until - now)
        if available == self.maximum:
            return Charges(
                maximum=self.maximum,
                available=self.maximum,
                recharge_ms=recharge_ms,
                remaining_ms=None,
                gap_remaining_ms=gap_rem,
            )
        rem_ms = max(1, next_charge_at - now) if next_charge_at > now else 1
        return Charges(
            maximum=self.maximum,
            available=available,
            recharge_ms=recharge_ms,
            remaining_ms=rem_ms,
            gap_remaining_ms=gap_rem,
        )

    def sync(self, actor: Any, state: dict[str, Any], now: int) -> bool:
        """Advance elapsed charge recovery and return True if count changed."""
        before = int(state.get("available", self.maximum))
        available = max(0, min(self.maximum, before))
        if available >= self.maximum:
            state["available"] = self.maximum
            state["next_charge_at"] = 0
            return False

        recharge_ms = self._effective_recharge_ms(actor)
        next_at = int(state.get("next_charge_at", 0))
        if next_at <= 0:
            next_at = now + recharge_ms
        while available < self.maximum and now >= next_at:
            available += 1
            if available < self.maximum:
                next_at += recharge_ms
            else:
                next_at = 0
        state["available"] = available
        state["next_charge_at"] = next_at if available < self.maximum else 0
        if int(state.get("gap_until", 0)) <= now:
            state["gap_until"] = 0
        return available != before

    def can_spend(self, actor: Any, state: dict[str, Any], now: int) -> bool:
        self.sync(actor, state, now)
        return int(state.get("available", 0)) > 0 and int(state.get("gap_until", 0)) <= now

    def spend(self, actor: Any, state: dict[str, Any], now: int) -> Charges:
        self.sync(actor, state, now)
        recharge_ms = self._effective_recharge_ms(actor)
        current = self._to_charges(state, now, recharge_ms)
        gap_ms = int(actor.skill_cooldown(self.use_gap_ms, self.slot)) if self.use_gap_ms else 0
        updated = current.spend(gap_ms)
        state["available"] = updated.available
        state["gap_until"] = now + gap_ms if gap_ms > 0 else 0
        if updated.available == self.maximum:
            state["next_charge_at"] = 0
        elif int(state.get("next_charge_at", 0)) <= now:
            state["next_charge_at"] = now + recharge_ms
        actor.cooldowns[self.slot] = max(int(state["gap_until"]), int(state["next_charge_at"]) if updated.available == 0 else 0)
        return updated

    def reset(self, actor: Any, state: dict[str, Any], *, clear_gap: bool = True) -> None:
        recharge_ms = self._effective_recharge_ms(actor)
        pool = self._to_charges(state, actor.clock(), recharge_ms).reset(clear_gap=clear_gap)
        state["available"] = pool.available
        state["next_charge_at"] = 0
        if clear_gap:
            state["gap_until"] = 0
        actor.cooldowns[self.slot] = int(state.get("gap_until", 0))

    def cooldown_packet(
        self,
        actor: Any,
        skill_id: int,
        state: dict[str, Any],
        now: int,
        *,
        changed: bool = False,
    ) -> tuple[int, bytes]:
        self.sync(actor, state, now)
        available = int(state.get("available", self.maximum))
        next_charge = int(state.get("next_charge_at", 0))
        gap_until = int(state.get("gap_until", 0))
        end = max(gap_until, next_charge if available == 0 else 0)
        body = props(skill_id, self.slot, available, end, next_charge)
        return (1579, body) if changed and human(actor) else (1572, body + struct.pack("<I", actor.id))
