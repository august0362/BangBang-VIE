"""Phoenix: finite trails, one burn clock and shield-gated rebirth."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.collision import actor_contact, point_at
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props,scene
from bangbang.gameplay.tanks._melee_common import prepare_displacement
from bangbang.persistence.template_repo import PHOENIX_RECAST_MS

SLOTS = {0:334010,1:334021,2:334031,10:334041}
MAX_DASHES = len(PHOENIX_RECAST_MS) + 1
# How early a player may aim the next dash, measured back from landing.
EARLY_PRESS_MS = (240, 160, 100, 60, 40)
DASH_HIT_RADIUS = 60
BURN_MS = 2000
CHAIN_BURN_MS = 4000
DASH_BUFF = 334233
DASH_BONUS_PER_STACK = D('.05')
EGG_MS = 2500
EGG_SHIELD_MS = 2600
# Armor plus the egg's reduction already reach the shared 80% cap, so only the shield makes it tougher.
EGG_SHIELD_HP_RATIO = D('.6')
EGG_SHIELD_MIN_RATIO = D('.25')


class PhoenixDashBuff:
    """The active E buff belongs to the caster, including a copied dash."""
    def _dash_bonus(self, now):
        if not self.has_buff(DASH_BUFF, now):
            return D(0)
        return DASH_BONUS_PER_STACK * self.buff_stacks[DASH_BUFF]

    def bonus_lifesteal(self, target, now, *, basic=False, school='physical', reflected=False, periodic=False):
        if reflected or getattr(target, 'ordinary_obstacle', False) or target.info.get('map_object'):
            return D(0)
        return self._dash_bonus(now)

    def incoming_cc_duration(self, row, effect, template, duration, now):
        return max(1, round(duration * (1 - self._dash_bonus(now))))


class PhoenixActions(PhoenixDashBuff, TankActions):
    def __init__(self,*args):
        super().__init__(*args)
        self.dash = self.egg = None
        self.e_second_until = 0
        self.e_next_dash = 2
        self.burns,self.trail_hits = {},{}

    def _early_press_at(self):
        if not self.dash or self.dash['step'] >= MAX_DASHES:
            return 0
        return self.dash['end'] - EARLY_PRESS_MS[self.dash['step'] - 1]

    def _cooldown(self,slot,changed=False):
        if slot == 1 and self.dash:
            # E has no charges. Its spare timestamp tells the hotbar when to accept a tap.
            body = props(SLOTS[1], 1, next_charge=self._early_press_at())
        elif slot == 1 and self.e_second_until > self.clock():
            body = props(334023, 1)
        else:
            body = props(SLOTS[slot], slot, end=self.cooldowns[slot])
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def on_spawn(self,now):
        return self._buff(334101,now)+[self._cooldown(1,True)]

    def _speed(self,now):
        return 0 if self.egg or self.dash else super()._speed(now)

    def blocked(self,action,now):
        return bool(self.egg or self.dash) or super().blocked(action,now)

    def _burn(self, target, now, *, step=0):
        if not target.alive or target.reject_buff({'nEffectType': '201'}, self, now):
            return []
        key = target.id, target.generation
        mark = self.burns.get(key)
        if mark and (mark['end'] < now or target.buff_versions.get(334111) != mark['version']):
            mark = None

        # Each flight has a fixed tier even if it hits a new enemy. Other skills
        # and ground fire refresh the same clock without lowering or raising its tier.
        tier = min(4, max(step, mark.get('tier', 1) if mark else 1))
        duration = CHAIN_BURN_MS if step >= 2 else BURN_MS
        if mark:
            duration = max(duration, mark['end'] - now)
        packets = self._buff(334111, now, target.id, duration=duration, stacks=tier, refresh=True)
        if not target.has_buff(334111, now) or target.buff_sources.get(334111) != self.id:
            return packets
        packets.extend(self._buff(334112, now, target.id, duration=duration, refresh=True))
        if not mark:
            mark = dict(target=target.id, target_generation=target.generation)
            self.burns[key] = mark
            self._queue(now + 1000, 'phoenix_burn', mark)
        mark.update(end=now + duration, version=target.buff_versions[334111], tier=tier)
        return packets

    def _dash_refund(self, step, now):
        packets = []
        for slot in ((2,) if step == 5 else (2, 10)):
            remaining = self.cooldowns[slot] - now
            if remaining > 0:
                self.reduce_cooldown(slot, round(remaining * D('.25')) if step == 5 else remaining, now)
                packets.append(self._cooldown(slot))
        return packets

    def _hurt(self, target, raw, now, *, periodic=False, step=0):
        packets, _ = self.damage(raw, now, target=target, school='energy', periodic=periodic)
        if target.alive:
            packets.extend(self._burn(target, now, step=step))
        return packets

    def _finish_chain(self, now):
        self.e_second_until = 0
        self.cooldowns[1] = now + self.skill_cooldown(6000, 1)
        packets = self.remove_buff(334232, now)
        return packets + [self._cooldown(1, True), self._cooldown(1)]

    def _end_dash(self, now, *, landed=False):
        cast = self.dash
        if not cast:
            return []
        self.dash = None
        self.position,self.motion,self.forced_until = self.position_at(now),None,now
        packets = [scene(moves=(self._move_event(self.position,0,5),))]
        for t in (334210,334211,334212,334252,334261):
            packets.extend(self.remove_buff(t,now))
        if landed and self.alive and cast['step'] < MAX_DASHES and any(cast['hits'].values()):
            window = PHOENIX_RECAST_MS[cast['step'] - 1]
            self.e_next_dash = cast['step'] + 1
            self.e_second_until = now + window
            # Resolve at the landing timestamp, even when a tick spans the entire 20 ms grant.
            if 'next_dest' in cast:
                packets.extend(self.cast(1, self.position, cast['next_dest'], 0, now))
                if self.dash:
                    return packets
            self._queue(self.e_second_until, 'phoenix_expire')
            packets.extend(self._buff(334232, now, duration=window))
            packets.extend((self._cooldown(1, True), self._cooldown(1)))
        else:
            packets.extend(self._finish_chain(now))
        return packets+self.sync_speed(now)

    def _end_egg(self,now,*,success=False):
        cast,self.egg = self.egg,None
        if not cast:
            return []
        packets = self.remove_object(cast['id'])
        for t in (334301,334303,334304,334305,334307):
            packets.extend(self.remove_buff(t,now))
        packets.append(self.shield_packet(now))
        if success and self.alive:
            packets.extend(self.commit_hp(self.max_hp, now))
            packets.extend(self._buff(334333,now))
            self.cooldowns[1] = self.cooldowns[10] = now
            if self.e_second_until:
                self.e_second_until = 0
                packets.extend(self.remove_buff(334232, now))
                packets.append(self._cooldown(1, True))
            packets.extend((self._cooldown(1),self._cooldown(10)))
            for target in list(self.arena.actors.values()):
                if target.alive and target.camp!=self.camp and math.dist(cast['pos'],target.position_at(now))<=288:
                    packets.extend(self._buff(334332,now,target.id))
        else:
            packets.extend(self._buff(334321,now))
        return packets+self.sync_speed(now)

    def on_shield_break(self,template,now):
        if template==334304:
            if self.egg:
                self.egg['broken'] = True
            return self._end_egg(now)
        return []

    def interrupt(self,now):
        packets = self._end_dash(now)
        if self.e_second_until:
            packets.extend(self._finish_chain(now))
        if not self.alive:
            packets.extend(self._end_egg(now))
        return packets

    def update(self,now):
        self.trail_hits = {k:v for k,v in self.trail_hits.items() if v['end']>now}
        return super().update(now)

    def _event(self,now,kind,data):
        if kind == 'phoenix_expire':
            # A consumed grant must never start a cooldown during another dash.
            return self._finish_chain(now) if now == self.e_second_until else []
        if kind == 'phoenix_burn':
            mark, = data
            key = mark['target'], mark['target_generation']
            if self.burns.get(key) is not mark:
                return []
            target = self.arena.actors.get(mark['target'])
            if (now > mark['end'] or not target or not target.alive
                    or target.generation != mark['target_generation']
                    or target.buff_versions.get(334111) != mark['version']):
                del self.burns[key]
                return []
            # Keep the same one-second rhythm even if a refresh arrives between
            # the last full tick and expiry. A late check never deals extra damage.
            if now < mark['end']:
                self._queue(now + 1000, kind, mark)
            else:
                del self.burns[key]
            hp_ratio = D('.01') if mark.get('tier', 1) >= 3 else D('.005')
            raw = self.combat_stat('iAttack', now) * D('.03') + target.max_hp * hp_ratio
            return self.damage(raw, now, target=target, school='energy', periodic=True)[0]
        if kind=='phoenix_dash':
            cast, = data
            if self.dash is not cast or not self.alive:
                return []
            if not self.motion:
                return self._end_dash(now)
            start,end = self.position_at(cast['previous']),self.position_at(now)
            packets = []
            for target in list(self.arena.actors.values()):
                key = target.id, target.generation
                if (key in cast['hits'] or not target.alive or target.camp == self.camp
                        or target.is_untargetable()):
                    continue
                if actor_contact(start, end, target, cast['previous'], now, DASH_HIT_RADIUS) is None:
                    continue
                # Track all contacts for damage, but hitting scenery never grants a recast.
                cast['hits'][key] = not (getattr(target, 'ordinary_obstacle', False)
                                         or target.info.get('map_object'))
                step = cast['step'] if cast['hits'][key] else 0
                if step >= 5 and not cast.get('refunded'):
                    cast['refunded'] = True
                    packets.extend(self._dash_refund(step, now))
                packets.extend(self._hurt(target, cast['power'] * D('1.38'), now, step=step))
                if self.dash is not cast or not self.alive:
                    return packets
            if now >= cast['end']:
                return packets + self._end_dash(now, landed=True)
            cast['previous'] = now
            self._queue(min(now+20,cast['end']),kind,cast)
            return packets
        if kind=='phoenix_trail_create':
            cast, = data
            if self.dash is not cast or not self.alive:
                return []
            pos = self.position_at(now)
            ident,packet = self.add_object(334241,pos)
            area = dict(id=ident,pos=pos,power=cast['power'],end=now+3000)
            self._queue(now+1000,'phoenix_trail',area)
            return [packet,scene(skills=(self._skill_event(334022,pos,pos,self.id),))]
        if kind=='phoenix_trail':
            cast, = data
            packets = []
            for target in list(self.arena.actors.values()):
                key = target.id,target.generation
                if target.alive and target.camp!=self.camp and math.dist(cast['pos'],target.position_at(now))<=72:
                    if self.trail_hits.get(key,{}).get('end',0)>now:
                        continue
                    self.trail_hits[key] = dict(end=now+1000)
                    packets.extend(self._buff(334251,now,target.id))
                    packets.extend(self._hurt(target,cast['power']*D('.91'),now,periodic=True))
            if now<cast['end']:
                self._queue(now+1000,kind,cast)
            else:
                packets.extend(self.remove_object(cast['id']))
            return packets
        if kind=='phoenix_egg':
            cast,index = data
            if self.egg is not cast or not self.alive:
                return []
            packets = []
            for target in list(self.arena.actors.values()):
                if target.alive and target.camp!=self.camp and math.dist(cast['pos'],target.position_at(now))<=288:
                    packets.extend(self._hurt(target,cast['power']*D('.88'),now,periodic=True))
                    packets.extend(self._buff(334312,now,target.id)+self._buff(334313,now,target.id))
            if self.egg is not cast or not self.alive:
                return packets
            if index==5:
                survived = (not cast['broken']) and (
                    any(s.shield_id=='334304' and s.remaining>0 for s in self.shields)
                    if cast['has_shield'] else True
                )
                return packets+self._end_egg(now,success=survived)
            return packets
        return super()._event(now,kind,data)

    def cast(self,slot,start,dest,target_id,now):
        if slot not in SLOTS or not self.alive or self.skill_sealed(slot,now) or self.egg:
            return []
        if slot == 1 and self.dash:
            opens = self._early_press_at()
            if (opens and opens <= now < self.dash['end'] and self._inside(dest)
                    and self.motion and dest != self.motion[1] and not super().blocked('attack', now)):
                self.dash.setdefault('next_dest', dest)
            return []
        if slot!=2 and self.blocked('attack',now):
            return []
        second = slot==1 and self.e_second_until>now
        if not second and self.cooldowns[slot]>now:
            return []
        if slot in (0,1) and (not self._inside(dest) or dest==start):
            return []
        power = self.combat_stat('iEgAtk',now)
        if slot != 1:
            self.cooldowns[slot] = now+self.skill_cooldown({0:self.fire_interval(now),2:25000,10:8000}[slot], slot)
        if slot==0:
            return self.shoot(334010,start,dest,now,power,school='energy',basic=True)+[self._cooldown(0)]
        packets = []
        if slot==1:
            if second:
                self.e_second_until = 0
                packets.extend(self.remove_buff(334232,now))
            dest = point_at(start,dest,432/math.dist(start,dest))
            origin,stopped = prepare_displacement(self,now,interrupt=False)
            origin = origin if stopped else start
            duration = self._set_motion(origin,dest,600,now,kind=3)
            self.forced_until = now+duration
            self.dash = dict(previous=now, end=now+duration, power=power, hits={},
                             step=self.e_next_dash if second else 1)
            if second:
                packets.append(self._cooldown(1,True))
            # Queue trail before the final movement tick at the same timestamp.
            for offset in range(144,duration+1,144):
                self._queue(now+offset,'phoenix_trail_create',self.dash)
            self._queue(now+min(20,duration),'phoenix_dash',self.dash)
            # A new chain starts at one even if the previous counter is still visible.
            packets.extend(self._buff(DASH_BUFF, now, stacks=self.dash['step']))
            for t in (334210,334261 if second else 334211,334212,334252):
                packets.extend(self._buff(t,now,duration=duration))
            packets.extend(stopped)
            packets.append(scene(skills=(self._skill_event(334023 if second else 334021,start,self.motion[1]),),
                                 moves=(self._move_event(self.motion[1],600,3),)))
        elif slot==10:
            packets.append(scene(skills=(self._skill_event(334041,start,start,self.id),)))
            for target in list(self.arena.actors.values()):
                if target.alive and target.camp!=self.camp and math.dist(start,target.position_at(now))<=192:
                    packets.extend(self._hurt(target,power*D('2.14'),now))
                    packets.extend(self._buff(334411,now,target.id)+self._buff(334412,now,target.id))
        else:
            packets.extend(self._end_dash(now))
            packets.extend(self._buff(334301,now))
            shield_hp = max(self.hp * EGG_SHIELD_HP_RATIO, self.max_hp * EGG_SHIELD_MIN_RATIO)
            ident,packet = self.add_object(334306,start)
            # Completion precedes shield timeout (2600 ms) so a hit at 2500 ms never falsely expires the egg shield.
            self.egg = dict(id=ident,pos=start,power=power,end=now+EGG_MS,has_shield=False,broken=False)
            for index in range(1,6):
                self._queue(now+index*500,'phoenix_egg',self.egg,index)
            for t in (334303,334305,334307):
                packets.extend(self._buff(t,now))
            packets.extend(self.add_shield(334304, shield_hp, now, duration=EGG_SHIELD_MS))
            self.egg['has_shield'] = any(s.shield_id=='334304' and s.remaining>0 for s in self.shields)
            packets.extend((packet,scene(skills=(self._skill_event(334031,start,start,self.id),))))
        return packets+[self._cooldown(slot)]+self.sync_speed(now)
