"""Kakashi's copied button and the still-live effects of earlier E casts."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions, tank_action_classes
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.network.combat_codecs import DROP_COPY_INPUT, props, scene
from bangbang.engine.combat_math import D
from bangbang.persistence.template_repo import table_row

COPY_GUARD = 300  # A repeated copy packet must not fire the copied skill.


class BorrowedKits:
    # Exterior of the last opponent copied, per tank. Only the packet layer
    # (skin_effects) reads it; combat keeps base IDs. Replaced, never mutated.
    borrow_skins = {}

    def attr_bonus(self,attributes,now):
        value=super().attr_bonus(attributes,now)
        if 34 in attributes:
            pen=getattr(self,'_borrow_pen',None)
            value+=pen if pen is not None else D('.25') if self.has_buff(305201,now) else D(0)
        return value

    def borrowed_damage(self,view,raw,now,**kwargs):
        # Guaranteed criticals of the donor's E keep their damage, not their visual tag.
        kwargs['critical_display']=False
        pen=getattr(self,'_borrow_pen',None);multiplier=getattr(self,'_borrow_damage_multiplier',None)
        self._borrow_pen=getattr(view,'_borrow_pen',view._session.get('pen',D(0)))
        if kwargs.get('source_generation')!=self.generation:
            self._borrow_damage_multiplier=getattr(view,'_borrow_multiplier',view._session.get('multiplier',D(1)))
        try:return self.damage(raw,now,**kwargs)
        finally:self._borrow_pen=pen;self._borrow_damage_multiplier=multiplier

    def break_borrowed_stealth(self,now,existing):
        packets=[]
        for template,version in existing.items():
            if self.has_buff(template,now) and self.buff_versions.get(template)==version:
                packets+=self.remove_buff(template,now)
        return packets

    def stealth_versions(self,now):
        return {t:self.buff_versions[t] for t in (330131,322201,305202,390201)
                if self.has_buff(t,now)}

    def borrowed_views(self, *, current=True):
        return [executor(self,key) for key,s in self.borrow_sessions.items()
                if s['used'] and (not current or s['generation']==self.generation)]

    def borrowed_basic(self, now):
        for view in sorted(self.borrowed_views(),key=lambda v:(v._session.get('used_at',0),v._session['serial']),reverse=True):
            tank=view._session['tank']-10000000
            # A repeated copy of the same E replaces its buff instance.
            owned=lambda t:self.has_buff(t,now) and self.borrow_buff_owners.get(t)==view._session['serial']
            active={44:lambda:bool(view.shots and owned(318201)),
                    51:lambda:view.rage_until>now and owned(326201),69:lambda:owned(343201),
                    77:lambda:bool(view.scatter_count and owned(351204)),
                    95:lambda:owned(370203) or owned(370207),
                    104:lambda:bool(view.enhanced and owned(379203)),108:lambda:owned(383203),
                    114:lambda:owned(390204)}.get(tank)
            if active and active():return view
        return None

    def borrowed_slot(self, slot, now):
        view=executor(self,self.borrowed) if slot==1 and self.borrowed is not None else self.borrowed_basic(now) if slot==0 else None
        if view is None:return None
        skill,_,_,end,_=view.native_slot(slot)
        if slot==0 and view._session['tank'] in (10000051,10000077):skill=330100
        if slot==0:end=self.cooldowns[0]
        elif not view._session['used']:end=0
        return props(skill,slot,-1,end)

    def _borrow_finished(self, view, now, packets):
        session=view._session
        if self.borrowed!=session['serial'] or not session['used']:return packets
        skill=view.native_slot(1)[0]
        pending=bool(getattr(view,'ready',None) or getattr(view,'dash',None))
        if session['tank']==10000070:
            pending=pending or any(cb.__self__ is view and args[0]=='flight' for _,_,cb,args in self.arena.pending)
        if skill==session['base_skill'] and not pending:
            self.borrowed=None
            packets=list(packets)+[(-2,True)]
        return packets

    def cast_borrowed(self, start, dest, target_id, now):
        view=executor(self,self.borrowed) if self.borrowed is not None else None
        # Some E (Panda, Teddy) are made to be used while stunned.
        in_cc=view is not None and table_row('SkillTemplate_table.xml',nId=view._session['base_skill']).get('iUseInStun')=='1'
        if (not self.alive or self.in_stasis() or self.ready or self.dash or self.vanish or self.skill_sealed(1,now)
                or not in_cc and (TankActions.blocked(self,'attack',now)
                                  or any(v is not view and v.blocked('attack',now) for v in self.borrowed_views()))):return []
        stealth=self.stealth_versions(now)
        if view is None:
            target=self.arena.actors.get(target_id)
            donor_cls = tank_action_classes().get(target.info['tank_id']) if target else None
            if (now<self.cooldowns[1] or self.mp<10 or not target or not target.alive
                    or target.is_untargetable() or target.info.get('npc_template')
                    or target.info['tank_id']==10000055 or donor_cls is None
                    or not getattr(donor_cls, 'BORROWABLE_E', True)
                    or math.dist(start,target.position_at(now))>960):return []
            if target.camp!=self.camp:
                from bangbang.ai.legacy_policy import team_visible
                if not team_visible(self.arena,self,target,now):return []
            self.borrow_serial+=1;serial=self.borrow_serial
            self.borrow_sessions[serial]=dict(serial=serial,tank=target.info['tank_id'],generation=self.generation,
                                               used=False,copied_at=now,
                                               form={k:target.info[k] for k in getattr(donor_cls,'BORROWED_FORM',())
                                                     if k in target.info},
                                               form_state=target.borrowed_form(now))
            self.borrow_sessions[serial]['source']=target.id
            self.borrow_skins={**self.borrow_skins,target.info['tank_id']:int(target.info.get('tank_ext') or 0)}
            self.borrowed=serial
            view=executor(self,serial)
            view._session['base_skill']=view.native_slot(1)[0]
            self.cooldowns[1]=now+self.skill_cooldown(10000, 1)
            packets=self.break_borrowed_stealth(now,stealth)+self._resource(-10)+self._empower(now)
            packets+=self._buff(330203,now,duration=-1)
            packets.append(scene(skills=(self._skill_event(330201,start,target.position_at(now),target.id),)))
            return packets+[self._cooldown(1,True),self._cooldown(1)]
        if now<view._session.get('copied_at',0)+COPY_GUARD and not view._session['used']:return []
        packets=view.run('cast',1,start,dest,target_id,now)
        if packets:packets+=self.break_borrowed_stealth(now,stealth)+self._empower(now)
        return packets

    def drop_borrowed(self):
        # Holding E gives up an unused copy: no refund and no charge.
        session=self.borrow_sessions.get(self.borrowed)
        if not self.alive or session is None or session['used']:return []
        self.borrowed=None
        return [self._cooldown(1,True),self._cooldown(1)]

    def blocked(self, action, now):
        return super().blocked(action,now) or any(v.blocked(action,now) for v in self.borrowed_views())

    def _speed(self, now):
        values=[super()._speed(now)]+[v._speed(now) for v in self.borrowed_views()]
        return min(values)

    def ignores_water_walls(self, now):
        return super().ignores_water_walls(now) or any(v.ignores_water_walls(now) for v in self.borrowed_views())

    def is_untargetable(self):
        return super().is_untargetable() or any(v.is_untargetable() for v in self.borrowed_views())

    def is_area_targetable(self):
        return not self.in_stasis() and all(v.is_area_targetable() for v in self.borrowed_views())

    def cc_immune(self, now, *, slow=False):
        return super().cc_immune(now,slow=slow) or any(v.cc_immune(now,slow=slow) for v in self.borrowed_views())

    def damage_immune(self, school, now, periodic=False):
        return super().damage_immune(school,now,periodic) or any(v.damage_immune(school,now,periodic) for v in self.borrowed_views())

    def fog_views(self):
        return [v for v in self.borrowed_views() if v._session['tank']==10000084]

    def effect_blocked(self):
        return super().effect_blocked() or any(v.effect_blocked() for v in self.fog_views())

    def block_hit(self, key, amount, now, **kwargs):
        # Zhuge's fog E stops one enemy skill; other donors' blocks are passives.
        for view in self.fog_views():
            blocked,packets=view.block_hit(key,amount,now,**kwargs)
            if blocked:return blocked,packets
        return super().block_hit(key,amount,now,**kwargs)

    def reject_buff(self, row, source, now):
        return super().reject_buff(row,source,now) or any(v.reject_buff(row,source,now) for v in self.borrowed_views())

    def remove_buff(self, template, now, *, expired=False):
        serial=self.borrow_buff_owners.pop(template,None)
        if serial is not None and serial in self.borrow_sessions:
            return executor(self,serial).run('remove_buff',template,now,expired=expired)
        return super().remove_buff(template,now,expired=expired)

    def update(self, now):
        packets=[]
        for view in self.borrowed_views():packets+=view.update_borrowed(now)
        pending={cb.__self__._session['serial'] for _,_,cb,_ in self.arena.pending
                 if '_session' in vars(cb.__self__) and cb.__self__.id==self.id}
        pending.update(cb.__self__.info.get('borrow_session') for _,_,cb,_ in self.arena.pending
                       if getattr(cb.__self__,'info',{}).get('owner')==self.id)
        summoned={a.info.get('borrow_session') for a in self.arena.actors.values()
                  if a.alive and a.info.get('owner')==self.id}
        buffs={serial for template,serial in self.borrow_buff_owners.items() if self.has_buff(template,now)}
        for serial,session in list(self.borrow_sessions.items()):
            if serial==self.borrowed or serial in pending|summoned|buffs:continue
            state=session['state']
            if state.get('combo_until',0)>now:continue
            # Live clone marks stay cleansable after Naruto's last shot.
            marks=self.borrow_memory.get((session['generation'],session['tank']),{}).get('e_hits',{})
            if any(mark['end']>now for mark in marks.values()):continue
            del self.borrow_sessions[serial]
            self.__dict__.get('_borrow_views',{}).pop(serial,None)
        self.borrow_buff_owners={t:s for t,s in self.borrow_buff_owners.items() if s in self.borrow_sessions}
        retained={(s['generation'],s['tank']) for s in self.borrow_sessions.values()}
        self.borrow_memory={k:v for k,v in self.borrow_memory.items() if k[0]==self.generation or k in retained}
        return packets+super().update(now)

    def interrupt(self, now, *, own_only=False):
        # A silence stops K's own cast; a copied E reacts in its on_control.
        if own_only:return super().interrupt(now)
        packets=[]
        motion=self.motion
        for view in self.borrowed_views():packets+=view.run('interrupt',now)
        if motion and self.motion is None and self.alive:
            pos=self.move_destination(motion[0],self.position)
            if pos!=self.position:
                self.position=pos
                packets.append(scene(moves=(self._move_event(pos,0,5),)))
        return packets+super().interrupt(now)

    def on_death(self):
        for view in self.borrowed_views():view.on_death()
        self.borrowed=None
        self.borrow_buff_owners.clear()
        return super().on_death()

    def on_control(self, source, template, now):
        packets=[]
        for view in self.borrowed_views():
            # Na Tra's reaction to CC is an independent passive.
            if view._session['tank']!=10000082:packets+=view.run('on_control',source,template,now)
        return packets

    def on_skill_damage(self, source, hit, now):
        packets=[]
        for view in self.borrowed_views():
            if view._session['tank']==10000036:packets+=view.run('on_skill_damage',source,hit,now)
        return packets

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        packets=[]
        for view in self.borrowed_views():
            if view._session['tank'] in (10000030,10000114):
                packets+=view.run('on_damage',source,hit,now,school,reflected,attacker_ap)
        return packets

    def on_target_death(self, target, now):
        packets=[]
        for view in self.borrowed_views():
            if view._session['tank'] in (10000083,10000051):packets+=view.run('on_target_death',target,now)
        return packets

    def reflect_projectile(self, flight, now):
        for view in reversed(self.borrowed_views()):
            if view._session['tank']==10000111 and view.reflect_projectile(flight,now):return True
        return False

    def handle(self, message, payload):
        if message==503 and len(payload)==14 and payload[8]==1:
            packets=self.arena.tick(self.clock())
            if (payload[13]==DROP_COPY_INPUT and struct.unpack_from('<I',payload)[0]==self.scene_id
                    and self.arena.input_open(self.clock(),self)):packets+=self.drop_borrowed()
            return packets
        views=self.borrowed_views()
        if message==510 and len(payload)>=12:
            view=next((v for v in views if v._session['tank']==10000111 and v.reflections),None)
            if view:
                packets=self.arena.tick(self.clock())
                if not self.arena.input_open(self.clock(),self):return packets
                ident,_,_,x,y=struct.unpack_from('<Ihhhh',payload)
                if ident==self.scene_id:packets+=view.run('_reflect_reply',(x,y),self.clock())
                return packets
        if message==514 and len(payload)>=8:
            packets=self.arena.tick(self.clock());ident,x,y=struct.unpack_from('<Ihh',payload)
            if not self.arena.input_open(self.clock(),self):return packets
            if ident==self.scene_id:
                for view in views:
                    if view._session['tank']==10000111 and view.dash:view.dash['dest']=(x,y)
            return packets
        return super().handle(message,payload)
