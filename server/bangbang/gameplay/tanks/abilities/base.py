"""Base Ability contract, cast preparation helper, and ComposableTankActions."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
import struct
from typing import Any

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.viewers import human
from bangbang.gameplay.tanks._melee_common import prepare_displacement
from bangbang.gameplay.tanks.abilities.resources import ResourcePool
from bangbang.network.combat_codecs import props, scene


class CastPreparation:
    """Reusable cast-preparation / windup and interruption manager."""

    @staticmethod
    def begin_windup(
        actor: Any,
        slot: int,
        skill_id: int,
        duration_ms: int,
        start: tuple[int, int],
        dest: tuple[int, int],
        target_id: int,
        event_kind: str,
        payload: dict[str, Any],
        now: int,
        *,
        break_cd_ms: int = 0,
        lock_movement: bool = True,
    ) -> list[tuple[int, bytes]]:
        _, packets = prepare_displacement(actor, now, interrupt=False) if lock_movement else (start, [])
        token = actor._new_id(3)
        actor.ready = {
            "token": token,
            "slot": slot,
            "skill": int(skill_id),
            "dest": tuple(dest),
            "target": int(target_id or 0),
            "generation": actor.generation,
            "break_cd_ms": int(break_cd_ms),
            "windup_until": now + int(duration_ms),
        }
        event_data = dict(payload)
        event_data.update(
            token=token,
            slot=slot,
            skill_id=int(skill_id),
            generation=actor.generation,
            start=tuple(start),
            dest=tuple(dest),
            target_id=int(target_id or 0),
        )
        actor._queue(now + int(duration_ms), event_kind, event_data)
        packets = list(packets)
        packets.extend(actor.sync_speed(now))
        packets.append(scene(skills=(actor._skill_event(int(skill_id), start, dest, target_id or 0, ready=1),)))
        return packets

    @staticmethod
    def matches_token(actor: Any, event_data: dict[str, Any]) -> bool:
        ready = getattr(actor, "ready", None)
        if not isinstance(ready, dict):
            return False
        if not actor.alive or actor.generation != event_data.get("generation"):
            return False
        return ready.get("token") == event_data.get("token")

    @staticmethod
    def clear_ready(actor: Any, now: int) -> list[tuple[int, bytes]]:
        actor.ready = None
        return actor.sync_speed(now)

    @staticmethod
    def cancel(actor: Any, now: int) -> list[tuple[int, bytes]]:
        ready = getattr(actor, "ready", None)
        if not isinstance(ready, dict):
            return []
        actor.ready = None
        skill_id = int(ready.get("skill") or actor.slot_skill_id(ready.get("slot", 0)))
        slot = int(ready.get("slot", 0))
        break_cd = int(ready.get("break_cd_ms", 0))
        packets: list[tuple[int, bytes]] = [(1583, struct.pack("<II", actor.id, skill_id))]
        if break_cd > 0 and slot in actor.cooldowns:
            actor.cooldowns[slot] = now + actor.skill_cooldown(break_cd, slot)
            packets.append(actor._cooldown(slot))
        packets.extend(actor.sync_speed(now))
        return packets


@dataclass(frozen=True)
class Ability:
    """Declarative reusable ability descriptor attached to a ComposableTankActions class."""

    skill_id: int
    slot: int
    cooldown_ms: int = 0
    cost: int = 0
    charge_pool: Any = None
    extra_skill_ids: tuple[int, ...] = ()
    params: dict[str, Any] = field(default_factory=dict)

    def clone(self, **overrides: Any) -> Ability:
        """Return a customized copy with overridden fields or ``params`` entries."""
        own_fields = {f.name for f in self.__dataclass_fields__.values()}
        field_updates: dict[str, Any] = {}
        param_updates: dict[str, Any] = dict(self.params)
        for k, v in overrides.items():
            if k == "params" and isinstance(v, dict):
                param_updates.update(v)
            elif k in own_fields:
                field_updates[k] = v
            else:
                param_updates[k] = v

        new_slot = int(field_updates.get("slot", self.slot))
        pool = field_updates.get("charge_pool", self.charge_pool)
        if "charge_pool" not in field_updates:
            if "max_charges" in param_updates or "recharge_ms" in param_updates:
                from bangbang.gameplay.tanks.abilities.charges import ChargePool
                max_c = int(param_updates.get("max_charges", 0))
                rec_ms = int(param_updates.get("recharge_ms", 0))
                gap_ms = int(param_updates.get("use_gap_ms", 0))
                pool = ChargePool(new_slot, max_c, rec_ms, gap_ms) if max_c > 1 and rec_ms > 0 else None
            elif pool is not None and new_slot != self.slot:
                from bangbang.gameplay.tanks.abilities.charges import ChargePool
                pool = ChargePool(new_slot, pool.maximum, pool.recharge_ms, pool.use_gap_ms)

        copy_obj = object.__new__(type(self))
        object.__setattr__(copy_obj, "skill_id", int(field_updates.get("skill_id", self.skill_id)))
        object.__setattr__(copy_obj, "slot", new_slot)
        object.__setattr__(copy_obj, "cooldown_ms", int(field_updates.get("cooldown_ms", self.cooldown_ms)))
        object.__setattr__(copy_obj, "cost", int(field_updates.get("cost", self.cost)))
        object.__setattr__(copy_obj, "charge_pool", pool)
        object.__setattr__(copy_obj, "extra_skill_ids", tuple(field_updates.get("extra_skill_ids", self.extra_skill_ids)))
        object.__setattr__(copy_obj, "params", param_updates)
        return copy_obj

    def initial_state(self) -> dict[str, Any]:
        if self.charge_pool is not None:
            return self.charge_pool.initial_state()
        return {}

    def state(self, actor: Any) -> dict[str, Any]:
        all_states = actor.__dict__.setdefault("ability_state", {})
        if self.slot not in all_states:
            all_states[self.slot] = self.initial_state()
        return all_states[self.slot]

    def effective_cooldown_ms(self, actor: Any) -> int:
        if self.slot == 0:
            return actor.fire_interval(actor.clock())
        return actor.skill_cooldown(self.cooldown_ms, self.slot) if self.cooldown_ms > 0 else 0

    def is_blocked(self, actor: Any, action: str, now: int) -> bool:
        return False

    def can_cast(
        self,
        actor: Any,
        start: tuple[int, int],
        dest: tuple[int, int],
        target_id: int,
        now: int,
    ) -> bool:
        if actor.blocked("attack", now) or actor.skill_sealed(self.slot, now):
            return False
        if self.cost and float(getattr(actor, "mp", 0)) < self.cost:
            return False
        if self.charge_pool is not None:
            return self.charge_pool.can_spend(actor, self.state(actor), now)
        return now >= actor.cooldowns.get(self.slot, 0)

    def spend_cast(self, actor: Any, now: int, *, gap_cooldown_ms: int | None = None) -> list[tuple[int, bytes]]:
        packets: list[tuple[int, bytes]] = []
        if self.cost and hasattr(actor, "_resource"):
            packets.extend(actor._resource(-self.cost))
        if self.charge_pool is not None:
            self.charge_pool.spend(actor, self.state(actor), now)
        elif gap_cooldown_ms is not None:
            actor.cooldowns[self.slot] = now + int(gap_cooldown_ms)
        elif self.slot == 0:
            actor.cooldowns[0] = now + actor.fire_interval(now)
        elif self.cooldown_ms > 0:
            actor.cooldowns[self.slot] = now + actor.skill_cooldown(self.cooldown_ms, self.slot)
        return packets

    def cast(
        self,
        actor: Any,
        start: tuple[int, int],
        dest: tuple[int, int],
        target_id: int,
        now: int,
    ) -> list[tuple[int, bytes]]:
        return []

    def on_event(self, actor: Any, now: int, kind: str, data: Any) -> list[tuple[int, bytes]] | None:
        return None

    def on_flight(self, actor: Any, flight: dict[str, Any], now: int) -> list[tuple[int, bytes]] | None:
        return None

    def on_bullet_hit(self, actor: Any, flight: dict[str, Any], target: Any, now: int) -> list[tuple[int, bytes]]:
        return []

    def on_update(self, actor: Any, now: int) -> list[tuple[int, bytes]]:
        if self.charge_pool is not None:
            st = self.state(actor)
            if self.charge_pool.sync(actor, st, now):
                return [self.cooldown_packet(actor, self.slot, changed=False)]
        return []

    def on_interrupt(self, actor: Any, now: int) -> list[tuple[int, bytes]]:
        return []

    def on_death(self, actor: Any) -> None:
        return None

    def cooldown_packet(self, actor: Any, slot: int, *, changed: bool = False) -> tuple[int, bytes]:
        if self.charge_pool is not None:
            return self.charge_pool.cooldown_packet(actor, self.skill_id, self.state(actor), actor.clock(), changed=changed)
        body = props(self.skill_id, slot, -1, actor.cooldowns.get(slot, 0), 0)
        return (1579, body) if changed and human(actor) else (1572, body + struct.pack("<I", actor.id))


class ComposableTankActions(TankActions):
    """TankActions subclass supporting declarative slot Abilities plus Python passives/overrides."""

    ABILITIES: dict[int, Ability] = {}
    RESOURCE_POOL: ResourcePool | None = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        abilities = dict(getattr(cls, "ABILITIES", {}) or {})
        if abilities:
            cls.SLOT_SKILLS = {int(slot): int(ab.skill_id) for slot, ab in abilities.items()}
        if cls.RESOURCE_POOL is not None:
            cls.HAS_MP_BAR = True
            cls.MAX_MP = int(cls.RESOURCE_POOL.maximum)
        super().__init_subclass__(**kwargs)

    def __init__(self, arena: Any, ident: Any, info: dict, camp: int, spawn: tuple[int, int]) -> None:
        super().__init__(arena, ident, info, camp, spawn)
        self.ability_state: dict[int, dict[str, Any]] = {
            slot: deepcopy(ab.initial_state()) for slot, ab in self.ABILITIES.items()
        }
        self.ready = None
        self.dash = None
        self.dash_id = 0
        self.next_tick_at = self.clock() + 1000
        if self.RESOURCE_POOL is not None:
            self.RESOURCE_POOL.init_actor(self, self.clock())

    @property
    def _ability_by_slot(self) -> dict[int, Ability]:
        if "_host" in self.__dict__:
            ab = self.ABILITIES.get(1)
            return {1: ab} if ab is not None else {}
        return self.ABILITIES

    def _resource(self, delta: float, *args: Any) -> list[tuple[int, bytes]]:
        if self.RESOURCE_POOL is not None:
            return self.RESOURCE_POOL.modify(self, delta)
        return []

    def _cooldown(self, slot: int, changed: bool = False) -> tuple[int, bytes]:
        ab = self._ability_by_slot.get(slot)
        if ab is not None:
            return ab.cooldown_packet(self, slot, changed=changed)
        return super()._cooldown(slot, changed=changed)

    def blocked(self, action: str, now: int) -> bool:
        if super().blocked(action, now):
            return True
        if self.ready is not None or self.dash is not None:
            return True
        return any(ab.is_blocked(self, action, now) for ab in self._ability_by_slot.values())

    def _speed(self, now: int) -> int:
        if self.ready is not None or self.dash is not None:
            return 0
        return super()._speed(now)

    def cast(
        self,
        slot: int,
        start: tuple[int, int],
        dest: tuple[int, int],
        target_id: int,
        now: int,
    ) -> list[tuple[int, bytes]]:
        ab = self._ability_by_slot.get(slot)
        if ab is None:
            return []
        return ab.cast(self, start, dest, target_id, now)

    def _event(self, now: int, kind: str, data: tuple[Any, ...]) -> list[tuple[int, bytes]]:
        if kind == "ability_windup" and data and isinstance(data[0], dict):
            payload = data[0]
            ab = self._ability_by_slot.get(payload.get("slot"))
            if ab is not None:
                res = ab.on_event(self, now, kind, payload)
                if res is not None:
                    return res
        for ab in self._ability_by_slot.values():
            res = ab.on_event(self, now, kind, data)
            if res is not None:
                return res
        return super()._event(now, kind, data)

    def _flight(self, flight: dict[str, Any], now: int) -> list[tuple[int, bytes]]:
        slot = flight.get("ability_slot")
        if slot is not None:
            ab = self._ability_by_slot.get(slot)
            if ab is not None:
                res = ab.on_flight(self, flight, now)
                if res is not None:
                    return res
        return super()._flight(flight, now)

    def on_bullet_hit(self, flight: dict[str, Any], target: Any, now: int) -> list[tuple[int, bytes]]:
        packets: list[tuple[int, bytes]] = []
        slot = flight.get("ability_slot")
        if slot is not None:
            ab = self._ability_by_slot.get(slot)
            if ab is not None:
                packets.extend(ab.on_bullet_hit(self, flight, target, now))
        return packets

    def update(self, now: int) -> list[tuple[int, bytes]]:
        packets: list[tuple[int, bytes]] = []
        if not getattr(self.arena, "disable_passives", False) and self.RESOURCE_POOL is not None:
            packets.extend(self.RESOURCE_POOL.tick(self, now))
        for ab in self._ability_by_slot.values():
            packets.extend(ab.on_update(self, now))
        packets.extend(super().update(now))
        return packets

    def interrupt(self, now: int) -> list[tuple[int, bytes]]:
        packets = CastPreparation.cancel(self, now)
        for ab in self._ability_by_slot.values():
            packets.extend(ab.on_interrupt(self, now))
        if self.dash is not None:
            self.dash = None
            self.dash_id = 0
        return packets

    def on_death(self) -> None:
        self.ready = None
        self.dash = None
        self.dash_id = 0
        for ab in self._ability_by_slot.values():
            ab.on_death(self)

    @classmethod
    def borrowed_e_overrides(cls, slot: int = 1) -> dict[str, Any]:
        """Explicit Kakashi BorrowedE isolation: allow the copied slot only, strip passives/basic overrides."""
        def _nothing(self, *args, **kwargs):
            return []

        def _no_mods(self, *args, **kwargs):
            return ()

        def _borrowed_update(self, now):
            ab = self._ability_by_slot.get(slot)
            packets = ab.on_update(self, now) if ab is not None else []
            return packets + self.sync_speed(now)

        def _borrowed_cast(self, pressed, start, dest, target_id, now):
            if pressed != slot:
                return []
            ab = self._ability_by_slot.get(slot)
            return ab.cast(self, start, dest, target_id, now) if ab is not None else []

        def _borrowed_hit(self, flight, target, now):
            if flight.get("ability_slot") != slot:
                return []
            ab = self._ability_by_slot.get(slot)
            return ab.on_bullet_hit(self, flight, target, now) if ab is not None else []

        return {
            "RESOURCE_POOL": None,
            "HAS_MP_BAR": False,
            "_has_custom_projectile_block": False,
            "_has_incoming_damage_hook": False,
            "_has_damage_dealt_hook": False,
            "on_spawn": _nothing,
            "update": _borrowed_update,
            "blocks_projectile": lambda self, flight, now: False,
            "on_damage_dealt": _nothing,
            "modify_incoming_damage": _no_mods,
            "cast": _borrowed_cast,
            "on_bullet_hit": _borrowed_hit,
        }
