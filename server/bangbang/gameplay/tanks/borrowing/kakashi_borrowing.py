"""Kakashi's copied button and the still-live effects of earlier copies.

Tap E copies the opponent's last used skill among E and R; holding it copies the
ultimate through a short channel. Every copy then sits on Kakashi's slot 1.
"""
import math
import struct

from bangbang.engine.battle_runtime import TankActions, tank_action_classes
from bangbang.gameplay.tanks.borrowing.borrowed_e import executor
from bangbang.gameplay.tanks.borrowing.borrowed_e_rules import NO_R, NO_ULT, ULT_COOLDOWNS
from bangbang.network.combat_codecs import (
    COPY_ULT_INPUT, DROP_COPY_INPUT, COPY_LONG_SAT_PRESS, COPY_LONG_SAT_DRAG,
    LONG_SAT_PRESS, LONG_SAT_DRAG, props, scene, stop_move,
)
from bangbang.engine.combat_math import D
from bangbang.persistence.template_repo import table_row

COPY_GUARD = 300  # A repeated copy packet must not fire the copied skill.
COPY_RANGE, ULT_COPY_RANGE = 960, 600
COPY_COOLDOWN = 10000
SECOND_USE = D('.75')  # The second use waits this part of the donor's full cooldown.
# Copying an ultimate: K walks at half speed without shooting. One more tomoe shows
# under the target every 0.5 s; a broken channel costs a short cooldown.
ULT_COPY_MS, ULT_MARK_MS, ULT_CHECK_MS, ULT_BROKEN_MS = 1500, 500, 100, 5000
ULT_FEE = 100
# Cooldown left at most when an unused copy is given up: E or R, ultimate.
DROP_MS, ULT_DROP_MS = 5000, 10000
ULT_CANCEL = .3  # Part of the cooldown left when a running ultimate is given up.
ULT_BUTTON_MS = 25000  # The button never stays on a running ultimate longer than this.
TARGET_MARK, HOLD_MARK, CANCEL_MARK = 330211, 330212, 330213
KIEM_AP = 339121  # Ichigo's empowered attack: earned by his skills, so his copy lends it.
# State of a donor's ultimate while K himself is still performing it. Auras, shields
# and fields on the ground are not: they were paid for and simply run out.
RUNNING = ('ready','dash','channel','vanish','combo','burrow','egg','attach','hook','jump','rewind',
           'sweep','roll','special','form','link','spray','storm','hostage','active_beam','gatling')


class BorrowedKits:
    # Exterior of the last opponent copied, per tank. Only the packet layer
    # (skin_effects) reads it; combat keeps base IDs. Replaced, never mutated.
    borrow_skins = {}

    def attr_bonus(self,attributes,now):
        value=super().attr_bonus(attributes,now)
        # These form buffs mean attack power only, as on their donors.
        if 1 in attributes and self.has_buff(356325,now):value-=D('.1')*self.buff_stacks[356325]
        if 5 in attributes and self.has_buff(387313,now):value-=D('.05')*self.buff_stacks.get(387313,1)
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
        return {t:self.buff_versions[t] for t in (330131,322201,305202,368403,390201,390304)
                if self.has_buff(t,now)}

    def borrowed_views(self, *, current=True):
        return [executor(self,key) for key,s in self.borrow_sessions.items()
                if s['used'] and (not current or s['generation']==self.generation and not s.get('cancelled'))]

    def ult_views(self, *tanks):
        # Hooks of an ultimate's own effects; the same hooks of an E copy are passives.
        return [v for v in self.borrowed_views()
                if v._session.get('slot')==2 and v._session['tank']-10000000 in tanks]

    def r_views(self, *tanks):
        return [v for v in self.borrowed_views()
                if v._session.get('slot')==10 and v._session['tank']-10000000 in tanks]

    def borrowed_basic(self, now):
        for view in sorted(self.borrowed_views(),key=lambda v:(v._session.get('used_at',0),v._session['serial']),reverse=True):
            tank=view._session['tank']-10000000
            if view._session.get('slot',1)!=1:
                # A form or a special shot of the copied R/ultimate replaces the basic.
                if view.native_slot(0)[0]!=view._session.get('base_basic'):return view
                continue
            # A repeated copy of the same E replaces its buff instance.
            owned=lambda t:self.has_buff(t,now) and self.borrow_buff_owners.get(t)==view._session['serial']
            active={44:lambda:bool(view.shots and owned(318201)),
                    64:lambda:owned(339111),
                    51:lambda:view.rage_until>now and owned(326201),69:lambda:owned(343201),
                    95:lambda:owned(370203) or owned(370207),
                    104:lambda:bool(view.enhanced and owned(379203)),108:lambda:owned(383203),
                    114:lambda:owned(390204)}.get(tank)
            if active and active():return view
        return None

    def borrowed_slot(self, slot, now):
        view=executor(self,self.borrowed) if slot==1 and self.borrowed is not None else self.borrowed_basic(now) if slot==0 else None
        if view is None:return None
        session=view._session
        own=session.get('slot',1) if slot==1 else slot
        skill,_,count,end,next_charge=view.native_slot(own)
        if own==2 and session['used'] and not self._ult_recast(view,now):end=self.cooldowns[1]
        if slot==0 and session.get('slot',1)==1 and session['tank']==10000051:skill=330100
        if slot==0:end=0 if skill==KIEM_AP else self.cooldowns[0]  # A click does not wait for the gun.
        elif not session['used']:end=session.get('ready_at',0)
        # Long Sat and Phoenix use the spare timestamp for follow-up input.
        timed_press = (own, session['tank']) in ((2, 10000067), (1, 10000059))
        window=next_charge if timed_press and session['used'] else 0
        # The HUD recognizes Naruto's single acceleration by count=1.
        shown=count if own==2 and session['tank']==10000044 and session['used'] else -1
        return props(skill,slot,shown,end,window)

    def _ult_recast(self, view, now):
        # Another press continues the ultimate. Optimus and Zhao Yun keep one skill id.
        # Sima Yi's id only counts the orbs left.
        tank=view._session['tank']-10000000
        if tank==44:return view.vortex_recast(now) is not None
        return bool(tank!=98 and view.native_slot(2)[0]!=view._session['base_skill'] or tank==62 and view.ult_stage_at(now)
                    or tank==67 and view.space_recast)

    def _ult_running(self, view, now):
        # Pea's gatling and Sniper's scope last until K ends them, so the button must stay.
        tank=view._session['tank']
        if tank==10000033 and view.gatling or tank==10000101 and view.special:return True
        if now>=view._session['used_at']+ULT_BUTTON_MS:return False
        if self._ult_recast(view,now) or any(getattr(view,name,None) for name in RUNNING):return True
        # The Rasengan may unlock a second press when it reaches multiple tanks.
        return tank==10000044 and any(
            getattr(cb,'__self__',None) is view and args[0]=='flight' and args[1][0]['template']==318301
            for _,_,cb,args in self.arena.pending)

    def latest_copy(self, session):
        """True until K copies something newer; the second use is still the same copy."""
        latest=self.borrow_sessions.get(self.borrow_serial)
        return latest is None or latest['copied_at']==session['copied_at']

    def _second_wait(self, session):
        native=session.get('native_cd')
        if native is None:
            # Donors whose code starts the cooldown later, or never asks for one.
            slot=session.get('slot',1)
            if slot==2 and session['tank']==10000062:
                from bangbang.gameplay.tanks.optimus import ULT_GAPS_MS
                native=ULT_GAPS_MS[-1]
            else:
                native=slot==2 and ULT_COOLDOWNS.get(session['tank']) or int(
                    table_row('SkillTemplate_table.xml',nId=session['base_skill'])['iCoolTime'] or 0)
        # User rule: 75% of the full number, without Kakashi's cooldown reduction.
        wait=int(native*SECOND_USE)
        return self.skill_cooldown(wait,1) if self.arena._is_firepower else wait

    def refund_second(self, session, ms, now):
        """What shortens the donor's cooldown also shortens the wait for the second use."""
        held=self.borrow_sessions.get(self.borrowed)
        if held is session:session['refund']=session.get('refund',0)+ms
        elif held and held.get('uses')==1 and not held['used'] and held['copied_at']==session['copied_at']:
            held['ready_at']=max(now,held['ready_at']-ms)

    def _finish_use(self, session, now, packets):
        # Keep projectiles, summons and buffs on the old executor. Only the
        # original form and skill belong to the next use, never its cast state.
        self.borrowed=None
        packets=list(packets)
        if (session.get('uses')==2 and self.alive and not session.get('cancelled')
                and session['generation']==self.generation):
            self.borrow_serial+=1
            self.borrowed=self.borrow_serial
            fresh={k:session[k] for k in ('tank','slot','generation','source','form','form_state',
                                          'base_skill','base_basic','cooldown','copied_at')}
            wait=max(COPY_GUARD,self._second_wait(session)-session.get('refund',0))
            fresh.update(serial=self.borrowed,used=False,uses=1,ready_at=now+wait)
            self.borrow_sessions[self.borrowed]=fresh
            executor(self,self.borrowed)
            packets+=self._buff(HOLD_MARK,now,duration=-1,stacks=4 if fresh['slot']==2 else 2)
        return packets+[(-2,True),(-2,False)]

    def _borrow_finished(self, view, now, packets):
        session=view._session
        if self.borrowed!=session['serial'] or not session['used']:return packets
        if session.get('slot')==2:
            if not self._ult_running(view,now):
                return self._finish_use(session,now,packets)
            return packets
        skill=view.native_slot(session.get('slot',1))[0]
        pending=bool(getattr(view,'ready',None) or getattr(view,'dash',None))
        if session.get('slot')==10:
            # The second step of these R only opens after a while.
            tank=session['tank']-10000000
            pending=(pending or tank==109 and bool(view.storm) or tank==93 and self.has_buff(368401,now)
                     or tank==99 and any('end' not in field for field in view.fields.values()))
        elif session['tank']==10000070:
            pending=pending or any(cb.__self__ is view and args[0]=='flight' for _,_,cb,args in self.arena.pending)
        if skill==session['base_skill'] and not pending:
            return self._finish_use(session,now,packets)
        return packets

    def copy_reach(self, start, target, reach, now):
        """The opponent or ally K may copy from here, or None."""
        donor_cls = tank_action_classes().get(target.info['tank_id']) if target else None
        if (not target or not target.alive or target.is_untargetable() or target.info.get('npc_template')
                or target.info['tank_id']==10000055 or donor_cls is None
                or not getattr(donor_cls, 'BORROWABLE_E', True)
                or math.dist(start,target.position_at(now))>reach):return None
        if target.camp!=self.camp:
            from bangbang.ai.legacy_policy import team_visible
            if not team_visible(self.arena,self,target,now):return None
        return target

    def _take_copy(self, target, slot, now, extra_form=None):
        tank=target.info['tank_id'];donor_cls=tank_action_classes()[tank]
        self.borrow_serial+=1;serial=self.borrow_serial
        form_state=dict(target.borrowed_form(now))
        if extra_form:form_state.update(extra_form)
        session=self.borrow_sessions[serial]=dict(serial=serial,tank=tank,slot=slot,generation=self.generation,
            used=False,uses=2,copied_at=now,source=target.id,
            form={k:target.info[k] for k in getattr(donor_cls,'BORROWED_FORM',()) if k in target.info},
            form_state=form_state)
        if slot==2 and tank==10000098:session['form_state']['orb_count']=3  # User rule: with three orbs.
        self.borrow_skins={**self.borrow_skins,tank:int(target.info.get('tank_ext') or 0)}
        self.borrowed=serial
        view=executor(self,serial)
        session['base_skill'],session['base_basic']=view.native_slot(slot)[0],view.native_slot(0)[0]
        if slot==2 and tank==10000062:
            # Optimus has fixed gaps between slashes instead of a template cooldown.
            from bangbang.gameplay.tanks.optimus import ULT_GAPS_MS
            session['cooldown']=ULT_GAPS_MS[0]
        elif slot==2:
            duration=ULT_COOLDOWNS.get(tank) or int(table_row('SkillTemplate_table.xml',nId=session['base_skill'])['iCoolTime'])
            session['cooldown']=self.skill_cooldown(duration,1)
        else:
            session['cooldown']=self.skill_cooldown(COPY_COOLDOWN,1)
        self.cooldowns[1]=now+session['cooldown']
        packets=self._buff(HOLD_MARK,now,duration=-1,stacks=3 if slot==2 else 1)
        packets.append(scene(skills=(self._skill_event(330201,self.position_at(now),target.position_at(now),target.id),)))
        # Award the copy only when the tap or full channel succeeded.
        return packets+self._empower(now)+[self._cooldown(1,True),self._cooldown(1)]

    def settle_ult(self, now):
        # Only half of an ultimate's cooldown runs while it is held.
        session=self.borrow_sessions[self.borrowed]
        if session.get('uses')!=1:
            self.cooldowns[1]=max(self.cooldowns[1],now+session['cooldown']//2)

    def _start_ult_copy(self, start, target_id, now):
        target=self.copy_reach(start,self.arena.actors.get(target_id),ULT_COPY_RANGE,now)
        if self.copying or now<self.cooldowns[1] or target is None or target.info['tank_id'] in NO_ULT:return []
        packets=self.break_borrowed_stealth(now,self.stealth_versions(now))
        self.copying=dict(target=target.id,target_generation=target.generation,generation=self.generation,
                          begin=now,end=now+ULT_COPY_MS)
        self._queue(now,'copy_ult',self.copying)
        return packets+[self._cooldown(1)]+self.sync_speed(now)

    def _unmark(self, cast, now):
        target=self.arena.actors.get(cast['target'])
        return target.remove_buff(TARGET_MARK,now) if target and target.buff_sources.get(TARGET_MARK)==self.id else []

    def _break_copy(self, now):
        cast,self.copying=self.copying,None
        if not cast:return []
        self.cooldowns[1]=max(self.cooldowns[1],now+ULT_BROKEN_MS)
        return self._unmark(cast,now)+self.sync_speed(now)+[self._cooldown(1,True),self._cooldown(1)]

    def _event(self, now, kind, data):
        if kind!='copy_ult':return super()._event(now,kind,data)
        cast,=data
        if self.copying is not cast:return self._unmark(cast,now) if not self.copying else []
        target=self.copy_reach(self.position_at(now),self.arena.actors.get(cast['target']),ULT_COPY_RANGE,now)
        if (not self.alive or self.generation!=cast['generation'] or target is None
                or target.generation!=cast['target_generation'] or now<self.forced_until
                or TankActions.blocked(self,'attack',now) or self.skill_sealed(1,now)):return self._break_copy(now)
        if target.info['tank_id']==10000077 and (target.tam_kiem_ready(now) or target.last_tam_kiem_at>=cast['begin']):
            cast['zoro_tam_kiem']=True
        if now<cast['end']:
            self._queue(min(cast['end'],now+ULT_CHECK_MS),kind,cast)
            step=1+(now-cast['begin'])//ULT_MARK_MS
            if target.buff_sources.get(TARGET_MARK)==self.id and target.buff_stacks.get(TARGET_MARK)==step:return []
            # Looking at a tank is no hit: Zhuge's fog must not spend its block on it.
            context,self.arena.damage_context=self.arena.damage_context,None
            try:return self._buff(TARGET_MARK,now,target.id,duration=cast['end']-now+ULT_CHECK_MS,stacks=step)
            finally:self.arena.damage_context=context
        self.copying=None
        extra={'borrowed_tam_kiem':True} if cast.get('zoro_tam_kiem') else None
        return self._unmark(cast,now)+self._take_copy(target,2,now,extra_form=extra)+self.sync_speed(now)

    def cast_borrowed(self, start, dest, target_id, now):
        copy_ult,self._copy_ult=getattr(self,'_copy_ult',False),False
        view=executor(self,self.borrowed) if self.borrowed is not None else None
        # Some E (Panda, Teddy) are made to be used while stunned.
        in_cc=view is not None and table_row('SkillTemplate_table.xml',nId=view._session['base_skill']).get('iUseInStun')=='1'
        # The later steps of an ultimate are gated by the donor's own cast alone.
        follow=view is not None and view._session.get('slot')==2 and view._session['used']
        if (not self.alive or self.in_stasis() or self.ready or self.dash or self.vanish or not follow and self.skill_sealed(1,now)
                or not follow and not in_cc and (TankActions.blocked(self,'attack',now)
                                  or any(v is not view and v.blocked('attack',now) for v in self.borrowed_views()))):return []
        stealth=self.stealth_versions(now)
        if getattr(self,'_copy_long_sat',None) and not follow:return []
        if copy_ult:return self._start_ult_copy(start,target_id,now) if view is None else []
        if view is None:
            target=self.copy_reach(start,self.arena.actors.get(target_id),COPY_RANGE,now)
            if now<self.cooldowns[1] or self.mp<10 or target is None:return []
            packets=self.break_borrowed_stealth(now,stealth)+self._resource(-10)
            packets+=self._buff(330203,now,duration=-1)
            slot=10 if target.last_skill==10 and target.info['tank_id'] not in NO_R else 1
            return packets+self._take_copy(target,slot,now)
        session=view._session;ult=session.get('slot')==2;first=not session['used']
        if first and (now<session.get('ready_at',session.get('copied_at',0)+COPY_GUARD) or ult and self.mp<ULT_FEE):return []
        options=getattr(self,'_copy_long_sat',None)
        if options:
            if not (follow and session['tank']==10000067 and view.space_recast
                    and view.space_recast.get('stage',2)==2):return []
            return view.run('cast',2,start,dest,target_id,now,long_sat_options=options)
        packets=view.run('cast',session.get('slot',1),start,dest,target_id,now)
        if not packets:return []
        if first:
            # An instant cast may already have replaced this mark with use two.
            if self.borrowed in (None,session['serial']):
                packets=self.remove_buff(HOLD_MARK,now)+packets
            if ult:packets+=self._resource(-ULT_FEE)
            if self.alive:packets+=self._empower(now)
        return packets+self.break_borrowed_stealth(now,stealth)

    def drop_borrowed(self, now):
        """Holding E gives up the copy: no charge and no Chakra back."""
        if not self.alive:return []
        if self.copying:
            return self._break_copy(now)+self._buff(CANCEL_MARK,now)
        session=self.borrow_sessions.get(self.borrowed)
        if session is None:return []
        self.borrowed=None  # Interrupt callbacks must not unlock another use.
        ult=session.get('slot')==2;left=self.cooldowns[1]-now
        if not session['used']:
            # Only dropping a completely unused copy earns the short cooldown.
            if session.get('uses')!=1:
                left=min(max(left,session['cooldown']//2),ULT_DROP_MS) if ult else min(left,DROP_MS)
            packets=self.remove_buff(HOLD_MARK,now)
        else:
            if ult:left=round(left*ULT_CANCEL)
            packets=self._cancel_running(executor(self,session['serial']),now)
        self.cooldowns[1]=now+max(0,left)
        packets+=self._buff(CANCEL_MARK,now)
        return packets+[self._cooldown(slot,changed) for slot in (0,1) for changed in (True,False)]

    def _held_by_others(self, now):
        # An egg or a grapple stops K by a stun of his own; that one he may give up.
        return bool(self.in_stasis() or getattr(self,'dracula_ritual',None) or getattr(self,'caocao_hostage',None)
                    or any(owner==self.id and end>now and self.buff_sources.get(template)!=self.id
                           and table_row('BuffTemplate_table.xml',nBuffId=template)['nEffectType'] in ('30','62')
                           for (owner,template),(_,end) in self.active_buffs.items()))

    def _cancel_running(self, view, now):
        # The donors already end everything they run on their own body when they
        # die, so the copy alone 'dies' here. Shots in the air still land.
        session=view._session;serial=session['serial']
        held=self._held_by_others(now)
        session['cancelled']=True
        if not held:self.position,self.motion=self.stop_position(now),None
        packets=view.run('interrupt',now)
        view.on_death()
        for template in [t for t,owner in self.borrow_buff_owners.items() if owner==serial]:
            if self.has_buff(template,now):packets+=self.remove_buff(template,now)
        self.borrow_buff_owners={t:s for t,s in self.borrow_buff_owners.items() if s!=serial}
        if not held:
            self.forced_until=min(self.forced_until,now)
            packets.append(stop_move(self.scene_id,self.id,self.position))
        return packets+[self.shield_packet(now)]+self.sync_speed(now)

    def blocked(self, action, now):
        if self.copying and action=='attack':return True
        return super().blocked(action,now) or any(v.blocked(action,now) for v in self.borrowed_views())

    def skill_sealed(self, slot, now):
        # A running R/ultimate locks the donor's other slots, not the button it sits on.
        session=self.borrow_sessions.get(self.borrowed) if slot==1 else None
        return super().skill_sealed(session.get('slot',1) if session and session['used'] else slot,now)

    def _speed(self, now):
        values=[super()._speed(now)]+[v._speed(now) for v in self.borrowed_views()]
        # A 0 comes from a root or a cast; walking on while copying is half speed.
        return round(min(values)/2) if self.copying else min(values)

    def position_at(self, now):
        # Stone God's ultimate rides on its target.
        for session in vars(self).get('borrow_sessions',{}).values():
            if (session['tank']==10000109 and session.get('slot')==2 and session['used']
                    and session['state'].get('attach') and not session.get('cancelled')):
                return executor(self,session['serial']).position_at(now)
        return super().position_at(now)

    def ignores_water_walls(self, now):
        return super().ignores_water_walls(now) or any(v.ignores_water_walls(now) for v in self.borrowed_views())

    def resume_slot_overrides(self, slot, now):
        # The client tells a copied ultimate from an E or R by the hold mark, which is
        # gone once the copy is used: show it for a moment to a client that reconnects.
        packets=super().resume_slot_overrides(slot,now)
        session=self.borrow_sessions.get(self.borrowed) if slot==1 else None
        if session and session['used']:
            packets=packets+[(1558,struct.pack('<IIIBII',self.id,HOLD_MARK,0xfffffffe,3 if session.get('slot')==2 else 1,self.id,1000)),
                             (1559,struct.pack('<II',self.id,0xfffffffe))]
        return packets

    def is_untargetable(self):
        return super().is_untargetable() or any(v.is_untargetable() for v in self.borrowed_views())

    def is_area_targetable(self):
        return not self.in_stasis() and all(v.is_area_targetable() for v in self.borrowed_views())

    def cc_immune(self, now, *, slow=False):
        return super().cc_immune(now,slow=slow) or any(v.cc_immune(now,slow=slow) for v in self.borrowed_views())

    def damage_immune(self, school, now, periodic=False):
        return super().damage_immune(school,now,periodic) or any(v.damage_immune(school,now,periodic) for v in self.borrowed_views())

    def fog_views(self):
        return [v for v in self.borrowed_views() if v._session['tank']==10000084 and v._session.get('slot',1)==1]

    def effect_blocked(self):
        return super().effect_blocked() or any(v.effect_blocked() for v in self.fog_views())

    def block_hit(self, key, amount, now, **kwargs):
        # Zhuge's fog E stops one enemy skill; other donors' blocks are passives.
        for view in self.fog_views():
            blocked,packets=view.block_hit(key,amount,now,**kwargs)
            if blocked:return blocked,packets
        # Shadowblade's and Sasuke's guards against basics come from their R/ultimate.
        for view in self.borrowed_views():
            if view._session.get('slot',1)!=1 and view._session['tank'] in (10000093,10000108):
                blocked,packets=view.run('block_hit',key,amount,now,**kwargs)
                if blocked:return blocked,packets
        # Zoro's guard also answers melee blows and area skills from the front.
        for view in self.r_views(77):view.run('block_hit',key,amount,now,**kwargs)
        return super().block_hit(key,amount,now,**kwargs)

    def modify_incoming_damage(self, source, raw, school, basic, now):
        for view in self.r_views(77):
            reduction=view.modify_incoming_damage(source,raw,school,basic,now)
            if reduction:return reduction
        return super().modify_incoming_damage(source,raw,school,basic,now)

    def parries(self, flight, now):
        views=[v for v in self.r_views(77) if v.guard]
        return not views or any(v.parries(flight,now) for v in views)

    def limit_hit(self, key, amount, now):
        for view in self.ult_views(76):amount=view.limit_hit(key,amount,now)
        return super().limit_hit(key,amount,now)

    def damage_hp_floor(self, now):
        return max([super().damage_hp_floor(now)]+[D(v.info.get('death_floor',0)) for v in self.ult_views(51)])

    def borrowed_shell(self):
        """Son Tinh's stone form has its own health: losing it only ends the form."""
        return next((v for v in self.ult_views(51) if v.form and v.form['phase']=='active'),None)

    def commit_hp(self, hp, now, *, critical=False):
        shell=self.borrowed_shell() if hp<=0 and self.alive else None
        return shell.run('_end_form',now) if shell else super().commit_hp(hp,now,critical=critical)

    @property
    def attach(self):
        # While K rides (or flies at) a tank as Stone God, nobody can ride him.
        return next((v.attach or v.dash for v in self.ult_views(109) if v.attach or v.dash),None)

    @property
    def hostage(self):
        return next((v.hostage for v in self.ult_views(91) if v.hostage),None)

    def redirect_damage(self, amount, school, now):
        view=next(v for v in self.ult_views(91) if v.hostage)
        return view.redirect_damage(amount,school,now)

    def on_bullet_hit(self, flight, target, now):
        # Falcon's ultimate, Assassin's and Erlang's R mark a target for the next basics.
        packets=super().on_bullet_hit(flight,target,now)
        if flight['basic']:
            for view in self.ult_views(104)+self.r_views(48,87):packets+=view.run('on_bullet_hit',flight,target,now)
        return packets

    def on_basic_damage(self, source, hit, now):
        packets=super().on_basic_damage(source,hit,now)
        for view in self.ult_views(34):packets+=view.run('on_basic_damage',source,hit,now)
        return packets

    def on_shield_break(self, template, now):
        packets=super().on_shield_break(template,now)
        for view in self.ult_views(59):packets+=view.run('on_shield_break',template,now)
        return packets

    def reject_buff(self, row, source, now):
        return (super().reject_buff(row,source,now)
                or any(v.reject_buff(row,source,now) for v in self.borrowed_views()))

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
            if (session['generation']==self.generation and not session.get('cancelled')
                    and session.get('slot')==2 and session['tank']==10000035
                    and any(a['end']>=now for a in state.get('assists',{}).values())):continue
            if (session['tank']==10000077 and session.get('slot')==10
                    and any(r['end']>=now for r in state.get('reflections',()))):continue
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
        # A silence stops K's own cast; a copied skill reacts in its on_control.
        packets=self._break_copy(now)
        if own_only:return packets+super().interrupt(now)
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
        self.borrowed=self.copying=None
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
            if view._session['tank'] in (10000030,10000114) or view._session['tank'] in (10000003,10000076) and view._session.get('slot')==2:
                packets+=view.run('on_damage',source,hit,now,school,reflected,attacker_ap)
        return packets

    def on_target_death(self, target, now):
        packets=[]
        for view in self.borrowed_views():
            tank,slot=view._session['tank']-10000000,view._session.get('slot',1)
            if tank in (83,51) or slot==2 and tank in (35,38,43,57,73,91,100,109) or slot==10 and tank in (33,57):
                packets+=view.run('on_target_death',target,now)
        return packets

    def clear_hidden_traps(self, center, radius):
        # Radar visits actors, whereas a copied mine lives on the cast view.
        packets=[]
        for view in self.borrowed_views(current=False):
            s=view._session
            if (s['tank'],s.get('slot',1)) in ((10000101,10),(10000033,1)):
                packets+=view.clear_hidden_traps(center,radius)
        return packets

    def reflect_projectile(self, flight, now):
        for view in reversed(self.borrowed_views()):
            if (view._session['tank']==10000077 and view._session.get('slot')==10
                    and self.borrow_buff_owners.get(351401)==view._session['serial']
                    and self.has_buff(351401,now) and not flight.get('reflected')):
                view.reflect_projectile(flight,now)
                return True
            if view._session['tank']==10000111 and view.reflect_projectile(flight,now):return True
        return False

    def handle(self, message, payload):
        if message==503 and len(payload)==14 and payload[8]==1:
            if payload[13] in (COPY_LONG_SAT_PRESS,COPY_LONG_SAT_DRAG):
                self._copy_long_sat=bytes([LONG_SAT_PRESS if payload[13]==COPY_LONG_SAT_PRESS else LONG_SAT_DRAG])
                try:return super().handle(message,payload[:13])
                finally:self._copy_long_sat=None
            if payload[13]==COPY_ULT_INPUT:
                self._copy_ult=True
                try:return super().handle(message,payload[:13])
                finally:self._copy_ult=False
            packets=self.arena.tick(self.clock())
            if (payload[13]==DROP_COPY_INPUT and struct.unpack_from('<I',payload)[0]==self.scene_id
                    and self.arena.input_open(self.clock(),self)):packets+=self.drop_borrowed(self.clock())
            return packets
        views=self.borrowed_views()
        # A copied R or ultimate reads its aim like the donor does.
        if message in (510,514):
            for view in views:
                if view._session.get('slot',1)==1:continue
                tank=view._session['tank']-10000000
                if (view.channel if tank in (1,46,58,67,112) and message==514 or tank==30 and message==510
                        else view.channel and view.channel.get('aim_pending') if tank==67
                        else view.vanish if tank==96 and message==514
                        else view.combo if tank==100 and message==514 else None):
                    return view.run('handle',message,payload)
        if message==510 and len(payload)>=12:
            view=next((v for v in views if v._session['tank'] in (10000111,10000077) and v.reflections),None)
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
