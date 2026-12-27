"""Duong Tien: one travelling dog, four manual Space phases and Q40 marks."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.persistence.template_repo import table_row
from bangbang.engine.collision import point_at
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props,scene,move_event
from bangbang.gameplay.tanks._melee_common import aimed,enemies,in_cone,piercing_step

SLOTS={0:361100,1:361201,2:361301,10:361401}
R_HIT2_SKILL=361411
PLANT_SKILL=361611
PHASE_SKILLS={1:361301,2:361601,3:PLANT_SKILL,4:361701}
MARK_DURATION=7000
SLASH_BASE_RANGE=192
SLASH_MARK_STEP=24
SLASH_MAX_RANGE=312
ULT_MARK_CAP=5
ULT_MARK_STEP=D('0.125')
PLANT_WINDUP=300
PLANT_RANGE=400
PLANT_ANGLE=60         # a sixth of a circle
PLANT_KNOCKUP=800
OVERLORD=361621        # Ba Vuong: 3 s of control resistance after an ultimate hit
EYE_RANGE=600
EYE_CONTACT_RADIUS=54  # 36 * 1.5
DOG_RANGE=720          # native template range, also the minimum run
BLINK_BASE=D('2.29')   # damage of a blink over no distance
BLINK_FULL=1440        # jump length at which the blink deals double


def _aim_dest(start,dest,distance,angle):
    if start!=dest:
        return aimed(start,dest,distance,fixed=True)
    return (start[0]+round(distance*math.cos(angle)),start[1]+round(distance*math.sin(angle)))


def dog_run(start,dest,width,height):
    """Distance from start along the aim to the edge of the map, at least DOG_RANGE."""
    length=math.dist(start,dest);edges=[]
    for a,b,size in zip(start,dest,(width,height)):
        step=(b-a)/length
        if step>0:edges.append((size-a)/step)
        elif step<0:edges.append(-a/step)
    return max(DOG_RANGE,min(edges))


def blink_ratio(distance):
    return BLINK_BASE*(1+min(D(1),D(str(distance))/BLINK_FULL))


def ult_scale(marked):
    return 1+ULT_MARK_STEP*min(max(0,marked),ULT_MARK_CAP)


class ErlangActions(TankActions):
    def __init__(self,*args):
        super().__init__(*args)
        self.dog=self.ready=None
        self.phase=1;self.phase_end=0;self.phase_gap=0

    def _marked_count(self,now):
        return sum(1 for a in self.arena.actors.values()
                   if a.camp!=self.camp and a.alive and not a.info.get('map_object')
                   and a.has_buff(361403,now) and a.buff_sources.get(361403)==self.id)

    def _ult_scale(self,now):
        return ult_scale(self._marked_count(now))

    def _slash_range(self,now):
        return int(SLASH_BASE_RANGE*self._ult_scale(now))

    def _plant_range(self,now):
        return int(PLANT_RANGE*self._ult_scale(now))

    def _ult_range(self,phase,now):
        base=EYE_RANGE if phase==4 else PLANT_RANGE if phase==3 else SLASH_BASE_RANGE
        return int(base*self._ult_scale(now))

    def _ult_heal_rate(self,now):
        return min(D('.20'),D('.15')+D('.01')*self._marked_count(now))

    def _apply_armor_shred(self,target,now,duration):
        end=target.active_buffs.get((target.id,361111),(0,0))[1]
        if end>=now+duration:
            return []
        return self._buff(361111,now,target.id,duration=duration)

    def _mark(self,target,now):
        return self._buff(361403,now,target.id,duration=MARK_DURATION)+self._apply_armor_shred(target,now,MARK_DURATION)

    def _cooldown(self,slot,changed=False):
        skill=SLOTS[slot];end=self.cooldowns[slot]
        if slot==1 and self.dog and self.has_buff(361201,self.clock()):skill,end=361801,0
        if slot==2 and self.phase>1 and (self.clock()<self.phase_end or (self.ready and self.ready['slot']==2)):
            skill,end=PHASE_SKILLS[self.phase],self.phase_gap
        body=props(skill,slot,end=end)
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def on_spawn(self,now):
        self.dog=self.ready=None;self.phase=1;self.phase_end=self.phase_gap=0
        return self._buff(361101,now)+self._buff(361102,now)+[self._cooldown(1,True),self._cooldown(2,True)]

    def interrupt(self,now):
        cast=self.ready;self.ready=None
        if cast and cast['slot']==2:
            self.phase=1;self.phase_end=self.phase_gap=0;self.cooldowns[2]=now+500
            return self.remove_buff(361303,now)+self.remove_buff(361603,now)+[(1583,struct.pack('<II',self.id,cast['skill'])),self._cooldown(2,True),self._cooldown(2)]
        return [(1583,struct.pack('<II',self.id,361801))] if cast else []

    def on_control(self,source,template,now):
        if self.ready and int(table_row('BuffTemplate_table.xml',nBuffId=template)['nEffectType']) in (30,35,66):return self.interrupt(now)
        return []

    def _drop_dog(self,now):
        self.dog=None
        return self.remove_buff(361201,now)+[self._cooldown(1,True),self._cooldown(1)]

    def update(self,now):
        packets=[]
        if self.dog and (not self.alive or now>=self.dog['finish'] or not any(
                callback.__self__ is self and callback.__name__=='_event' and args[0]=='flight' and args[1][0] is self.dog
                for _,_,callback,args in self.arena.pending)):
            packets.extend(self._drop_dog(now))
        if self.phase>1 and (not self.alive or (now>=self.phase_end and not (self.ready and self.ready['slot']==2))):
            self.phase=1;self.phase_end=self.phase_gap=0
            packets.extend(self.remove_buff(361303,now)+self.remove_buff(361603,now)+[self._cooldown(2,True),self._cooldown(2)])
        return packets+super().update(now)

    def _hit(self,target,raw,power,generation,now,*,basic=False,heal=False):
        heal_rate=self._ult_heal_rate(now) if heal is True else heal
        marked=target.has_buff(361403,now) and target.buff_sources.get(361403)==self.id
        packets=self.damage(raw,now,target=target,basic=basic)[0]
        current=self.alive and self.generation==generation
        if marked:
            packets.extend(self.damage(power*D('.45'),now,target=target)[0])
            packets.extend(self._buff(361901,now,target.id))
            if current:
                packets.extend(self.restore_hp(self.max_hp*D('.015'),now))
                self.cooldowns[1]=now+max(0,round((self.cooldowns[1]-now)*.9))
                packets.append(self._cooldown(1))
        packets.extend(self._apply_armor_shred(target,now,2000))
        packets.extend(self._buff(361112,now,target.id))
        if current:
            packets.extend(self._buff(361113,now)+self._buff(361114,now))
            if heal_rate:
                rate=heal_rate/2 if target.info.get('npc_template') else heal_rate
                packets.extend(self.restore_hp((self.max_hp-self.hp)*rate,now))
        return packets

    def _overlord(self,generation,now):
        return self._buff(OVERLORD,now,refresh=True) if self.alive and self.generation==generation else []

    def _bullet_hit(self,flight,target,now):
        template=flight['template'];raw=flight['raw'];heal=False
        if template==361701:
            counts=flight['context']['counts'];key=target.id,target.generation
            index=counts.get(key,0);counts[key]=index+1;raw*=D('.75')**index;heal=index==0
        packets=self._hit(target,raw,flight['power'],flight['source_generation'],now,basic=template==361100,heal=heal)
        return packets+self._overlord(flight['source_generation'],now) if template==361701 else packets

    def _flight(self,flight,now):
        if flight['template']==361501 and (not self.alive or flight['source_generation']!=self.generation):
            return [scene(expired_bullets=(struct.pack('<I',flight['id']),))]
        contact_radius=float(EYE_CONTACT_RADIUS*flight.get('context',{}).get('scale',1)) if flight['template']==361701 else 36
        packets=piercing_step(self,flight,now,self._bullet_hit,pierce=flight['template']!=361100,contact_radius=contact_radius)
        if flight['template']==361501 and (now>=flight['finish'] or not any(
                callback.__self__ is self and callback.__name__=='_event' and args[0]=='flight' and args[1][0] is flight
                for _,_,callback,args in self.arena.pending)):
            packets.extend(self._drop_dog(now))
        return packets

    def _event(self,now,kind,data):
        if kind=='erlang_landing':
            target_id,generation,version=data;target=self.arena.actors.get(target_id)
            if not target or not target.alive or target.generation!=generation:return []
            if target.has_buff(361402,now):
                self._queue(now+20,kind,*data);return []
            return self._buff(361406,now,target.id) if target.buff_versions.get(361402)==version else []
        if kind=='erlang_r2':
            cast,=data
            if not self.alive or self.generation!=cast['generation']:return []
            start=self.position_at(now);power=cast['power']
            packets=[scene(skills=(self._skill_event(R_HIT2_SKILL,start,start),))]
            for target in enemies(self,area=True):
                if math.dist(start,target.position_at(now))>260:continue
                packets.extend(self._hit(target,power*D('.76'),power,cast['generation'],now))
                packets.extend(self._buff(361402,now,target.id)+self._mark(target,now))
                if target.has_buff(361402,now):self._queue(now+20,'erlang_landing',target.id,target.generation,target.buff_versions[361402])
            return packets
        if kind=='erlang_ready':
            cast,=data
            if self.ready is not cast or not self.alive:return []
            self.ready=None;start=self.position_at(now);dest=cast['dest'];power=cast['power']
            if cast['slot']==1:
                dog=cast['dog']
                if self.dog is not dog or now>=dog['finish']:return []
                pos=point_at(dog['start'],dog['end'],(now-dog['begin'])/(dog['finish']-dog['begin']))
                origin=start
                self.position=self.blink_destination(start,pos);self.motion=None;start=self.position
                ratio=blink_ratio(math.dist(origin,start))
                packets=[scene(moves=(move_event(start,0,5,self.id),),skills=(self._skill_event(361801,start,start),))]
                for target in enemies(self,area=True):
                    if math.dist(start,target.position_at(now))<=192:packets.extend(self._hit(target,power*ratio,power,cast['generation'],now))
                return packets+self._buff(361803,now)
            marked=self._marked_count(now)
            scale=ult_scale(marked)
            heal_rate=min(D('.20'),D('.15')+D('.01')*marked);landed=False
            if cast['phase'] in (1,2):
                radius=int(SLASH_BASE_RANGE*scale)
                aim_dest=_aim_dest(start,dest,radius,cast['angle'])
                packets=[scene(skills=(self._skill_event(cast['skill'],start,aim_dest),))]
                for target in enemies(self,area=True):
                    hit=(in_cone(target.position_at(now),start,aim_dest,radius,180)
                         if cast['phase']==1 else math.dist(start,target.position_at(now))<=radius)
                    if hit:
                        packets.extend(self._hit(target,power*2,power,cast['generation'],now,heal=heal_rate))
                        packets.extend(self._buff(361305,now,target.id,duration=1500));landed=True
                if landed:packets.extend(self._overlord(cast['generation'],now))
                self.phase=cast['phase']+1;self.phase_end=now+5000;self.phase_gap=now+500
                if self.phase==2:packets.extend(self._buff(361303,now))
                packets.extend(self._buff(361304,now))
                return packets+[self._cooldown(2,True),self._cooldown(2)]
            radius=int(PLANT_RANGE*scale)
            aim_dest=_aim_dest(start,dest,radius,cast['angle'])
            packets=[scene(skills=(self._skill_event(PLANT_SKILL,start,aim_dest),))]
            for target in enemies(self,area=True):
                if in_cone(target.position_at(now),start,aim_dest,radius,PLANT_ANGLE):
                    packets.extend(self._hit(target,power*D('1.5'),power,cast['generation'],now,heal=heal_rate))
                    packets.extend(self._buff(361402,now,target.id,duration=PLANT_KNOCKUP));landed=True
            if landed:packets.extend(self._overlord(cast['generation'],now))
            self.phase=4;self.phase_end=now+5000;self.phase_gap=now+500
            packets.extend(self._buff(361603,now)+self._buff(361304,now))
            return packets+[self._cooldown(2,True),self._cooldown(2)]
        return super()._event(now,kind,data)

    def cast(self,slot,start,dest,target_id,now):
        if slot not in SLOTS or not self.alive or self.ready or self.blocked('attack',now) or self.skill_sealed(slot,now):return []
        second=slot==1 and self.dog and self.has_buff(361201,now)
        phase=self.phase if slot==2 and now<self.phase_end else 1
        if not second and (self.phase_gap if slot==2 and phase>1 else self.cooldowns[slot])>now:return []
        if slot in (0,1,2) and not second and start==dest:return []
        power=self.combat_stat('iAttack',now)
        if slot==0:
            self.cooldowns[0]=now+self.fire_interval(now)
            return self.shoot(361100,start,dest,now,power,school='physical',basic=True,power=power)+[self._cooldown(0)]
        if slot==1:
            if second:
                self.ready=dict(slot=1,skill=361801,dest=dest,power=power,dog=self.dog,generation=self.generation)
                self._queue(now+50,'erlang_ready',self.ready)
                return self.remove_buff(361201,now)+[scene(skills=(self._skill_event(361801,start,start,ready=1),)),self._cooldown(1,True),self._cooldown(1)]
            self.cooldowns[1]=now+self.skill_cooldown(8000, 1)
            field=self.arena.geometry
            packets=self.shoot(361501,start,dest,now,power*D('1.12'),school='physical',power=power,through_walls=True,
                               range_multiplier=D(str(dog_run(start,dest,field.width,field.height)))/DOG_RANGE)
            self.dog=next(args[1][0] for _,_,cb,args in reversed(sorted(self.arena.pending)) if cb.__self__ is self and cb.__name__=='_event' and args[0]=='flight')
            return packets+self._buff(361201,now,duration=self.dog['finish']-now)+[self._cooldown(1,True),self._cooldown(1)]
        if slot==10:
            self.cooldowns[10]=now+self.skill_cooldown(6000, 10);packets=[scene(skills=(self._skill_event(361401,start,start),)),self._cooldown(10)]
            for target in enemies(self,area=True):
                if math.dist(start,target.position_at(now))>192:continue
                packets.extend(self._hit(target,power*D('.6'),power,self.generation,now))
                packets.extend(self._mark(target,now))
            self._queue(now+400,'erlang_r2',dict(power=power,generation=self.generation))
            return packets+self._buff(361404,now,duration=MARK_DURATION)+self._buff(361405,now,duration=MARK_DURATION)
        if phase==1:self.cooldowns[2]=now+self.skill_cooldown(15000, 2)
        packets=self.remove_buff(361303,now)+self.remove_buff(361603,now)
        if phase<4:
            skill=PHASE_SKILLS[phase]
            windup=PLANT_WINDUP if phase==3 else 100
            angle=math.atan2(dest[1]-start[1],dest[0]-start[0])
            preview_dist=self._ult_range(phase,now)
            aim_dest=_aim_dest(start,dest,preview_dist,angle)
            self.ready=dict(slot=2,skill=skill,dest=dest,angle=angle,power=power,phase=phase,generation=self.generation)
            self._queue(now+windup,'erlang_ready',self.ready)
            return packets+[scene(skills=(self._skill_event(skill,start,aim_dest,ready=1),)),self._cooldown(2)]
        self.phase=1;self.phase_end=self.phase_gap=0;scale=self._ult_scale(now);context=dict(counts={},scale=scale)
        angle=math.atan2(dest[1]-start[1],dest[0]-start[0])
        for offset in (-15,0,15):
            a=angle+math.radians(offset);end=(start[0]+round(EYE_RANGE*math.cos(a)),start[1]+round(EYE_RANGE*math.sin(a)))
            packets.extend(self.shoot(361701,start,end,now,power*2,school='physical',power=power,through_walls=True,range_multiplier=scale,context=context))
        return packets+[self._cooldown(2,True),self._cooldown(2)]
