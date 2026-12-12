"""Optimus base 819xxx: live rage, independent sword area and the rage-fed slash ultimate.

Ultimate (slot 2, 819031) is a three-slash sequence paid only with rage:
burst slash (true damage, Justice Knight form, 18-35% max-HP heal by enemy tanks hit)
followed by two Justice Knight slashes whose heal scales with tanks hit.
"""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.collision import TANK_CONTACT_RADIUS, actor_contact, circle_contact
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props,scene
from bangbang.gameplay.tanks._melee_common import enemies,in_cone,in_strip,prepare_displacement

SLOTS={0:819010,1:819021,2:819031,10:819041}

RAGE_MAX=200
ULT_COST=25                 # Rage paid per ultimate slash.
ULT_GAPS_MS=(400,400,1200)   # Wait after burst, left, right slash: a full chain then 1.2 s rest. Fixed, shown as the Space cooldown (not reduced by CDR).
ULT_RESET_MS=7000           # Idle time after which the sequence restarts at the burst slash.
ULT_RAGE_HOLD_MS=1500       # Rage does not decay for this long after each slash (the slash still costs ULT_COST).
ULT_SEQUENCE=(819031,819012,819013)  # Burst slash, then the two Justice Knight slashes.
ULT_RADIUS=216
BURST_POWER=(D('1.6'),D('.8'))   # Burst slash: x1.6 at the centre falling to x0.8 at the edge.
SLASH_POWER=D('.8')              # Follow-up slashes, physical.
SKILL1_POWER=D('1.2')            # Skill 1 strip slash.
SWORD_POWER=D('1.5')             # Skill 2 sword landing.
DASH_POWER=D('1.4')              # Skill 1 dash to the sword (combo).
BURST_HEAL=(D(0),D('.18'),D('.2225'),D('.265'),D('.3075'),D('.35'))  # 18% on one enemy tank, +4.25% each, 35% cap at 5+ (user-set 2026-12-10).
SLASH_HEAL=(D(0),D('.10'),D('.1375'),D('.175'),D('.2125'),D('.25'))  # Indexed by enemy tanks hit, 5+ capped.
MULTI_FALLOFF=D('.15')        # Each extra target hit (nearest first) takes 15% less damage...
MULTI_FLOOR=D('.5')           # ...down to half damage.
FORM_MS=8000
COMBO_KNOCKUP_MS=1500        # Centre of the dash path: long stun, full-height throw.
COMBO_KNOCKUP_EDGE_MS=800    # Edge of the dash path: short stun, low hop.
COMBO_CENTRE_RATIO=.5        # Within half the contact reach of the dash line counts as centre.
THROW_LIGHT=2                # Client throwType: low-height arc (battle_view scales it down).
BASIC_RAGE=4                 # Basic hit landed or damage taken.
SKILL_RAGE=20
COMBO_RAGE=43
COMBO_MISS_RAGE=COMBO_RAGE//2  # Skill 2 + skill 1 dash that hits no enemy tank at all.
TAKEDOWN_RAGE=43
ASSIST_WINDOW_MS=5000


def _line_distance(point,start,end):
    (px,py),(sx,sy),(ex,ey)=point,start,end
    dx,dy=ex-sx,ey-sy;length=dx*dx+dy*dy
    f=0 if not length else max(0,min(1,((px-sx)*dx+(py-sy)*dy)/length))
    return math.dist(point,(sx+dx*f,sy+dy*f))


def enemy_tank(actor):
    info=actor.info
    return not any(info.get(k) for k in ('npc_template','map_object','totem','bomb_cart'))


class OptimusActions(TankActions):
    def __init__(self,*args):
        super().__init__(*args)
        self.mp=0;self.form=None;self.swing=819012;self.swords=[];self.proc_locks={};self.dash=None
        self.ult_stage=0;self.ult_last=None;self.ult_ready=0;self.takedowns={}

    def _cooldown(self,slot,changed=False):
        skill=SLOTS[slot]  # Basic attack stays a shot even in Justice Knight; only Space slashes.
        body=props(skill,slot,end=self.cooldowns[slot])
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def _resource(self,delta,now=None):
        if getattr(self,'noel_box',None):return []  # Stasis suppresses resource effects too.
        now=self.clock() if now is None else now
        old,self.mp=self.mp,max(0,min(RAGE_MAX,self.mp+delta))
        return [scene(mp=(struct.pack('<Ii',self.id,self.mp),))]+self.sync_speed(now) if old!=self.mp else []

    def attr_bonus(self,attributes,now):
        value=super().attr_bonus(attributes,now)
        if 10 in attributes and self.has_buff(8190101,now):value+=D('.5')*self.mp/200
        return value

    def _speed(self,now):
        base=super()._speed(now)
        if 36 not in self.buff_types(now) and self.has_buff(8190102,now):
            base+=round(D(self.stats['iSpeed'])*D('.5')*self.mp/200)
        return base

    def on_spawn(self,now):
        self.mp=0;self.form=self.dash=None;self.swing=819012;self.proc_locks={}
        self.ult_stage=0;self.ult_last=None;self.ult_ready=0;self.takedowns={}
        self._queue(now+600,'optimus_rage',self.generation)
        packets=[scene(mp=(struct.pack('<Ii',self.id,0),)),self._cooldown(0,True)]
        for template in range(8190101,8190108):packets.extend(self._buff(template,now))
        return packets

    def on_damage(self,source,hit,now,school,reflected,attacker_ap):
        return self._resource(BASIC_RAGE,now) if self.alive and hit.hp_loss>0 else []

    def _strike(self,target,power,now,*,basic=False,school='physical',current=True,rage=True):
        """Deal one Optimus hit; returns (packets, hp_lost)."""
        before=target.hp;key=(target.id,target.generation)
        proc=basic and self.proc_locks.get(key,{}).get('end',0)<=now
        marked=current and self.alive and target.camp!=self.camp and enemy_tank(target)
        if marked:
            # Recorded before the blow so a killing hit still finds its mark.
            self.takedowns={k:v for k,v in self.takedowns.items() if v['end']>=now}
            previous=self.takedowns.get(key)
            self.takedowns[key]=dict(end=now+ASSIST_WINDOW_MS,generation=self.generation)
        packets,lost=self.damage(power,now,target=target,basic=basic,school=school)
        if marked and not lost and key in self.takedowns:
            if previous:self.takedowns[key]=previous
            else:self.takedowns.pop(key,None)
        if lost and current and self.alive and (basic or rage and enemy_tank(target)):  # Basic hits: any target; skills: enemy tanks only.
            packets.extend(self._resource(BASIC_RAGE if basic else SKILL_RAGE,now))
        if proc and lost:
            self.proc_locks[key]=dict(end=now+6000)
            packets.extend(self.damage(before*D('.1'),now,target=target,school='true',basic=True)[0])
            packets.extend(self._buff(8190113,now,target.id))
        return packets,lost

    def _hit(self,target,power,now,*,basic=False,school='physical',current=True,rage=True):
        return self._strike(target,power,now,basic=basic,school=school,current=current,rage=rage)[0]

    def on_target_death(self,target,now):
        key=target.id,target.generation;mark=self.takedowns.pop(key,None)
        if (not self.alive or target.camp==self.camp or not enemy_tank(target) or not mark
                or mark['end']<now or mark['generation']!=self.generation):
            return []
        return self._resource(TAKEDOWN_RAGE,now)  # Kill or assist.

    def _combo_reward(self,now):
        return self._resource(COMBO_RAGE,now) if self.alive else []

    def on_bullet_hit(self,flight,target,now):
        return []

    def _flight(self,flight,now):
        from bangbang.gameplay.tanks._melee_common import piercing_step
        return piercing_step(self,flight,now,lambda f,t,n:self._hit(t,f['raw'],n,basic=True,
            current=self.alive and self.generation==f['source_generation']),pierce=False)

    def _end_form(self,now):
        if not self.form:return []
        self.form=None  # The rage ultimate has no cooldown when Justice Knight ends.
        packets=[]
        for template in (8190311,8190312,8190315,8190316,8190114,8190115):
            packets.extend(self.remove_buff(template,now))
        packets.extend(self._buff(8190321,now))
        return packets+[self._cooldown(0,True),self._cooldown(2)]

    def interrupt(self,now):
        self.dash=None
        return self._end_form(now) if not self.alive else []

    def _sword_area(self,cast,now):
        packets=[]
        for target in list(self.arena.actors.values()):
            if not target.alive or math.dist(cast['pos'],target.position_at(now))>192:continue
            template=8190421 if target.id==self.id and self.generation==cast['generation'] else 8190422 if target.camp==self.camp else 8190423
            packets.extend(self._buff(template,now,target.id,duration=min(550,cast['end']-now)))
        return packets

    def _event(self,now,kind,data):
        if kind=='optimus_rage':
            if not self.alive or data[0]!=self.generation:return []
            self._queue(now+600,kind,*data)
            if self.ult_last is not None and now-self.ult_last<ULT_RAGE_HOLD_MS:return []
            return self._resource(-5,now)
        if kind=='optimus_sword_land':
            cast,=data
            packets=self.remove_object(cast['id'])
            cast['id'],packet=self.add_object(8190412,cast['pos']);cast['end']=now+2000
            packets.append(packet)
            for target in enemies(self,area=True):
                if math.dist(cast['pos'],target.position_at(now))<=192:
                    packets.extend(self._hit(target,cast['power']*SWORD_POWER,now,
                        current=self.alive and self.generation==cast['generation']))
            packets.extend(self._sword_area(cast,now));self._queue(now+500,'optimus_area',cast)
            return packets
        if kind=='optimus_area':
            cast,=data
            if now>=cast['end']:
                self.swords=[s for s in self.swords if s is not cast]
                return self.remove_object(cast['id'])
            self._queue(now+500,kind,cast)
            return self._sword_area(cast,now)
        if kind=='optimus_form_end':
            return self._end_form(now) if self.form is data[0] else []
        if kind=='optimus_dash':
            cast,=data
            if self.dash is not cast or not self.alive:return []
            start,end=self.position_at(cast['previous']),self.position_at(now);packets=[]
            for target in enemies(self):
                key=target.id,target.generation
                if key in cast['hits'] or actor_contact(start,end,target,cast['previous'],now) is None:continue
                cast['hits'].add(key)
                # Skill 1 + skill 2 combo knock-up (native airborne 8190222): tanks
                # on the centre of the dash line fly high and stay up longest,
                # tanks clipped by the edge only hop briefly.
                pos=target.position_at(now)
                centre=_line_distance(pos,cast['origin'],cast['dest'])<=TANK_CONTACT_RADIUS*COMBO_CENTRE_RATIO
                duration=COMBO_KNOCKUP_MS if centre else COMBO_KNOCKUP_EDGE_MS
                knocked=self._buff(8190222,now,target.id,duration=duration)
                if knocked and not target.cc_immune(now):
                    origin,stopped=prepare_displacement(target,now,cancel_motion=True)
                    packets.extend(stopped)
                    packets.append((1578,struct.pack('<IhhhhIB',target.id,*map(round,origin),*map(round,origin),
                                                     duration,0 if centre else THROW_LIGHT)))
                packets.extend(knocked)
                # A knocked-up target pays the one-off +50 combo rage instead of +25.
                hit,lost=self._strike(target,cast['power']*DASH_POWER,now,rage=not knocked)
                packets.extend(hit);cast['tank_hit']=cast.get('tank_hit') or bool(lost and enemy_tank(target))
                if knocked and enemy_tank(target) and not cast.get('rewarded'):
                    cast['rewarded']=True
                    packets.extend(self._combo_reward(now))
            if not self.motion or now>=self.motion[3]:
                self.dash=None
                if not cast.get('tank_hit') and not cast.get('rewarded') and self.alive:
                    packets.extend(self._resource(COMBO_MISS_RAGE,now))  # Combo whiffed: half rage.
            else:cast['previous']=now;self._queue(min(now+20,self.motion[3]),kind,cast)
            return packets
        return super()._event(now,kind,data)

    def cast(self,slot,start,dest,target_id,now):
        if slot not in SLOTS or self.blocked('attack',now) or self.skill_sealed(slot,now) or self.cooldowns[slot]>now:return []
        if slot in (0,1) and start==dest or slot==2 and (self.mp<ULT_COST or self.ult_ready>now):return []
        if slot==10 and (not self._inside(dest) or math.dist(start,dest)>480):return []
        power=self.combat_stat('iAttack',now);packets=[]
        self.cooldowns[slot]=now+(ULT_GAPS_MS[self.ult_stage_at(now)] if slot==2 else self.skill_cooldown({0:self.fire_interval(now),1:6000,10:8000}[slot], slot))
        if slot==0:
            return self.shoot(819010,start,dest,now,power,school='physical',basic=True)+[self._cooldown(0)]
        elif slot==1:
            packets.append(scene(skills=(self._skill_event(819021,start,dest),)))
            strip_tank=False
            for target in enemies(self,area=True):
                if in_strip(target.position_at(now),start,dest,480,72):
                    hit,lost=self._strike(target,power*SKILL1_POWER,now)
                    packets.extend(hit);strip_tank=strip_tank or bool(lost and enemy_tank(target))
                    packets.extend(self._buff(8190214,now,target.id))
            packets.extend(self._buff(8190215,now))
            swords=[s for s in self.swords if s['end']>now and s['generation']==self.generation and in_strip(s['pos'],start,dest,480,72)]
            if swords and not (self.arena.pk and self.arena.pk['finished']):
                chosen=min(swords,key=lambda s:math.dist(start,s['pos']))
                duration=self._set_motion(start,chosen['pos'],960,now,3);self.forced_until=now+duration
                self.dash=dict(previous=now,hits=set(),power=power,origin=start,dest=chosen['pos'],tank_hit=strip_tank)
                packets.extend(self._buff(8190221,now,duration=duration))
                packets.append(scene(moves=(self._move_event(self.motion[1],960,3),)))
                self._queue(now+min(20,duration),'optimus_dash',self.dash)
        elif slot==10:
            ident,packet=self.add_object(8190411,dest)
            cast=dict(id=ident,pos=dest,power=power,generation=self.generation,end=now+2500)
            self.swords.append(cast);packets.append(packet);self._queue(now+500,'optimus_sword_land',cast)
        else:
            packets.extend(self._ultimate(start,dest,power,now))
        return packets+[self._cooldown(slot)]

    def ult_stage_at(self,now):
        """Next slash index; 7 s without slashing restarts at the burst slash."""
        if self.ult_last is None or now-self.ult_last>=ULT_RESET_MS:return 0
        return self.ult_stage

    def _enter_form(self,now):
        # Each burst slash (re)enters Justice Knight for the full duration.
        self.form=dict(end=now+FORM_MS);self.swing=819012;packets=[]
        # 8190316 (native Space silence) is no longer applied: the follow-up
        # slashes are cast from the same Space slot during Justice Knight.
        # 8190311 (native "basic attack becomes melee") is not applied: basic
        # attacks stay shots; only Space slashes.
        for t in (8190312,8190315):packets.extend(self._buff(t,now,duration=FORM_MS))
        packets.append(self._cooldown(0,True));self._queue(now+FORM_MS,'optimus_form_end',self.form)
        return packets

    def _ultimate(self,start,dest,power,now):
        stage=self.ult_stage_at(now)
        self.ult_stage=(stage+1)%len(ULT_SEQUENCE);self.ult_last=now;self.ult_ready=now+ULT_GAPS_MS[stage]
        packets=self._resource(-ULT_COST,now);tanks=0
        skill=ULT_SEQUENCE[stage]
        packets.append(scene(skills=(self._skill_event(skill,start,start if start==dest or stage==0 else dest,self.id if stage==0 else 0),)))
        hits=sorted(((math.dist(start,t.position_at(now)),t) for t in enemies(self,area=True)),key=lambda h:h[0])
        for order,(distance,target) in enumerate(h for h in hits if h[0]<=ULT_RADIUS):
            power_n=power*max(MULTI_FLOOR,1-MULTI_FALLOFF*order)
            if stage==0:
                # Burst slash: true damage, closer targets take more.
                hit,lost=self._strike(target,power_n*(BURST_POWER[0]-BURST_POWER[1]*D(str(distance))/ULT_RADIUS),now,
                                      school='true',rage=False)
                packets.extend(hit)
                for t in (8190313,8190317):packets.extend(self._buff(t,now,target.id))
            else:
                hit,lost=self._strike(target,power_n*SLASH_POWER,now,rage=False)
                packets.extend(hit);packets.extend(self._buff(8190116,now,target.id))
            tanks+=bool(lost and enemy_tank(target))
        if stage==0:
            packets.extend(self._enter_form(now))
            ratio=BURST_HEAL[min(tanks,len(BURST_HEAL)-1)]
        else:
            ratio=SLASH_HEAL[min(tanks,len(SLASH_HEAL)-1)]
        if ratio and self.alive:packets.extend(self.restore_hp(self.max_hp*ratio,now))
        return packets
