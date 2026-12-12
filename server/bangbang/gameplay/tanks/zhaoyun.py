"""Zhao Yun: separate charge clocks, missing-health defense and a three-stage Space."""
from bangbang.engine.viewers import human, private
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.collision import actor_contact, point_at, rect_contact
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import LONG_SAT_DRAG,LONG_SAT_PRESS,LONG_SAT_TAP,props,scene,stop_move
from bangbang.gameplay.tanks._melee_common import aimed,enemies,in_cone,in_strip,prepare_displacement

SLOTS={0:342100,1:342201,2:342301,10:342401}
E_RECHARGE_MS=3500
R_RECHARGE_MS=8000
R_E_REFUND_PER_TARGET_MS=300
SKILL_ARMOR_PENETRATION=D('.2')
E_KNOCKBACK=72
KNOCKBACK_SPEED=600
GUARD_MS=3000  # Server-only HP floor; template 342104 is absent from the client catalog, so no buff is sent.
GUARD_THRESHOLD=D('.1')
GUARD_COOLDOWN_MS=45_000
LIFESTEAL=D('.50')
LOW_HP_HEAL_COOLDOWN_MS=20_000
LOW_HP_HEAL_THRESHOLD=D('.15')
MAX_DAMAGE_REDUCTION=D('.4')
MAX_ARMOR_BONUS=D('.25')
SPACE_RECAST_MS=5000      # window to trigger the second Space after the root
SPACE_HOLD_MS=220
SPACE_HOLD_NETWORK_MARGIN_MS=50
SPACE_DASH_RANGE=480
SPACE_DASH_SPEED=960       # 480 units in 12 frames of the 24 fps dragon effect
SPACE_DASH_WIDTH=192
SPACE_DASH_KNOCKBACK=180
SPACE_DASH_VISUAL=2       # HTML5 skill event phase for the dragon attached to the dash
SPACE_DASH_DAMAGE=D('3.4')  # x attack; E dash is 2.06
SPACE_FINAL_MS=3000       # window for the third Space after the dash lands
SPACE_ROOT_DAMAGE=SPACE_DASH_DAMAGE/2  # x attack; first cast = 1/2 of the dash hit
SPACE_FINAL_DAMAGE=SPACE_DASH_DAMAGE/2  # x attack; third cast = 1/2 of the dash hit


class ZhaoYunActions(TankActions):
    UNIVERSAL_INCOMING_REDUCTION=True

    def __init__(self,*args):
        super().__init__(*args)
        self.e_count,self.r_count=1,2
        self.e_next_charge=self.r_next_charge=0
        self.passive_ready_at=0
        self.guard_until=0
        self.low_hp_heal_ready_at=0
        self.ready=self.channel=self.dash=None
        self.r_visual=None
        self.space_recast=None

    def _cooldown(self,slot):
        count=int(bool(self.e_count)) if slot==1 else self.r_count if slot==10 else -1
        next_charge=self.e_next_charge if slot==1 and not count else self.r_next_charge if slot==10 else 0
        if slot==2 and self.space_recast and self.space_recast.get('stage',2)==2:
            # Uncharged Space uses this unused native timestamp for the Long Sát deadline.
            next_charge=self.space_recast['until']
        return 1572,props(SLOTS[slot],slot,count,self.cooldowns[slot],next_charge)+struct.pack('<I',self.id)

    def _update_e_recharge(self,now,refund=0):
        if not self.e_next_charge or (not refund and self.e_next_charge>now):
            return []
        self.e_next_charge-=refund
        if self.e_next_charge<=now:
            self.e_count,self.e_next_charge=1,0
        return [self._cooldown(1)]

    def on_spawn(self,now):
        self.space_recast=None
        return self._buff(342101,now)

    def _missing_health_ratio(self):
        return min(D(1),max(D(0),1-self.hp/self.max_hp))

    def combat_stat(self,key,now):
        value=super().combat_stat(key,now)
        if key in ('iArmor','iEgArmor') and not self.arena.disable_passives:
            value*=1+MAX_ARMOR_BONUS*self._missing_health_ratio()
        return value

    def modify_incoming_damage(self,source,raw,school,basic,now):
        return (MAX_DAMAGE_REDUCTION*self._missing_health_ratio(),)

    def _guard_protects(self,now):
        return not self.arena.disable_passives and (now>=self.passive_ready_at or now<self.guard_until)

    def damage_hp_floor(self,now):
        floor=super().damage_hp_floor(now)
        return max(floor,D(1)) if self._guard_protects(now) else floor

    def _activate_guard_if_low(self,now):
        if now<self.passive_ready_at or self.arena.disable_passives or not 0<self.hp<self.max_hp*GUARD_THRESHOLD:
            return []
        if self.in_stasis():
            return []
        self.guard_until=now+GUARD_MS
        self.passive_ready_at=now+GUARD_COOLDOWN_MS
        return []

    def _heal_if_low(self,now):
        if (self.arena.disable_passives or now<self.low_hp_heal_ready_at
                or not 0<self.hp<self.max_hp*LOW_HP_HEAL_THRESHOLD):
            return []
        ratio=D('.05') if self.hp<self.max_hp*D('.10') else D('.03')
        self.low_hp_heal_ready_at=now+LOW_HP_HEAL_COOLDOWN_MS
        return self.restore_hp(self.max_hp*ratio,now)

    def commit_hp(self,hp,now,*,critical=False):
        previous=self.hp
        if self.alive and hp<previous and self._guard_protects(now):
            hp=max(hp,min(previous,D(1)))
        packets=super().commit_hp(hp,now,critical=critical)
        if self.hp<previous:
            packets.extend(self._activate_guard_if_low(now))
            packets.extend(self._heal_if_low(now))
        return packets

    def damage(self,raw,now,**kwargs):
        current=self.alive and not self.arena.disable_passives
        flight=getattr(self.arena,'current_flight',None)
        if flight:
            current=current and flight['source_generation']==self.generation
        if current:
            kwargs['lifesteal']=LIFESTEAL
        return super().damage(raw,now,**kwargs)

    def _skill_hit(self,target,raw,now):
        return self.damage(raw,now,target=target,penetration_bonus=SKILL_ARMOR_PENETRATION)

    def _dash_knockback(self,target,destination,distance,now):
        if not target.alive or target.cc_immune(now) or target.effect_blocked():
            return []
        origin,packets=prepare_displacement(target,now)
        dest=aimed(origin,destination,distance)
        if dest!=origin:
            duration=target._set_motion(origin,dest,KNOCKBACK_SPEED,now,kind=1)
            target.forced_until=now+duration
            packets.append(scene(moves=(self._move_event(target.motion[1],KNOCKBACK_SPEED,1,target.id),)))
        return packets

    def _speed(self,now):
        return 0 if self.ready or self.channel else super()._speed(now)

    def blocked(self,action,now):
        return bool(self.ready or self.channel or self.dash) or super().blocked(action,now)

    def ignores_water_walls(self,now):
        return bool(self.dash and self.dash.get('through_water') and self.motion and now<self.motion[3])

    def cc_immune(self,now,*,slow=False):
        return self.ignores_water_walls(now) or super().cc_immune(now,slow=slow)

    def _dash_landing(self,cast,position,now):
        if cast.get('through_water'):
            return self.arena.clip_motion(cast['start'],position,now,through_water=True)
        return position

    def _drag_target(self,cast,target,now):
        if not target.alive or target.cc_immune(now) or target.effect_blocked():
            return []
        origin,packets=prepare_displacement(target,now)
        if self.dash is not cast:
            return packets
        landing=self.motion[1]
        remaining=max(1,self.motion[3]-now)
        speed=max(1,min(32767,round(math.dist(origin,landing)*1000/remaining)))
        duration=target._set_motion(origin,landing,speed,now,kind=1,through_water=True)
        cast['dragged'][target.id]=dict(generation=target.generation,motion=target.motion)
        target.forced_until=now+max(remaining,duration)
        packets.append(scene(moves=(target._move_event(target.motion[1],speed,1),)))
        return packets

    def _release_drag(self,cast,now,landing=None):
        packets=[]
        for ident,held in cast.get('dragged',{}).items():
            target=self.arena.actors.get(ident)
            if not target or not target.alive or target.generation!=held['generation'] or target.motion!=held['motion']:
                continue
            current=target.position_at(now) if landing is None else landing
            final=self.arena.clip_motion(held['motion'][0],current,now,through_water=True)
            target.position,target.motion=final,None
            target.forced_until=now
            packets.append(stop_move(self.scene_id,target.id,final))
        return packets

    def _stop_packets(self,packets,position,movement=()):
        # Install ready/auto-move before stopMoveAt retries held movement;
        # never let the old walking tween finish after selfSpeed becomes zero.
        attrs=[p for p in packets if p[0]==1560]
        stop=stop_move(self.scene_id,self.id,position)
        return [p for p in packets if p[0]!=1560 and p!=stop and p not in movement]+[stop]+list(movement)+attrs

    def interrupt(self,now):
        packets=[]
        if self.space_recast:
            self.space_recast.pop('begin',None)
        if self.ready or self.channel or self.dash:
            pos=self.position_at(now)
            if self.dash:
                origin=self.motion[0] if self.motion else self.dash.get('start',pos)
                pos=(self._dash_landing(self.dash,pos,now) if self.dash.get('through_water')
                     else self.move_destination(origin,pos))
            self.position,self.motion=pos,None
            packets.append(stop_move(self.scene_id,self.id,pos))
            if self.dash:
                packets.extend(self._release_drag(self.dash,now))
        if self.ready or (self.dash and self.dash.get('space')):
            packets.append((1583,struct.pack('<II',self.id,342301)))
        if self.channel or self.r_visual:
            packets.append((1583,struct.pack('<II',self.id,342401)))
        controlled=bool(self.channel or self.dash)
        self.r_visual=None
        self.ready=self.channel=self.dash=None
        self.forced_until=now
        if controlled:
            for template in (342211,342402,342403,50353):
                packets.extend(self.remove_buff(template,now))
        return packets+self.sync_speed(now)

    def update(self,now):
        packets=self._activate_guard_if_low(now)
        packets.extend(self._heal_if_low(now))
        for template in (342102,342103):  # Saved battles can carry the old stacks.
            if template in self.buff_stacks:
                packets.extend(self.remove_buff(template,now))
        packets.extend(self._update_e_recharge(now))
        while self.r_next_charge and self.r_next_charge<=now:
            self.r_count=min(2,self.r_count+1)
            self.r_next_charge=self.r_next_charge+self.skill_cooldown(R_RECHARGE_MS) if self.r_count<2 else 0
            packets.append(self._cooldown(10))
        if self.space_recast and now>self.space_recast['until']:
            # Window missed: the full cooldown still counts from the first cast.
            self.cooldowns[2]=max(self.cooldowns[2],self.space_recast['full'])
            self.space_recast=None
            packets.append(self._cooldown(2))
        if self.space_recast and 'begin' in self.space_recast and (self.blocked('attack',now) or self.skill_sealed(2,now)):
            self.space_recast.pop('begin')
        if self.ready and self.skill_sealed(2,now):
            packets.extend(self.interrupt(now))
        return packets+super().update(now)

    def _event(self,now,kind,data):
        if kind=='zhao_visual_end':
            cast,=data
            if self.r_visual is not cast:return []
            self.r_visual=None
            return [(1583,struct.pack('<II',self.id,342401))]
        if kind=='zhao_dash':
            cast,=data
            if self.dash is not cast or not self.alive:
                return []
            start,end=self.position_at(cast['previous']),self.position_at(now)
            packets=[]
            for target in enemies(self):
                key=target.id,target.generation
                if key in cast['hits'] or actor_contact(start,end,target,cast['previous'],now) is None:
                    continue
                cast['hits'].add(key)
                packets.extend(self._skill_hit(target,cast['power']*D('2.06'),now)[0])
                for t in (342205,342206,342208):
                    packets.extend(self._buff(t,now,target.id))
                packets.extend(self._buff(342207,now,duration=3000))
                if self.motion:
                    packets.extend(self._dash_knockback(target,self.motion[1],E_KNOCKBACK,now))
                if self.dash is not cast:
                    return packets
            if not self.motion or now>=min(cast['end'],self.motion[3]):
                end=self._dash_landing(cast,end,now)
                self.position,self.motion=end,None
                packets.append(stop_move(self.scene_id,self.id,end))
                self.dash=None;self.forced_until=now
                packets.extend(self.remove_buff(342211,now)+self.remove_buff(50353,now))
                return packets
            cast['previous']=now;self._queue(min(now+20,self.motion[3]),kind,cast)
            return packets
        if kind=='zhao_space_dash':
            cast,=data
            if self.dash is not cast or not self.alive:
                return []
            if 'dragged' in cast and self.motion!=cast['motion']:
                return self.interrupt(now)
            if 'pending_pull' not in cast:
                # Recover the link for checkpoints saved before the combo shared it.
                cast['pending_pull']=next((args[1][0] for _,_,callback,args in self.arena.pending
                    if callback==self._event and args[0]=='zhao_pull'
                    and args[1][0]['generation']==self.generation),None)
            pull=cast['pending_pull']
            start=cast['previous_position']
            end=self.position_at(now)
            packets=[]
            if start!=end:
                ux,uy=cast['direction']
                half_width=SPACE_DASH_WIDTH/2
                # Sweep the width of the dash against each target's relative motion.
                for target in enemies(self,area=True):
                    key=target.id,target.generation
                    if key in cast['hits']:
                        continue
                    x0,y0=target.position_at(cast['previous'])
                    x1,y1=target.position_at(now)
                    x0,y0=x0-start[0],y0-start[1]
                    x1,y1=x1-end[0],y1-end[1]
                    before=(x0*ux+y0*uy,y0*ux-x0*uy)
                    after=(x1*ux+y1*uy,y1*ux-x1*uy)
                    if rect_contact(before,after,((0,-half_width,0,half_width),)) is None:
                        continue
                    cast['hits'].add(key)
                    packets.extend(self._skill_hit(target,cast['power']*SPACE_DASH_DAMAGE,now)[0])
                    if self.dash is not cast:
                        return packets
                    if target.alive and target.is_area_targetable() and not target.cc_immune(now):
                        version=target.buff_versions.get(342304,0)
                        packets.extend(self._buff(342304,now,target.id))
                        if self.dash is not cast:
                            return packets
                        if target.buff_versions.get(342304,0)!=version:
                            # Long Sát supersedes Long Định's pending pull on this life.
                            if pull and key in pull['targets']:
                                pull['targets'].remove(key)
                            if 'dragged' in cast:
                                packets.extend(self._drag_target(cast,target,now))
                            else:
                                # Root stops the previous motion before the new push.
                                x,y=target.position_at(now)
                                dest=(x+ux*SPACE_DASH_KNOCKBACK,y+uy*SPACE_DASH_KNOCKBACK)
                                packets.extend(self._dash_knockback(target,dest,SPACE_DASH_KNOCKBACK,now))
                    if self.dash is not cast:
                        return packets
            if self.motion and now<self.motion[3]:
                cast['previous'],cast['previous_position']=now,end
                self._queue(min(now+20,self.motion[3]),kind,cast)
                return packets
            end=self._dash_landing(cast,end,now)
            self.position,self.motion=end,None
            packets.append(stop_move(self.scene_id,self.id,end))
            packets.extend(self._release_drag(cast,now,end))
            self.dash=None;self.forced_until=now
            packets.append((1583,struct.pack('<II',self.id,342301)))
            if cast.get('full') is not None:
                self.space_recast=dict(until=now+SPACE_FINAL_MS,full=cast['full'],stage=3)
                self.cooldowns[2]=now
                packets.append(self._cooldown(2))
            return packets+self.remove_buff(50353,now)
        if kind=='zhao_stab':
            cast,index=data
            if self.channel is not cast or not self.alive:
                return []
            start=self.position_at(now)
            # iMultiType=5 loops until S1583. Reusing its key without stopping
            # first strands the previous MovieClip in EffectLayer forever.
            packets=[(1583,struct.pack('<II',self.id,342401))] if self.r_visual else []
            self.r_visual=cast
            packets.append(scene(skills=(self._skill_event(342401,start,cast['dest']),)))
            hits=cast.setdefault('hits',set())
            previous_hits=len(hits)
            for target in enemies(self,area=True):
                if in_cone(target.position_at(now),start,cast['dest'],240,90):
                    raw=cast['power']*D('.5')
                    if target.has_buff(342208,now) and target.buff_sources.get(342208)==self.id:
                        raw*=D('1.25')
                    key=target.id,target.generation
                    shields=target.shields
                    damage_packets,hit=self._skill_hit(target,raw,now)
                    packets.extend(damage_packets)
                    if target.camp==0 and target.info.get('map_object'):
                        continue
                    if hit or any(shield.expires_ms>now and shield not in target.shields for shield in shields):
                        hits.add(key)
            refund=(len(hits)-previous_hits)*R_E_REFUND_PER_TARGET_MS
            if refund:
                packets.extend(self._update_e_recharge(now,refund))
            if index==5:
                self.channel=None
                self._queue(now+200,'zhao_visual_end',cast)
                packets.append(stop_move(self.scene_id,self.id,start))
                packets.extend(self.remove_buff(342402,now)+self.remove_buff(342403,now)
                               +self.remove_buff(50353,now)+self.sync_speed(now))
            elif human(self) and not cast['aim_pending']:
                cast['aim_pending']=True
                packets.append(private(self,(1590,b'')))
            return packets
        if kind=='zhao_field':
            cast,=data
            if self.ready is not cast or not self.alive:
                return []
            self.ready=None
            packets=[]
            if cast.get('final'):
                for target in enemies(self,area=True):
                    if in_strip(target.position_at(now),cast['start'],cast['dest'],480,192):
                        packets.extend(self._skill_hit(target,cast['power']*SPACE_FINAL_DAMAGE,now)[0])
                return packets+self.sync_speed(now)
            cast['targets']=[]
            if self.space_recast:
                self.space_recast['pending_pull']=cast
            for target in enemies(self,area=True):
                if in_strip(target.position_at(now),cast['start'],cast['dest'],480,192):
                    version=target.buff_versions.get(342304,0)
                    packets.extend(self._buff(342304,now,target.id))
                    # Capture only a successfully rooted life. A rejected first
                    # root must not become a delayed pull after immunity ends.
                    if target.buff_versions.get(342304,0)!=version:
                        cast['targets'].append((target.id,target.generation))
                    packets.extend(self._skill_hit(target,cast['power']*SPACE_ROOT_DAMAGE,now)[0])
            self._queue(now+1000,'zhao_pull',cast)
            return packets+self.sync_speed(now)
        if kind=='zhao_pull':
            cast,=data
            center=point_at(cast['start'],cast['dest'],.5)
            packets=[]
            for ident,generation in cast['targets']:
                target=self.arena.actors.get(ident)
                if (not target or not target.alive or target.generation!=generation
                        or not target.is_area_targetable() or target.cc_immune(now)):
                    continue
                version=target.buff_versions.get(342304,0)
                # Revalidate the native protection/rejection rules at impact.
                # _buff stops the whole old motion at a valid tank position;
                # do not sample an in-wall dash point before interrupting it.
                packets.extend(self._buff(342304,now,target.id))
                if (target.buff_versions.get(342304,0)==version or not target.alive
                        or not target.is_area_targetable() or target.cc_immune(now)):
                    continue
                packets.extend(target.interrupt(now))
                pos=target.stop_position(now)
                target.position,target.motion=target.move_destination(pos,center),None
                packets.append(stop_move(self.scene_id,target.id,target.position))
            return packets
        return super()._event(now,kind,data)

    def handle(self,message,payload):
        if message==510:
            packets=self.arena.tick(self.clock())
            if not self.arena.input_open(self.clock(),self):return packets
            if self.channel and self.channel['aim_pending'] and len(payload)>=12:
                scene_id,_,_,x,y=struct.unpack_from('<Ihhhh',payload)
                if scene_id==self.scene_id:
                    self.channel['dest']=x,y
                    self.channel['aim_pending']=False
            return packets
        if message==514:
            packets=self.arena.tick(self.clock())
            if not self.arena.input_open(self.clock(),self):return packets
            if self.channel and len(payload)==8:
                scene_id,x,y=struct.unpack_from('<Ihh',payload)
                if scene_id==self.scene_id:
                    self.channel['dest']=x,y
            return packets
        return super().handle(message,payload)

    def _cast_input(self,slot,start,dest,target,now,options):
        if not options:
            return self.cast(slot,start,dest,target,now)
        recast=self.space_recast
        if (len(options)!=1 or slot!=2 or not recast or recast.get('stage',2)!=2
                or now>recast['until'] or self.blocked('attack',now) or self.cooldowns[2]>now):
            return []
        option=options[0]
        if option==LONG_SAT_PRESS:
            recast['begin']=now
            return []
        began=recast.pop('begin',None)
        if option==LONG_SAT_TAP:
            return self.cast(slot,start,dest,target,now)
        # The browser waits the full interval; allow a small difference in packet transit time.
        if option==LONG_SAT_DRAG and began is not None and now-began>=SPACE_HOLD_MS-SPACE_HOLD_NETWORK_MARGIN_MS:
            return self.cast(slot,start,dest,target,now,drag=True)
        return []

    def cast(self,slot,start,dest,target_id,now,*,drag=False):
        if slot not in SLOTS or self.blocked('attack',now) or self.skill_sealed(slot,now) or self.cooldowns[slot]>now:
            return []
        if start==dest or not self._inside(dest) or slot==1 and not self.e_count or slot==10 and not self.r_count:
            return []
        power=self.combat_stat('iAttack',now)
        if slot==2 and self.space_recast:
            if self.space_recast.get('stage')==3:
                return self._space_final(start,dest,now,power)
            return self._space_dash(start,dest,now,power,drag=drag)
        self.cooldowns[slot]=now+self.skill_cooldown({0:self.fire_interval(now),1:1500,2:20000,10:1500}[slot], slot)
        if slot==1:
            self.e_count=0
            self.e_next_charge=now+self.skill_cooldown(E_RECHARGE_MS)
        elif slot==10:
            self.r_count-=1
            if not self.r_next_charge:
                self.r_next_charge=now+self.skill_cooldown(R_RECHARGE_MS)
        packets=[self._cooldown(slot)]
        if slot==0:
            return packets+self.shoot(342100,start,dest,now,power,school='physical',basic=True)
        if slot==1:
            intended=aimed(start,dest,360,fixed=True)
            body,stopped=prepare_displacement(self,now,interrupt=False)
            body=body if stopped else start
            duration=self._set_motion(body,intended,600,now,kind=3,through_water=True)
            self.forced_until=now+duration
            self.dash=dict(start=body,previous=now,end=now+duration,power=power,hits=set(),
                           generation=self.generation,through_water=True)
            self._queue(now+min(20,duration),'zhao_dash',self.dash)
            packets+=self._buff(50353,now)+self._buff(342211,now,duration=duration)
            return self._stop_packets(packets,body,[scene(moves=(self._move_event(self.motion[1],600,3),))])
        body,stopped=prepare_displacement(self,now,interrupt=False)
        body=body if stopped else start
        self.position,self.motion=body,None
        if slot==10:
            self.channel=dict(dest=dest,power=power,generation=self.generation,end=now+1000,aim_pending=human(self))
            for index in range(1,6):
                self._queue(now+index*200,'zhao_stab',self.channel,index)
            packets+=self._buff(50353,now)+self._buff(342402,now,duration=1000)+self._buff(342403,now,duration=1000)
            return self._stop_packets(packets+([private(self,(1590,b''))] if human(self) else [])+self.sync_speed(now),body)
        # First Space roots as before and opens a short window for the dash.
        self.space_recast=dict(until=now+SPACE_RECAST_MS,full=self.cooldowns[2])
        self.cooldowns[2]=now+300
        packets[0]=self._cooldown(2)
        self.ready=dict(slot=2,start=start,dest=aimed(start,dest,480,fixed=True),generation=self.generation,power=power)
        self._queue(now+100,'zhao_field',self.ready)
        return self._stop_packets(packets+[scene(skills=(self._skill_event(342301,start,self.ready['dest'],ready=1),))]+self.sync_speed(now),body)

    def _space_final(self,start,dest,now,power):
        """Third Space: the first cast's field aimed anew, without the root."""
        self.cooldowns[2]=max(self.space_recast['full'],now+300)
        self.space_recast=None
        packets=[self._cooldown(2)]
        body,stopped=prepare_displacement(self,now,interrupt=False)
        body=body if stopped else start
        self.position,self.motion=body,None
        self.ready=dict(slot=2,start=body,dest=aimed(body,dest,480,fixed=True),generation=self.generation,
                        power=power,final=True)
        self._queue(now+100,'zhao_field',self.ready)
        return self._stop_packets(packets+[scene(skills=(self._skill_event(342301,body,self.ready['dest'],ready=1),))]+self.sync_speed(now),body)

    def _space_dash(self,start,dest,now,power,*,drag=False):
        """Second Space: carry the dragon effect and hit enemies as the dash passes."""
        recast=self.space_recast
        full=recast['full']
        # Locked until landing; the landing opens the third-cast window.
        self.cooldowns[2]=full
        self.space_recast=None
        packets=[self._cooldown(2)]
        body,stopped=prepare_displacement(self,now,interrupt=False)
        body=body if stopped else start
        intended=aimed(body,dest,SPACE_DASH_RANGE,fixed=True)
        duration=self._set_motion(body,intended,SPACE_DASH_SPEED,now,kind=3,through_water=True)
        body,landing,_,end=self.motion
        length=math.dist(body,landing) or 1
        direction=((landing[0]-body[0])/length,(landing[1]-body[1])/length)
        self.forced_until=now+duration
        self.dash=dict(start=body,previous=now,previous_position=body,direction=direction,power=power,
                       hits=set(),generation=self.generation,space=True,full=full,through_water=True)
        if drag:
            self.dash.update(dragged={},motion=self.motion)
        if 'pending_pull' in recast:
            self.dash['pending_pull']=recast['pending_pull']
        self._queue(min(now+20,end),'zhao_space_dash',self.dash)
        packets+=self._buff(50353,now)
        move=self._move_event(landing,SPACE_DASH_SPEED,3)
        visual=self._skill_event(342301,body,landing,ready=SPACE_DASH_VISUAL)
        return self._stop_packets(packets,body,[scene(moves=(move,),skills=(visual,))])
