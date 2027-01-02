"""Black Panther: Vibranium armour, two-stage carry, mouse-aimed bombs and one Space finale."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions, _buff_row
from bangbang.engine.collision import actor_contact, circle_contact, point_at
from bangbang.engine.combat_math import D
from bangbang.network.combat_codecs import BURST_HERE_INPUT, props, scene, stop_move
from bangbang.gameplay.tanks._melee_common import aimed, enemies, prepare_displacement

SLOTS = {0:375100, 1:375201, 2:375301, 10:375401}
OWN_BUFFS = (375202,375211,375220,375404,375405,375406,375407,
             375302,375305,375306,375313,375321,375330)
# Passive, Vibranium armour: less damage taken, and the HP he still loses charges the suit.
# From BURST_STEPS on, E becomes the burst: a short press lets everything go where he stands,
# holding it (see beginBurst in visual_fixes) leaps to the cursor at once and lets it go there.
# After a burst the suit stores nothing for BURST_REST_MS; it still softens every hit.
ARMOR_REDUCTION = D('.20')
TRUE_REDUCTION = D('.15')
STACK_COST = D('.015')     # fraction of max HP lost per stack
WAVE_PER_STACK = D('.01')  # fraction of max HP dealt per whole stack
ARMOR_HOLD_MS = 8000       # without new damage the charge then drains one step at a time
ARMOR_DRAIN_MS = 250
ARMOR_STEPS = 20           # stacks shown on the tank and in the HUD, see panther.js
ARMOR_BUFF = 375431
REST_BUFF = 375435         # counts the rest down in the HUD
BURST_REST_MS = 5000
BURST_SKILL = 375433       # in the E slot while the suit holds enough energy; E keeps its own cooldown
BURST_STEPS = 10           # 20 = only a full suit can burst
BURST_RANGE = 320
BURST_JUMP_MS = 380
BURST_LEAP_MIN = 24         # a nearer spot is his own: no leap
STUN_BREAK_MS = 3000       # stunned this long without a pause: the suit bursts by itself and frees him
STUNS = (30,62)            # stun, freeze, knock-up; charm
CONTROLS = (30,35,36,39,62,66,88)
WAVE_SKILL = 375432        # drawing only; its second point tells the client how far the wave goes
WAVE_RADIUS = (150, 220)   # at half a suit, at a full one
WAVE_PUSH = (80, 180)
WAVE_START = 40            # the front leaves the edge of his tank and runs outwards
WAVE_MS = 240
SLASH_POWER = D('2.45')    # Space: each of the six slashes
SPACE_RANGE = 288
SLASHES = 6
SLASH_GAP_MS = 500
CHAIN_RANGE = 408
WEAKEST_CHANCE = .70       # each later slash goes for the weakest enemy in reach, otherwise for the one beside him
KILL_SLASHES = 4           # most extra slashes from kills, one each
FINALE_POWER = D('3.50')   # the last one, plus 15% of the HP the target has lost
FINALE_RADIUS = 200
FINALE_PUSH = 180
FINALE_SKILL = 375436      # drawing only, like WAVE_SKILL


class PantherActions(TankActions):
    UNIVERSAL_INCOMING_REDUCTION = True
    CONTROL_DODGE_CHANCE = .20
    OPTION_SLOT = 1
    charge = D(0)  # fraction of max HP lost, including progress toward the next stack
    charge_drains_at = 0
    charge_from = 0  # no new energy before this time
    stunned_at = None  # start of the stun he is in; stuns that follow without a pause count as one

    def __init__(self, *args):
        super().__init__(*args)
        self.combo = None

    def _cooldown(self, slot, changed=False):
        skill,end = SLOTS[slot],self.cooldowns[slot]
        if slot==1 and self.burst_ready():
            skill,end = BURST_SKILL,0
        if slot==2 and self.combo and self.combo['kind']=='space':
            end = 0  # Show the recast without resetting the real cooldown.
        body = props(skill,slot,-1,end)
        return (1579,body) if changed and self.id==1 else (1572,body+struct.pack('<I',self.id))

    def slot_skill_id(self, slot):
        return BURST_SKILL if slot==1 and self.burst_ready() else super().slot_skill_id(slot)

    def burst_ready(self):
        return self.charge>=STACK_COST*BURST_STEPS

    def on_spawn(self, now):
        self.charge,self.charge_from,self.stunned_at = D(0),0,None
        return self._buff(375101,now)+self._buff(375102,now)+[self._cooldown(1)]

    def on_death(self):
        self.charge = D(0)  # The engine removes the buff itself.

    def modify_incoming_damage(self, source, raw, school, basic, now):
        # Teddy's defence break turns every reduction off.
        return () if self.has_buff(306341,now) else (TRUE_REDUCTION if school=='true' else ARMOR_REDUCTION,)

    def incoming_cc_duration(self, row, effect, template, duration, now):
        return max(1,round(duration*.8))

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        if not self.alive or hit.hp_loss<=0 or source.camp==self.camp or now<self.charge_from:
            return []
        self.charge = min(STACK_COST*ARMOR_STEPS,self.charge+hit.hp_loss/self.max_hp)
        self.charge_drains_at = now+ARMOR_HOLD_MS
        return self._show_charge(now)

    def update(self, now):
        packets = []
        if self.charge and now>=self.charge_drains_at:
            self.charge = max(D(0),self.charge-STACK_COST)
            self.charge_drains_at = now+ARMOR_DRAIN_MS
            packets = self._show_charge(now)
        return packets+self._break_stun(now)+super().update(now)

    def _break_stun(self, now):
        types = self.buff_types(now)
        if not self.alive or not any(t in types for t in STUNS):
            self.stunned_at = None
            return []
        if self.stunned_at is None:
            self.stunned_at = now
        if now-self.stunned_at<STUN_BREAK_MS or not self.burst_ready() or self.combo or self.in_stasis():
            return []
        self.stunned_at = None
        packets = []
        for template,_ in list(self._own_active_buffs()):
            row = _buff_row(template)
            effect = int(row['nEffectType'])
            slow = effect==201 and row.get('nTypeParam')=='11' and D(row.get('fEffectValA','0'))<0
            source = self.arena.actors.get(self.buff_sources.get(template))
            if (effect in CONTROLS or slow) and source and source.camp!=self.camp:
                packets.extend(self.remove_buff(template,now))
        center = self.stop_position(now)
        self.position,self.motion,self.forced_until = center,None,now
        packets.append(scene(moves=(self._move_event(center,0,5),)))
        return packets+self._burst(center,center,now)

    def flight_cancelled(self, flight, now):
        return self._finish(now) if self.combo is not None and self.combo is flight.get('context') else []

    def _show_charge(self, now):
        steps,before = int(self.charge//STACK_COST),self.buff_stacks.get(ARMOR_BUFF,0)
        if steps==before or self.combo and self.combo['kind']=='burst':  # Keep glowing until he lands.
            return []
        packets = self._buff(ARMOR_BUFF,now,stacks=steps) if steps else self.remove_buff(ARMOR_BUFF,now)
        if (steps>=BURST_STEPS)!=(before>=BURST_STEPS):
            packets.append(self._cooldown(1))
        return packets

    def _burst(self, start, dest, now):
        """Leap to the chosen spot; everything stored so far goes off on landing, or at once without a leap."""
        charge,self.charge = self.charge,D(0)
        self.charge_from = now+BURST_REST_MS
        if math.dist(start,dest)<BURST_LEAP_MIN:
            return self._show_charge(now)+self._release(charge,start,now)
        self.charge_from += BURST_JUMP_MS
        packets = [self._cooldown(1)]
        body,handoff = prepare_displacement(self,now,interrupt=False)
        if not handoff: body = start
        self.combo = cast = dict(kind='burst',generation=self.generation,start=start,aim=dest,charge=charge,begin=now)
        dest = self.move_destination(body,aimed(body,dest,BURST_RANGE))
        self._set_motion(body,dest,max(1,round(math.dist(body,dest)*1000/BURST_JUMP_MS)),now,4)
        self.forced_until = now+BURST_JUMP_MS
        self._queue(now+BURST_JUMP_MS,'panther_burst',cast)
        return (packets+handoff+self._buff(375407,now,duration=BURST_JUMP_MS)+self.sync_speed(now)
                +[scene(skills=(self._skill_event(BURST_SKILL,*self.motion[:2]),)),  # the sound of the leap
                  (1578,struct.pack('<IhhhhIB',self.id,*map(round,self.motion[0]),*map(round,self.motion[1]),BURST_JUMP_MS,2))])  # 2 = low jump: the tank hardly grows.

    def _burst_land(self, cast, now):
        packets = self._finish(now)
        return packets+self._release(cast['charge'],self.position,now)

    def _release(self, charge, center, now):
        steps = int(charge//STACK_COST)
        full = (steps-BURST_STEPS)/(ARMOR_STEPS-BURST_STEPS)
        radius,push = (round(low+(high-low)*full) for low,high in (WAVE_RADIUS,WAVE_PUSH))
        wave = dict(center=center,radius=radius,push=push,raw=self.max_hp*WAVE_PER_STACK*steps,
                    begin=now,generation=self.generation,hits=set())
        return (self._buff(REST_BUFF,now,duration=BURST_REST_MS)
                +[scene(skills=(self._skill_event(WAVE_SKILL,center,(center[0]+radius,center[1])),))]+self._wave(wave,now))

    def _wave(self, wave, now):
        """The front runs outwards and hits every enemy it reaches once."""
        if self.generation!=wave['generation'] or self.arena.pk and self.arena.pk['finished']:
            return []
        center,radius = wave['center'],wave['radius']
        front = WAVE_START+(radius-WAVE_START)*min(1,(now-wave['begin'])/WAVE_MS)
        packets = []
        for target in enemies(self,area=True):
            pos,key = target.position_at(now),(target.id,target.generation)
            length = math.dist(center,pos)
            if length>front or key in wave['hits']:
                continue
            wave['hits'].add(key)
            packets.extend(self.damage(wave['raw'],now,target=target)[0])
            if self.arena.pk and self.arena.pk['finished']:
                return packets
            if target.alive and not target.cc_immune(now) and not target.effect_blocked():
                packets.extend(target.interrupt(now))
                away = point_at(center,pos,(length+wave['push'])/length) if length else (pos[0]+wave['push'],pos[1])
                target._set_motion(pos,away,720,now,1)
                target.forced_until = target.motion[3]
                packets.append(scene(moves=(target._move_event(target.motion[1],720,1),)))
        if front<radius:
            self._queue(min(now+40,wave['begin']+WAVE_MS),'vibranium_wave',wave)
        return packets

    def blocked(self, action, now):
        return super().blocked(action,now) or self.combo is not None

    def _speed(self, now):
        return 0 if self.combo else super()._speed(now)

    def cc_immune(self, now, *, slow=False):
        return bool(self.combo and self.combo['kind'] in ('space','burst')) or super().cc_immune(now,slow=slow)

    def _valid(self, cast):
        return self.combo is cast and self.alive and self.generation==cast['generation']

    def _enemies(self, position, radius, now):
        from bangbang.ai.legacy_policy import team_visible
        return [a for a in self.arena.actors.values() if a.alive and a.camp!=self.camp
                and not a.is_untargetable() and math.dist(position,a.position_at(now))<=radius and team_visible(self.arena,self,a,now)]

    def _object(self, template, position, duration, now):
        ident,packet = self.add_object(template,position)
        kind = 'panther_visual_remove' if template==375326 else 'object_expire'
        self._queue(now+duration,kind,ident)
        return [packet]

    def _finish(self, now):
        cast,self.combo = self.combo,None
        if cast is None:
            return []
        self.position,self.motion,self.forced_until = self.position_at(now),None,now
        if cast['kind']=='space':
            self.info['untargetable'] = cast['was_untargetable']
            self.info['damage_immune'] = cast['was_immune']
        packets = [scene(moves=(self._move_event(self.position,0,5),))]
        if cast['kind']=='space':
            packets.append(self._cooldown(2))
        if cast['kind']=='burst':
            packets.extend(self._show_charge(now))
        finished = self.arena.pk and self.arena.pk['finished']
        for ident,held in cast.get('held',{}).items():
            target = self.arena.actors[ident]
            if target.generation==held['generation'] and (target.motion==held['motion']
                    or finished and target.motion is None):
                target.position,target.motion,target.forced_until = target.position_at(now),None,now
                packets.append(scene(moves=(target._move_event(target.position,0,5),)))
        for template in OWN_BUFFS:
            if (self.id,template) in self.active_buffs:
                packets.extend(self.remove_buff(template,now))
        return packets if finished else packets+self.sync_speed(now)

    def interrupt(self, now):
        return self._finish(now)

    def _motion(self, cast, start, dest, speed, now, kind):
        self._set_motion(start,dest,speed,now,kind)
        self.forced_until = self.motion[3]
        cast['previous'] = now
        self._queue(min(now+20,self.motion[3]),'panther_dash',cast)
        return [scene(moves=(self._move_event(self.motion[1],speed,kind),))]

    def _dash(self, cast, now):
        if not self._valid(cast):
            return []
        if not self.motion:
            return self._finish(now)
        start,end = self.position_at(cast['previous']),self.position_at(now)
        packets = []
        if cast['phase'] in ('e_first','e_second'):
            contacts = []
            for target in self.arena.actors.values():
                if (target.alive and target.camp!=self.camp and not target.is_untargetable()
                        and (target.id,target.generation) not in cast['hits']):
                    hit = actor_contact(start,end,target,cast['previous'],now)
                    if hit is not None:
                        contacts.append((hit,target.id))
            for hit,ident in sorted(contacts):
                target = self.arena.actors[ident]
                cast['hits'].add((ident,target.generation))
                if cast['phase']=='e_first':
                    impact = tuple(round(v) for v in point_at(start,end,hit))
                    # E can be interrupted during its wait; that stop must already be clear.
                    self.position,self.motion,self.forced_until = self.stop_position(now,impact),None,now
                    cast.update(phase='e_wait',target=ident,target_generation=target.generation)
                    packets.extend(self.remove_buff(375202,now))
                    packets.append(stop_move(self.scene_id,self.id,self.position))
                    packets.append(scene(moves=(self._move_event(self.position,0,5),),
                        skills=(self._skill_event(375210,impact,target.position_at(now),ident),)))
                    packets.extend(self.damage(cast['power']*D('1.25'),now,target=target)[0])
                    if self.arena.pk and self.arena.pk['finished']:
                        return packets+self._finish(now)
                    if not self._valid(cast):
                        return packets
                    packets.extend(self._buff(375211,now))
                    self._queue(now+200,'panther_e_second',cast)
                    return packets
                # Carry along the remaining dash; one impact per victim/life.
                if not target.cc_immune(now):
                    packets.extend(target.interrupt(now))
                    target_start = target.position_at(now)
                    target._set_motion(target_start,self.motion[1],792,now,1)
                    target.forced_until = target.motion[3]
                    cast['held'][ident] = dict(generation=target.generation,motion=target.motion)
                    packets.append(scene(moves=(target._move_event(target.motion[1],792,1),)))
                packets.extend(self.damage(cast['power']*D('1.65'),now,target=target)[0])
                if self.arena.pk and self.arena.pk['finished']:
                    return packets+self._finish(now)
                if not self._valid(cast):
                    return packets
        if now>=self.motion[3]:
            if cast['phase']=='r_jump':
                self.position,self.motion,self.forced_until = self.position_at(now),None,now
                cast['phase'] = 'r_wait_bombs'
                return packets+[scene(moves=(self._move_event(self.position,0,5),))]
            return packets+self._finish(now)
        cast['previous'] = now
        self._queue(min(now+20,self.motion[3]),'panther_dash',cast)
        return packets

    def _e_second(self, cast, now):
        if not self._valid(cast):
            return []
        target = self.arena.actors[cast['target']]
        start = self.position_at(now)
        if not target.alive or target.generation!=cast['target_generation'] or target.is_untargetable():
            candidates = self._enemies(start,336,now)
            if not candidates:
                return self._finish(now)
            target = min(candidates,key=lambda a:(math.dist(start,a.position_at(now)),a.id))
        direction = target.position_at(now)
        if direction==start:
            direction = cast['aim']
        dest = point_at(start,direction,240/max(1,math.dist(start,direction)))
        cast.update(phase='e_second',hits=set(),held={})
        packets = self.remove_buff(375211,now)+self._buff(375220,now)
        return packets+self._motion(cast,start,dest,792,now,3)

    def _r_hit(self, cast, target, now):
        if not self._valid(cast):
            return []
        start = self.position_at(now)
        self.position,self.motion = self.move_destination(start,target.position_at(now)),None
        packets = [scene(moves=(self._move_event(self.position,0,5),))]
        packets.extend(self.damage(cast['power']*D('1.45'),now,target=target)[0])
        if self.arena.pk and self.arena.pk['finished']:
            return packets+self._finish(now)
        if not self._valid(cast):
            return packets
        packets.extend(self._buff(375430,now,target.id))
        for template in (375404,375405,375407):
            # Native auto-move removal resumes held walking immediately. Keep
            # its invisible marker until _finish: bombs follow the jump by
            # 100 ms, and server walking remains locked in that interval.
            packets.extend(self._buff(template,now,**({'duration':-1} if template==375407 else {})))
        cast['phase'] = 'r_jump'
        dx,dy = cast['start'][0]-self.position[0],cast['start'][1]-self.position[1]
        distance = max(1,math.hypot(dx,dy))
        dest = self.move_destination(self.position,(self.position[0]+336*dx/distance,self.position[1]+336*dy/distance))
        # User-approved interpretation: the raw 700 is the jump duration.
        speed = max(1,round(math.dist(self.position,dest)*1000/700))
        packets.extend(self._motion(cast,self.position,dest,speed,now,4))
        self._queue(now+300,'panther_r_aim',cast)
        self._queue(now+800,'panther_bombs',cast)
        return packets

    def _bombs(self, cast, now):
        if not self._valid(cast):
            return []
        start = self.position_at(now)
        dest = cast['aim']
        if start==dest:
            dest = (start[0]+1,start[1])
        angle = math.atan2(dest[1]-start[1],dest[0]-start[0])
        packets = []
        for offset in (-45,-22.5,0,22.5,45):
            rad = angle+math.radians(offset)
            aim = (round(start[0]+336*math.cos(rad)),round(start[1]+336*math.sin(rad)))
            packets.extend(self.shoot(375420,start,aim,now,cast['power']*D('1.94'),school='physical',power=cast['power']))
        return packets+self._finish(now)

    def _flight(self, flight, now):
        if flight['template']==375100:
            return super()._flight(flight,now)
        if flight['template']==375310:
            if now>=flight['finish']:
                return [scene(expired_bullets=(struct.pack('<I',flight['id']),))]
            self._queue(flight['finish'],'flight',flight)
            return []  # Presentation only; the Space schedule owns the hit.
        if flight['template']==375401:
            cast = flight['context']
            target = self.arena.actors[flight['target']]
            if (not self._valid(cast) or not target.alive or target.is_untargetable()
                    or target.generation!=flight['target_generation']):
                packets = self._finish(now) if self.combo is cast else []
                return packets+[scene(expired_bullets=(struct.pack('<I',flight['id']),))]
            start,dest = flight['pos'],target.position_at(now)
            end = point_at(start,dest,min(1,flight['speed']*(now-flight['previous'])/1000/max(1,math.dist(start,dest))))
            packets = []
            if dest!=flight['end']:
                packets.append((1562,struct.pack('<Ihhhh',flight['id'],*(round(x) for x in (*start,*dest)))))
                flight['end'] = dest
            flight['pos'] = end
            if circle_contact(start,end,target.position_at(flight['previous']),dest) is not None:
                packets.extend(self._finish(now) if self.projectile_blocked(target,now) else self._r_hit(cast,target,now))
                return packets+[scene(expired_bullets=(struct.pack('<I',flight['id']),))]
            if now>=flight['finish']:
                return packets+self._finish(now)+[scene(expired_bullets=(struct.pack('<I',flight['id']),))]
        else:
            begin,finish,previous = flight['begin'],flight['finish'],flight['previous']
            start = point_at(flight['start'],flight['end'],(previous-begin)/(finish-begin))
            end = point_at(flight['start'],flight['end'],min(1,(now-begin)/(finish-begin)))
            contacts = []
            for target in list(self.arena.actors.values()):
                if target.alive and target.camp!=self.camp:
                    hit = actor_contact(start,end,target,previous,now)
                    if hit is not None:
                        contacts.append((hit,target.id))
            wall = self.arena.geometry.wall_contact(start,end)
            contact = min(contacts) if contacts else None
            at_target = contact and (wall is None or contact[0]<wall)
            if at_target and self.projectile_blocked(self.arena.actors[contact[1]],now):
                return [scene(expired_bullets=(struct.pack('<I',flight['id']),))]
            if at_target or wall is not None or now>=finish:
                pos = point_at(start,end,contact[0] if at_target else wall if wall is not None else 1)
                pos = tuple(round(x) for x in pos)
                packets = self._object(375420,pos,100,now)
                for target in list(self.arena.actors.values()):
                    if target.alive and target.camp!=self.camp and math.dist(pos,target.position_at(now))<=96:
                        packets.extend(self.damage(flight['raw'],now,target=target)[0])
                        packets.extend(self._buff(375421,now,target.id))
                return packets+[scene(blown_bullets=(struct.pack('<I',flight['id']),))]
            packets = []
        flight['previous'] = now
        self._queue(min(now+20,flight['finish']),'flight',flight)
        return packets

    def _space_enemy(self, target):
        if not target.alive or target.camp==self.camp or target.is_untargetable():
            return False
        info = target.info
        if any(info.get(key) for key in ('map_object','base','map_turret','building','wall','totem','bomb_cart','mascot')):
            return False
        npc = info.get('npc_template')
        if not npc:
            return True
        return npc not in (20006,20017,353201) and any(info.get(key) for key in
            ('robo','base_robot','pve_npc','world_boss_npc','owner','summoned'))

    def _space_target(self, center, aim, radius, now, cast=None):
        from bangbang.ai.legacy_policy import team_visible
        dx,dy = aim[0]-center[0],aim[1]-center[1]
        choices = []
        for target in self.arena.actors.values():
            if not self._space_enemy(target):
                continue
            pos = target.position_at(now)
            if math.dist(center,pos)>radius or not team_visible(self.arena,self,target,now):
                continue
            if cast and target.id==cast['target'] and target.generation==cast['target_generation']:
                return target
            npc = bool(target.info.get('npc_template'))
            cursor = math.dist(aim,pos)
            x,y = pos[0]-center[0],pos[1]-center[1]
            if not npc and cursor<=72:
                priority = (0,cursor)
            elif dx*x+dy*y>=abs(dx*y-dy*x):  # within 45 degrees of the cursor
                priority = (1+npc,target.hp/target.max_hp)
            else:
                continue
            choices.append((*priority,target.id,target))
        return min(choices)[-1] if choices else None

    def _space_next(self, center, now):
        """Who the next slash hunts, on any side of him. Tanks come before minions."""
        from bangbang.ai.legacy_policy import team_visible
        near = [a for a in self.arena.actors.values() if self._space_enemy(a)
                and math.dist(center,a.position_at(now))<=CHAIN_RANGE and team_visible(self.arena,self,a,now)]
        near = [a for a in near if not a.info.get('npc_template')] or near
        if not near:
            return None
        weakest = min(near,key=lambda a:(a.hp/a.max_hp,a.id))
        others = [a for a in near if a is not weakest]
        if not others or self.arena.rng.random()<WEAKEST_CHANCE:
            return weakest
        pos = weakest.position_at(now)
        return min(others,key=lambda a:(math.dist(pos,a.position_at(now)),a.id))

    def _space_schedule(self, cast, now):
        """Queue the next slash, or the finale after the last one. An older plan no longer counts."""
        packets = self.remove_buff(375313,now) if (self.id,375313) in self.active_buffs else []
        cast['plan'] = plan = cast.get('plan',0)+1
        if cast['left']:
            self._queue(now+SLASH_GAP_MS,'panther_space_hit',cast,plan)
        else:
            self._queue(now+700,'panther_space_final_ready',cast,plan)
            self._queue(now+1300,'panther_space_final',cast,plan)
        return packets

    def _space_final(self, cast, now):
        if not self._valid(cast) or cast.get('final'):
            return []
        cast['final'] = True
        center = self.position_at(now)
        packets = self._finish(now)
        packets.extend(self._object(375323,center,300,now)+self._object(375326,center,100,now))
        packets.append(scene(skills=(self._skill_event(FINALE_SKILL,center,(center[0]+FINALE_RADIUS,center[1])),)))
        for target in list(self.arena.actors.values()):
            if not self._space_enemy(target) or math.dist(center,target.position_at(now))>FINALE_RADIUS:
                continue
            raw = cast['power']*FINALE_POWER+(target.max_hp-target.hp)*D('.15')
            packets.extend(self.damage(raw,now,target=target)[0])
            if self.arena.pk and self.arena.pk['finished']:
                return packets
            if target.alive and not target.cc_immune(now):
                packets.extend(target.interrupt(now))
                pos = target.position_at(now)
                aim = pos if pos!=center else cast['aim']
                if aim==center:
                    aim = (center[0]+1,center[1])
                dx,dy = aim[0]-center[0],aim[1]-center[1]
                length = math.hypot(dx,dy)
                target._set_motion(pos,(pos[0]+FINALE_PUSH*dx/length,pos[1]+FINALE_PUSH*dy/length),720,now,1)
                target.forced_until = target.motion[3]
                packets.append(scene(moves=(target._move_event(target.motion[1],720,1),)))
            packets.extend(self._buff(375309,now,target.id))
        return packets

    def _space_hit(self, cast, now):
        if not self._valid(cast):
            return []
        center,first = self.position_at(now),not cast['slashes']
        target = self._space_target(center,cast['aim'],CHAIN_RANGE,now,cast) if first else None
        target = target or self._space_next(center,now)
        if target is None:
            return self._space_final(cast,now)
        pos = target.position_at(now)
        self.position,self.motion = self.blink_destination(center,pos),None
        cast.update(target=target.id,target_generation=target.generation,resolving=True,
                    slashes=cast['slashes']+1,left=cast['left']-1)
        packets = [scene(moves=(self._move_event(self.position,0,5),))]
        if first:
            packets.extend(self.remove_buff(375302,now))
        if first or cast.pop('longer',False):  # He stays hidden until the finale.
            packets.extend(self._buff(375305,now,duration=SLASH_GAP_MS*cast['left']+700))
            packets.extend(self._buff(375306,now,duration=SLASH_GAP_MS*cast['left']+1300))
        if first:
            packets.extend(self._buff(375304,now,target.id))
        else:
            # Original follow-up slash has a projectile exhibit. It is a visual
            # event only; this scheduled strike owns the damage exactly once.
            packets.extend(self.shoot(375310,center,pos,now,0,school='physical',target=target))
            packets.extend(self._buff(375312,now,target.id))
        for victim in list(self.arena.actors.values()):
            if self._space_enemy(victim) and math.dist(pos,victim.position_at(now))<=72:
                packets.extend(self.damage(cast['power']*SLASH_POWER,now,target=victim)[0])
                packets.extend(self._buff(375309,now,victim.id))
        cast['resolving'] = False
        if self._valid(cast):
            if not target.alive and not self._space_next(self.position,now):
                packets.extend(self._space_final(cast,now))
            else:
                packets.extend(self._space_schedule(cast,now))
        return packets

    def on_target_death(self, target, now):
        cast = self.combo
        if not cast or cast['kind']!='space':
            return []
        if (not target.info.get('npc_template') and target.camp!=self.camp and cast['extra']<KILL_SLASHES
                and getattr(target,'damage_credit',None)==(self.id,self.generation)):
            cast.update(extra=cast['extra']+1,left=cast['left']+1,longer=True)
            if cast['left']==1 and cast['slashes'] and not cast.get('resolving'):
                return self._space_schedule(cast,now)  # The finale was already on its way.
        if (not cast.get('resolving') and target.id==cast['target']
                and not self._space_next(self.position_at(now),now)):
            return self._space_final(cast,now)
        return []

    def _event(self, now, kind, data):
        if kind=='panther_visual_remove':
            # Native presentation prop375326 begins its impact SWF on remove;
            # the actual burst has already run and is never repeated here.
            return self.remove_object(data[0],destroyed=True)
        if kind=='vibranium_wave':
            return self._wave(data[0],now)
        if kind.startswith('panther_'):
            cast = data[0]
            if not self._valid(cast):
                return []
            if kind=='panther_dash':
                return self._dash(cast,now)
            if kind=='panther_burst':
                return self._burst_land(cast,now)
            if kind=='panther_e_second':
                return self._e_second(cast,now)
            if kind=='panther_r_aim':
                return self._buff(375406,now)
            if kind=='panther_bombs':
                return self._bombs(cast,now)
            if kind.startswith('panther_space') and data[1]!=cast['plan']:
                return []
            if kind=='panther_space_hit':
                return self._space_hit(cast,now)
            if kind=='panther_space_final_ready':
                return self._buff(375313,now)
            if kind=='panther_space_final':
                return self._space_final(cast,now)
        return super()._event(now,kind,data)

    def handle(self, message, payload):
        if message==514:
            now = self.clock()
            packets = self.arena.tick(now)
            if not self.arena.input_open(now,self):return packets
            if len(payload)==8 and self.combo and self.combo['kind']=='r' and self.alive:
                scene_id,x,y = struct.unpack('<Ihh',payload)
                if scene_id==self.scene_id and (x,y)!=self.position_at(now):
                    self.combo['aim'] = (x,y)  # Original client projects 2000 units.
            return packets
        return super().handle(message,payload)

    def _cast_input(self, slot, start, dest, target, now, options):
        if not options:
            return self.cast(slot,start,dest,target,now)
        # A short press on E. If the energy drained a moment ago, it must not become the dash.
        return self.cast(1,start,start,0,now) if options==bytes((BURST_HERE_INPUT,)) and self.burst_ready() else []

    def cast(self, slot, start, dest, target_id, now):
        if slot==2 and self.combo and self.combo['kind']=='space':
            return self._space_final(self.combo,now) if now>self.combo['begin'] else []
        if slot not in SLOTS or self.blocked('attack',now) or self.skill_sealed(slot,now):
            return []
        if slot==1 and self.burst_ready():
            return self._burst(start,dest,now) if self._inside(dest) else []
        if self.cooldowns[slot]>now:
            return []
        target = self.arena.actors.get(target_id)
        if slot==2:
            target = self._space_target(start,dest,SPACE_RANGE,now)
            if target is None:
                return []
        elif slot==10:
            from bangbang.ai.legacy_policy import team_visible
            if (not target or not target.alive or target.camp==self.camp or target.is_untargetable()
                    or math.dist(start,target.position_at(now))>408
                    or not team_visible(self.arena,self,target,now)):
                return []
        elif not self._inside(dest) or start==dest:
            return []
        power = self.combat_stat('iAttack',now)
        self.cooldowns[slot] = now+(self.skill_cooldown({1:8000,2:25000,10:6000}.get(slot,self.fire_interval(now)), slot))
        packets = [] if slot==2 else [self._cooldown(slot)]
        if slot==0:
            return packets+self.shoot(375100,start,dest,now,power,school='physical',basic=True,power=power)
        body,handoff = start,[]
        if slot==1:
            body,handoff = prepare_displacement(self,now,interrupt=False)
            if not handoff: body = start
        cast = self.combo = dict(kind={1:'e',2:'space',10:'r'}[slot],generation=self.generation,
                                 start=start,aim=dest,power=power,begin=now)
        self.position,self.motion = body,None
        if slot==1:
            cast.update(phase='e_first',hits=set())
            dest = point_at(start,dest,408/math.dist(start,dest))
            packets.extend(self._buff(375202,now))
            packets.extend(handoff)
            packets.extend(self._motion(cast,body,dest,840,now,3))
        elif slot==10:
            cast['phase'] = 'r_flight'
            packets.extend(self.shoot(375401,start,target.position_at(now),now,0,
                school='physical',target=target,power=power,through_walls=True,context=cast))
        else:
            cast.update(target=target.id,target_generation=target.generation,slashes=0,left=SLASHES,extra=0,plan=0,
                        was_immune=self.info.get('damage_immune',False),
                        was_untargetable=self.info.get('untargetable',False))
            self.position,self.motion = start,None
            self.info['damage_immune'] = self.info['untargetable'] = True
            packets.append(self._cooldown(2))
            packets.extend(self._buff(375302,now)+self._buff(375308,now,target.id))
            packets.extend(self._object(375307,start,700,now))
            self._queue(now+600,'panther_space_hit',cast,0)
        return packets+self.sync_speed(now)
