"""Ichigo: three-step reserves, Bankai slots and four generation-bound cuts."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.persistence.template_repo import table_row
from bangbang.engine.collision import rect_contact
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props,scene
from bangbang.gameplay.tanks._melee_common import enemies,in_strip,piercing_step

SLOTS={0:339100,1:339201,2:339301,10:339401}
E_RECHARGE=8000  # User rule: each E charge takes 8 s (native 6 s).
E_MAX=2  # User rule: E stores 2 charges (native 3).
BASIC_POWER=D('0.9')
KIEM_POWER=D('0.72')
STEP_POWER=D('1.125')
R_POWER=D('1.485')
SLASH_POWER=D('1.08')
GAI_CUT=D('1.125')
GAI_WEAKNESS=339347
WEAK_FACTOR=D('0.70')
# User rule: Bankai Space chain is Bankai -> Nguyet Nha Tan Nhan slash (339305) -> Gai Hac Luu.
SLASH_RADIUS=45  # 1.25x R's 72 px width (36 px half-width).
SLASH_MP=40
SLASH_SLOW=339348
GAI_MIN_WINDOW=2000  # Gai Hac Luu stays usable at least this long after the slash.


class IchigoActions(TankActions):
    R_COST = 30

    def __init__(self,*args):
        super().__init__(*args)
        self.mp=150;self.e_count=E_MAX;self.e_next_charge=0
        self.ready=self.vanish=None;self.next_stack_at=0
        self.kiem=[]  # Held Kiem Ap charges (max 2); True = Kiem Sieu Ap (from Bankai).

    def _skill(self,slot,now):
        if slot==0:return 339121 if self.has_buff(339111,now) else 339106 if self.has_buff(339308,now) else 339100
        if slot==2 and self.has_buff(339303,now):return 339306
        if slot==2 and self.has_buff(339302,now):return 339305  # R no longer changes in Bankai.
        return SLOTS[slot]

    def _cooldown(self,slot,changed=False):
        skill=self._skill(slot,self.clock())
        # Holding Kiem Ap: slot 0 shows ready, so a click is not held back by the gun's fire interval.
        # The Bankai Space chain (339305, 339306) is ready while its buff lasts.
        end=0 if skill in (339305,339306,339121) else self.cooldowns[slot]
        body=props(skill,slot,self.e_count if slot==1 else -1,end,self.e_next_charge if slot==1 else 0)
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def _resource(self,delta):
        if getattr(self,'noel_box',None):return []  # Stasis suppresses resource effects too.
        old,self.mp=self.mp,max(0,min(150,self.mp+delta))
        return [scene(mp=(struct.pack('<Ii',self.id,self.mp),))] if old!=self.mp else []

    def on_spawn(self,now):
        self.mp=150;self.ready=self.vanish=None;self.next_stack_at=0;self.kiem=[]
        self._queue(now+3000,'ichigo_energy',self.generation)
        return self._buff(339101,now)+self._buff(339102,now)+[scene(mp=(struct.pack('<Ii',self.id,self.mp),))]+[self._cooldown(s,True) for s in (0,2,10)]

    @property
    def super_kiem(self):
        return bool(getattr(self,'kiem',None)) and self.kiem[0]

    def _sync_kiem(self,now):
        # 339111 stacks = all held charges, 339131 stacks = super charges.
        # Both are permanent until spent; death clears every buff.
        packets=[];held=len(self.kiem);sup=sum(self.kiem)
        for template,n in ((339111,held),(339131,sup)):
            if n:
                if not self.has_buff(template,now) or self.buff_stacks.get(template)!=n:
                    packets.extend(self._buff(template,now,duration=-1,stacks=n))
            elif self.has_buff(template,now):packets.extend(super().remove_buff(template,now))
        return packets+[self._cooldown(0,True),self._cooldown(0)]

    def _empower(self,now):
        # User rules: held until spent, up to 2 charges. Any charge gained in
        # Bankai is Kiem Sieu Ap; held charges are upgraded when Bankai starts
        # (ichigo_form empowers after 339308) and stay super after it ends.
        if not getattr(self,'kiem',None) or not self.has_buff(339111,now):self.kiem=[]  # Death wipes all.
        if len(self.kiem)<2:self.kiem.append(False)
        if self.has_buff(339308,now):self.kiem=[True]*len(self.kiem)
        self.kiem.sort(reverse=True)  # Super charges are spent first.
        return self._sync_kiem(now)

    def _hit(self,target,power,now,*,critical_display=False):
        packets,lost=self.damage(power,now,target=target,critical_display=critical_display)
        if lost and self.alive and now>=self.next_stack_at:
            self.next_stack_at=now+500
            for template in (339112,339113,339114):packets.extend(self._buff(template,now))
        return packets

    def remove_buff(self,template,now,*,expired=False):
        packets=super().remove_buff(template,now,expired=expired)
        if template in (339111,339131):
            # Lost outside a spend (death, dispel): every charge goes.
            had=bool(getattr(self,'kiem',None));self.kiem=[]
            if had and template==339111 and self.has_buff(339131,now):packets.extend(super().remove_buff(339131,now))
        if template in (339111,339308,339303,339302):
            slot={339111:0,339308:0,339303:2,339302:2}[template]
            packets.append(self._cooldown(slot,True));packets.append(self._cooldown(slot))
        return packets

    def cleanse(self,now):
        packets=super().cleanse(now)
        for owner,template in list(self.active_buffs):
            source=self.arena.actors.get(self.buff_sources.get(template))
            if owner==self.id and source and source.camp!=self.camp and int(table_row('BuffTemplate_table.xml',nBuffId=template)['nEffectType']) in (30,35,36,39,62,66):
                packets.extend(self.remove_buff(template,now))
        return packets

    def damage(self,raw,now,**kwargs):
        # Apply on impact, including projectiles already in flight. Healing still uses full AP.
        if self.has_buff(GAI_WEAKNESS,now):
            raw=D(raw)*WEAK_FACTOR
        return super().damage(raw,now,**kwargs)

    def fire_interval(self,now):
        interval=super().fire_interval(now)
        return math.ceil(interval/WEAK_FACTOR) if self.has_buff(GAI_WEAKNESS,now) else interval

    def _speed(self,now):
        if self.vanish:return 0
        speed=super()._speed(now)
        # Apply once after the 180% cap, even when two or three windows overlap.
        if self.has_buff(339301,now) or self.has_buff(339205,now) or self.has_buff(SLASH_SLOW,now):
            return round(speed*.9)
        return speed

    def blocked(self,action,now):
        return bool(self.vanish) or super().blocked(action,now)

    def cc_immune(self,now,*,slow=False):
        return bool(self.vanish) or super().cc_immune(now,slow=slow)

    def reject_buff(self,row,source,now):
        return bool(self.vanish and source.camp!=self.camp)

    def _end_vanish(self,now):
        cast,self.vanish=self.vanish,None
        if not cast:return []
        self.info['untargetable']=cast['was_untargetable'];self.info['damage_immune']=cast['was_immune']
        packets=self.remove_buff(339336,now)+self.remove_buff(339346,now)
        packets.extend(self.remove_object(cast['object']))
        if self.alive:
            packets.extend(self._buff(GAI_WEAKNESS,now))
        return packets+self.sync_speed(now)

    def interrupt(self,now):
        if self.alive and self.vanish:return []
        self.ready=None
        return self._end_vanish(now) if not self.alive else []

    def update(self,now):
        packets=[]
        while self.e_next_charge and self.e_next_charge<=now:
            self.e_count=min(E_MAX,self.e_count+1)
            self.e_next_charge=self.e_next_charge+self.skill_cooldown(E_RECHARGE) if self.e_count<E_MAX else 0
            packets.append(self._cooldown(1))
        return packets+super().update(now)

    def _blade(self,flight,target,now):
        if flight['basic']:
            targets=[target] if flight['template']==339100 else [t for t in enemies(self,area=True) if math.dist(target.position_at(now),t.position_at(now))<=96]
            packets=[]
            for t in targets:packets.extend(self.damage(flight['raw'],now,target=t,basic=True)[0])
            return packets
        current=self.alive and self.generation==flight['source_generation']
        packets=self._hit(target,flight['raw'],now) if current else self.damage(flight['raw'],now,target=target)[0]
        return packets+self._buff(339315 if flight['template']==339305 else 339402,now,target.id)

    def _flight(self,flight,now):
        if flight['template']==339201:
            if now<flight['finish']:
                self._queue(flight['finish'],'flight',flight)
                return []
            return [scene(expired_bullets=(struct.pack('<I',flight['id']),))]
        radius=SLASH_RADIUS if flight['template']==339305 else 36
        return piercing_step(self,flight,now,self._blade,pierce=not flight['basic'],contact_radius=radius)

    def _slashes(self,start,dest,now):
        # User rule: one click spends every held charge, one full slash each (2 charges = x2).
        packets=self._enhanced(start,dest,now)
        while self.kiem:
            self.arena.damage_context=(self.id,self.generation,0,self._new_id(2))  # Own crystal rolls.
            packets.extend(self._enhanced(start,dest,now))
        return packets

    def _enhanced(self,start,dest,now):
        power=self.combat_stat('iAttack',now);packets=[];landed=False
        span=math.dist(start,dest) or 1
        sup=self.kiem.pop(0) if getattr(self,'kiem',None) else False
        # Kiem Sieu Ap: crit deals +150% (x2.5) instead of +100%, heal 130% AP, 20 energy.
        # Damage is 72% AP (crit 144% / super crit 180%); heal still uses full AP.
        crit_mult,heal_mult,energy=(D('2.5'),D('1.3'),20) if sup else (2,1,15)
        for target in enemies(self,area=True):
            pos=target.position_at(now)
            if not in_strip(pos,start,dest,408,72) or rect_contact(start,pos,self.arena.water_rects(now)) is not None:continue
            # User rule: the closer to the far edge, the higher the odds:
            # crit 0->100% (x2 damage), stun 0->70% for 0.75 s.
            # Kiem Sieu Ap (every Bankai charge): stun 50->100% for 1 s.
            edge=max(0,min(1,((pos[0]-start[0])*(dest[0]-start[0])+(pos[1]-start[1])*(dest[1]-start[1]))/span/408))
            crit=self.arena.rng.random()<edge
            hit,lost=self.damage(power*KIEM_POWER*(crit_mult if crit else 1),now,target=target,basic=True,critical_display=crit)
            packets.extend(hit);landed|=lost
            stun=.5+.5*edge if sup else .7*edge
            if target.alive and self.arena.rng.random()<stun:packets.extend(self._buff(339122,now,target.id,duration=1000 if sup else 750))
            if target.buff_sources.get(339210)==self.id:packets.extend(target.remove_buff(339210,now))
            packets.extend(self._buff(339127,now,target.id))
        if landed:packets.extend(self.restore_hp(power*heal_mult,now)+self._resource(energy))
        packets.append(scene(skills=(self._skill_event(339121,start,dest),)))
        if sup:packets.extend(self._super_wave(start,dest,now))
        return packets+self._sync_kiem(now)

    def _super_wave(self,start,dest,now):
        # Visual only: a Getsuga wave (339401) rides over the slash across the
        # 408 strip. No flight is queued, so it deals no damage. 339305 is the
        # Bankai Space slash now and is drawn thicker by the client.
        length=math.dist(start,dest)
        if not length:return []
        end=tuple(round(start[i]+(dest[i]-start[i])*408/length) for i in (0,1))
        ident=self._new_id(2);speed=750  # 339401 native speed: 600 px / 800 ms.
        self._queue(now+round(408*1000/speed),'ichigo_wave_end',ident)
        return [scene(fires=(struct.pack('<IIhhhhhI',ident,self.id,*start,*end,speed,339401),))]

    @staticmethod
    def _airborne(target,now):
        return any(owner==target.id and end>now and table_row('BuffTemplate_table.xml',nBuffId=t).get('nBuffShowType')=='1'
                   for (owner,t),(_,end) in target.active_buffs.items())

    def gai_target(self,start,now):
        # Keep targeting and stealth rules, but skip line-of-sight for this recast.
        from bangbang.ai.legacy_policy import _visible_kind
        candidates=(t for t in self.arena.actors.values()
                    if t.camp!=self.camp and t.alive and math.dist(start,t.position_at(now))<=600
                    and self._airborne(t,now) and _visible_kind(self.arena,self,t,now) is not None)
        return min(candidates,key=lambda t:(math.dist(start,t.position_at(now)),t.id),default=None)

    def gai_landing(self,center,now):
        # Search from the target so an invalid pose cannot backtrack across the wall.
        return self.arena.geometry.nearest_walkable_position(center,water=self.arena.water_rects(now))

    def _event(self,now,kind,data):
        if kind=='ichigo_step':
            cast,=data
            if self.ready is not cast or not self.alive:return []
            self.ready=None;target=self.arena.actors.get(cast['target'])
            if not target or not target.alive or target.generation!=cast['target_generation']:return []
            start=self.position_at(now);aim=target.position_at(now);dest=self.blink_destination(start,aim)
            self.position,self.motion,self.forced_until=dest,None,now
            packets=self.shoot(339201,start,aim,now,0,school='physical',target=target,through_walls=True,fixed_destination=True)
            packets.append(scene(moves=(self._move_event(dest,0,5),)))
            if target.camp!=self.camp:
                packets.extend(self._hit(target,cast['power']*STEP_POWER,now))
                packets.extend(self._buff(339210,now,target.id))
            for template in (339204,339205,339206):packets.extend(self._buff(template,now))
            return packets+self._empower(now)
        if kind=='ichigo_wave_end':
            return [scene(expired_bullets=(struct.pack('<I',data[0]),))]
        if kind=='ichigo_energy':
            if not self.alive or data[0]!=self.generation:return []
            self._queue(now+3000,kind,*data);return self._resource(5)
        if kind=='ichigo_form':
            cast,=data
            if self.ready is not cast or not self.alive:return []
            self.ready=None;packets=self.cleanse(now)+self._resource(75)
            # User rule: Bankai cuts the remaining R cooldown and the charging E's
            # remaining time by 70% (no free charge, no full reset).
            if self.cooldowns[10]>now:self.cooldowns[10]=now+round((self.cooldowns[10]-now)*.3)
            if self.e_next_charge>now:self.e_next_charge=now+round((self.e_next_charge-now)*.3)
            # 339302 puts the slash on Space; Gai Hac Luu (339303) only follows the slash.
            for template in (339301,339302,339308,339309):packets.extend(self._buff(template,now))
            packets.extend(self._empower(now))
            return packets+[self._cooldown(s,True) for s in (0,2,10)]+[self._cooldown(10),self._cooldown(1)]
        if kind=='ichigo_cut':
            cast,index=data
            if self.vanish is not cast or not self.alive:return []
            packets=[]
            for ident,generation in cast['targets']:
                target=self.arena.actors.get(ident)
                if target and target.alive and target.generation==generation:
                    # Shown as a critical, like native; 112.5% AP per cut (4 cuts = 450%).
                    packets.extend(self._hit(target,cast['power']*GAI_CUT,now,critical_display=True))
            if index<3:self._queue(now+375,kind,cast,index+1)
            else:packets.extend(self._end_vanish(now))
            return packets
        return super()._event(now,kind,data)

    def _start_step(self,start,dest,target,now,power):
        self.e_count-=1
        if not self.e_next_charge:self.e_next_charge=now+self.skill_cooldown(E_RECHARGE)
        self.cooldowns[1]=now+self.skill_cooldown(1500, 1)
        self.ready=dict(slot=1,target=target.id,target_generation=target.generation,power=power)
        self._queue(now+50,'ichigo_step',self.ready)
        return self._resource(-40)+self._buff(339207,now)+[self._cooldown(1)]

    def cast(self,slot,start,dest,target_id,now):
        if slot not in SLOTS or not self.alive or self.vanish:return []
        skill=self._skill(slot,now)
        if slot!=2 or skill in (339305,339306):
            if self.blocked('attack',now) or self.skill_sealed(slot,now):return []
        # User rule: a clicked Kiem Ap has priority: it ignores the fire interval.
        kiem_click=slot==0 and skill==339121 and not self.auto_basic
        # The Bankai chain (slash, Gai Hac Luu) ignores Space's 25 s Bankai cooldown.
        # Auto-fire while a charge is held is paced by the client's clock: accept a
        # shot up to 80 ms early instead of losing a whole interval (see kakashi.cast).
        early=self.cooldowns[0]-now if slot==0 and skill==339121 and self.auto_basic else 0
        if not kiem_click and skill not in (339305,339306) and self.cooldowns[slot]>now and not 0<early<=80:return []
        if (slot in (0,10) or skill==339305) and start==dest or self.ready:return []
        target=self.arena.actors.get(target_id)
        if slot==1:
            if not self.e_count or self.mp<40 or not target or target.id==self.id or not target.alive or target.is_untargetable() or math.dist(start,target.position_at(now))>432:return []
            if target.has_buff(339210,now) and target.buff_sources.get(339210)==self.id:return []
            if target.camp!=self.camp:
                from bangbang.ai.legacy_policy import team_visible
                if not team_visible(self.arena,self,target,now):return []
        if slot==10 and self.mp<self.R_COST or skill==339305 and self.mp<SLASH_MP:return []
        if skill==339306:
            target=self.gai_target(start,now)
            if target is None or self.effect_blocked():return []
            landing=self.gai_landing(target.position_at(now),now)
            if landing is None:return []
        power=self.combat_stat('iAttack',now);packets=[]
        if slot==0 and skill==339121 and self.auto_basic:
            # User rule: auto-fire never spends Kiem Ap; only a mouse click does.
            skill=339106 if self.has_buff(339308,now) else 339100
        if slot==0:
            self.cooldowns[0]=now+max(0,early)+self.fire_interval(now)  # Auto-fire waits a full interval after a slash too.
            packets=self._slashes(start,dest,now) if skill==339121 else self.shoot(skill,start,dest,now,power*BASIC_POWER,school='physical',basic=True)
        elif slot==1:
            return self._start_step(start,dest,target,now,power)
        elif slot==10:
            self.cooldowns[10]=now+self.skill_cooldown(8000, 10);packets=self._resource(-self.R_COST)
            packets.extend(self.shoot(skill,start,dest,now,power*R_POWER,school='physical',through_walls=True))
            packets.extend(self._empower(now))
        elif skill==339305:
            # User rule: 108% AP, 40 MP, 1.25x R's width, knocks up 1.5 s (339315 in _blade).
            packets=self._resource(-SLASH_MP)+self._buff(SLASH_SLOW,now)
            packets.extend(self.shoot(skill,start,dest,now,power*SLASH_POWER,school='physical',through_walls=True))
            bankai=self.active_buffs.get((self.id,339308))
            window=max(GAI_MIN_WINDOW,(bankai[1]-now) if bankai else 0)
            packets.extend(self._buff(339303,now,duration=window))
            packets.extend(self.remove_buff(339302,now))  # Resends Space, now as Gai Hac Luu.
            packets.extend(self._empower(now))
        elif skill==339301:
            self.cooldowns[2]=now+self.skill_cooldown(25000, 2);self.ready=dict(slot=2,dest=start)
            self._queue(now+50,'ichigo_form',self.ready)
            packets=[scene(skills=(self._skill_event(skill,start,start),))]
        else:
            center=target.position_at(now);targets=[t for t in enemies(self,area=True) if math.dist(center,t.position_at(now))<=96]
            self.position,self.motion,self.forced_until=landing,None,now
            packets=self.remove_buff(339303,now)
            ident,packet=self.add_object(339327,center);packets.append(packet)
            self.vanish=dict(power=power,targets=[(t.id,t.generation) for t in targets],object=ident,
                             was_untargetable=self.info.get('untargetable',False),was_immune=self.info.get('damage_immune',False))
            self.info['untargetable']=self.info['damage_immune']=True
            for t in targets:packets.extend(self._buff(339306,now,t.id))
            for template in (339336,339346):packets.extend(self._buff(template,now))
            packets.extend(self._empower(now)+self.sync_speed(now));packets.append(scene(moves=(self._move_event(self.position,0,5),)))
            self._queue(now+375,'ichigo_cut',self.vanish,0)
        return packets+[self._cooldown(slot)]
