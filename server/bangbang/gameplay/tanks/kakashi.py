"""Kakashi's own kit. Copied skills are isolated from donor passives."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.persistence.template_repo import table_row
from bangbang.engine.collision import actor_contact, circle_contact, point_at
from bangbang.engine.combat_math import D
from bangbang.engine.viewers import human
from bangbang.network.combat_codecs import props, scene, stop_move
from bangbang.gameplay.tanks._melee_common import aimed, enemies, prepare_displacement
from bangbang.gameplay.tanks.phoenix import PhoenixDashBuff
from bangbang.gameplay.tanks.strange import StrangeShadow
from bangbang.gameplay.tanks.borrowing.kakashi_borrowing import BorrowedKits, KIEM_AP

SLOTS = {0:330100, 1:330201, 2:330301, 10:330401}
# Each charge is a blink-shock for 3 s. Unused, it becomes a plain
# shock, held until spent or death. From 5 shocks the storm covers Space until it
# is released: 5/10/15/20 shocks are tiers 1-4, each wider and stronger. It spends whole tiers, so fewer than 5 remain and Kamui is back.
BLINK_BUFF, SHOCK_BUFF, STUN_BUFF = 330111, 330112, 330145
BLINK_SKILL, SHOCK_SKILL, STORM_SKILL = 330141, 330161, 330321  # Storm tiers: 330321-330324.
SHOCK_MAX = 20
STORM_COST = 5
BLINK_LIFE = 3000
STUN_MS = 500
BLINK_STUN, SHOCK_STUN = .70, .25
SHOCK_RADIUS = 120
STORM_RADIUS_BY_TIER = (228, 288, 345.6, 414.72)
SHOCK_RANGE, STORM_RANGE = 480, 600  # User rule: both land on the chosen point.
FIRE_SLACK = 80  # Early arrival allowed to auto-fire, see cast().
SHOCK_POWER = D('.6')  # Plain shock only; the blink-shock keeps 100%.
SHOCK_LIFESTEAL = D('.15')  # Plain shock only, shown by DRAIN_MARK on each tank it drained.
DRAIN_MARK = 330214
KIEM_REACH = 380  # Bots only slash with a copied Kiem Ap when it can land.
STORM_POWER_BY_TIER = (D('3.15'), D('3.6'), D('4.32'), D('5.184'))  # 5, 10, 15, 20 shocks.
STORM_GUARD = 400  # A repeated Space packet must not open Kamui right after the storm.
# Scene items of kakashi_shock.js; storm tiers use the storm skill ids.
SHOCK_MARK, BLINK_MARK = 330161, 330162
STRIKE_MS = 60  # The marker must exist on the client before its removal plays the lightning.


class KakashiActions(BorrowedKits, PhoenixDashBuff, TankActions):
    HAS_MP_BAR = True
    MAX_MP = 200
    MP_REGEN = 6
    storm_until = 0

    def __init__(self, *args):
        super().__init__(*args)
        self.stats['iMp'] = str(self.MAX_MP)  # Initial HUD, respawns and reconnects.
        self.ready = self.dash = self.vanish = self.kamui = None
        self.passive_ready_at = 0
        self.borrowed = None
        self.copying = None
        self.borrow_sessions = {}
        self.borrow_serial = 0
        self.borrow_buff_owners = {}
        self.borrow_memory = {}
        self.shocks = 0
        self.blinks = []  # Each charge is dict(end=deadline); checkpoints rebase 'end'.

    def _cooldown(self, slot, changed=False):
        borrowed=self.borrowed_slot(slot,self.clock())
        if borrowed is not None:
            return (1579,borrowed) if changed and self.id==1 else (1572,borrowed+struct.pack('<I',self.id))
        skill,end = SLOTS[slot],self.cooldowns[slot]
        # A held charge shows as ready: a click does not wait for the fire interval.
        if slot==0 and self.blinks: skill,end = BLINK_SKILL,0
        elif slot==0 and self.shocks: skill,end = SHOCK_SKILL,0
        elif slot==2 and self.kamui: skill,end = 330311,self.kamui['begin']+1000
        elif slot==2 and self.storm_ready: skill,end = STORM_SKILL+self.shocks//STORM_COST-1,0
        body = props(skill,slot,-1,end)
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def _resource(self, amount):
        if not self.alive or self.in_stasis(): return []
        self.mp = min(self.MAX_MP,max(0,self.mp+amount))
        return [scene(mp=(struct.pack('<Ii',self.id,math.ceil(self.mp)),))]

    def on_spawn(self, now):
        self.mp = self.MAX_MP
        self.ready = self.dash = self.vanish = self.kamui = None
        self.passive_ready_at = 0
        self.borrowed = self.copying = None
        self.shocks,self.blinks = 0,[]
        self._queue(now+1000,'kakashi_regen',self.generation)
        packets = self._resource(0)
        for template in (330101,330102,330103): packets.extend(self._buff(template,now))
        return packets+[self._cooldown(slot,True) for slot in SLOTS]

    def damage_bonus(self, target):
        if getattr(self,'_borrow_damage_multiplier',None) is not None:return self._borrow_damage_multiplier
        now = getattr(self.arena,'event_now',None) or self.clock()
        return 1+D('.1')*self.buff_stacks.get(330122,0) if self.has_buff(330122,now) else D(1)

    def fire_interval(self, now):
        interval=super().fire_interval(now)
        return math.ceil(interval/D('.70')) if self.has_buff(339347,now) else interval

    def damage(self, raw, now, **kwargs):
        # Ichigo's weakness is checked at impact, including shots already in flight.
        if self.has_buff(339347,now):raw=D(raw)*D('.70')
        if kwargs.get('basic') and not kwargs.get('reflected') and kwargs.get('source_generation',self.generation)==self.generation:
            target=kwargs.get('target') or self.enemy
            # Modify the original hit so its school, armor and on-hit count stay intact.
            for mark,ratio in ((318313,'1.5'),(335311,'1.25'),(391413,'1.25')):
                if target.buff_sources.get(mark)==self.id and target.has_buff(mark,now):
                    raw=D(raw)*D(ratio)
            if any(v._own_mark(target,now) for v in self.r_views(48)):raw=D(raw)*D('1.25')
        trigger_passive=kwargs.pop('trigger_passive',True)
        previous=getattr(self,'_borrow_pen',None)
        flight=getattr(self.arena,'current_flight',None) or {}
        self._borrow_pen=kwargs.pop('pen_snapshot',flight.get('kakashi_pen',previous))
        try:packets,lost = super().damage(raw,now,**kwargs)
        finally:self._borrow_pen=previous
        # The killing hit can finish the match and clear its pending queue.
        # Do not recreate passive resource/buff work after that boundary.
        if self.arena.pk and self.arena.pk['finished']:
            return packets,lost
        target = kwargs.get('target') or self.enemy
        generation = kwargs.get('source_generation',self.generation)
        if (trigger_passive and lost and not kwargs.get('basic') and not kwargs.get('reflected')
                and not target.info.get('npc_template') and target.camp!=self.camp
                and self.alive and self.generation==generation):
            packets.extend(self._resource(10)+self._buff(330122,now))
        return packets,lost

    @property
    def storm_ready(self):
        return self.shocks>=STORM_COST

    def _empower(self, now, count=1):
        packets = self._fade(now)
        self.blinks = (self.blinks+[dict(end=now+BLINK_LIFE) for _ in range(count)])[-SHOCK_MAX:]
        return packets+self._sync_charges(now)

    def _fade(self, now):
        # An unused blink-shock turns into a plain shock.
        late = sum(cast['end']<=now for cast in self.blinks)
        if not late: return []
        self.blinks = [cast for cast in self.blinks if cast['end']>now]
        self.shocks = min(SHOCK_MAX,self.shocks+late)
        return self._sync_charges(now)

    def _sync_charges(self, now):
        packets = []
        # The blink buff counts down to the first charge that will fade.
        for template,count,left in ((BLINK_BUFF,len(self.blinks),self.blinks[0]['end']-now if self.blinks else 0),
                                    (SHOCK_BUFF,self.shocks,-1)):
            if not count:
                if self.has_buff(template,now): packets.extend(super().remove_buff(template,now))
                continue
            active = self.active_buffs.get((self.id,template))
            end = now+left if left>=0 else 2**63-1
            if active is None or active[1]!=end or self.buff_stacks.get(template)!=count:
                packets.extend(self._buff(template,now,duration=left,stacks=count))
        # 1579 only reaches the player's own HUD; 1572 keeps later packets in step.
        for slot in (0,2): packets.extend(dict.fromkeys((self._cooldown(slot,True),self._cooldown(slot))))
        return packets

    def update(self, now):
        packets = self._fade(now)
        # Stasis rejects buffs; show the held shocks again afterwards.
        if self.alive and self.shocks and not self.has_buff(SHOCK_BUFF,now) and not self.in_stasis():
            packets.extend(self._sync_charges(now))
        return packets+super().update(now)

    def on_death(self):
        self.shocks,self.blinks = 0,[]
        return super().on_death()

    def _strike(self, now, template, point):
        # Visual only: the client plays the lightning when the marker is removed.
        ident,packet = self.add_object(template,point)
        self._queue(now+STRIKE_MS,'kakashi_strike',ident,None)
        return [packet]

    def _shock(self, now, center, power, *, radius=SHOCK_RADIUS, chance=SHOCK_STUN, basic=True, pen=None, lifesteal=0):
        packets = []
        for target in enemies(self,area=True):
            if math.dist(center,target.position_at(now))>radius: continue
            if self.arena.rng.random()<chance:
                packets.extend(self._buff(STUN_BUFF,now,target.id,duration=STUN_MS))
            hit,lost = self.damage(power,now,target=target,school='energy',basic=basic,pen_snapshot=pen,lifesteal=lifesteal)
            packets.extend(hit)
            if lifesteal and lost and target.alive: packets.extend(self._buff(DRAIN_MARK,now,target.id))
            if self.arena.pk and self.arena.pk['finished']: break
        return packets

    def _shock_clicked(self, start, dest, now):
        # Bots have no auto-fire flag: they keep shocks for the storm unless an
        # enemy is close and the shock would land.
        if self.auto_basic or not self.shocks: return False
        point = aimed(start,dest,SHOCK_RANGE)
        return human(self) or any(math.dist(start,p)<=SHOCK_RADIUS*2 and math.dist(point,p)<=SHOCK_RADIUS
                                  for p in (t.position_at(now) for t in enemies(self,area=True)))

    def _spend_shock(self, start, dest, now):
        # Lands on the chosen point: no blink, no wind-up, movement and the gun go on.
        stealth = self.break_borrowed_stealth(now,self.stealth_versions(now))
        point = aimed(start,dest,SHOCK_RANGE)
        self.shocks -= 1
        packets = stealth+self._sync_charges(now)+self._strike(now,SHOCK_MARK,point)
        packets.append(scene(skills=(self._skill_event(SHOCK_SKILL,start,point),)))
        return packets+self._shock(now,point,self.combat_stat('iEgAtk',now)*SHOCK_POWER,lifesteal=SHOCK_LIFESTEAL)

    def _storm(self, start, dest, now):
        # Evolved ultimate: no Chakra, Kamui's cooldown is untouched.
        stealth = self.break_borrowed_stealth(now,self.stealth_versions(now))
        tier = self.shocks//STORM_COST
        self.shocks -= tier*STORM_COST
        self.storm_until = now+STORM_GUARD
        if getattr(self.arena,'recap_action',None):  # The slot's own id is Kamui's.
            self.arena.recap_action = (self.id,STORM_SKILL+tier-1,2,0)
        radius = STORM_RADIUS_BY_TIER[tier-1]
        power = self.combat_stat('iEgAtk',now)*STORM_POWER_BY_TIER[tier-1]
        center = aimed(start,dest,STORM_RANGE)
        packets = stealth+self._sync_charges(now)+self._strike(now,STORM_SKILL+tier-1,center)
        packets.append(scene(skills=(self._skill_event(STORM_SKILL+tier-1,start,center),)))
        return packets+self._shock(now,center,power,radius=radius,basic=False)

    def _break_stealth(self, now):
        return self.remove_buff(330131,now) if self.has_buff(330131,now) else []

    def _queue(self,due,kind,*data):
        if kind=='flight' and data:
            data[0]['kakashi_pen']=getattr(self,'_cast_pen',D(0))
        return super()._queue(due,kind,*data)

    def is_untargetable(self):
        now = getattr(self.arena,'event_now',None) or self.clock()
        return bool(self.vanish) or (self.has_buff(330131,now) and 32 not in self.buff_types(now)) or super().is_untargetable()

    def is_area_targetable(self):
        return not self.vanish and super().is_area_targetable()

    def cc_immune(self, now, *, slow=False):
        return bool(self.vanish) or super().cc_immune(now,slow=slow)

    def damage_immune(self, school, now, periodic=False):
        return bool(self.vanish) or super().damage_immune(school,now,periodic)

    def blocked(self, action, now):
        return bool(self.ready or self.dash or self.vanish) or super().blocked(action,now)

    def _speed(self, now):
        return 0 if self.ready or self.dash or self.vanish else super()._speed(now)

    def _stop_packets(self, packets, position, movement=()):
        # Install ready/disappear/auto-move before S1554's held-key retry.
        # _buff may already have emitted speed=0: defer attrs until after stop.
        attrs = [p for p in packets if p[0]==1560]
        stop=stop_move(self.scene_id,self.id,position)
        return [p for p in packets if p[0]!=1560 and p!=stop and p not in movement]+[stop]+list(movement)+attrs

    def remove_buff(self, template, now, *, expired=False):
        packets = super().remove_buff(template,now,expired=expired)
        if template==BLINK_BUFF and expired: return packets+self._fade(now)
        # Lost outside a spend (dispel): that kind of charge goes.
        if template==BLINK_BUFF and self.blinks: self.blinks = []
        elif template==SHOCK_BUFF and self.shocks: self.shocks = 0
        else: return packets
        return packets+self._sync_charges(now)

    def _substitute(self, now, *, lethal=False):
        if lethal:
            self.passive_ready_at = now+30000
            self.hp = D(1)
            self.info['hp'] = 1
        packets = self.cleanse(now) if lethal else []
        packets.append(self._hp_packet(self.id,self.hp))
        packets.append(scene(skills=(self._skill_event(330101,self.position_at(now),self.position_at(now)),)))
        for template in (330131,330132,330133,330135): packets.extend(self._buff(template,now))
        stats = dict(self.stats)
        for key in ('iAttack','iEgAtk','iArmor','iEgArmor','iCentesis','iEgCtsis'):
            stats[key] = str(self.combat_stat(key,now))
        stats['iHp'] = str(self.max_hp)
        info = dict(acct_id=self.info['acct_id'],tank_id=self.info['tank_id'],tank_level=self.info['tank_level'],
                    npc_template=20003,owner=self.id,source_generation=self.generation,name=self.info['name'],
                    in_room=True,summon_stats=stats,summon_hp=str(self.max_hp))
        wood = KakashiWood(self.arena,self._new_id(5),info,self.camp,self.position_at(now))
        self.arena.actors[wood.id] = wood
        wood._queue(now+2500,'kakashi_wood_end')
        return packets+[wood.snapshot(now)]

    def prevent_lethal_hit(self, hit, now):
        if self.alive and hit.hp_after==0 and now>=self.passive_ready_at and not self.borrowed_shell():
            self.shields = hit.shields
            return self._substitute(now,lethal=True)+[self.shield_packet(now)]
        return None

    def commit_hp(self, hp, now,*,critical=False):
        if self.alive and hp==0 and now>=self.passive_ready_at and not self.borrowed_shell():
            return self._substitute(now,lethal=True)
        return super().commit_hp(hp,now,critical=critical)

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        packets=super().on_damage(source,hit,now,school,reflected,attacker_ap)
        return packets+(self._break_stealth(now) if self.alive and hit.hp_loss>0 else [])

    def on_skill_damage(self, source, hit, now):
        packets=super().on_skill_damage(source,hit,now)
        if self.alive and hit.hp_loss>0 and self.has_buff(330403,now):
            return packets+self.remove_buff(330403,now)+self._substitute(now)
        return packets

    def on_control(self, source, template, now):
        packets=super().on_control(source,template,now)
        row = table_row('BuffTemplate_table.xml',nBuffId=template)
        if row['nEffectType'] in ('30','35','66') and template!=330304:
            return packets+self.interrupt(now,own_only=row['nEffectType']!='30')
        return packets

    def interrupt(self, now, *, own_only=False):
        packets = []
        if self.ready:
            packets.append((1583,struct.pack('<II',self.id,self.ready['skill'])))
            self.ready = None
        if self.dash:
            # CC/death may have cleared motion before calling interrupt.
            origin = self.motion[0] if self.motion else self.dash.get('start',self.position)
            self.position,self.motion = self.move_destination(origin,self.position_at(now)),None
            self.dash = None
            packets.append(stop_move(self.scene_id,self.id,self.position))
            packets.extend(self.remove_buff(330402,now))
            packets.extend(self.remove_buff(50353,now))
        if not self.alive:
            self.vanish = None
            if self.kamui: packets.extend(self._end_kamui(now,explode=False))
        return packets+super().interrupt(now,own_only=own_only)+self.sync_speed(now)

    def _end_kamui(self, now, *, explode):
        cast,self.kamui = self.kamui,None
        if not cast: return []
        packets = []
        blast = explode and self.alive and self.generation==cast['generation']
        # Only the completed Kamui field (330302, first object) owns the
        # native si_fuzhirenzhe_k03 remove movie. Cancellation stays silent.
        for index,ident in enumerate(cast['objects']):
            packets.extend(self.remove_object(ident,destroyed=blast and index==0))
        for target in list(self.arena.actors.values()):
            for template in (330304,330305):
                if target.buff_sources.get(template)==self.id:
                    packets.extend(target.remove_buff(template,now))
        for template in (330307,330308,330310): packets.extend(self.remove_buff(template,now))
        packets.append(self._cooldown(2,True))
        if blast:
            for target in enemies(self,area=True):
                if math.dist(cast['pos'],target.position_at(now))<=192:
                    packets.extend(self.damage(cast['power']*D('3.39'),now,target=target,school='energy',pen_snapshot=cast['pen'])[0])
        return packets

    def _event(self, now, kind, data):
        if kind=='kakashi_regen':
            if not self.alive or self.generation!=data[0]: return []
            self._queue(now+1000,kind,self.generation)
            return self._resource(self.MP_REGEN)
        if kind=='kakashi_ready':
            cast, = data
            if self.ready is not cast or not self.alive or self.generation!=cast['generation']: return []
            self.ready = None
            start = self.position_at(now)
            packets = [scene(skills=(self._skill_event(cast['skill'],start,cast['dest']),))]
            if cast['skill']==330141:
                dest = self.blink_destination(start,aimed(start,cast['dest'],300))
                self.position,self.motion = dest,None
                self.vanish = cast
                cast['pos'] = dest
                packets.extend(self._buff(330143,now))
                packets = self._stop_packets(packets,dest)
                for template,pos,duration in ((330142,start,700),(330144,dest,500)):
                    ident,packet = self.add_object(template,pos);packets.append(packet)
                    self._queue(now+duration,'object_expire',ident)
                self._queue(now+500,'kakashi_thunder',cast)
            else:
                cast.update(pos=start,objects=[])
                ident,packet = self.add_object(330301,start)
                cast['objects'].append(ident);packets.append(packet)
                self._queue(now+250,'kakashi_open',cast)
            return packets+self.sync_speed(now)
        if kind=='kakashi_thunder':
            cast, = data
            if self.vanish is not cast or not self.alive or self.generation!=cast['generation']: return []
            self.vanish = None
            packets = self.remove_buff(330143,now)
            return packets+self._shock(now,cast['pos'],cast['power'],chance=BLINK_STUN,pen=cast['pen'])+self.sync_speed(now)
        if kind=='kakashi_strike':
            ident,cast = data
            # An interrupted blink-shock removes its marker silently.
            landed = cast is None or self.vanish is cast
            return self.remove_object(ident,destroyed=landed)
        if kind=='kakashi_open':
            cast, = data
            packets = []
            for ident in cast['objects']: packets.extend(self.remove_object(ident))
            if not self.alive or self.generation!=cast['generation']: return packets
            cast.update(begin=now,end=now+3000,objects=[])
            self.kamui = cast
            for template in (330302,330303):
                ident,packet = self.add_object(template,cast['pos']);cast['objects'].append(ident);packets.append(packet)
            packets.extend(self._buff(330307,now)+self._buff(330308,now))
            packets.append(self._cooldown(2,True))
            for i in (1,2,3): self._queue(now+1000*i,'kakashi_heal',cast)
            packets.extend(self._event(now,'kakashi_field',(cast,)))
            return packets
        if kind=='kakashi_field':
            cast, = data
            if self.kamui is not cast: return []
            if not self.alive or self.generation!=cast['generation']: return self._end_kamui(now,explode=False)
            if now>=cast['end']: return self._end_kamui(now,explode=True)
            packets = []
            for target in list(self.arena.actors.values()):
                if not target.alive or not target.is_area_targetable() or math.dist(cast['pos'],target.position_at(now))>192: continue
                if not target.cc_immune(now): packets.extend(self._buff(330304,now,target.id,duration=min(300,cast['end']-now)))
                packets.extend(self._buff(330305,now,target.id,duration=min(300,cast['end']-now)))
            self._queue(min(now+250,cast['end']),kind,cast)
            return packets
        if kind=='kakashi_heal':
            cast, = data
            return self.restore_hp(cast['power']*D('.75'),now) if self.kamui is cast and self.alive and math.dist(self.position_at(now),cast['pos'])<=192 else []
        if kind=='kakashi_dash':
            cast, = data
            if self.dash is not cast or not self.alive: return []
            # Roots can stop motion without interrupting attack-capable casts.
            # A stopped dash cannot inspect its old trajectory or hit again.
            if self.motion is None:
                self.dash=None
                return ([stop_move(self.scene_id,self.id,self.position)]
                        +self.remove_buff(330402,now)+self.remove_buff(50353,now)+self.sync_speed(now))
            start,end = self.position_at(cast['previous']),self.position_at(now)
            contacts = [(h,t.id,t) for t in enemies(self)
                        if (h:=actor_contact(start,end,t,cast['previous'],now)) is not None]
            packets = []
            if contacts:
                h,_,target = min(contacts,key=lambda r:r[:2])
                pos = self.move_destination(self.motion[0],tuple(round(v) for v in point_at(start,end,h)))
                self.position,self.motion = pos,None
                packets.append(stop_move(self.scene_id,self.id,pos))
                packets.append(scene(skills=(self._skill_event(330411,pos,pos,target.id),)))
                for target in enemies(self,area=True):
                    if math.dist(pos,target.position_at(now))>144: continue
                    packets.extend(self.damage(cast['power']*D('1.75'),now,target=target,school='energy',pen_snapshot=cast['pen'])[0])
                    if self.arena.pk and self.arena.pk['finished']:
                        break  # Keep the existing dash teardown below.
                    packets.extend(self._buff(330412,now,target.id))
                    if target.alive and not target.cc_immune(now):
                        p = target.position_at(now)
                        dest = aimed(pos,p,math.dist(pos,p)+72,fixed=True) if p!=pos else (p[0]+72,p[1])
                        target._set_motion(p,dest,480,now,kind=1)
                        target.forced_until=target.motion[3]
                        packets.append(scene(moves=(target._move_event(target.motion[1],480,1),)))
            if contacts or not self.motion or now>=self.motion[3]:
                if not contacts:
                    self.position,self.motion = self.position_at(now),None
                    packets.append(stop_move(self.scene_id,self.id,self.position))
                self.dash = None
                packets.extend(self.remove_buff(330402,now))
                packets.extend(self.remove_buff(50353,now))
                return packets+self.sync_speed(now)
            cast['previous'] = now
            self._queue(min(now+20,self.motion[3]),kind,cast)
            return packets
        return super()._event(now,kind,data)

    def cast(self, slot, start, dest, target_id, now):
        if slot==1:return self.cast_borrowed(start,dest,target_id,now)
        if slot==2 and self.kamui:
            if not self.alive or self.in_stasis() or not self.kamui['begin']+1000 <= now < self.kamui['end']: return []
            return self._end_kamui(now,explode=False)+self._empower(now)
        if slot not in SLOTS or self.blocked('attack',now) or self.skill_sealed(slot,now): return []
        if slot==2 and now<self.storm_until: return []
        if slot==2 and self.storm_ready: return self._storm(start,dest,now)
        borrowed = self.borrowed_basic(now) if slot==0 else None
        # A copied Kiem Ap is spent by a click before any shock, like Ichigo's own.
        kiem = borrowed is not None and borrowed.native_slot(0)[0]==KIEM_AP
        slash = kiem and not self.auto_basic and (human(self) or any(
            math.dist(start,t.position_at(now))<=KIEM_REACH for t in enemies(self,area=True)))
        if kiem and not slash and not self.has_buff(339308,now): borrowed = None  # Bankai has its own bullets.
        # User rule: only a mouse click spends a charge, and it does not wait for
        # the fire interval. Auto-fire keeps shooting normal bullets.
        blink = slot==0 and not borrowed and not self.auto_basic and bool(self.blinks) and start!=dest
        if slot==0 and not borrowed and not self.blinks and self._shock_clicked(start,dest,now):
            return self._spend_shock(start,dest,now)
        # While a charge is held the client sees slot 0 as ready and paces auto-fire
        # by its own clock, so a shot can arrive a few ms early. Dropping it would
        # cost a whole interval; accept it and keep the rhythm of the last deadline.
        early = self.cooldowns[0]-now if slot==0 and self.auto_basic and (self.blinks or self.shocks or kiem) else 0
        if not blink and not slash and now<self.cooldowns[slot] and not 0<early<=FIRE_SLACK: return []
        if slot==0:
            if borrowed:
                stealth=self.stealth_versions(now)
                packets=borrowed.run('cast',0,start,dest,target_id,now)
                return packets+self.break_borrowed_stealth(now,stealth)+[self._cooldown(0,True)] if packets else []
        fee = {0:0,2:75,10:25}[slot]
        if self.mp<fee or slot in (0,10) and start==dest: return []
        power = self.combat_stat('iEgAtk',now)
        self._cast_pen=D('.25') if self.has_buff(305201,now) else D(0)
        packets = self.break_borrowed_stealth(now,self.stealth_versions(now))+self._resource(-fee)
        if not blink:  # Charges never make the gun wait.
            self.cooldowns[slot] = now+max(0,early)+self.skill_cooldown({0:self.fire_interval(now),2:30000,10:8000}[slot], slot)
        if slot==0 and not blink:
            if self.has_buff(322212,now): power *= D('1.5')  # Copied Assassin E: just out of stealth.
            return packets+self.shoot(330100,start,dest,now,power,school='energy',basic=True)+[self._cooldown(0)]
        if slot==0:
            self.blinks.pop(0)
            packets.extend(self._sync_charges(now))
            skill = BLINK_SKILL
            # Removing the marker plays the landing lightning as the shock lands.
            warning,packet=self.add_object(BLINK_MARK,self.blink_destination(start,aimed(start,dest,300)))
            packets.append(packet)
        else:
            packets.extend(self._empower(now, count=2))
            skill = SLOTS[slot]
        body,handoff = prepare_displacement(self,now,interrupt=False)
        if not handoff: body = start  # Preserve a legal C510 client origin.
        if slot==10:
            duration = self._set_motion(body,aimed(start,dest,480),720,now,kind=3)
            self.dash = dict(start=start,previous=now,generation=self.generation,power=power,pen=self._cast_pen)
            self._queue(now+min(20,duration),'kakashi_dash',self.dash)
            # Original generic BUT_AUTO_MOVE/MOVE_DASH marker. The visual hit
            # buff330402 is type46 and alone does not stop held movement keys.
            packets.extend(self._buff(50353,now)+self._buff(330402,now)+self._buff(330403,now))
            movement = [scene(moves=(self._move_event(self.motion[1],720,3),),skills=(self._skill_event(skill,start,dest),))]
        else:
            self.position,self.motion = body,None
            self.ready = dict(slot=slot,skill=skill,dest=dest,power=power,generation=self.generation,pen=self._cast_pen)
            self._queue(now+50,'kakashi_ready',self.ready)
            if slot==0: self._queue(now+425,'kakashi_strike',warning,self.ready)
            packets.append(scene(skills=(self._skill_event(skill,start,dest,ready=1),)))
            movement = []
        return self._stop_packets(packets+[self._cooldown(slot)]+self.sync_speed(now)+handoff,body,movement)


class KakashiWood(StrangeShadow):
    def snapshot(self, now):
        body = struct.pack('<IIhhiBiIiH',self.id,20003,*self.position_at(now),math.ceil(self.hp),self.camp,
                           math.ceil(self.max_hp),self.info['owner'],0,0)
        return 1556,struct.pack('<I',self.scene_id)+body

    def _event(self, now, kind, data):
        if kind=='kakashi_wood_end': return self.commit_hp(D(0),now) if self.alive else []
        return super()._event(now,kind,data)
