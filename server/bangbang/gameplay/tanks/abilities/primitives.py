"""Concrete reusable ability primitives built over TankActions, _melee_common, and combat_math."""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Any

from bangbang.engine.collision import point_at
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks._melee_common import (
    aimed,
    enemies,
    in_cone,
    in_strip,
    piercing_step,
    prepare_displacement,
)
from bangbang.gameplay.tanks.abilities.base import Ability, CastPreparation
from bangbang.gameplay.tanks.abilities.charges import ChargePool
from bangbang.network.combat_codecs import scene


def _scaled_raw(actor: Any, stat_key: str, damage_ratio: str | float, flat_damage: str | float, now: int) -> D:
    base = actor.combat_stat(stat_key, now) if stat_key else D(0)
    return base * D(str(damage_ratio)) + D(str(flat_damage))


@dataclass(frozen=True)
class ProjectileAttackAbility(Ability):
    """Single-shot, multi-pellet fan, or piercing projectile ability with optional charges & windup."""

    def __init__(
        self,
        *,
        skill_id: int,
        slot: int,
        cooldown_ms: int = 0,
        cost: int = 0,
        school: str = "physical",
        stat_key: str = "iAttack",
        damage_ratio: str | float = "1.0",
        flat_damage: str | float = "0",
        count: int = 1,
        spread_deg: float = 12.0,
        pierce: bool = False,
        through_walls: bool = False,
        speed_multiplier: float = 1.0,
        range_multiplier: float = 1.0,
        lifesteal: str | float = "0",
        on_hit_buff_id: int = 0,
        on_hit_buff_duration_ms: int = -1,
        max_charges: int = 0,
        recharge_ms: int = 0,
        use_gap_ms: int = 0,
        windup_ms: int = 0,
        break_cd_ms: int = 0,
        extra_skill_ids: tuple[int, ...] = (),
        params: dict[str, Any] | None = None,
    ) -> None:
        pool = (
            ChargePool(slot, max_charges, recharge_ms, use_gap_ms)
            if max_charges > 1 and recharge_ms > 0
            else None
        )
        merged_params = {
            "school": school,
            "stat_key": stat_key,
            "damage_ratio": str(damage_ratio),
            "flat_damage": str(flat_damage),
            "count": int(count),
            "spread_deg": float(spread_deg),
            "pierce": bool(pierce),
            "through_walls": bool(through_walls),
            "speed_multiplier": float(speed_multiplier),
            "range_multiplier": float(range_multiplier),
            "lifesteal": str(lifesteal),
            "on_hit_buff_id": int(on_hit_buff_id),
            "on_hit_buff_duration_ms": int(on_hit_buff_duration_ms),
            "max_charges": int(max_charges),
            "recharge_ms": int(recharge_ms),
            "use_gap_ms": int(use_gap_ms),
            "windup_ms": int(windup_ms),
            "break_cd_ms": int(break_cd_ms),
        }
        if params:
            merged_params.update(params)
        super().__init__(
            skill_id=skill_id,
            slot=slot,
            cooldown_ms=cooldown_ms,
            cost=cost,
            charge_pool=pool,
            extra_skill_ids=extra_skill_ids,
            params=merged_params,
        )

    def cast(self, actor: Any, start: tuple[int, int], dest: tuple[int, int], target_id: int, now: int) -> list[tuple[int, bytes]]:
        if not self.can_cast(actor, start, dest, target_id, now):
            return []
        if start == dest and target_id:
            target = actor.arena.actors.get(target_id)
            if target is not None and target.alive:
                dest = target.position_at(now)
        if start == dest:
            return []
        windup_ms = int(self.params.get("windup_ms", 0))
        if windup_ms > 0:
            packets = self.spend_cast(actor, now)
            packets.extend(
                CastPreparation.begin_windup(
                    actor,
                    self.slot,
                    self.skill_id,
                    windup_ms,
                    start,
                    dest,
                    target_id,
                    "ability_windup",
                    {"kind": "projectile"},
                    now,
                    break_cd_ms=int(self.params.get("break_cd_ms", 0)),
                )
            )
            return packets + [self.cooldown_packet(actor, self.slot, changed=(self.slot != 0))]
        packets = self.spend_cast(actor, now)
        packets.extend(self._fire(actor, start, dest, now))
        return packets + [self.cooldown_packet(actor, self.slot)]

    def on_event(self, actor: Any, now: int, kind: str, data: Any) -> list[tuple[int, bytes]] | None:
        if kind != "ability_windup" or not isinstance(data, dict) or data.get("slot") != self.slot:
            return None
        if not CastPreparation.matches_token(actor, data):
            return []
        packets = CastPreparation.clear_ready(actor, now)
        packets.extend(self._fire(actor, data["start"], data["dest"], now))
        return packets + [self.cooldown_packet(actor, self.slot)]

    def _fire(self, actor: Any, start: tuple[int, int], dest: tuple[int, int], now: int) -> list[tuple[int, bytes]]:
        p = self.params
        raw = _scaled_raw(actor, p["stat_key"], p["damage_ratio"], p["flat_damage"], now)
        basic = self.slot == 0
        count = max(1, int(p.get("count", 1)))
        spread = float(p.get("spread_deg", 12.0))
        angle = math.atan2(dest[1] - start[1], dest[0] - start[0])
        shared_hits: set | None = set() if count > 1 else None
        packets: list[tuple[int, bytes]] = []
        if not basic:
            packets.append(scene(skills=(actor._skill_event(self.skill_id, start, dest, 0),)))
        for idx in range(count):
            offset = (idx - (count - 1) / 2) * spread if count > 1 else 0.0
            aim = dest if offset == 0 else (
                round(start[0] + 600 * math.cos(angle + math.radians(offset))),
                round(start[1] + 600 * math.sin(angle + math.radians(offset))),
            )
            shot_pkts = actor.shoot(
                self.skill_id,
                start,
                aim,
                now,
                raw,
                school=p["school"],
                basic=basic,
                speed_multiplier=float(p.get("speed_multiplier", 1.0)),
                range_multiplier=str(p.get("range_multiplier", "1")),
                through_walls=bool(p.get("through_walls", False)),
                shared_hits=shared_hits,
                lifesteal=D(str(p.get("lifesteal", "0"))),
            )
            packets.extend(shot_pkts)
        # Tag recently queued flights with this ability slot so on_bullet_hit / pierce runs cleanly.
        for _, _, cb, ev_args in reversed(actor.arena.pending):
            if cb.__self__ is actor and ev_args and ev_args[0] == "flight":
                flight = ev_args[1][0]
                if flight.get("template") == self.skill_id and flight.get("begin") == now and "ability_slot" not in flight:
                    flight["ability_slot"] = self.slot
                    if p.get("pierce"):
                        flight["pierce"] = True
        return packets

    def on_flight(self, actor: Any, flight: dict[str, Any], now: int) -> list[tuple[int, bytes]] | None:
        if not flight.get("pierce") or flight.get("kind") != "bullet":
            return None

        def _hit(cur_flight: dict[str, Any], target: Any, hit_now: int) -> list[tuple[int, bytes]]:
            is_extra = bool(cur_flight.get("proc_extra") or cur_flight.get("no_proc"))
            pkts = actor.damage(
                cur_flight["raw"],
                hit_now,
                target=target,
                school=cur_flight["school"],
                basic=cur_flight["basic"],
                lifesteal=0 if is_extra else (cur_flight.get("lifesteal", 0) if cur_flight.get("source_generation") == actor.generation else 0),
                attacker_ap=cur_flight.get("attacker_ap"),
                source_generation=cur_flight.get("source_generation"),
                no_proc=is_extra,
            )[0]
            if not is_extra and not getattr(actor.arena, "disable_passives", False):
                pkts.extend(self.on_bullet_hit(actor, cur_flight, target, hit_now))
            return pkts

        return piercing_step(actor, flight, now, _hit, pierce=True)

    def on_bullet_hit(self, actor: Any, flight: dict[str, Any], target: Any, now: int) -> list[tuple[int, bytes]]:
        buff_id = int(self.params.get("on_hit_buff_id", 0))
        if not buff_id or not target.alive:
            return []
        dur = int(self.params.get("on_hit_buff_duration_ms", -1))
        return actor._buff(buff_id, now, target.id, duration=dur)


@dataclass(frozen=True)
class DashBlinkAbility(Ability):
    """Dash or instant blink ability with optional collision damage and defensive shield."""

    def __init__(
        self,
        *,
        skill_id: int,
        slot: int,
        cooldown_ms: int = 8000,
        cost: int = 0,
        mode: str = "dash",  # 'dash' | 'blink'
        distance: int = 240,
        speed: int = 900,
        through_walls: bool = False,
        school: str = "physical",
        stat_key: str = "iAttack",
        damage_ratio: str | float = "0",
        flat_damage: str | float = "0",
        hit_radius: int = 72,
        shield_buff_id: int = 0,
        shield_hp_ratio: str | float = "0",
        shield_flat: str | float = "0",
        shield_duration_ms: int = 3000,
        on_hit_buff_id: int = 0,
        on_hit_buff_duration_ms: int = -1,
        params: dict[str, Any] | None = None,
    ) -> None:
        merged_params = {
            "mode": str(mode),
            "distance": int(distance),
            "speed": int(speed),
            "through_walls": bool(through_walls),
            "school": str(school),
            "stat_key": str(stat_key),
            "damage_ratio": str(damage_ratio),
            "flat_damage": str(flat_damage),
            "hit_radius": int(hit_radius),
            "shield_buff_id": int(shield_buff_id),
            "shield_hp_ratio": str(shield_hp_ratio),
            "shield_flat": str(shield_flat),
            "shield_duration_ms": int(shield_duration_ms),
            "on_hit_buff_id": int(on_hit_buff_id),
            "on_hit_buff_duration_ms": int(on_hit_buff_duration_ms),
        }
        if params:
            merged_params.update(params)
        super().__init__(skill_id=skill_id, slot=slot, cooldown_ms=cooldown_ms, cost=cost, params=merged_params)

    def cast(self, actor: Any, start: tuple[int, int], dest: tuple[int, int], target_id: int, now: int) -> list[tuple[int, bytes]]:
        if not self.can_cast(actor, start, dest, target_id, now) or actor.blocked("move", now):
            return []
        p = self.params
        origin, packets = prepare_displacement(actor, now, interrupt=True)
        packets = list(packets) + self.spend_cast(actor, now)
        end = aimed(origin, dest, int(p["distance"]), fixed=False)
        mode = p.get("mode", "dash")

        if mode == "blink":
            if bool(p.get("through_walls", False)):
                final_pos = (
                    origin
                    if actor.effect_blocked()
                    else (
                        actor.arena.free_position(actor.arena.geometry.clamp_tank_position(end), now)
                        or actor.blink_destination(origin, end)
                    )
                )
            else:
                final_pos = actor.blink_destination(origin, end)
            actor.position, actor.motion = final_pos, None
            packets.append(scene(skills=(actor._skill_event(self.skill_id, origin, final_pos, 0),)))
            packets.append(scene(moves=(actor._move_event(final_pos, 0, 5),)))
            packets.extend(self._impact_and_shield(actor, origin, final_pos, now))
            return packets + [self.cooldown_packet(actor, self.slot)]

        # Dash segment
        end = actor.move_destination(origin, end) if not p.get("through_walls") else actor.arena.geometry.clamp_tank_position(end)
        dash_speed = max(1, int(p.get("speed", 900)))
        duration = actor._set_motion(origin, end, dash_speed, now, kind=1)
        final_pos = actor.position_at(now + duration)
        actor.dash_id = actor._new_id(3)
        actor.dash = {"id": actor.dash_id, "slot": self.slot, "end": now + duration}
        actor._queue(
            now + duration,
            "ability_dash_end",
            {"token": actor.dash_id, "slot": self.slot, "generation": actor.generation, "origin": origin, "end": final_pos},
        )
        packets.append(scene(skills=(actor._skill_event(self.skill_id, origin, final_pos, 0),)))
        packets.append(scene(moves=(actor._move_event(final_pos, dash_speed, 1),)))
        packets.extend(self._impact_and_shield(actor, origin, final_pos, now))
        return packets + [self.cooldown_packet(actor, self.slot)]

    def _impact_and_shield(
        self,
        actor: Any,
        origin: tuple[int, int],
        final_pos: tuple[int, int],
        now: int,
    ) -> list[tuple[int, bytes]]:
        p = self.params
        packets: list[tuple[int, bytes]] = []
        ratio = D(str(p.get("shield_hp_ratio", "0")))
        flat = D(str(p.get("shield_flat", "0")))
        sbuff = int(p.get("shield_buff_id", 0))
        if (ratio > 0 or flat > 0) and sbuff:
            dur = int(p.get("shield_duration_ms", 3000))
            amount = actor.max_hp * ratio + flat
            packets.extend(actor.add_shield(sbuff, amount, now, caster=actor, duration=dur))
        dmg_ratio = D(str(p.get("damage_ratio", "0")))
        dmg_flat = D(str(p.get("flat_damage", "0")))
        if dmg_ratio > 0 or dmg_flat > 0:
            raw = _scaled_raw(actor, p["stat_key"], dmg_ratio, dmg_flat, now)
            width = int(p.get("hit_radius", 72)) * 2
            length = max(1.0, math.dist(origin, final_pos)) + int(p.get("hit_radius", 72))
            for foe in enemies(actor, area=True):
                if in_strip(foe.position_at(now), origin, final_pos if final_pos != origin else (origin[0] + 1, origin[1]), length, width):
                    packets.extend(actor.damage(raw, now, target=foe, school=p["school"])[0])
                    if foe.alive and p.get("on_hit_buff_id"):
                        packets.extend(actor._buff(int(p["on_hit_buff_id"]), now, foe.id, duration=int(p.get("on_hit_buff_duration_ms", -1))))
        return packets

    def on_event(self, actor: Any, now: int, kind: str, data: Any) -> list[tuple[int, bytes]] | None:
        if kind != "ability_dash_end" or not data or not isinstance(data[0], dict):
            return None
        payload = data[0]
        if payload.get("slot") != self.slot:
            return None
        if actor.dash and actor.dash.get("id") == payload.get("token"):
            actor.dash = None
            actor.dash_id = 0
        return actor.sync_speed(now)


@dataclass(frozen=True)
class AreaTargetAbility(Ability):
    """Circle, cone, or strip AoE ability with optional cast windup and interruption cooldown."""

    def __init__(
        self,
        *,
        skill_id: int,
        slot: int,
        cooldown_ms: int = 10000,
        cost: int = 0,
        shape: str = "circle",  # 'circle' | 'cone' | 'strip'
        radius: int = 180,
        length: int = 260,
        width: int = 120,
        angle_deg: float = 90.0,
        range_px: int = 0,
        windup_ms: int = 0,
        break_cd_ms: int = 3000,
        school: str = "energy",
        stat_key: str = "iEgAtk",
        damage_ratio: str | float = "1.2",
        flat_damage: str | float = "0",
        on_hit_buff_id: int = 0,
        on_hit_buff_duration_ms: int = -1,
        friendly_heal_ratio: str | float = "0",
        friendly_shield_buff_id: int = 0,
        friendly_shield_ratio: str | float = "0",
        friendly_shield_duration_ms: int = 3000,
        params: dict[str, Any] | None = None,
    ) -> None:
        merged_params = {
            "shape": str(shape),
            "radius": int(radius),
            "length": int(length),
            "width": int(width),
            "angle_deg": float(angle_deg),
            "range_px": int(range_px),
            "windup_ms": int(windup_ms),
            "break_cd_ms": int(break_cd_ms),
            "school": str(school),
            "stat_key": str(stat_key),
            "damage_ratio": str(damage_ratio),
            "flat_damage": str(flat_damage),
            "on_hit_buff_id": int(on_hit_buff_id),
            "on_hit_buff_duration_ms": int(on_hit_buff_duration_ms),
            "friendly_heal_ratio": str(friendly_heal_ratio),
            "friendly_shield_buff_id": int(friendly_shield_buff_id),
            "friendly_shield_ratio": str(friendly_shield_ratio),
            "friendly_shield_duration_ms": int(friendly_shield_duration_ms),
        }
        if params:
            merged_params.update(params)
        super().__init__(skill_id=skill_id, slot=slot, cooldown_ms=cooldown_ms, cost=cost, params=merged_params)

    def cast(self, actor: Any, start: tuple[int, int], dest: tuple[int, int], target_id: int, now: int) -> list[tuple[int, bytes]]:
        if not self.can_cast(actor, start, dest, target_id, now):
            return []
        p = self.params
        range_px = int(p.get("range_px", 0))
        center = aimed(start, dest, range_px, fixed=False) if range_px > 0 else start
        windup = int(p.get("windup_ms", 0))
        if windup > 0:
            packets = self.spend_cast(actor, now)
            packets.extend(
                CastPreparation.begin_windup(
                    actor,
                    self.slot,
                    self.skill_id,
                    windup,
                    start,
                    center,
                    target_id,
                    "ability_windup",
                    {"kind": "area", "center": center},
                    now,
                    break_cd_ms=int(p.get("break_cd_ms", 3000)),
                )
            )
            return packets + [self.cooldown_packet(actor, self.slot, changed=True)]
        packets = self.spend_cast(actor, now)
        packets.append(scene(skills=(actor._skill_event(self.skill_id, start, center, target_id or 0),)))
        packets.extend(self._apply_area(actor, start, dest, center, now))
        return packets + [self.cooldown_packet(actor, self.slot)]

    def on_event(self, actor: Any, now: int, kind: str, data: Any) -> list[tuple[int, bytes]] | None:
        if kind != "ability_windup" or not isinstance(data, dict) or data.get("slot") != self.slot:
            return None
        if not CastPreparation.matches_token(actor, data):
            return []
        packets = CastPreparation.clear_ready(actor, now)
        center = data.get("center", data["dest"])
        packets.append(scene(skills=(actor._skill_event(self.skill_id, data["start"], center, data.get("target_id", 0)),)))
        packets.extend(self._apply_area(actor, data["start"], data["dest"], center, now))
        return packets + [self.cooldown_packet(actor, self.slot)]

    def _in_shape(self, pos: tuple[int, int], origin: tuple[int, int], dest: tuple[int, int], center: tuple[int, int]) -> bool:
        p = self.params
        shape = p.get("shape", "circle")
        if shape == "cone":
            aim = dest if dest != origin else (origin[0] + 1, origin[1])
            return in_cone(pos, origin, aim, int(p["radius"]), float(p["angle_deg"]))
        if shape == "strip":
            aim = dest if dest != origin else (origin[0] + 1, origin[1])
            return in_strip(pos, origin, aim, int(p["length"]), int(p["width"]))
        return math.dist(center, pos) <= int(p["radius"])

    def _apply_area(
        self,
        actor: Any,
        origin: tuple[int, int],
        dest: tuple[int, int],
        center: tuple[int, int],
        now: int,
    ) -> list[tuple[int, bytes]]:
        p = self.params
        packets: list[tuple[int, bytes]] = []
        raw = _scaled_raw(actor, p["stat_key"], p["damage_ratio"], p["flat_damage"], now)
        if raw > 0:
            for foe in enemies(actor, area=True):
                if self._in_shape(foe.position_at(now), origin, dest, center):
                    packets.extend(actor.damage(raw, now, target=foe, school=p["school"])[0])
                    if foe.alive and p.get("on_hit_buff_id"):
                        packets.extend(actor._buff(int(p["on_hit_buff_id"]), now, foe.id, duration=int(p.get("on_hit_buff_duration_ms", -1))))
        heal_ratio = D(str(p.get("friendly_heal_ratio", "0")))
        shield_ratio = D(str(p.get("friendly_shield_ratio", "0")))
        sbuff = int(p.get("friendly_shield_buff_id", 0))
        if heal_ratio > 0 or (shield_ratio > 0 and sbuff):
            dur = int(p.get("friendly_shield_duration_ms", 3000))
            for ally in actor.arena.actors.values():
                if ally.alive and ally.camp == actor.camp and not ally.info.get("npc_template"):
                    if self._in_shape(ally.position_at(now), origin, dest, center):
                        if heal_ratio > 0:
                            packets.extend(ally.restore_hp(ally.max_hp * heal_ratio, now, actor))
                        if shield_ratio > 0 and sbuff:
                            packets.extend(ally.add_shield(sbuff, ally.max_hp * shield_ratio, now, caster=actor, duration=dur))
        return packets


@dataclass(frozen=True)
class ShieldHealAbility(Ability):
    """Self or allied-target shield, heal, buff, and optional cleanse ability."""

    def __init__(
        self,
        *,
        skill_id: int,
        slot: int,
        cooldown_ms: int = 10000,
        cost: int = 0,
        heal_max_hp_ratio: str | float = "0",
        heal_flat: str | float = "0",
        shield_buff_id: int = 0,
        shield_max_hp_ratio: str | float = "0",
        shield_flat: str | float = "0",
        shield_duration_ms: int = 4000,
        cleanse: bool = False,
        buff_id: int = 0,
        buff_duration_ms: int = -1,
        range_px: int = 600,
        params: dict[str, Any] | None = None,
    ) -> None:
        merged_params = {
            "heal_max_hp_ratio": str(heal_max_hp_ratio),
            "heal_flat": str(heal_flat),
            "shield_buff_id": int(shield_buff_id),
            "shield_max_hp_ratio": str(shield_max_hp_ratio),
            "shield_flat": str(shield_flat),
            "shield_duration_ms": int(shield_duration_ms),
            "cleanse": bool(cleanse),
            "buff_id": int(buff_id),
            "buff_duration_ms": int(buff_duration_ms),
            "range_px": int(range_px),
        }
        if params:
            merged_params.update(params)
        super().__init__(skill_id=skill_id, slot=slot, cooldown_ms=cooldown_ms, cost=cost, params=merged_params)

    def cast(self, actor: Any, start: tuple[int, int], dest: tuple[int, int], target_id: int, now: int) -> list[tuple[int, bytes]]:
        if not self.can_cast(actor, start, dest, target_id, now):
            return []
        p = self.params
        recipient = actor.arena.actors.get(target_id)
        if (
            recipient is None
            or not recipient.alive
            or recipient.camp != actor.camp
            or math.dist(start, recipient.position_at(now)) > int(p.get("range_px", 600))
        ):
            recipient = actor
        packets = self.spend_cast(actor, now)
        packets.append(scene(skills=(actor._skill_event(self.skill_id, start, recipient.position_at(now), recipient.id),)))
        if p.get("cleanse"):
            packets.extend(recipient.cleanse(now))
        heal_amt = recipient.max_hp * D(str(p.get("heal_max_hp_ratio", "0"))) + D(str(p.get("heal_flat", "0")))
        if heal_amt > 0:
            packets.extend(recipient.restore_hp(heal_amt, now, actor))
        sbuff = int(p.get("shield_buff_id", 0))
        shield_amt = recipient.max_hp * D(str(p.get("shield_max_hp_ratio", "0"))) + D(str(p.get("shield_flat", "0")))
        if sbuff and shield_amt > 0:
            dur = int(p.get("shield_duration_ms", 4000))
            packets.extend(recipient.add_shield(sbuff, shield_amt, now, caster=actor, duration=dur))
        if p.get("buff_id"):
            packets.extend(actor._buff(int(p["buff_id"]), now, recipient.id, duration=int(p.get("buff_duration_ms", -1))))
        return packets + [self.cooldown_packet(actor, self.slot)]


@dataclass(frozen=True)
class BuffCCAbility(Ability):
    """Applies buffs or crowd control to self, target, or enemies around target point."""

    def __init__(
        self,
        *,
        skill_id: int,
        slot: int,
        cooldown_ms: int = 8000,
        cost: int = 0,
        buff_id: int = 0,
        duration_ms: int = -1,
        target_mode: str = "self",  # 'self' | 'enemy_aoe' | 'enemy_target'
        radius: int = 180,
        range_px: int = 480,
        cleanse_self: bool = False,
        params: dict[str, Any] | None = None,
    ) -> None:
        merged_params = {
            "buff_id": int(buff_id),
            "duration_ms": int(duration_ms),
            "target_mode": str(target_mode),
            "radius": int(radius),
            "range_px": int(range_px),
            "cleanse_self": bool(cleanse_self),
        }
        if params:
            merged_params.update(params)
        super().__init__(skill_id=skill_id, slot=slot, cooldown_ms=cooldown_ms, cost=cost, params=merged_params)

    def cast(self, actor: Any, start: tuple[int, int], dest: tuple[int, int], target_id: int, now: int) -> list[tuple[int, bytes]]:
        if not self.can_cast(actor, start, dest, target_id, now):
            return []
        p = self.params
        mode = p.get("target_mode", "self")
        bid = int(p.get("buff_id", 0))
        dur = int(p.get("duration_ms", -1))
        if mode == "enemy_target":
            target = actor.arena.actors.get(target_id)
            if not target or not target.alive or target.camp == actor.camp or math.dist(start, target.position_at(now)) > int(p["range_px"]):
                return []
            packets = self.spend_cast(actor, now)
            if p.get("cleanse_self"):
                packets.extend(actor.cleanse(now))
            packets.append(scene(skills=(actor._skill_event(self.skill_id, start, target.position_at(now), target.id),)))
            if bid:
                packets.extend(actor._buff(bid, now, target.id, duration=dur))
            return packets + [self.cooldown_packet(actor, self.slot)]
        packets = self.spend_cast(actor, now)
        if p.get("cleanse_self"):
            packets.extend(actor.cleanse(now))
        if mode == "self":
            packets.append(scene(skills=(actor._skill_event(self.skill_id, start, start, actor.id),)))
            if bid:
                packets.extend(actor._buff(bid, now, actor.id, duration=dur))
        else:
            center = aimed(start, dest, int(p["range_px"]), fixed=False)
            packets.append(scene(skills=(actor._skill_event(self.skill_id, start, center, 0),)))
            if bid:
                for foe in enemies(actor, area=True):
                    if math.dist(center, foe.position_at(now)) <= int(p["radius"]):
                        packets.extend(actor._buff(bid, now, foe.id, duration=dur))
        return packets + [self.cooldown_packet(actor, self.slot)]
