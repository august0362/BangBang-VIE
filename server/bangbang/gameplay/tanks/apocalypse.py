"""Apocalypse: bounded pellet budget, timed bursts and non-lethal recovery."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.persistence.template_repo import table_row
from bangbang.engine.collision import actor_contact, circle_contact, point_at
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props, scene
from bangbang.gameplay.tanks._melee_common import aimed, enemies, in_cone, in_strip, piercing_step, prepare_displacement

BASIC_DAMAGE = D('1.4')
SLOTS = {0:346100, 1:346201, 2:346301, 10:346401}

E_RANGE = 480
E_WIDTH = 96
E_CLOSE_RADIUS = 100
E_DAMAGE = D('1.65')
E_PUSH_DIST = 280
E_PUSH_SPEED = 900
E_SLOW_MS = 1200

R_RANGE = 720
R_ANGLES = (-16, -8, 0, 8, 16)
R_PELLET_MULT = D('1.5')
R_CAP_MULT = D('2.6')
R_SLOW_MS = 1600
R_REVEAL_BUFF = 346402
R_REVEAL_MS = 4000

ULT_MIN_RANGE = 840
ULT_SPEED = 1500
ULT_HIT_RADIUS = 28
ULT_EXPLOSION_RADIUS = 170
ULT_ZONE_DURATION_MS = 8000
ULT_ZONE_TICK_MS = 500
ULT_ZONE_RADIUS = ULT_EXPLOSION_RADIUS
ULT_ZONE_TICK_MULT = D('0.18')
ULT_SCALE_DIST = 1800
ULT_MIN_MULT = D('2.00')
ULT_MAX_MULT = D('6.90')
ULT_MIN_STUN_MS = 400
ULT_MAX_STUN_MS = 1000


def map_edge_run(start, dest, width, height) -> float:
    """Distance from start along the aim ray to the edge of the map, at least ULT_MIN_RANGE."""
    length = math.dist(start, dest)
    if not length:
        return float(ULT_MIN_RANGE)
    edges = []
    for a, b, size in zip(start, dest, (width, height)):
        step = (b - a) / length
        if step > 0:
            edges.append((size - a) / step)
        elif step < 0:
            edges.append(-a / step)
    return max(float(ULT_MIN_RANGE), min(edges) if edges else float(ULT_MIN_RANGE))


def ult_damage_mult(distance: float) -> D:
    ratio = min(D('1'), max(D('0'), D(str(distance))) / D(ULT_SCALE_DIST))
    return ULT_MIN_MULT + (ULT_MAX_MULT - ULT_MIN_MULT) * ratio


def ult_stun_ms(distance: float) -> int:
    ratio = min(1.0, max(0.0, float(distance)) / ULT_SCALE_DIST)
    return round(ULT_MIN_STUN_MS + (ULT_MAX_STUN_MS - ULT_MIN_STUN_MS) * ratio)


class ApocalypseActions(TankActions):
    def __init__(self, *args):
        super().__init__(*args)
        self.ready = None
        self.burst_count = 0
        self.passive_ready_at = 0

    def _cooldown(self, slot, changed=False):
        body = props(SLOTS[slot], slot, -1, self.cooldowns[slot])
        return (1579, body) if changed and self.id==1 else (1572, body+struct.pack('<I', self.id))

    def on_spawn(self, now):
        self.ready = None
        self.burst_count = self.passive_ready_at = 0
        self._queue(now+3000, 'apoc_reload', self.generation)
        packets = []
        for template in (346101,346102,346103): packets.extend(self._buff(template, now))
        return packets

    def blocked(self, action, now):
        return bool(self.ready) or super().blocked(action, now)

    def _speed(self, now):
        return 0 if self.ready else super()._speed(now)

    def interrupt(self, now):
        packets = []
        if self.ready:
            packets.append((1583, struct.pack('<II', self.id, self.ready['skill'])))
            self.ready = None
        return packets+self.sync_speed(now)

    def on_control(self, source, template, now):
        return self.interrupt(now) if table_row('BuffTemplate_table.xml', nBuffId=template)['nEffectType'] in ('30','35','66') else []

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        if not self.alive or hit.hp_loss <= 0 or self.hp >= self.max_hp/2 or now < self.passive_ready_at:
            return []
        # Set the cooldown before healing/cleansing can invoke other hooks.
        self.passive_ready_at = now+30000
        packets = self.cleanse(now)+self._buff(346112, now)+self._buff(346113, now, duration=30000)
        packets.extend(self.restore_hp(self.max_hp*D('.1'), now))
        for tick in range(1,6): self._queue(now+1000*tick, 'apoc_heal', self.generation)
        return packets

    def _pellet(self, flight, target, now):
        cast = flight['context']
        key = target.id, target.generation
        used = cast['budget'].get(key, D(0))
        raw = min(flight['raw'], max(D(0), cast['power']*R_CAP_MULT-used))
        cast['budget'][key] = used+raw
        return (self.damage(raw, now, target=target, basic=True)[0]
                + self._buff(346201, now, target.id, duration=R_SLOW_MS)
                + self._buff(R_REVEAL_BUFF, now, target.id, duration=R_REVEAL_MS))

    def _launch_ult_missile(self, start, dest, now, power):
        distance = map_edge_run(start, dest, self.arena.geometry.width, self.arena.geometry.height)
        end = aimed(start, dest, distance, fixed=True)
        launch_speed_factor = max(0.01, float(1 + self.attr_bonus((37,), now)))
        speed = max(1, round(ULT_SPEED * launch_speed_factor))
        duration = max(1, round(distance * 1000 / speed))
        ident = self._new_id(2)
        packet = scene(fires=(struct.pack('<IIhhhhhI', ident, self.id, *start, *end, speed, 346301),))
        flight = dict(
            kind='bullet', id=ident, start=start, end=end, begin=now,
            finish=now + duration, previous=now, raw=power, school='physical', basic=False,
            template=346301, proc=False, source_generation=self.generation,
            target=None, target_generation=None, pos=start, speed=speed,
            attacker_ap=self.combat_stat('iAttack', now), lifesteal=0, reflected=False,
            power=power, hits=set(), through_walls=True,
            projectile_radius=ULT_HIT_RADIUS,
            attack_key=(self.id, self.generation, 346301, ident),
        )
        self._queue(min(now + 20, flight['finish']), 'flight', flight)
        return [packet]

    def _flight(self, flight, now):
        if flight['template'] == 346401:
            return piercing_step(self, flight, now, self._pellet, pierce=False)
        if flight['template'] != 346301:
            return super()._flight(flight, now)
        start = point_at(flight['start'], flight['end'], (flight['previous']-flight['begin'])/(flight['finish']-flight['begin']))
        end = point_at(flight['start'], flight['end'], min(1, (now-flight['begin'])/(flight['finish']-flight['begin'])))
        radius = 36 + flight.get('projectile_radius', ULT_HIT_RADIUS)
        contacts = [(h,t.id,t) for t in enemies(self)
                    if (h := actor_contact(start,end,t,flight['previous'],now,radius)) is not None]
        if contacts:
            h, _, target = min(contacts, key=lambda row:row[:2])
            prev_flight = getattr(self.arena, 'current_flight', None)
            self.arena.current_flight = flight
            try:
                blocked = self.projectile_blocked(target, now)
            finally:
                self.arena.current_flight = prev_flight
            if blocked:
                return [scene(expired_bullets=(struct.pack('<I', flight['id']),))]
            pos = tuple(round(v) for v in point_at(start,end,h))
            travel = math.dist(flight['start'], pos)
            raw = flight['raw'] * ult_damage_mult(travel)
            stun_ms = ult_stun_ms(travel)
            ident, packet = self.add_object(346302, pos)
            zone_end = now + ULT_ZONE_DURATION_MS
            self._queue(zone_end, 'object_expire', ident)
            self._queue(now + ULT_ZONE_TICK_MS, 'apoc_ult_zone', self.generation, ident, pos, flight['raw'], zone_end)
            packets = [packet, scene(blown_bullets=(struct.pack('<I', flight['id']),))]
            for enemy in enemies(self, area=True):
                if math.dist(pos,enemy.position_at(now)) <= ULT_EXPLOSION_RADIUS:
                    packets.extend(self.damage(raw, now, target=enemy)[0])
                    packets.extend(self._buff(346303, now, enemy.id, duration=stun_ms))
            return packets
        if now >= flight['finish']:
            return [scene(expired_bullets=(struct.pack('<I', flight['id']),))]
        flight['previous'] = now
        self._queue(min(now+20,flight['finish']), 'flight', flight)
        return []

    def _event(self, now, kind, data):
        if kind == 'apoc_reload':
            if not self.alive or self.generation != data[0]: return []
            self._queue(now+3000, kind, self.generation)
            return self._buff(346121, now)
        if kind == 'apoc_heal':
            return self.restore_hp(self.max_hp*D('.04'), now) if self.alive and self.generation == data[0] else []
        if kind == 'apoc_ult_zone':
            _generation, ident, pos, power, end_at = data
            if now > end_at or ident not in self.arena.objects:
                return []
            packets = []
            tick_raw = power * ULT_ZONE_TICK_MULT
            for enemy in enemies(self, area=True):
                if math.dist(pos, enemy.position_at(now)) <= ULT_ZONE_RADIUS:
                    packets.extend(self.damage(tick_raw, now, target=enemy, school='physical', basic=False, periodic=True)[0])
            if now + ULT_ZONE_TICK_MS <= end_at:
                self._queue(now + ULT_ZONE_TICK_MS, 'apoc_ult_zone', _generation, ident, pos, power, end_at)
            return packets
        if kind == 'apoc_burst':
            cast, = data
            if not self.alive or self.generation != cast['generation'] or self.blocked('attack',now) or self.skill_sealed(0,now): return []
            start = self.position_at(now)
            dest = start[0]+cast['direction'][0], start[1]+cast['direction'][1]
            return self.shoot(346100, start, dest, now, cast['power']*BASIC_DAMAGE, school='physical',
                              basic=True, speed_multiplier=1.5, proc=True)
        if kind == 'apoc_cast':
            cast, = data
            if self.ready is not cast or not self.alive or self.generation != cast['generation']: return []
            self.ready = None
            start, dest = self.position_at(now), cast['dest']
            packets = self.sync_speed(now)
            self.burst_count = 2
            packets.extend(self._buff(346131,now)+self._buff(346132,now))
            if cast['slot'] == 1:
                packets.append(scene(skills=(self._skill_event(346201,start,dest),)))
                aim_dx, aim_dy = dest[0]-start[0], dest[1]-start[1]
                for target in enemies(self,area=True):
                    tpos = target.position_at(now)
                    tdx, tdy = tpos[0]-start[0], tpos[1]-start[1]
                    in_close = math.dist(start, tpos) <= E_CLOSE_RADIUS and (tdx*aim_dx + tdy*aim_dy) >= 0
                    if in_strip(tpos,start,dest,E_RANGE,E_WIDTH) or in_close:
                        packets.extend(self.damage(cast['power']*E_DAMAGE,now,target=target)[0])
                        packets.extend(self._buff(346203,now,target.id))
                        packets.extend(self._buff(346201,now,target.id,duration=E_SLOW_MS))
                        if target.alive and not target.cc_immune(now):
                            pos,stopped = prepare_displacement(target,now,interrupt=False)
                            packets.extend(stopped)
                            push_ref = pos if pos != start else dest
                            if pos == start:
                                pushed = aimed(start, dest, E_PUSH_DIST, fixed=True)
                            else:
                                pushed = aimed(start, push_ref, math.dist(start, push_ref) + E_PUSH_DIST, fixed=True)
                            target._set_motion(pos,target.arena.clip_motion(pos,pushed,now),E_PUSH_SPEED,now,kind=1)
                            target.forced_until = target.motion[3]
                            packets.append(scene(moves=(target._move_event(target.motion[1],E_PUSH_SPEED,1),)))
                packets.extend(self._buff(346204,now))
            elif cast['slot'] == 10:
                angle = math.atan2(dest[1]-start[1],dest[0]-start[0])
                for degree in R_ANGLES:
                    endpoint = (round(start[0]+R_RANGE*math.cos(angle+math.radians(degree))),round(start[1]+R_RANGE*math.sin(angle+math.radians(degree))))
                    packets.extend(self.shoot(346401,start,endpoint,now,cast['power']*R_PELLET_MULT,school='physical',basic=True,
                                              through_walls=True,context=cast))
            else:
                packets.extend(self._launch_ult_missile(start, dest, now, cast['power']))
            return packets
        return super()._event(now,kind,data)

    def cast(self, slot, start, dest, target_id, now):
        if slot not in SLOTS or start == dest or self.blocked('attack',now) or self.skill_sealed(slot,now) or now < self.cooldowns[slot]: return []
        power = self.combat_stat('iAttack',now)
        self.cooldowns[slot] = now+self.skill_cooldown({0:self.fire_interval(now),1:6000,2:25000,10:8000}[slot], slot)
        if slot == 0:
            packets = self.shoot(346100,start,dest,now,power*BASIC_DAMAGE,school='physical',basic=True,speed_multiplier=1.5)
            burst = False
            if self.has_buff(346131,now) and self.burst_count:
                self.burst_count -= 1
                burst = True
                if not self.burst_count: packets.extend(self.remove_buff(346131,now)+self.remove_buff(346132,now))
            elif self.has_buff(346121,now):
                burst = True
                packets.extend(self.remove_buff(346121,now))
            if burst:
                cast = dict(power=power,direction=(dest[0]-start[0],dest[1]-start[1]),generation=self.generation)
                for delay in (100,200): self._queue(now+delay,'apoc_burst',cast)
            return packets+[self._cooldown(0)]
        body,stopped = prepare_displacement(self,now,interrupt=False,cancel_motion=True)
        self.position,self.motion = body if stopped else start,None
        self.ready = dict(slot=slot,skill=SLOTS[slot],dest=dest,power=power,generation=self.generation,budget={})
        self._queue(now+100,'apoc_cast',self.ready)
        return [scene(skills=(self._skill_event(SLOTS[slot],start,dest,ready=1),)),self._cooldown(slot)]+self.sync_speed(now)+stopped
