"""Run a canonical E, R or ultimate on Kakashi's actor with a separate, persistent cast state.

The donor is never spawned and never joins the arena. Its own executor supplies
timing/geometry; health, resources and ownership remain on the real actor.
Independent donor passives are excluded explicitly in borrowed_e_rules.
"""
import math
import struct
from functools import lru_cache

from bangbang.engine.battle_runtime import TankActions, tank_action_classes
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props


SHARED = frozenset(('arena','state','clock','id','camp','scene_id','stats',
    'position','spawn','motion','motion_kind','hp','max_hp','generation','forced_until',
    'last_speed','speed_lock','last_interval','last_attack','auto_basic','buff_started','buff_stacks',
    'buff_versions','buff_sources','shields','athena_shield','stat_loans','mp',
    'noel_box','dora_travel','damage_credit','caocao_hostage','crystal_crits','crystal_heal_at',
    'water_motion_reclip'))
CACHES = frozenset(('skills','buffs','effects','dash_effect'))
# An ultimate copy pays one fixed Chakra price up front. Whatever the donor's
# own steps spend or gain afterwards goes through this private pool.
ULT_POOL = {10000062:75,10000081:100}
ULT_POWER = D('.99')
# A kill by these ultimates makes K's button ready, as it does the donor's.
KILL_RESET = frozenset(10000000+t for t in (35,48,56,77,98))
KILL_RESET_MS = 1500
MEMORY = {10000044:('e_hits',),10000060:('turret_marks',),10000064:('kiem',),10000095:('combo_count','combo_until')}


@lru_cache(maxsize=None)
def executor_class(tank, slot=1):
    from bangbang.gameplay.tanks.borrowing.borrowed_e_rules import overrides
    donor = tank_action_classes()[tank]
    return type('Borrowed'+donor.__name__, (BorrowedE, donor),
                dict(_donor=donor, **overrides(tank,slot)))


from bangbang.gameplay.tanks.registry import REGISTRY as _TANK_REGISTRY
_TANK_REGISTRY.subscribe(executor_class.cache_clear)


def executor(host, serial):
    cached = host.__dict__.setdefault('_borrow_views', {})
    if serial in cached: return cached[serial]
    session = host.borrow_sessions[serial]
    slot = session.get('slot',1)
    cls = executor_class(session['tank'],slot)
    view = cls.__new__(cls)
    # Construction only reads donor tables. Never mutate the player's info or
    # run on_spawn, which would install donor passives and refill resources.
    cls._donor.__init__(view, host.arena, host.id, dict(host.info), host.camp, host.spawn)
    fields = vars(view).copy()
    if 'state' not in session:
        session['state'] = {k:v for k,v in fields.items() if k not in SHARED and k not in CACHES}
        # Gear/form the donor had when it was copied.
        session['state']['info'] = dict(host.info,**session.get('form',{}))
        session['state'].update(session.get('form_state',{}))
        if slot==2:session['state']['mp'] = ULT_POOL.get(session['tank'],fields.get('mp') or 150)
    vars(view).clear()
    vars(view).update({k:v for k,v in fields.items() if k in CACHES})
    object.__setattr__(view, '_host', host)
    object.__setattr__(view, '_session', session)
    memory=host.borrow_memory.setdefault((session['generation'],session['tank']),{})
    for key in MEMORY.get(session['tank'],()):memory.setdefault(key,session['state'][key])
    cached[serial] = view
    return view


class BorrowedE:
    def __getattribute__(self, name):
        fields = object.__getattribute__(self, '__dict__')
        if '_host' in fields and name in SHARED:
            if name=='mp' and fields['_session'].get('slot')==2:return fields['_session']['state']['mp']
            value = getattr(fields['_host'], name)
            # Sword God's own E consumes and scales at most 100 Chakra.
            if name=='mp' and fields['_session']['tank']==10000081: return min(100,value)
            return value
        if '_host' in fields and name in MEMORY.get(fields['_session']['tank'],()):
            s=fields['_session']
            return fields['_host'].borrow_memory[(s['generation'],s['tank'])][name]
        return object.__getattribute__(self, name)

    def __getattr__(self, name):
        session = object.__getattribute__(self, '__dict__').get('_session')
        if session is not None and name in session['state']: return session['state'][name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        fields = object.__getattribute__(self, '__dict__')
        if '_host' not in fields or name in CACHES or name.startswith('_borrow_'):
            object.__setattr__(self,name,value)
        elif name=='mp' and fields['_session'].get('slot')==2:
            fields['_session']['state']['mp'] = value
        elif name in SHARED:
            setattr(fields['_host'],name,value)
        elif name in MEMORY.get(fields['_session']['tank'],()):
            s=fields['_session']
            fields['_host'].borrow_memory[(s['generation'],s['tank'])][name]=value
        else:
            fields['_session']['state'][name] = value

    @property
    def alive(self):
        fields = vars(self)
        if '_host' not in fields: return TankActions.alive.fget(self)
        return self._host.alive and self.generation==self._session['generation'] and not self._session.get('cancelled')

    def native_slot(self, slot):
        packet = self._donor._cooldown(self,slot)
        return struct.unpack_from('<IBbQQ',packet[1])

    def _cooldown(self, slot, changed=False, **_):
        # Donors may report their native charge pool. Only one chain is lent.
        return (-slot-1, bool(changed))

    def skill_cooldown(self, duration, slot=None):
        # Remember the cooldown the donor's own code asks for: the second use waits a part of it.
        session=vars(self).get('_session')
        if session is not None and slot==session.get('slot',1):
            session['native_cd']=max(session.get('native_cd') or 0,int(duration))
        return self._donor.skill_cooldown(self,duration,slot)

    def _note_charge(self, now):
        # Donors with charges show a short gap; their real cooldown is the recharge.
        slot=self._session.get('slot',1)
        due=self._session['state'].get({1:'e_next_charge',2:'space_next_charge',10:'r_next_charge'}[slot]) or 0
        if due>now:self._session['native_cd']=due-now

    def _queue(self,due,kind,*data):
        if data and isinstance(data[0],dict):
            data[0].setdefault('kakashi_pen',getattr(self,'_borrow_pen',self._session.get('pen',D(0))))
            data[0].setdefault('kakashi_multiplier',self._host.damage_bonus(self._host.enemy))
        return super()._queue(due,kind,*data)

    def _resource(self, amount, *args):
        if not self.alive:return []
        if self._session.get('slot')==2:
            self.mp=max(0,min(200,self.mp+amount))
            return []
        if self._session['tank']==10000081 and amount==-100: amount=-min(100,self._host.mp)
        return self._host._resource(amount)

    def damage(self, raw, now, **kwargs):
        kwargs.setdefault('source_generation',self._session['generation'])
        if not self.alive or self._session.get('slot',1)==1 and self._session['tank'] in (10000033,10000074):kwargs['lifesteal']=0
        target=kwargs.get('target') or self.enemy
        key=target.id,target.generation
        ult=self._session.get('slot')==2
        # An ultimate feeds K's passive once per target, however many times it hits.
        # So does Chu Du's fire breath, which would otherwise pay for itself and never end.
        once=ult or self._session.get('slot')==10 and self._session['tank']==10000112
        credited=self._session.setdefault('credited',set()) if once else vars(self).get('_borrow_hits',set())
        if ult and kwargs.get('resolved_damage') is None:raw=D(raw)*ULT_POWER
        was_alive=target.alive
        if key in credited:kwargs['trigger_passive']=False
        result=self._host.borrowed_damage(self,raw,now,**kwargs)
        if result[1] and not kwargs.get('basic') and not kwargs.get('reflected'):credited.add(key)
        if (ult and was_alive and not target.alive and target.camp!=self.camp
                and not target.info.get('npc_template')):self._session['kill']=True
        return result

    def restore_hp(self, amount, now, source=None):
        return self._host.restore_hp(amount,now,source) if self.alive else []

    def commit_hp(self, hp, now, *, critical=False):
        return self._host.commit_hp(hp,now,critical=critical) if self.alive else []

    def combat_stat(self, key, now):
        value=self._host.combat_stat(key,now)
        form=self._session['state'].get('form') if self._session['tank']==10000082 and key=='iAttack' else None
        if form and form.get('landed') and self.has_buff(356325,now):value+=form['power']*D('.15')*form['count']
        return value
    def attr_bonus(self, attributes, now):return self._host.attr_bonus(attributes,now)
    def fire_interval(self, now):return self._host.fire_interval(now)
    def damage_bonus(self, target):return self._host.damage_bonus(target)
    def reject_buff(self, row, source, now):
        if self._session['tank']==10000083:return False  # Strange's silence immunity is passive.
        return self._donor.reject_buff(self,row,source,now)

    def remove_buff(self, template, now, *, expired=False):
        owner=self._host.borrow_buff_owners.get(template)
        if owner is not None and owner>self._session['serial']:return []
        self._host.borrow_buff_owners.pop(template,None)
        return self._donor.remove_buff(self,template,now,expired=expired)

    def _buff(self, template, now, owner=None, **kwargs):
        if self._session['tank']==10000072 and template in (346131,346132):return []
        if self._session['tank']==10000008 and template==303111:return []  # Spider's 0.5 s immunity is passive.
        if self._session['tank']==10000092 and template in (367602,367603):return []  # Only for Harvester's own basics.
        packets=TankActions._buff(self,template,now,owner,**kwargs)
        if packets and (owner is None or owner==self.id):
            self._host.borrow_buff_owners[template]=self._session['serial']
        return packets
    def sync_speed(self, now):
        return self._host.sync_speed(now) if '_host' in vars(self) else []

    def _event(self, now, kind, data):
        if vars(self).get('_borrow_running'):return self._donor._event(self,now,kind,data)
        return self.run('_event',now,kind,data)

    def run(self, method, *args, **kwargs):
        """Invoke a donor operation, forwarding refunds without replacing K's CD."""
        index={'cast':-1,'on_skill_damage':-1,'on_control':-1,'on_target_death':-1,
               'on_damage':2,'on_basic_damage':-1,'on_shield_break':-1,'on_bullet_hit':-1,
               'remove_buff':1,'_reflect_reply':1,'block_hit':2}.get(method,0)
        now=args[index] if args and method!='handle' else self.clock()
        if self._session.get('slot',1)!=1:return self._run_other(method,now,args,kwargs)
        state = self._session['state']
        cds = state['cooldowns']
        first = method=='cast' and args[0]==1 and not self._session['used']
        before = dict(self._host.cooldowns)
        gate=cds[1]
        refunding=method not in ('cast','update','interrupt','remove_buff')
        for slot in (0,2,10):cds[slot]=before[slot]
        if not first:
            if refunding:cds[1]=before[1]
        else:
            cds[1]=0
        charge = 'e_next_charge' in state
        old_charge=state.get('e_next_charge',0)
        if charge and (refunding or first):state['e_next_charge']=before[1] if not first else 0
        actors = set(self.arena.actors)
        if method=='cast':
            self._session['pen']=D('.25') if self.has_buff(305201,now) else D(0)
            self._session['multiplier']=self._host.damage_bonus(self._host.enemy)
        context=args[2][0] if method=='_event' and args[2] and isinstance(args[2][0],dict) else {}
        self._borrow_pen=context.get('kakashi_pen',self._session.get('pen',D(0)))
        self._borrow_multiplier=context.get('kakashi_multiplier',self._session.get('multiplier',D(1)))
        self._borrow_hits=set()
        self._borrow_running=True
        try:
            packets = getattr(type(self),method)(self,*args,**kwargs) if method!='_event' else self._donor._event(self,*args)
        finally:self._borrow_running=False
        if method=='cast' and packets:
            if args[0]==0:self._host.cooldowns[0]=cds[0]
            elif args[0]==1:
                self._session['used']=True
                self._session['used_at']=now
                if first:self._note_charge(now)
        for slot in (1,2,10):
            if not self.alive:continue
            if slot==1 and (not refunding or self._session['tank']-10000000 not in (8,31,36,42,44,58,63,76,82,86,89,105,112)):continue
            end = state['e_next_charge'] if slot==1 and charge else cds[slot]
            if 0<=end<before[slot]:
                scale={31:1.25,58:1.25,86:10/6,44:2}.get(self._session['tank']-10000000,1) if slot==1 else 1
                self._host.cooldowns[slot]=max(now,before[slot]-round((before[slot]-end)*scale))
                if slot==1:self._host.refund_second(self._session,before[1]-self._host.cooldowns[1],now)
        if refunding:
            cds[1]=gate
            if charge:state['e_next_charge']=old_charge
        for ident in set(self.arena.actors)-actors:
            actor=self.arena.actors[ident]
            if actor.info.get('owner')==self.id:actor.info['borrow_session']=self._session['serial']
        packets=self._host._borrow_finished(self,now,packets)
        return [self._host._cooldown(-code-1,body) if code<0 else (code,body) for code,body in packets]

    def _run_other(self, method, now, args, kwargs):
        """run() for a copied R or ultimate, which sits on K's E button.

        The donor sees K's cooldowns on its other slots. Refunds reach K's own R
        and Space; the button itself is only refunded by a kill (KILL_RESET)."""
        session=self._session;host=self._host;own=session['slot']
        state=session['state'];cds=state['cooldowns']
        first=method=='cast' and args[0]==own and not session['used']
        kept=host.cooldowns[1]
        if first:
            # The donor checks `target is self`, which a copy never is.
            if args[3]==host.id and session['tank'] in (10000057,10000073,10000109):return []
            cds[own]=0
            if own==2:host.settle_ult(now)
        before=dict(host.cooldowns);gate=cds[own]
        for slot in (0,1,2,10):
            if slot!=own:cds[slot]=before[slot]
        if method=='cast':
            session['pen']=D('.25') if self.has_buff(305201,now) else D(0)
            session['multiplier']=host.damage_bonus(host.enemy)
        context=args[2][0] if method=='_event' and args[2] and isinstance(args[2][0],dict) else {}
        self._borrow_pen=context.get('kakashi_pen',session.get('pen',D(0)))
        self._borrow_multiplier=context.get('kakashi_multiplier',session.get('multiplier',D(1)))
        self._borrow_hits=set()
        actors=set(self.arena.actors)
        self._borrow_running=True
        try:
            if method=='cast' and own==2 and session['tank']==10000067 and 'long_sat_options' in kwargs:
                packets=self._donor._cast_input(self,*args,kwargs['long_sat_options'])
            else:
                packets=getattr(type(self),method)(self,*args,**kwargs) if method!='_event' else self._donor._event(self,*args)
        finally:self._borrow_running=False
        host.info.update(hp=math.ceil(host.hp),max_hp=math.ceil(host.max_hp))
        if method=='block_hit':
            blocked,packets=packets
            return blocked,[host._cooldown(1 if -c-1==own else -c-1,b) if c<0 else (c,b) for c,b in packets]
        if method=='cast' and packets:
            if args[0]==0:host.cooldowns[0]=cds[0]
            elif args[0]==own:
                session.update(used=True,used_at=now)
                if first:self._note_charge(now)
                if own==2 and session['tank']==10000062:
                    host.cooldowns[1]=cds[own]  # Optimus sets the gap on each slash.
        elif first:host.cooldowns[1]=kept
        for slot in (2,10):
            if slot!=own and self.alive and 0<=cds[slot]<before[slot]:host.cooldowns[slot]=max(now,cds[slot])
        if own==2 and method!='cast' and session['used'] and self.alive and cds[own]<gate:
            # The donor shortens the cooldown of an ultimate that was stopped while preparing.
            host.cooldowns[1]=min(host.cooldowns[1],max(now+5000,cds[own]))
        if session['tank']==10000056 and own==2 and cds[1]<before[1]:session['kill']=True  # The execute is not a damage() call.
        if (session['tank']==10000035 and own==2 and method=='on_target_death'
                and host.latest_copy(session) and cds[1]<before[1]):
            session['kill']=True
        if session.pop('kill',False) and session['tank'] in KILL_RESET and self.alive:
            host.cooldowns[1]=min(host.cooldowns[1],now+KILL_RESET_MS)
            host.refund_second(session,10**9,now)
            packets=list(packets)+[(-2,True),(-2,False)]
        for ident in set(self.arena.actors)-actors:
            actor=self.arena.actors[ident]
            if actor.info.get('owner')==self.id:actor.info['borrow_session']=session['serial']
        packets=host._borrow_finished(self,now,packets)
        # The donor's slot is K's E button.
        return [host._cooldown(1 if -code-1==own else -code-1,body) if code<0 else (code,body) for code,body in packets]

    def update_borrowed(self, now):
        return self.run('update',now)


def owner_executor(arena, info):
    owner=arena.actors.get(info['owner'])
    serial=info.get('borrow_session')
    return executor(owner,serial) if owner and serial is not None else owner
