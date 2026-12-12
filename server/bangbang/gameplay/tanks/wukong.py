"""Wukong: one empowered sweep per cast and one reactive shield per E.

Mini-rework (docs/wukong_rework/SPEC.md, WUKONG_REWORK_REPORT.md):
- Linh Hau points: +1 per empowered sweep that hits at least one real enemy
  tank, +1 per accepted spin (R) and per accepted ultimate, hit or miss; the
  clone spends CLONE_COST.
- The ultimate does not empower the next basic (the spin still does).
- Staff tip: the outer ring of the sweep/spin deals bonus damage.
- Armor break: empowered sweeps stack armor penetration on the target for
  Wukong's own hits (engine penetration_pct, no private damage formula).
- Clone ("An Than Chi Thuat") shares the E slot while E is cooling and the
  player holds enough points. Three independent timers: the real E cooldown
  (self.cooldowns[1]), the activation window and the clone/stealth lifetimes.
- Ultimate executes: damage grows with each target's missing HP.
"""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import props,scene,stop_move
from bangbang.gameplay.tanks._melee_common import aimed,enemies,in_cone,prepare_displacement
from bangbang.gameplay.tanks.hulu import HuluTurret

SLOTS={0:310100,1:310201,2:310301,10:310401}

# --- Rework configuration. Unless marked "spec", values are test values awaiting owner sign-off. ---
# Client gate. The shipped client only knows templates present in its built catalog
# (assets/html5/m6_asset_catalog.json). An unknown buff on a tank makes that player's client
# refuse every cast ("unknownTemplates"), and an unknown skill in a slot cannot be cast
# ("metadata"). 310151/310251 were added to the built catalogs on 2026-12-10 (backup and restore
# notes: docs/wukong_rework/backup/client_catalog_20261210/); set False again if they are rolled back.
CLIENT_TEMPLATES_READY=True
LINH_HAU_BUFF=310151          # Stack buff; server row in gameplay/data/wukong_rework.json.
LINH_HAU_PER_ACTION=1         # spec: at most one point per sweep/spin/ultimate.
LINH_HAU_DISPLAY_MAX=255      # S1558/S1581 stack count is a u8; the real count is uncapped.
LINH_HAU_KEEP_ON_DEATH=False  # Owner decision. Default follows kit resources (Optimus rage, Saitama, Natsu): reset on death.
CLONE_SKILL=310251            # Clone skill shown in the E slot while the window is open (gated).
CLONE_COST=5                  # spec
CLONE_WINDOW_MS=3500          # spec: activation window.
CLONE_INPUT_GUARD_MS=300      # A newly opened window ignores slot-1 input this long (duplicate E packets).
CLONE_STEALTH_MS=2000         # Stealth duration after casting the clone.
CLONE_BLINK=160               # Blink toward the cursor; crosses a 72px wall when the body fits beyond. The clone stays where Wukong stood.
CLONE_LIFETIME_MS=3500        # Clone lifetime.
CLONE_STEALTH_BUFF=451403     # Existing generic stealth (effect 26, "yin shen") template already in the client catalog.
CLONE_RENDER_TEMPLATE=451401  # Client NPC binding "owner-derived-TankShadow": draws the owner's current skin.
CLONE_NPC_TEMPLATE=310261     # Server-only summon key (registry._LEGACY_SUMMONS); never sent to the client.
TIP_RATIO=.70                 # Sweep: hits at >= 70% of the 192 radius land on the staff tip.
TIP_BONUS=D('.30')            # +30% damage on the tip.
SPIN_TIP_RATIO=TIP_RATIO      # Spin (216 radius) reuses the sweep's tip convention.
SPIN_TIP_BONUS=TIP_BONUS
ARMOR_BREAK_PER_STACK=D('.05')  # Armor penetration per stack, Wukong's own hits only.
ARMOR_BREAK_MAX_STACKS=3
ARMOR_BREAK_MS=5000           # Each new stack refreshes the duration.
EXECUTE_BONUS_MAX=D('.30')    # Owner: ultimate x(1 + 0.3 * missing HP ratio), per target at impact.


def enemy_tank(actor):
    """Real tanks only: no summons/clones, map objects, totems or carts."""
    info=actor.info
    return not any(info.get(k) for k in ('npc_template','map_object','totem','bomb_cart'))


class WukongActions(TankActions):
    def __init__(self,*args):
        super().__init__(*args)
        self.ready=self.vanish=None
        self.linh_hau=0
        self.window=None
        self.clones=[]
        self.shreds={}

    def _slot_skill(self,slot,now):
        if slot==0 and self.has_buff(310111,now):
            return 310121
        if slot==1 and self.window and CLIENT_TEMPLATES_READY:
            return CLONE_SKILL
        return SLOTS[slot]

    def _cooldown(self,slot,changed=False):
        now=self.clock()
        end=self.cooldowns[slot]
        if slot==1 and self.window:
            # The E slot reads "ready" while the clone window is open; the real
            # E cooldown keeps running underneath in self.cooldowns[1].
            end=self.window['ready_at'] if self.window['ready_at']>now else 0
        body=props(self._slot_skill(slot,now),slot,end=end)
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def on_spawn(self,now):
        self.window=None
        self.shreds={}
        return self._buff(310101,now)+[self._cooldown(0,True)]+self._show_points(now)

    def _empower(self,now):
        return self._buff(310111,now)+self._buff(310112,now)+[self._cooldown(0,True)]

    # --- Linh Hau ---
    def _show_points(self,now):
        if not CLIENT_TEMPLATES_READY:
            return []
        if self.linh_hau<=0:
            return self.remove_buff(LINH_HAU_BUFF,now)
        return self._buff(LINH_HAU_BUFF,now,duration=-1,stacks=min(self.linh_hau,LINH_HAU_DISPLAY_MAX))

    def _gain(self,now):
        if not self.alive:
            return []
        self.linh_hau+=LINH_HAU_PER_ACTION
        return self._show_points(now)+self._open_window(now)

    # --- Clone window ---
    def _open_window(self,now):
        """Open only on an event (E cast, point gained, clone used); never from a timer."""
        if self.window or not self.alive or self.linh_hau<CLONE_COST or self.cooldowns[1]<=now:
            return []
        self.window=dict(end=now+CLONE_WINDOW_MS,ready_at=now+CLONE_INPUT_GUARD_MS,generation=self.generation)
        self._queue(self.window['end'],'wukong_window_end',self.window)
        return [self._cooldown(1,True)]

    def _close_window(self):
        self.window=None

    def _cast_clone(self,start,dest,now):
        window=self.window
        if now<window['ready_at'] or self.linh_hau<CLONE_COST:
            return []
        pos=self.position_at(now)
        packets=[]
        if self.motion is not None:
            # Same cut as any accepted action mid-dash: never start inside an inner wall.
            pos=self.move_destination(self.motion[0],pos)
            self.forced_until=0
            packets.extend(self.remove_buff(310211,now))
        self.linh_hau-=CLONE_COST
        self.window=None
        # Plain blink: wall-clipped, no trail objects, no immunity.
        landed=self.blink_destination(pos,aimed(pos,dest,CLONE_BLINK,fixed=True))
        self.position,self.motion=landed,None
        packets.extend(self._buff(CLONE_STEALTH_BUFF,now,duration=CLONE_STEALTH_MS))
        packets.extend(self._spawn_clone(pos,now))
        packets.extend(self._show_points(now))
        packets.extend(self._open_window(now) or [self._cooldown(1,True)])
        return self._stop_packets(packets,landed)

    def _spawn_clone(self,pos,now):
        info=dict(acct_id=self.info['acct_id'],tank_level=self.info['tank_level'],tank_id=self.info['tank_id'],
                  npc_template=CLONE_NPC_TEMPLATE,owner=self.id,source_generation=self.generation,
                  name=self.info['name'],in_room=True,summon_stats=dict(self.stats),summon_hp=str(self.hp))
        for key in ('iAttack','iEgAtk','iArmor','iEgArmor','iCentesis','iEgCtsis'):
            info['summon_stats'][key]=str(self.combat_stat(key,now))
        info['summon_stats']['iHp']=str(self.max_hp)
        clone=WukongClone(self.arena,self._new_id(5),info,self.camp,pos)
        self.arena.actors[clone.id]=clone
        self.clones=[i for i in self.clones if i in self.arena.actors and self.arena.actors[i].alive]+[clone.id]
        return [clone.snapshot(now)]+clone.on_spawn(now)

    def _remove_clones(self,now):
        packets=[]
        for ident in self.clones:
            clone=self.arena.actors.get(ident)
            if clone is not None and clone.alive:
                packets.extend(clone.commit_hp(D(0),now))
        self.clones=[]
        return packets

    def _break_stealth(self,now):
        return self.remove_buff(CLONE_STEALTH_BUFF,now) if self.has_buff(CLONE_STEALTH_BUFF,now) else []

    # --- Armor break (penetration on Wukong's own hits) ---
    def _shred(self,target,now):
        mark=self.shreds.get((target.id,target.generation))
        return ARMOR_BREAK_PER_STACK*mark['stacks'] if mark and mark['end']>now else D(0)

    def _add_shred(self,target,now):
        self.shreds={k:v for k,v in self.shreds.items() if v['end']>now}
        key=target.id,target.generation
        stacks=min(ARMOR_BREAK_MAX_STACKS,self.shreds.get(key,{}).get('stacks',0)+1)
        self.shreds[key]=dict(stacks=stacks,end=now+ARMOR_BREAK_MS)

    def damage(self,raw,now,*,target=None,penetration_bonus=0,**kwargs):
        shred=self._shred(target,now) if target is not None else D(0)
        return super().damage(raw,now,target=target,penetration_bonus=D(penetration_bonus)+shred,**kwargs)

    def _stop_packets(self,packets,position):
        # S1564 MOVE_SERVER queues behind a running tween. S1554 stops it now.
        # Install ready/disappear first (its handler retries held movement),
        # then stop, then set selfSpeed=0 so the old tween cannot chain at zero.
        attrs=[p for p in packets if p[0]==1560]
        stop=stop_move(self.scene_id,self.id,position)
        return [p for p in packets if p[0]!=1560 and p!=stop]+[stop]+attrs

    def remove_buff(self,template,now,*,expired=False):
        packets=super().remove_buff(template,now,expired=expired)
        if template==310111:
            packets.extend(self.remove_buff(310112,now))
            packets.append(self._cooldown(0,True))
        return packets

    def _speed(self,now):
        return 0 if self.ready or self.vanish else super()._speed(now)

    def blocked(self,action,now):
        return bool(self.ready or self.vanish) or super().blocked(action,now)

    def reject_buff(self,row,source,now):
        return bool(self.vanish and source.camp!=self.camp)

    def cc_immune(self,now,*,slow=False):
        return bool(self.vanish) or super().cc_immune(now,slow=slow)

    def on_skill_damage(self,source,hit,now):
        if not self.alive or hit.potential_damage<=0 or not self.has_buff(310204,now):
            return []
        packets=self.remove_buff(310204,now)
        for slot in (1,10):
            self.cooldowns[slot]=now+round(max(0,self.cooldowns[slot]-now)*.75)
            packets.append(self._cooldown(slot))
        return packets+self.add_shield(310223,self.max_hp*D('.25'),now)

    def interrupt(self,now):
        packets=[]
        if self.ready:
            packets.append((1583,struct.pack('<II',self.id,self.ready['skill'])))
            self.ready=None
        if not self.alive and self.vanish:
            for ident in self.vanish['objects']:
                packets.extend(self.remove_object(ident))
            self.vanish=None
            self.info.pop('untargetable',None);self.info.pop('damage_immune',None)
        if not self.alive:
            # Death: the window closes, clones vanish (stealth/stack buffs are
            # already stripped by commit_hp) and points follow the kit convention.
            self._close_window()
            packets.extend(self._remove_clones(now))
            if not LINH_HAU_KEEP_ON_DEATH:
                self.linh_hau=0
        return packets+self.sync_speed(now)

    def update(self,now):
        packets=self.interrupt(now) if self.ready and self.skill_sealed(self.ready['slot'],now) else []
        return packets+super().update(now)

    def _event(self,now,kind,data):
        if kind=='wukong_window_end':
            window,=data
            if self.window is not window:
                return []
            self._close_window()  # Expired unused: no cost and no automatic reopen.
            return [self._cooldown(1,True)]
        if kind=='wukong_hit':
            cast,=data
            if self.ready is not cast or not self.alive:
                return []
            self.ready=None
            start=self.position_at(now)
            packets=[scene(skills=(self._skill_event(cast['skill'],start,cast['dest']),))]
            sweep=cast['slot']==0
            radius,tip_ratio,tip_bonus=(192,TIP_RATIO,TIP_BONUS) if sweep else (216,SPIN_TIP_RATIO,SPIN_TIP_BONUS)
            tank_hit=False
            for target in enemies(self,area=True):
                pos=target.position_at(now)
                distance=math.dist(start,pos)
                if not (in_cone(pos,start,cast['dest'],radius,180) if sweep else distance<=radius):
                    continue
                ratio=D(2) if sweep else D('1.77')
                if distance>=radius*tip_ratio:
                    ratio*=1+tip_bonus
                packets.extend(self.damage(cast['power']*ratio,now,target=target,
                                          basic=sweep,lifesteal=D('.25') if sweep else 0)[0])
                packets.extend(self._buff(310122 if sweep else 310402,now,target.id))
                if sweep:
                    packets.extend(self._buff(310123,now,target.id))
                    self._add_shred(target,now)
                tank_hit=tank_hit or enemy_tank(target)
            if not sweep:
                packets.extend(self._empower(now))
            if sweep and tank_hit:
                packets.extend(self._gain(now))
            return packets+self.sync_speed(now)
        if kind=='wukong_land':
            cast,=data
            if self.vanish is not cast or not self.alive:
                return []
            self.vanish=None
            self.info.pop('untargetable',None);self.info.pop('damage_immune',None)
            packets=self.remove_buff(310302,now)
            for target in enemies(self,area=True):
                if math.dist(cast['dest'],target.position_at(now))<=192:
                    missing=min(D(1),max(D(0),1-target.hp/target.max_hp)) if target.max_hp>0 else D(0)
                    packets.extend(self.damage(cast['power']*D('4.87')*(1+EXECUTE_BONUS_MAX*missing),now,target=target)[0])
                    packets.extend(self._buff(310312,now,target.id))
            return packets+self.sync_speed(now)  # No empowered basic after the ultimate.
        return super()._event(now,kind,data)

    def cast(self,slot,start,dest,target_id,now):
        if slot not in SLOTS or self.blocked('attack',now) or self.skill_sealed(slot,now):
            return []
        if slot==1 and self.window:
            # The clone owns the E slot for the whole window, even if the real
            # E cooldown has finished underneath it.
            return self._cast_clone(start,dest,now)
        if self.cooldowns[slot]>now:
            return []
        if slot in (0,1,2) and (start==dest or not self._inside(dest)):
            return []
        cancelled_e=self.has_buff(310211,now) and self.motion is not None
        packets=[]
        if cancelled_e:
            # A new accepted action cuts E short; never land the 72px body
            # inside an inner wall just because the dash can cross that wall.
            start=self.move_destination(self.motion[0],self.position_at(now))
            self.position,self.motion,self.forced_until=start,None,0
            packets.extend(self.remove_buff(310211,now))
        if slot!=1:
            packets.extend(self._break_stealth(now))  # Attacking reveals Wukong; E keeps stealth.
        power=self.combat_stat('iAttack',now)
        self.cooldowns[slot]=now+self.skill_cooldown({0:self.fire_interval(now),1:6000,2:20000,10:8000}[slot], slot)
        packets.append(self._cooldown(slot))
        if slot==0 and not self.has_buff(310111,now):
            if cancelled_e:packets=self._stop_packets(packets,start)
            return packets+self.shoot(310100,start,dest,now,power,school='physical',basic=True)
        if slot in (0,10):
            skill=310121 if slot==0 else 310401
            if slot==0:
                packets.extend(self.remove_buff(310111,now))
            body,stopped=prepare_displacement(self,now,interrupt=False)
            body=body if stopped else start
            self.position,self.motion=body,None
            self.ready=dict(slot=slot,skill=skill,dest=dest,power=power,generation=self.generation)
            self._queue(now+(10 if slot==0 else 100),'wukong_hit',self.ready)
            if slot==10:
                packets.extend(self._gain(now))  # Accepted spin: +1 whether or not it lands on anyone.
            return self._stop_packets(packets+[scene(skills=(self._skill_event(skill,start,dest,ready=1),))]+self.sync_speed(now),body)
        if slot==1:
            intended=aimed(start,dest,384,fixed=True)
            body,stopped=prepare_displacement(self,now,interrupt=False)
            body=body if stopped else start
            duration=self._set_motion(body,intended,960,now,kind=3)
            self.forced_until=now+duration
            movement=scene(skills=(self._skill_event(310201,start,self.motion[1]),),moves=(self._move_event(self.motion[1],960,3),))
            if not stopped:packets.append(movement)
            for template in (310202,310203,310204,310211):
                packets.extend(self._buff(template,now,duration=duration if template==310211 else None))
            packets.extend(self._empower(now))
            packets.extend(self._open_window(now))
            return packets+stopped+[movement] if stopped else packets
        dest=self.blink_destination(start,aimed(start,dest,264))
        self.position,self.motion=dest,None
        self.vanish=dict(slot=2,dest=dest,power=power,generation=self.generation,objects=[])
        self.info.update(untargetable=True,damage_immune=True)
        for template,pos,life in ((310302,start,360),(310304,dest,700),(310305,dest,1350)):
            ident,packet=self.add_object(template,pos);packets.append(packet);self.vanish['objects'].append(ident)
            self._queue(now+life,'object_expire',ident)
        self._queue(now+700,'wukong_land',self.vanish)
        packets.extend(self._gain(now))  # Accepted ultimate: +1 whether or not it lands on anyone.
        return self._stop_packets(packets+self._buff(310302,now)+self.sync_speed(now),dest)


class WukongClone(TankActions):
    """Decoy left by the clone skill: no attacks, no damage, no point rewards.

    Rendered by the client's owner-derived shadow binding (CLONE_RENDER_TEMPLATE),
    so it wears Wukong's current skin. Enemies can hit it; it dies at 0 HP or
    after CLONE_LIFETIME_MS, and with its owner.
    """
    _respawn=HuluTurret._respawn

    def __init__(self,*args):
        super().__init__(*args)
        self.stats=dict(self.info['summon_stats'])
        self.max_hp=D(self.stats['iHp'])
        self.hp=min(self.max_hp,D(self.info['summon_hp']))
        self.info.update(hp=math.ceil(self.hp),max_hp=math.ceil(self.max_hp))
        self.cooldowns={}

    def snapshot(self,now):
        body=struct.pack('<IIhhiBiIiH',self.id,CLONE_RENDER_TEMPLATE,*self.position_at(now),math.ceil(self.hp),
                         self.camp,math.ceil(self.max_hp),self.info['owner'],
                         math.ceil(sum(s.remaining for s in self.shields if s.expires_ms>now)),0)
        return 1556,struct.pack('<I',self.scene_id)+body

    def sync_speed(self,now):
        return []

    def cast(self,slot,start,dest,target_id,now):
        return []

    def on_spawn(self,now):
        self._queue(now+CLONE_LIFETIME_MS,'wukong_clone_end')
        return []

    def commit_hp(self,hp,now,*,critical=False):
        before=self.alive
        packets=super().commit_hp(hp,now,critical=critical)
        if before and not self.alive:
            packets.append(scene(removed=(struct.pack('<I',self.id),)))
        return packets

    def _event(self,now,kind,data):
        if kind=='wukong_clone_end':
            return self.commit_hp(D(0),now) if self.alive else []
        return super()._event(now,kind,data)
