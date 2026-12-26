"""Songoku's persistent evolution and charged directional beam."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.collision import point_at
from bangbang.engine.combat_math import D, quantize
from bangbang.gameplay.tanks._melee_common import aimed, enemies, in_strip, prepare_displacement
from bangbang.gameplay.tanks.abilities.base import CastPreparation
from bangbang.gameplay.tanks.songoku_data import (
    ARMOR_BONUS, BASIC, BEAM, BEAM_COOLDOWN, BEAM_TICK_MS, BURST, BURST_DAMAGE, BURST_PUSH,
    EVOLUTION, EVOLUTION_LOCKOUT, FORM_AURAS, FORMS, KI_BURST_COOLDOWN,
    KI_BURST_DAMAGE, KI_BURST_PUSH, KI_BURST_RADII, KI_BURST_SHIELD, KI_BURST_SHIELD_MAX_ENEMIES,
    KI_BURST_SHIELD_MS, KI_BURST_SHIELD_PER_ENEMY, KI_BURST_WALL_STUN_MS, KI_HALF_WIDTH, KI_TEMPLATES,
    KI_EMPOWER_ATTACK_SPEED, KI_EMPOWER_CC_REDUCTION, KI_EMPOWER_DAMAGE, KI_EMPOWER_HP, KI_EMPOWER_MS,
    MOVE_SPEED_BONUS, MUZZLE_DISTANCE, OUT_OF_COMBAT_DELAY_MS, OUT_OF_COMBAT_REGEN, PASSIVE_RADII,
    RAGE_HP_PER_ENEMY, RAGE_MAX_ENEMIES, SSJ4_KI_SPLASH_POWER, SSJ4_KI_SPLASH_RADIUS,
    TELEPORT, TELEPORT_COOLDOWN, TELEPORT_DAMAGE, TELEPORT_RANGES, TELEPORT_WINDUPS,
)
from bangbang.network.combat_codecs import props, scene


# resume_packets also reads the module's slot table during beam preparation.
SLOTS = {0: BASIC, 1: TELEPORT, 2: BEAM, 10: EVOLUTION}


class SongokuActions(TankActions):
    SLOT_SKILLS = SLOTS
    MULTI_SHOT_BASIC_TEMPLATES = KI_TEMPLATES
    PERSISTENT_PRESENTATION_BUFFS = frozenset(FORM_AURAS[1:])
    BORROWED_FORM = ("songoku_stage",)  # Kakashi's copy keeps the form it saw.
    burst_cooldown_until = 0
    evolution_cooldown_until = 0
    empower_until = 0

    def __init__(self, *args):
        super().__init__(*args)
        self.info["songoku_stage"] = 0
        self.match_started_at = self.clock()
        self.nearby = 0
        self.teleport = None
        self.ready = None
        self.active_beam = None
        self.evolution_unlocked = False
        self.rage_hp_multiplier = D(1)
        self.last_combat_at = None  # Last hostile damage dealt or received.

    @property
    def stage(self):
        return self.info.get("songoku_stage", 0)

    @property
    def burst_radius(self):
        return KI_BURST_RADII[self.stage]

    @property
    def teleport_range(self):
        return TELEPORT_RANGES[self.stage]

    @property
    def passive_radius(self):
        return PASSIVE_RADII[self.stage]

    def evolution_requirement_met(self, now):
        if self.stage >= len(FORMS) - 1:
            return False
        seconds = FORMS[self.stage + 1][0]
        pk = self.arena.pk or {}
        if self.arena.geometry.id in (30, 40) and "match_started_at" in pk:
            start = pk["match_started_at"] + 3000
        else:
            start = max(pk.get("begin", self.match_started_at), pk.get("intro_until", 0))
        return now - start >= seconds * 1000

    def r_action(self, now):
        if self.evolution_requirement_met(now):
            return EVOLUTION, self.evolution_cooldown_until
        return BURST, self.burst_cooldown_until

    def evolution_available(self, now):
        return (self.evolution_requirement_met(now) and self.evolution_cooldown_until <= now
                and not self.blocked("attack", now) and not self.skill_sealed(10, now))

    def burst_available(self, now):
        return (not self.evolution_requirement_met(now) and self.burst_cooldown_until <= now
                and not self.blocked("attack", now) and not self.skill_sealed(10, now))

    def _cooldown(self, slot, changed=False, *, now=None):
        now = self.clock() if now is None else now
        if slot == 10:
            skill_id, end_ms = self.r_action(now)
            self.cooldowns[10] = end_ms
        else:
            skill_id, end_ms = self.SLOT_SKILLS[slot], self.cooldowns[slot]
        body = props(skill_id, slot, -1, end_ms)
        return 1572, body + struct.pack("<I", self.id)

    def is_enemy_tank(self, actor):
        return actor.camp != self.camp and not any(
            actor.info.get(key) for key in ("npc_template", "map_object", "totem", "bomb_cart"))

    def _count(self, now):
        position = self.position_at(now)
        radius = self.passive_radius
        return min(RAGE_MAX_ENEMIES, sum(
            actor.alive and self.is_enemy_tank(actor)
            and math.dist(position, actor.position_at(now)) <= radius
            for actor in self.arena.actors.values()
        ))

    def empowered(self, now):
        return self.alive and now < self.empower_until

    def attr_bonus(self, attributes, now):
        value = super().attr_bonus(attributes, now)
        if self.empowered(now):
            if 10 in attributes:
                value += KI_EMPOWER_ATTACK_SPEED
            if 5 in attributes:
                value += KI_EMPOWER_DAMAGE
        if 5 in attributes:
            for aura, bonus in zip(FORM_AURAS[1:], (D("1"), D("1.1"), D("1.3"), D("1.5"))):
                if self.has_buff(aura, now):
                    value -= bonus
        return value

    def combat_stat(self, key, now):
        value = super().combat_stat(key, now)
        if key in ("iArmor", "iEgArmor") and value > 0:
            value *= 1 + ARMOR_BONUS[self.stage]
        return value

    def _speed(self, now):
        if self.ready is not None:
            return 0
        value = super()._speed(now)
        base = int(self.stats.get("iSpeed", 0))
        bonus = MOVE_SPEED_BONUS[self.stage]
        if value <= 0 or base <= 0 or not bonus:
            return value
        return min((base * 180 + 50) // 100, value + round(base * bonus))

    def _max_hp_packet(self):
        self.info["max_hp"] = math.ceil(self.max_hp)
        return 1560, struct.pack("<IBi", self.info["acct_id"], 3, math.ceil(self.max_hp))

    def _set_rage_hp(self, count, now):
        """Saiyan Rage max HP (+5% per enemy tank), preserving the current HP percentage."""
        multiplier = 1 + RAGE_HP_PER_ENEMY * count + (KI_EMPOWER_HP if self.empowered(now) else 0)
        if multiplier == self.rage_hp_multiplier:
            return []
        ratio = self.hp / self.max_hp if self.max_hp > 0 else D(0)
        self.max_hp = self.max_hp / self.rage_hp_multiplier * multiplier
        self.rage_hp_multiplier = multiplier
        packets = [self._max_hp_packet()]
        if self.alive:
            # A max HP swap is not damage or healing: skip heal caps, wounds and recap ledgers.
            self.hp = min(self.max_hp, max(quantize(self.max_hp * ratio), D("0.001") if ratio > 0 else D(0)))
            self.info["hp"] = math.ceil(self.hp)
            packets.append(self._hp_packet(self.id, self.hp))
        return packets

    def incoming_cc_duration(self, row, effect, template, duration, now):
        duration = super().incoming_cc_duration(row, effect, template, duration, now)
        if self.empowered(now):
            duration = max(1, round(duration * (1 - KI_EMPOWER_CC_REDUCTION)))
        return duration

    def _set_empower(self, until, now):
        self.empower_until = until
        self._interval_cache = None  # Attack speed changed outside the buff table.
        return self._set_rage_hp(self.nearby, now)

    def on_death(self):
        super().on_death()
        self.empower_until = 0
        self._interval_cache = None
        if self.rage_hp_multiplier != 1:
            self.max_hp = self.max_hp / self.rage_hp_multiplier
            self.rage_hp_multiplier = D(1)
            self.info["max_hp"] = math.ceil(self.max_hp)

    def in_combat(self, now):
        return self.last_combat_at is not None and now - self.last_combat_at < OUT_OF_COMBAT_DELAY_MS

    def on_combat(self, now):
        # Engine hook: Songoku dealt positive damage.
        self.last_combat_at = now
        return super().on_combat(now)

    def block_hit(self, key, amount, now, *, basic=False, periodic=False, source=None):
        if amount > 0 and (source is None or source.camp != self.camp):
            self.last_combat_at = now  # Received hostile damage (shield absorption included).
        return super().block_hit(key, amount, now, basic=basic, periodic=periodic, source=source)

    def _regenerate(self, now):
        if not self.alive or self.in_combat(now) or self.hp >= self.max_hp:
            return []
        return self.restore_hp(self.max_hp * OUT_OF_COMBAT_REGEN[self.stage], now)

    def remove_buff(self, template, now, *, expired=False):
        if self.alive and template == FORM_AURAS[self.stage]:
            return []
        return super().remove_buff(template, now, expired=expired)

    @staticmethod
    def defense_buff(template):
        return template not in SongokuActions.PERSISTENT_PRESENTATION_BUFFS and TankActions.defense_buff(template)

    def on_spawn(self, now):
        self.nearby = 0
        self.empower_until = 0
        self._interval_cache = None
        self.teleport = self.ready = None
        self.active_beam = None
        self.last_combat_at = None
        self._queue(now, "goku_aura", self.generation)
        packets = self._set_rage_hp(0, now) or [self._max_hp_packet()]
        return packets + self._buff(316141, now) + self.evolution_presentation(now, refresh=True)

    def evolution_presentation(self, now, *, refresh=False):
        if self.stage and (refresh or not self.has_buff(FORM_AURAS[self.stage], now)):
            return self._buff(FORM_AURAS[self.stage], now, duration=-1)
        return []

    def update(self, now):
        packets = super().update(now)
        if self.ready and self.skill_sealed(2, now):
            packets.extend(self.interrupt(now))
        # Legacy checkpoints have no queued pulses for beams already fired.
        if self.active_beam and "end" not in self.active_beam:
            self.active_beam = None
        unlocked = self.evolution_requirement_met(now)
        if self.evolution_unlocked is not unlocked:
            self.evolution_unlocked = unlocked
            packets.append(self._cooldown(10, now=now))
        return packets

    def _aura(self, now):
        count = self._count(now)
        packets = []
        if count != self.nearby:
            if self.nearby:
                packets.extend(self.remove_buff(316130 + self.nearby, now))
            self.nearby = count
        if count:
            packets.extend(self._buff(316130 + count, now))
        packets.extend(self._set_rage_hp(count, now))
        packets.extend(self._regenerate(now))
        return packets

    def blocked(self, action, now):
        return self.ready is not None or super().blocked(action, now)

    def interrupt(self, now):
        if not self.alive:
            self.teleport = None
            self.active_beam = None
        # A placed Instant Transmission retains the original CC behavior.
        return CastPreparation.cancel(self, now)

    def on_control(self, source, template, now):
        if self.ready and (super().blocked("attack", now) or self.skill_sealed(2, now)):
            return self.interrupt(now)
        return super().on_control(source, template, now)

    def _beam_line(self, origin, bearing, stage, now):
        distance = MUZZLE_DISTANCE.get(int(self.info.get("tank_ext") or 273), 31)
        _, _, _, reach, *_ = FORMS[stage]
        muzzle = aimed(origin, bearing, distance, fixed=True)
        endpoint = aimed(origin, bearing, distance + reach, fixed=True)
        geometry = self.arena.geometry
        if not geometry.inside(muzzle):
            return muzzle, muzzle
        fraction = 1.0
        for coord, dest_coord, hi in ((muzzle[0], endpoint[0], geometry.width), (muzzle[1], endpoint[1], geometry.height)):
            delta = dest_coord - coord
            if delta > 0 and dest_coord > hi:
                fraction = min(fraction, (hi - coord) / delta)
            elif delta < 0 and dest_coord < 0:
                fraction = min(fraction, (0 - coord) / delta)
        fraction = max(0.0, fraction)
        return muzzle, tuple(round(coord) for coord in point_at(muzzle, endpoint, fraction))

    def _tick_active_beam(self, beam, now):
        if self.active_beam is not beam:
            return []
        if not self.alive or now >= beam["end"]:
            self.active_beam = None
            return []
        start, dest = beam["start"], beam["dest"]
        length = math.dist(start, dest)
        packets = []
        for enemy in enemies(self, area=True):
            if in_strip(enemy.position_at(now), start, dest, length, beam["width"]):
                packets.extend(self.damage(beam["raw"], now, target=enemy, school="energy")[0])
                if self.arena.pk and self.arena.pk["finished"]:
                    self.active_beam = None
                    return packets
        self._queue(now + BEAM_TICK_MS, "goku_beam_tick", beam)
        return packets

    def _release_beam(self, cast, now):
        if not CastPreparation.matches_token(self, cast):
            return []
        if super().blocked("attack", now) or self.skill_sealed(2, now):
            return CastPreparation.cancel(self, now)
        packets = CastPreparation.clear_ready(self, now)
        stage = cast["stage"]
        width, damage_ratio = FORMS[stage][2], FORMS[stage][4]
        beam_ms = FORMS[stage][8]
        origin = self.position_at(now)
        start, dest = self._beam_line(origin, cast["bearing"], stage, now)
        packets.append(scene(skills=(self._skill_event(BEAM, start, dest),)))
        total = self.combat_stat("iEgAtk", now) * damage_ratio
        self.active_beam = {
            "start": start, "dest": dest, "end": now + beam_ms,
            "width": width, "raw": total / (beam_ms // BEAM_TICK_MS),
        }
        packets.extend(self._tick_active_beam(self.active_beam, now))
        return packets

    def _teleport_target(self, target_id, start, now):
        target = self.arena.actors.get(target_id)
        if (not target or target.id == self.id or not target.alive or target.is_untargetable()
                or target.info.get("npc_template")
                or math.dist(start, target.position_at(now)) > self.teleport_range):
            return None
        if target.camp != self.camp:
            from bangbang.ai.legacy_policy import team_visible
            if not team_visible(self.arena, self, target, now):
                return None
        return target

    def _teleport_landing(self, start, aim, now):
        if start == aim or self.effect_blocked():
            return None
        reach = self.teleport_range
        point = aimed(start, aim, reach)
        landing = self.blink_destination(start, point)
        if landing == start:
            landing = self.arena.free_position(point, now)
        # Geometry may round endpoints to whole world units.
        if landing and landing != start and math.dist(start, landing) <= reach + 1:
            return landing
        return None

    def _push_nearby(self, start, now, *, push, damage_ratio, tank_hits=None):
        packets = []
        raw = self.combat_stat("iEgAtk", now) * damage_ratio
        for target in enemies(self, area=True):
            origin = target.position_at(now)
            if math.dist(start, origin) > self.burst_radius:
                continue
            if tank_hits is not None and target.alive and not target.in_stasis() and self.is_enemy_tank(target):
                tank_hits.append(target.id)
            packets.extend(self.damage(raw, now, target=target, school="energy")[0])
            if self.arena.pk and self.arena.pk["finished"]:
                break
            if target.alive and not target.cc_immune(now) and not target.effect_blocked():
                origin, stopped = prepare_displacement(target, now)
                packets.extend(stopped)
                bearing = origin if origin != start else (start[0] + 1, start[1])
                dest = aimed(start, bearing, math.dist(start, origin) + push, fixed=True)
                speed = 720
                duration = target._set_motion(origin, dest, speed, now, kind=1)
                landing, end = target.motion[1], now + duration
                target.forced_until = end
                packets.append(scene(moves=(target._move_event(landing, speed, 1),)))
                if math.dist(landing, dest) > 1:
                    self._queue(end, "goku_burst_wall", {
                        "target": target.id, "generation": target.generation, "motion": target.motion,
                    })
        return packets

    def _ki_burst(self, start, now):
        self.burst_cooldown_until = now + self.skill_cooldown(KI_BURST_COOLDOWN, 10)
        self.cooldowns[10] = self.burst_cooldown_until
        packets = [self._cooldown(10, now=now), scene(skills=(self._skill_event(BURST, start, start),))]
        hits = []
        packets.extend(self._push_nearby(start, now, push=KI_BURST_PUSH, damage_ratio=KI_BURST_DAMAGE, tank_hits=hits))
        # Empower first: the shield scales from the boosted max HP.
        if self.alive and not (self.arena.pk and self.arena.pk["finished"]):
            until = now + KI_EMPOWER_MS
            packets.extend(self._set_empower(until, now))
            self._queue(until, "goku_empower_end", until, self.generation)
        count = min(KI_BURST_SHIELD_MAX_ENEMIES, len(hits))
        if count and self.alive and not (self.arena.pk and self.arena.pk["finished"]):
            # Same template: a recast replaces the previous Ki Burst shield instead of stacking.
            packets.extend(self.add_shield(KI_BURST_SHIELD, self.max_hp * KI_BURST_SHIELD_PER_ENEMY * count, now,
                                           duration=KI_BURST_SHIELD_MS))
        return packets

    def _evolve(self, start, now):
        previous = FORM_AURAS[self.stage]
        self.info["songoku_stage"] = self.stage + 1
        lockout = now + self.skill_cooldown(EVOLUTION_LOCKOUT, 10)
        self.evolution_cooldown_until = lockout
        self.burst_cooldown_until = max(self.burst_cooldown_until, lockout)
        self.evolution_unlocked = self.evolution_requirement_met(now)
        packets = super().remove_buff(previous, now) if previous else []
        packets.extend(self._buff(FORM_AURAS[self.stage], now, duration=-1))
        packets.extend((self._cooldown(10, now=now), scene(skills=(self._skill_event(EVOLUTION, start, start),))))
        packets.extend(self._push_nearby(start, now, push=BURST_PUSH, damage_ratio=BURST_DAMAGE))
        return packets

    def _event(self, now, kind, data):
        if kind == "goku_aura":
            if not self.alive or data[0] != self.generation:
                return []
            self._queue(now + 1000, kind, *data)
            return self._aura(now)
        if kind == "goku_beam":
            return self._release_beam(data[0], now)
        if kind == "goku_empower_end":
            until, generation = data
            if generation != self.generation or self.empower_until != until or not self.alive:
                return []
            return self._set_empower(0, now)
        if kind == "goku_beam_tick":
            return self._tick_active_beam(data[0], now)
        if kind == "goku_burst_wall":
            cast, = data
            target = self.arena.actors.get(cast["target"])
            if (target and target.alive and target.generation == cast["generation"] and target.motion == cast["motion"]
                    and not target.cc_immune(now) and not target.effect_blocked()):
                return self._buff(316213, now, target.id, duration=KI_BURST_WALL_STUN_MS)
            return []
        if kind == "goku_teleport":
            cast, = data
            if self.teleport is not cast or not self.alive:
                return []
            self.teleport = None
            start = self.position_at(now)
            target = self._teleport_target(cast["target"], start, now)
            if target and target.generation != cast["target_generation"]:
                target = None
            aim = target.position_at(now) if target else cast["dest"]
            dest = self._teleport_landing(start, aim, now)
            if dest is None and (not target or self.effect_blocked()):
                self.cooldowns[1] = now
                return [self._cooldown(1, now=now)]
            dest = dest or start
            self.position, self.motion, self.forced_until = dest, None, now
            packets = [scene(moves=(self._move_event(dest, 0, 5),))]
            if target is not None and target.camp != self.camp:
                packets.extend(self.damage(cast["power"] * cast.get("ratio", TELEPORT_DAMAGE[-1]), now, target=target, school="energy")[0])
                packets.extend(self._buff(316213, now, target.id))
            return packets
        return super()._event(now, kind, data)

    def cast(self, slot, start, dest, target_id, now):
        if (slot not in self.SLOT_SKILLS or self.blocked("attack", now)
                or self.skill_sealed(slot, now)
                or (slot != 10 and self.cooldowns[slot] > now)):
            return []
        if slot == 10:
            skill_id, end_ms = self.r_action(now)
            if end_ms > now:
                return []
            center = self.position_at(now)
            return self._evolve(center, now) if skill_id == EVOLUTION else self._ki_burst(center, now)
        if slot == 1:
            if self.teleport or target_id == self.id or not self._inside(dest):
                return []
            target = self._teleport_target(target_id, start, now)
            aim = target.position_at(now) if target else dest
            landing = aim if target else self._teleport_landing(start, aim, now)
            if landing is None:
                return []
            self.cooldowns[slot] = now + self.skill_cooldown(TELEPORT_COOLDOWN, slot)
            windup = TELEPORT_WINDUPS[self.stage]
            self.teleport = dict(target=target.id if target else 0, target_generation=target.generation if target else 0,
                                 dest=aim, power=self.combat_stat("iEgAtk", now) if target else D(0),
                                 ratio=TELEPORT_DAMAGE[self.stage])
            self._queue(now + windup, "goku_teleport", self.teleport)
            target_id = self.teleport["target"]
            return [self._cooldown(slot, now=now),
                    scene(skills=(self._skill_event(TELEPORT, start, landing, target_id),)),
                    *self._buff(316201, now, target_id or self.id, duration=windup)]
        if start == dest:
            return []
        if slot == 0:
            self.cooldowns[slot] = now + self.skill_cooldown(self.fire_interval(now), slot)
            scale, multiplier = FORMS[self.stage][5:7]
            template = KI_TEMPLATES[self.stage]
            splash = (SSJ4_KI_SPLASH_RADIUS, SSJ4_KI_SPLASH_POWER) if template == KI_TEMPLATES[-1] else None
            return self.shoot(template, start, dest, now,
                              self.combat_stat("iEgAtk", now) * multiplier, school="energy", basic=True,
                              projectile_radius=KI_HALF_WIDTH * scale, splash=splash,
                              splash_effect=template if splash else None) + [self._cooldown(slot)]
        if self.teleport:
            return []
        self.cooldowns[slot] = now + self.skill_cooldown(BEAM_COOLDOWN, slot)
        origin, packets = prepare_displacement(self, now, interrupt=False, cancel_motion=True)
        bearing = (origin[0] + dest[0] - start[0], origin[1] + dest[1] - start[1])
        muzzle, endpoint = self._beam_line(origin, bearing, self.stage, now)
        charge_ms = FORMS[self.stage][7]
        packets.append(self._cooldown(slot))
        packets.extend(CastPreparation.begin_windup(
            self, slot, BEAM, charge_ms, muzzle, endpoint, 0, "goku_beam",
            {"origin": origin, "bearing": bearing, "stage": self.stage}, now, lock_movement=False,
        ))
        return packets
