"""Luffy's four Gear profiles, rubber attacks and Haki."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.collision import actor_contact, point_at
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props,scene,stop_move
from bangbang.gameplay.tanks._melee_common import aimed,enemies,in_cone,in_strip,prepare_displacement,accept_water_reclip

from bangbang.gameplay.tanks.abilities.resources import ResourcePool
from bangbang.gameplay.tanks.luffy_data import (
    BASE_MUZZLES, BASIC, BASIC_SPLASH_POWER, BASIC_SPLASH_RADIUS, BASIC_TEMPLATES, CHANNEL_MARKER,
    COMBAT_MS, COMBAT_RANGE, DASH, EVOLUTION, FORM_MARKERS,
    GATLING_ENERGY, GATLING_HIT, GATLING_LIFESTEAL, GATLING_MAX_PENETRATION, GATLING_PENETRATION_PER_HIT,
    GATLING_REGEN, GEARS, HAKI, HAKI_BASICS, HAKI_COOLDOWN, HAKI_MARKERS, HAKI_MS, HAKI_STUN,
    MUZZLE, PUNCH, RECAST_MS, RUSH_COOLDOWN, SHOCKWAVE_MS, SHOCKWAVE_RADIUS,
    SPACE, SPACE_COOLDOWN,
    GATLING_CC_FROM_GEAR, GATLING_REFUND_MS, GATLING_SLOW, GATLING_SLOW_MS, GATLING_STUN_CHANCE,
    GATLING_STUN_MS, HAKI_LIFESTEAL, HAKI_STUN_CHANCE, HAKI_STUN_DURATION, HAKI_CC_EFFECTS,
    PUNCH_ULT_REFUND_MS, PUNCH_ULT_REFUND_MAX_MS,
)


class LuffyActions(TankActions):
    SLOT_SKILLS = {0: BASIC, 1: DASH, 2: SPACE, 10: EVOLUTION}
    MULTI_SHOT_BASIC_TEMPLATES = BASIC_TEMPLATES + HAKI_BASICS
    PERSISTENT_PRESENTATION_BUFFS = frozenset(FORM_MARKERS[1:])
    HAS_MP_BAR = True
    MAX_MP = GATLING_ENERGY
    ENERGY = ResourcePool(GATLING_ENERGY, regen_per_sec=GATLING_REGEN)

    def __init__(self, *args):
        super().__init__(*args)
        self.stats['iMp'] = str(self.MAX_MP)
        self.ENERGY.init_actor(self)
        self.info['luffy_gear'] = 0
        self.match_started_at = self.clock()
        self.channel = None
        self.passive_ready_at = 0
        self.rush = None
        self.punch = None
        self.recent_hostile_until = 0
        self.next_context_at = 0
        self.r_wire = None
        self.haki_gear = 0

    @property
    def gear(self):
        return self.info.get('luffy_gear', 0)

    @property
    def profile(self):
        return GEARS[self.gear]

    def haki_active(self, now):
        return self.has_buff(HAKI_MARKERS[self.haki_gear], now)

    @staticmethod
    def _is_hard_cc(row):
        effect = int(row.get('nEffectType', 0))
        slow = effect == 201 and row.get('nTypeParam') == '11' and D(row.get('fEffectValA', '0')) < 0
        return effect in HAKI_CC_EFFECTS or slow or int(row.get('nBuffId', 0)) in (357402, 381203)

    def reject_buff(self, row, source, now):
        if (source is not self and source.camp != self.camp and self._is_hard_cc(row)
                and self.haki_active(now) and self.arena.rng.random() >= HAKI_STUN_CHANCE):
            return True
        return super().reject_buff(row, source, now)

    def incoming_cc_duration(self, row, effect, template, duration, now):
        duration = super().incoming_cc_duration(row, effect, template, duration, now)
        if self._is_hard_cc(row) and self.haki_active(now):
            duration = max(1, round(duration * HAKI_STUN_DURATION))
        return duration

    @staticmethod
    def _hostile_tank(actor, other):
        return (other.camp != actor.camp and other.camp in (1, 2)
                and not other.info.get('npc_template') and not other.info.get('map_object'))

    def _hostile_damage(self, other):
        return (other.camp != self.camp and not other.info.get('pve_hostage')
                and (self._hostile_tank(self, other) or other.info.get('pve_npc')
                     or other.info.get('map_turret') or other.info.get('base')))

    def in_r_combat(self, now):
        """Tell the bot when to spend Haki."""
        if now < self.recent_hostile_until:
            return True
        from bangbang.ai.legacy_policy import team_visible
        origin = self.position_at(now)
        return any(other.alive and self._hostile_tank(self, other)
                   and math.dist(origin, other.position_at(now)) <= COMBAT_RANGE
                   and team_visible(self.arena, self, other, now)
                   for other in self.arena.actors.values())

    def gear_eligible(self, now):
        if self.gear + 1 == len(GEARS):
            return False
        following = GEARS[self.gear + 1]
        pk = self.arena.pk or {}
        if self.arena.geometry.id in (30, 40) and 'match_started_at' in pk:
            begin = pk['match_started_at'] + 3000
        else:
            begin = max(pk.get('begin', self.match_started_at), pk.get('intro_until', 0))
        return now - begin >= following.seconds * 1000

    def r_action(self, now):
        if self.gear_eligible(now):
            return EVOLUTION, -1, 0
        return HAKI, -1, self.cooldowns[10]

    def _cooldown(self, slot, changed=False, *, now=None, r_wire=None):
        now = self.clock() if now is None else now
        skill, count, end, expiry = self.SLOT_SKILLS[slot], -1, self.cooldowns[slot], 0
        if slot == 1 and getattr(self, '_session', None):
            skill = PUNCH
        if slot == 10:
            skill, count, end = r_wire if r_wire is not None else self.r_action(now)
            if skill == EVOLUTION and self.cooldowns[10] > now:
                expiry = self.cooldowns[10]
        elif slot == 1 and getattr(self, 'rush', None):
            skill, end, expiry = PUNCH, self.rush['finish'], self.rush['end']
        if slot == 0 and self.haki_active(now):
            skill = HAKI_BASICS[self.gear]
        elif slot == 0:
            skill = BASIC_TEMPLATES[self.gear]
        return 1572, props(skill, slot, count, end, expiry) + struct.pack('<I', self.id)

    def evolution_presentation(self, now, *, refresh=False):
        marker = FORM_MARKERS[self.gear]
        return self._buff(marker, now, duration=-1) if marker and (refresh or not self.has_buff(marker, now)) else []

    def on_spawn(self, now):
        self.ENERGY.init_actor(self, now)
        self.r_wire = None
        self.next_context_at = 0
        return self._buff(320102, now) + self.evolution_presentation(now, refresh=True)

    def remove_buff(self, template, now, *, expired=False):
        if self.alive and template == FORM_MARKERS[self.gear]:
            return []
        packets = super().remove_buff(template, now, expired=expired)
        if packets and template in HAKI_MARKERS and self.alive:
            packets.append(self._cooldown(0, now=now))
        return packets

    def commit_hp(self, hp, now, *, critical=False):
        trigger = self.hp > 0 and hp < self.hp and hp < self.max_hp * D('.4') and now >= self.passive_ready_at
        if trigger:
            self.passive_ready_at = now + 30000
            return super().commit_hp(max(D(1), hp), now, critical=critical) + self._buff(320101, now)
        return super().commit_hp(hp, now, critical=critical)

    def attack_penetration_pct(self, school, now):
        bonus = super().attack_penetration_pct(school, now)
        if school == 'physical' and self.haki_active(now):
            bonus += D('.30') if self.haki_gear >= 2 else D('.20')
        return bonus

    def damage(self, raw, now, *, school='physical', lifesteal=0, reflected=False, no_proc=False, **kwargs):
        if school == 'physical' and not reflected and not no_proc and self.haki_active(now):
            lifesteal = D(lifesteal) + HAKI_LIFESTEAL[self.haki_gear]
        return super().damage(raw, now, school=school, lifesteal=lifesteal, reflected=reflected,
                              no_proc=no_proc, **kwargs)

    def _gatling_refund(self, now):
        """Each landed Gatling punch shortens E (when not mid-rush) and Haki."""
        packets = []
        if not getattr(self, 'rush', None) and self.cooldowns[1] > now:
            self.cooldowns[1] = max(now, self.cooldowns[1] - GATLING_REFUND_MS)
            packets.append(self._cooldown(1, now=now))
        if self.cooldowns[10] > now:
            self.cooldowns[10] = max(now, self.cooldowns[10] - GATLING_REFUND_MS)
            self.r_wire = self.r_action(now)
            packets.append(self._cooldown(10, now=now, r_wire=self.r_wire))
        return packets

    def modify_incoming_damage(self, source, raw, school, basic, now):
        return (D('.15'),) if school == 'physical' and self.haki_active(now) else ()

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        if (hit.hp_loss or hit.shield_absorbed) > 0 and self._hostile_damage(source):
            self.recent_hostile_until = now + COMBAT_MS
        return []

    def on_damage_dealt(self, target, hit, now, *, school, basic, reflected):
        if (hit.hp_loss or hit.shield_absorbed) > 0 and self._hostile_damage(target):
            self.recent_hostile_until = now + COMBAT_MS
        return []

    def _speed(self, now):
        if getattr(self, 'punch', None):
            return 0
        multiplier = self.profile.channel_movement if self.channel else self.profile.movement
        return round(super()._speed(now) * multiplier)

    def blocked(self, action, now):
        channel_locked = self.channel and (action != 'move' or not self.profile.channel_movement)
        return bool(channel_locked or getattr(self, 'punch', None)) or super().blocked(action, now)

    def _end_rush(self, now):
        self.rush = None
        self.cooldowns[1] = now + self.skill_cooldown(RUSH_COOLDOWN, 1)
        return [self._cooldown(1, now=now)]

    def interrupt(self, now):
        packets = self._end_rush(now) if not self.alive and getattr(self, 'rush', None) else []
        if self.channel:
            self.channel = None
            self.next_tick_at = now + 1000
            packets.extend(self.remove_buff(CHANNEL_MARKER, now))
            packets.append((1583, struct.pack('<II', self.id, SPACE)))
        if getattr(self, 'punch', None):
            self.punch = None
        return packets + (self.sync_speed(now) if self.alive else [])

    def update(self, now):
        if getattr(self, '_session', None):
            return self.sync_speed(now)
        sealed = self.channel and self.skill_sealed(2, now) or self.punch and self.skill_sealed(1, now)
        packets = self.interrupt(now) if sealed else []
        if self.alive and now >= self.next_context_at and 10 not in getattr(self.arena, 'disabled_slots', ()):
            self.next_context_at = now + 150
            wire = self.r_action(now)
            if wire != self.r_wire:
                self.r_wire = wire
                packets.append(self._cooldown(10, now=now, r_wire=wire))
        if not self.channel:
            packets.extend(self.ENERGY.tick(self, now))
        return packets + super().update(now)

    def handle(self, message, payload):
        if message != 514 or len(payload) != 8:
            return super().handle(message, payload)
        scene_id, x, y = struct.unpack('<Ihh', payload)
        dest = x, y
        release = dest == (-1, -1)
        if scene_id != self.scene_id or not (release or self._inside(dest)):
            return []
        now = self.clock()
        packets = self.arena.tick(now)
        if self.channel and self.alive and self.arena.input_open(now, self):
            if release:
                packets.extend(self.interrupt(now))
            else:
                self.channel['aim'] = dest
        return packets

    def _push(self,target,dest,now,pairs,distance=240,stun_ms=0):
        if not target.alive or target.cc_immune(now):
            return []
        current=target.position_at(now)
        # Keep the old dash origin until its interrupted body has a legal stop.
        start=target.stop_position(now)
        finish=aimed(start,(start[0]+dest[0],start[1]+dest[1]),distance,fixed=True)
        wall=self.arena.geometry.wall_contact(start,finish,36)
        if wall is not None:
            finish=point_at(start,finish,max(0,wall-.00001))
        requested=finish
        if start!=current:
            target.position,target.motion=start,None
        packets=target.interrupt(now)
        if start!=current:
            packets.append(stop_move(target.scene_id,target.id,start))
        duration=target._set_motion(start,finish,480,now,kind=1)
        finish=target.motion[1]
        target.forced_until=now+duration
        cast=dict(target=target.id,target_generation=target.generation,generation=self.generation,
                  start=start,end=now+duration,previous=now,motion=target.motion,pairs=pairs,
                  stun_ms=stun_ms, wall=wall is not None or math.dist(finish,requested)>.1)
        self._queue(now+min(20,duration),'luffy_push',cast)
        return packets+self._buff(320311,now,target.id,duration=duration)+self._buff(320321,now,target.id,duration=duration)+[scene(moves=(self._move_event(finish,480,1,target.id),))]

    def _event(self,now,kind,data):
        if kind == 'luffy_rush_expired':
            cast, = data
            return self._end_rush(cast['end']) if self.rush is cast else []
        if kind == 'luffy_elastic':
            cast, = data
            if self.punch is not cast or not self.alive:
                return []
            if super().blocked('attack', now) or self.skill_sealed(1, now):
                return self.interrupt(now)
            return self._elastic_punch(cast['start'], cast['dest'], now, cast['gear'])
        if kind == 'luffy_recover':
            cast, = data
            if self.punch is cast:
                self.punch = None
                return self.sync_speed(now)
            return []
        if kind == 'luffy_punch':
            cast, index = data
            if self.channel is not cast or not self.alive:
                return []
            if self.skill_sealed(2, now) or super().blocked('attack', now):
                return self.interrupt(now)
            profile = GEARS[cast.get('gear', 0)]
            legacy = 'begin' not in cast
            previous_hold = not legacy and 'hits' not in cast
            hits = 5 if legacy else cast.get('hits', profile.channel_hits // 2)
            interval = profile.channel_ms // profile.channel_hits
            if not legacy:
                interval = (cast['end'] - cast['begin']) // hits
            if legacy:
                reach, angle, power = profile.channel_range, profile.channel_angle, D('.91')
                packets = []
            else:
                reach = profile.channel_start_range + (profile.channel_range - profile.channel_start_range) * index / hits
                angle = profile.channel_start_angle + (profile.channel_angle - profile.channel_start_angle) * index / hits
                power = cast.get('hit_power', profile.channel_power * 2)
                cost = (self.MAX_MP * index // hits) - (self.MAX_MP * (index - 1) // hits)
                packets = self.ENERGY.modify(self, -cost)
            start, dest = self._gatling_axis(cast, now)
            cast['direction'] = (dest[0] - start[0], dest[1] - start[1])
            impact_packets = []
            strikes = []
            previous_streaks = cast.get('streaks', {})
            streaks = cast['streaks'] = {}
            heavy_gear = cast.get('gear', 0) >= GATLING_CC_FROM_GEAR
            landed = False
            for target in enemies(self, area=True):
                position = target.position_at(now)
                if in_cone(position, start, dest, reach, angle):
                    muzzle = self._attack_muzzle(start, position, cast.get('gear', 0))
                    strikes.append(self._skill_event(GATLING_HIT, muzzle, position, target.id))
                    target_key = target.id, target.generation
                    penetration = previous_streaks.get(target_key, D(0))
                    damage_packets, hit = self.damage(cast['power'] * power, now, target=target,
                                                      lifesteal=GATLING_LIFESTEAL, penetration_bonus=penetration)
                    impact_packets.extend(damage_packets)
                    if hit:
                        streaks[target_key] = min(GATLING_MAX_PENETRATION, penetration + GATLING_PENETRATION_PER_HIT)
                        landed = landed or self._hostile_damage(target)
                    if self.arena.pk and self.arena.pk['finished']:
                        break
                    if heavy_gear:
                        # Gear 3/4: slow every punch; 25% chance per punch of a light stun.
                        if target.alive and not target.cc_immune(now):
                            impact_packets.extend(self._buff(GATLING_SLOW, now, target.id, duration=GATLING_SLOW_MS))
                            if self.arena.rng.random() < GATLING_STUN_CHANCE:
                                impact_packets.extend(self._buff(HAKI_STUN, now, target.id, duration=GATLING_STUN_MS))
                    # Space lasts longer, with recovery gaps between roots so the
                    # same energy bar does not hold a target for twice as long.
                    elif index < hits and (legacy or previous_hold or index % 2):
                        impact_packets.extend(self._buff(320211, now, target.id, duration=interval))
            if not strikes:
                origin, endpoint = self._attack_line(start, dest, cast.get('gear', 0), reach)
                strikes.append(self._skill_event(GATLING_HIT, origin, endpoint))
            packets.append(scene(skills=strikes))
            packets.extend(impact_packets)
            if landed and self.alive:
                packets.extend(self._gatling_refund(now))
            if index == hits or not self.mp:
                packets.extend(self.interrupt(now))
            return packets
        if kind=='luffy_push':
            cast,=data
            target=self.arena.actors.get(cast['target'])
            if not target or not target.alive or target.generation!=cast['target_generation']:
                return []
            if target.motion!=cast['motion']:
                # A water wall may truncate an in-progress push. Use its new
                # endpoint and stop time, never continue the old collision path.
                if (target.motion and target.motion_kind==1 and target.motion[3]<=cast['end']
                        and target.has_buff(320311,now) and accept_water_reclip(target,cast)):
                    cast['motion']=target.motion
                    cast['previous']=max(cast['previous'],target.motion[2])
                    cast['end']=target.motion[3];cast['wall']=True
                else:
                    return target.remove_buff(320311,now)+target.remove_buff(320321,now)
            start,end=target.position_at(cast['previous']),target.position_at(now)
            contacts=[]
            for other in self.arena.actors.values():
                pair=tuple(sorted(((target.id,target.generation),(other.id,other.generation))))
                if other is target or not other.alive or other.is_untargetable() or pair in cast['pairs']:
                    continue
                hit=actor_contact(start,end,other,cast['previous'],now,radius=72)
                if hit is not None:
                    contacts.append((hit,other.id,other,pair))
            if contacts or now>=cast['end']:
                packets=[]
                other=None
                if contacts:
                    hit,_,other,pair=min(contacts,key=lambda v:v[:2]);cast['pairs'].add(pair)
                    target.position=target.move_destination(start,point_at(start,end,hit))
                else:
                    target.position=end
                target.motion=None;target.forced_until=now
                packets.extend(target.remove_buff(320311,now)+target.remove_buff(320321,now))
                packets.append(scene(moves=(self._move_event(target.position,0,5,target.id),)))
                if contacts or cast['wall']:
                    amount=target.max_hp*D('.05')
                    victims=[target]+([other] if other and other.camp!=self.camp else [])
                    for victim in victims:
                        packets.extend(self._buff(320411,now,victim.id))
                        packets.extend(self.damage(amount,now,target=victim)[0])
                elif cast.get('stun_ms'):
                    packets.extend(self._buff(320411, now, target.id, duration=cast['stun_ms']))
                return packets
            cast['previous']=now
            self._queue(min(now+20,cast['end']),kind,cast)
            return []
        return super()._event(now,kind,data)

    def _gatling_axis(self, cast, now):
        start = self.position_at(now)
        dest = cast.get('aim', cast['dest'])
        if start == dest:
            dx, dy = cast.get('direction', (cast['dest'][0] - cast['start'][0], cast['dest'][1] - cast['start'][1]))
            dest = start[0] + dx, start[1] + dy
        return start, dest

    def _attack_muzzle(self, start, dest, gear):
        distance = MUZZLE[gear] if gear else BASE_MUZZLES.get(self.info.get('tank_ext'), MUZZLE[0])
        return aimed(start, dest, distance, fixed=True)

    def _attack_line(self, start, dest, gear, reach):
        return self._attack_muzzle(start, dest, gear), aimed(start, dest, reach, fixed=True)

    def _elastic_punch(self, start, dest, now, gear, *, borrowed=False):
        profile = GEARS[gear]
        origin, endpoint = (start, dest) if borrowed else self._attack_line(start, dest, gear, profile.punch_range)
        packets = []
        contact = 0
        power = self.combat_stat('iAttack', now)
        pairs = set()
        struck = 0
        for target in enemies(self, area=True):
            if in_strip(target.position_at(now), start, dest, profile.punch_range, profile.punch_width):
                contact = contact or target.id
                struck += bool(self._hostile_damage(target))
                packets.extend(self.damage(power * (D('1.24') if borrowed else profile.punch_power), now, target=target)[0])
                if self.arena.pk and self.arena.pk['finished']:
                    break
                packets.extend(self._push(target, (dest[0] - start[0], dest[1] - start[1]), now, pairs,
                                          profile.push, 0 if borrowed else profile.punch_stun_ms))
        if struck and not borrowed and self.cooldowns[2] > now:
            cut = min(struck * PUNCH_ULT_REFUND_MS, PUNCH_ULT_REFUND_MAX_MS)
            self.cooldowns[2] = max(now, self.cooldowns[2] - cut)
            packets.append(self._cooldown(2, now=now))
        return [scene(skills=(self._skill_event(PUNCH, origin, endpoint, contact),))] + packets

    def _cast_r(self, start, now):
        skill, count, end = self.r_action(now)
        if count == 0 or end > now:
            return []
        if skill == EVOLUTION:
            previous = FORM_MARKERS[self.gear]
            self.info['luffy_gear'] = self.gear + 1
            packets = super().remove_buff(previous, now) if previous else []
            packets.extend(self.evolution_presentation(now))
        else:
            self.haki_gear = self.gear
            self.cooldowns[10] = now + self.skill_cooldown(HAKI_COOLDOWN, 10)
            packets = self._buff(HAKI_MARKERS[self.gear], now, duration=HAKI_MS)
            if self.gear == 3:
                for target in enemies(self, area=True):
                    if self._hostile_damage(target) and math.dist(start, target.position_at(now)) <= SHOCKWAVE_RADIUS:
                        packets.extend(self._buff(HAKI_STUN, now, target.id, duration=SHOCKWAVE_MS))
        self.r_wire = self.r_action(now)
        return packets + [self._cooldown(10, now=now, r_wire=self.r_wire), self._cooldown(0, now=now),
                          scene(skills=(self._skill_event(skill, start, start),))]

    def _cast_rush(self, start, dest, now):
        if self.rush:
            if now >= self.rush['end']:
                return self._end_rush(self.rush['end'])
            if now < self.rush['finish']:
                return []
            profile = self.profile
            body, stopped = prepare_displacement(self, now, interrupt=False, cancel_motion=True)
            self.punch = dict(start=body, dest=(body[0] + dest[0] - start[0], body[1] + dest[1] - start[1]), gear=self.gear)
            impact = now + profile.windup_ms
            self._queue(impact, 'luffy_elastic', self.punch)
            self._queue(impact + profile.recovery_ms, 'luffy_recover', self.punch)
            return self._end_rush(now) + stopped + self.sync_speed(now)
        profile = self.profile
        endpoint = aimed(start, dest, profile.dash_range, fixed=True)
        duration = self._set_motion(start, endpoint, profile.dash_speed, now, kind=1)
        self.forced_until = now + duration
        self.rush = dict(end=now + RECAST_MS, finish=now + duration)
        self._queue(self.rush['end'], 'luffy_rush_expired', self.rush)
        return [self._cooldown(1, now=now), scene(
            moves=(self._move_event(self.motion[1], profile.dash_speed, 1),),
            skills=(self._skill_event(DASH, start, self.motion[1]),),
        )]

    def cast(self, slot, start, dest, target_id, now):
        if getattr(self, '_session', None):
            if slot != 1 or self.blocked('attack', now) or self.skill_sealed(slot, now) or self.cooldowns[1] > now:
                return []
            if start == dest or not self._inside(dest):
                return []
            self.cooldowns[1] = now + self.skill_cooldown(RUSH_COOLDOWN, 1)
            return [self._cooldown(1)] + self._elastic_punch(start, dest, now, 0, borrowed=True)
        if (slot not in self.SLOT_SKILLS or not self.alive or self.forced_until > now
                or self.blocked('attack', now) or self.skill_sealed(slot, now)):
            return []
        if slot == 10:
            return self._cast_r(self.position_at(now), now)
        if self.cooldowns[slot] > now or start == dest or not self._inside(dest):
            return []
        if slot == 1:
            return self._cast_rush(start, dest, now)
        power = self.combat_stat('iAttack', now)
        profile = self.profile
        if slot == 0:
            haki = self.haki_active(now)
            template = HAKI_BASICS[self.gear] if haki else BASIC_TEMPLATES[self.gear]
            blast_radius = BASIC_SPLASH_RADIUS[self.gear]
            self.cooldowns[0] = now + self.skill_cooldown(self.fire_interval(now), 0)
            return [self._cooldown(0, now=now)] + self.shoot(
                template, start, dest, now, power * profile.basic_power, school='physical', basic=True,
                speed_multiplier=profile.basic_speed, projectile_radius=profile.basic_radius + (7 if haki else 0),
                splash=(blast_radius, BASIC_SPLASH_POWER) if blast_radius else None,
            )
        if self.mp < self.MAX_MP // profile.channel_hits:
            return []
        self.cooldowns[2] = now + self.skill_cooldown(SPACE_COOLDOWN, 2)
        body, handoff = prepare_displacement(self, now, interrupt=False, cancel_motion=True)
        dest = (body[0] + dest[0] - start[0], body[1] + dest[1] - start[1])
        start = body
        duration = profile.channel_ms
        self.channel = dict(start=start, dest=dest, power=power, gear=self.gear,
                            generation=self.generation, begin=now, end=now + duration,
                            hits=profile.channel_hits, hit_power=profile.channel_power)
        muzzle, endpoint = self._attack_line(start, dest, self.gear, profile.channel_range)
        packets = [self._cooldown(2, now=now)] + self._buff(CHANNEL_MARKER, now, duration=duration)
        packets.append(scene(skills=(self._skill_event(SPACE, muzzle, endpoint, ready=1),)))
        for index in range(1, profile.channel_hits + 1):
            self._queue(now + index * duration // profile.channel_hits, 'luffy_punch', self.channel, index)
        return packets + self.sync_speed(now) + handoff
