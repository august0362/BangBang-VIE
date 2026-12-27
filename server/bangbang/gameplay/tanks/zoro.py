"""Zoro (10000077): Kiem Y, 3-tier Space sword waves, Sat Kiem / Tam Kiem, E1+E2, frontal R guard."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.combat_math import D
from bangbang.engine.viewers import human, private
from bangbang.gameplay.tanks._melee_common import aimed, enemies, in_strip, piercing_step, prepare_displacement
from bangbang.network.combat_codecs import props, scene

# Skill and buff IDs
SLOTS = {0: 351100, 1: 351201, 2: 351301, 10: 351401}
E2_SKILL = 351211
TAM_KIEM_SKILL = 351321
SPACE_MAX_SKILL = 351322  # button only: the next slash is a maximum one
REFLECT_SKILL = 351411
PASSIVE_RESET_SKILL = 351121

MARK_BUFFS = (351111, 351112, 351113)
MARK_MAIN = 351112
MARK_MS = 3000
E1_HIT_BUFF = 351202
E1_SPEED_BUFFS = (351205, 351206)
SPACE_SLOW_BUFF = 351303
TAM_KIEM_KNOCKUP = 351312
GUARD_BUFF = 351401
KIEM_Y_BUFF = 351431
SAT_KIEM_BUFF = 351432
TAM_KIEM_BUFF = 351433

# Kiem Y (buff 351431)
KIEM_Y_MAX = 20
KIEM_Y_HOLD_MS = 12000
KIEM_Y_DECAY_MS = 1000
KIEM_Y_SPEED_PER_STACK = D('0.005')
KIEM_Y_HEAL_PER_STACK = D('0.005')
KIEM_Y_MED = 3
KIEM_Y_LARGE = 6

# Space: 3 sizes (Small, Medium, Large)
# (unlock_kiem_y, base_size, base_damage_ratio)
SPACE_TIERS = (
    (0, D('1.0'), D('2.00')),
    (KIEM_Y_MED, D('1.3'), D('2.60')),
    (KIEM_Y_LARGE, D('1.6'), D('3.22')),
)
SPACE_MAX_SIZE = D('2.0')
SPACE_MAX_RATIO = D('4.00')
SPACE_BASE_RANGE = 480
SPACE_RANGE_PER_SIZE = 300
SPACE_SPEED = 800
SPACE_BASE_CONTACT_RADIUS = 36
SPACE_RECHARGE_MS = 7000
SPACE_GAP_MS = 400
SPACE_MISSING_HP_TRUE = D('0.05')

# Sat Kiem (buff 351432) & Tam Kiem (buff 351433, skill 351321)
SAT_KIEM_MAX = 5
SAT_KIEM_MS = 15000
SAT_KIEM_LIFESTEAL_PER_STACK = D('0.02')
SAT_KIEM_TRUE_PER_STACK = D('0.02')
SAT_KIEM_CRIT_PER_STACK = D('0.10')
SAT_KIEM_SPEED_PER_STACK = D('0.05')

TAM_KIEM_RATIO = D('5.0')
TAM_KIEM_RANGE = 650
TAM_KIEM_SPEED = 500
TAM_KIEM_ANGLES = (-20, 0, 20)
TAM_KIEM_KNOCKUP_MS = 800
TAM_KIEM_CONTACT_RADIUS = 36

# E1 (dash) & E2 (second press slash)
E_COOLDOWN_MS = 10000
E1_WINDUP_MS = 50
E1_DASH_RANGE = 456
E1_STRIP_MAX = 432
E1_STRIP_WIDTH = 96
E1_RATIO = D('2.07')
E2_WINDOW_MS = 3000
E2_BASE_RATIO = D('2.0')
E2_BASE_RANGE = 450
E2_SPEED = 600
E2_BASE_CONTACT_RADIUS = 36
E2_KIEM_Y_STEP = D('0.025')

# R (frontal guard)
R_COOLDOWN_MS = 10000
GUARD_MS = 2000
GUARD_ARC = 180
GUARD_REDUCTION = D('0.6')
COUNTER_GAP_MS = 300
REFLECT_RATIO = D('1.5')
REFLECT_TIMEOUT_MS = 2000

# Passive / Basic
BASIC_RANGE = 336
PASSIVE_HEAL_RATIO = D('0.25')
PASSIVE_CDR_MS = 500

_ZERO = D(0)
_CC_EFFECTS = frozenset((30, 35, 36, 39, 62, 66, 88))
_CC_TEMPLATES = frozenset((357402, 381203))


def _off_axis(angle, dx, dy):
    turn = math.atan2(dy, dx) - angle
    return abs(math.atan2(math.sin(turn), math.cos(turn)))


class ZoroActions(TankActions):
    UNIVERSAL_INCOMING_REDUCTION = True

    def __init__(self, *args):
        super().__init__(*args)
        self.ready = None
        self.guard = None
        self.facing = None
        self.marks = {}
        self.reflections = []
        self.space_charges = [True, False, False]
        self.space_next_charge = 0
        self.space_shown = SLOTS[2]
        self.kiem_y = 0
        self.kiem_y_decay_at = 0
        self.kiem_y_seq = 0
        self.sat_kiem = 0
        self.sat_kiem_end = 0
        self.last_tam_kiem_at = 0
        self.borrowed_tam_kiem = False
        self.e2_until = 0

    @property
    def space_count(self):
        return sum(self.space_charges)

    def _reset_combat_state(self):
        self.ready = None
        self.guard = None
        self.reflections = []
        self.e2_until = 0
        self.kiem_y = 0
        self.kiem_y_decay_at = 0
        self.kiem_y_seq += 1
        self.sat_kiem = 0
        self.sat_kiem_end = 0
        self.marks.clear()

    def kiem_y_stacks(self, now):
        return self.kiem_y if self.kiem_y > 0 and self.has_buff(KIEM_Y_BUFF, now) else 0

    def sat_kiem_stacks(self, now):
        return self.sat_kiem if self.sat_kiem > 0 and self.has_buff(SAT_KIEM_BUFF, now) else 0

    def tam_kiem_ready(self, now):
        return bool(self.sat_kiem >= SAT_KIEM_MAX and self.has_buff(SAT_KIEM_BUFF, now))

    def _tam_kiem_active(self, now):
        return bool(getattr(self, 'borrowed_tam_kiem', False) or self.tam_kiem_ready(now))

    def borrowed_form(self, now):
        return {'borrowed_tam_kiem': True} if self.tam_kiem_ready(now) else {}

    @staticmethod
    def space_stats(tier, kiem_y):
        _, base_size, base_ratio = SPACE_TIERS[tier]
        t = D(max(0, min(KIEM_Y_MAX, kiem_y))) / D(KIEM_Y_MAX)
        size = base_size + (SPACE_MAX_SIZE - base_size) * t
        ratio = base_ratio + (SPACE_MAX_RATIO - base_ratio) * t
        reach = D(SPACE_BASE_RANGE) + D(SPACE_RANGE_PER_SIZE) * (size - 1)
        return size, ratio, reach

    def next_space_tier(self):
        for i, available in enumerate(self.space_charges):
            if available:
                return i
        return None

    def _slash_button(self, now):
        """Large slash next, or 20 Kiem Y (every slash is then maximum size)."""
        if self.next_space_tier() == len(SPACE_TIERS) - 1 or self.kiem_y_stacks(now) >= KIEM_Y_MAX:
            return SPACE_MAX_SKILL
        return SLOTS[2]

    def next_space_range(self, now):
        if self._tam_kiem_active(now):
            return TAM_KIEM_RANGE
        tier = self.next_space_tier()
        if tier is None:
            return 0
        return float(self.space_stats(tier, self.kiem_y_stacks(now))[2])

    def _missing_unlocked_tier(self, now):
        k = self.kiem_y_stacks(now)
        for i, (threshold, _, _) in enumerate(SPACE_TIERS):
            if k >= threshold and not self.space_charges[i]:
                return i
        return None

    def _space_recharge_ms(self):
        # Pass slot=None so TankActions.skill_cooldown applies full CDR reduction.
        return self.skill_cooldown(SPACE_RECHARGE_MS)

    def _sync_space_timer(self, now):
        missing = self._missing_unlocked_tier(now)
        changed = False
        if missing is None:
            if self.space_next_charge:
                self.space_next_charge = 0
                changed = True
        elif not self.space_next_charge:
            self.space_next_charge = now + self._space_recharge_ms()
            changed = True
        return changed

    def _recharge_space(self, now):
        changed = False
        while self.space_next_charge and self.space_next_charge <= now:
            missing = self._missing_unlocked_tier(now)
            if missing is None:
                self.space_next_charge = 0
                changed = True
                break
            self.space_charges[missing] = True
            changed = True
            if self._missing_unlocked_tier(now) is not None:
                self.space_next_charge += self._space_recharge_ms()
            else:
                self.space_next_charge = 0
        return changed

    def _is_real_enemy(self, target):
        if target.camp == self.camp:
            return False
        info = target.info
        if info.get('map_object') or info.get('totem') or info.get('bomb_cart') or info.get('mascot'):
            return False
        if info.get('npc_template'):
            return bool(info.get('robo') or info.get('base_robot') or info.get('pve_npc') or info.get('world_boss_npc'))
        return True

    def _cooldown(self, slot, changed=False):
        now = self.clock()
        if slot == 1:
            if now < self.e2_until and self.alive:
                skill, count, end, next_charge = E2_SKILL, -1, 0, self.e2_until
            else:
                skill, count, end, next_charge = SLOTS[1], -1, self.cooldowns[1], 0
        elif slot == 2:
            if self._tam_kiem_active(now):
                skill, count, end, next_charge = TAM_KIEM_SKILL, -1, 0, 0
            else:
                skill, count, end, next_charge = self._slash_button(now), self.space_count, self.cooldowns[2], self.space_next_charge
        else:
            skill, count, end, next_charge = SLOTS[slot], -1, self.cooldowns[slot], 0
        body = props(skill, slot, count, end, next_charge)
        return (1579, body) if changed and self.id == 1 else (1572, body + struct.pack('<I', self.id))

    def _e_button(self):
        return [self._cooldown(1, True), self._cooldown(1)]

    def _space_button(self):
        self.space_shown = self._slash_button(self.clock())
        return [self._cooldown(2, True), self._cooldown(2)]

    def on_spawn(self, now):
        self._reset_combat_state()
        if self._missing_unlocked_tier(now) is None:
            self.space_next_charge = 0
        return self._buff(351101, now) + self._e_button() + self._space_button()

    def on_death(self):
        self._reset_combat_state()
        if self._missing_unlocked_tier(self.clock()) is None:
            self.space_next_charge = 0
        return super().on_death()

    # Engine hooks for Kiem Y / Sat Kiem
    def bonus_healing_received(self, now):
        return KIEM_Y_HEAL_PER_STACK * self.kiem_y_stacks(now)

    def bonus_crit_chance(self, now):
        return SAT_KIEM_CRIT_PER_STACK * self.sat_kiem_stacks(now)

    def bonus_lifesteal(self, target, now, *, basic=False, school='physical', reflected=False, periodic=False):
        if periodic:
            return _ZERO
        return SAT_KIEM_LIFESTEAL_PER_STACK * self.sat_kiem_stacks(now)

    def bonus_true_damage_rate(self, target, now, *, school='physical', basic=False, reflected=False, periodic=False):
        if periodic or getattr(target, 'ordinary_obstacle', False):
            return _ZERO
        return SAT_KIEM_TRUE_PER_STACK * self.sat_kiem_stacks(now)

    # Kiem Y stack management
    def _add_kiem_y(self, delta, now):
        if delta <= 0 or not self.alive:
            return []
        old = self.kiem_y_stacks(now)
        new = min(KIEM_Y_MAX, old + delta)
        self.kiem_y = new
        self.kiem_y_decay_at = now + KIEM_Y_HOLD_MS
        self.kiem_y_seq += 1
        # Schedule decay before the matching unbuff at the same timestamp.
        self._queue(self.kiem_y_decay_at, 'zoro_kiem_y_decay', self.generation, self.kiem_y_seq)
        packets = self._buff(KIEM_Y_BUFF, now, duration=KIEM_Y_HOLD_MS, stacks=new, refresh=(new == old))
        space_changed = False
        for tier, (threshold, _, _) in enumerate(SPACE_TIERS):
            if threshold > 0 and old < threshold <= new and not self.space_charges[tier]:
                self.space_charges[tier] = True
                space_changed = True
        if self._sync_space_timer(now) or space_changed:
            packets.append(self._cooldown(2))
        return packets

    # Sat Kiem stack management
    def _gain_sat_kiem(self, now):
        if not self.alive:
            return []
        old = self.sat_kiem_stacks(now)
        new = min(SAT_KIEM_MAX, old + 1)
        self.sat_kiem = new
        self.sat_kiem_end = now + SAT_KIEM_MS
        packets = self._buff(SAT_KIEM_BUFF, now, duration=SAT_KIEM_MS, stacks=new, refresh=(new == old))
        if new == SAT_KIEM_MAX:
            packets.extend(self._buff(TAM_KIEM_BUFF, now, duration=SAT_KIEM_MS, refresh=(old == SAT_KIEM_MAX)))
            if old < SAT_KIEM_MAX:
                packets.extend(self._space_button())
        return packets

    def remove_buff(self, template, now, *, expired=False):
        packets = super().remove_buff(template, now, expired=expired)
        if template == SAT_KIEM_BUFF:
            was_ready = self.sat_kiem >= SAT_KIEM_MAX
            self.sat_kiem = 0
            self.sat_kiem_end = 0
            if self.has_buff(TAM_KIEM_BUFF, now):
                packets.extend(super().remove_buff(TAM_KIEM_BUFF, now, expired=expired))
            if was_ready:
                packets.extend(self._space_button())
        elif template == GUARD_BUFF:
            self.guard = None
        return packets

    # Oni mark passive
    def _marked(self, target, now):
        mark = self.marks.get(target.id)
        return bool(mark and mark['end'] > now and mark['generation'] == self.generation
                    and mark['target_generation'] == target.generation
                    and target.has_buff(MARK_MAIN, now) and target.buff_sources.get(MARK_MAIN) == self.id)

    def _mark(self, target, now, generation):
        packets = []
        for template in MARK_BUFFS:
            packets.extend(self._buff(template, now, target.id))
        if target.has_buff(MARK_MAIN, now) and target.buff_sources.get(MARK_MAIN) == self.id:
            self.marks[target.id] = dict(generation=generation, target_generation=target.generation,
                                         end=now + MARK_MS, version=target.buff_versions[MARK_MAIN])
        return packets

    def on_target_death(self, target, now):
        mark = self.marks.pop(target.id, None)
        if not (mark and mark['end'] > now and mark['generation'] == self.generation and self.alive
                and mark['target_generation'] == target.generation
                and target.buff_versions.get(MARK_MAIN) == mark['version']
                and target.buff_sources.get(MARK_MAIN) == self.id):
            return []
        self.cooldowns[1] = now
        self.e2_until = 0
        return self._e_button() + [scene(skills=(self._skill_event(PASSIVE_RESET_SKILL, self.position_at(now), self.position_at(now)),))]

    def _basic_hit(self, flight, target, now):
        mark = self.marks.get(target.id)
        marked = self._marked(target, now)
        packets = self.damage(flight['raw'], now, target=target, basic=True)[0]
        if marked and self.alive and self.generation == flight['source_generation'] == mark['generation']:
            packets.extend(self._mark(target, now, mark['generation']))
            packets.extend(self.restore_hp(flight['attacker_ap'] * PASSIVE_HEAL_RATIO, now))
            for slot in (1, 2, 10):
                if self.cooldowns[slot] > now:
                    self.cooldowns[slot] = max(now, self.cooldowns[slot] - PASSIVE_CDR_MS)
                    packets.append(self._cooldown(slot))
            if self.space_next_charge:
                self.space_next_charge = max(now, self.space_next_charge - PASSIVE_CDR_MS)
                self._recharge_space(now)
                packets.append(self._cooldown(2))
        return packets

    def _skill_hit(self, flight, target, now):
        template = flight['template']
        missing = target.max_hp - target.hp
        # Attach mark before damage so a lethal hit still awards E reset.
        packets = self._mark(target, now, flight['source_generation'])
        packets.extend(self.damage(flight['raw'], now, target=target, reflected=flight.get('reflected', False))[0])
        if template == SLOTS[2]:
            packets.extend(self.damage(missing * SPACE_MISSING_HP_TRUE, now, target=target, school='true')[0])
            packets.extend(self._buff(SPACE_SLOW_BUFF, now, target.id))
            ctx = flight.get('context')
            if (ctx is not None and not ctx.get('sat_kiem_granted')
                    and self._is_real_enemy(target) and self.alive and self.generation == flight['source_generation']):
                ctx['sat_kiem_granted'] = True
                packets.extend(self._gain_sat_kiem(now))
        elif template == TAM_KIEM_SKILL:
            packets.extend(self._buff(TAM_KIEM_KNOCKUP, now, target.id, duration=TAM_KIEM_KNOCKUP_MS))
            packets.append(scene(skills=(self._skill_event(TAM_KIEM_SKILL, flight['start'], target.position_at(now), target.id),)))
        elif template == E2_SKILL:
            packets.append(scene(skills=(self._skill_event(E2_SKILL, flight['start'], target.position_at(now), target.id),)))
            packets.extend(self._add_kiem_y(1, now))
        return packets

    def _flight(self, flight, now):
        template = flight['template']
        if template == SLOTS[0]:
            return piercing_step(self, flight, now, self._basic_hit, pierce=False)
        ctx = flight.get('context') or {}
        if template == SLOTS[2]:
            radius = float(SPACE_BASE_CONTACT_RADIUS * ctx.get('size', 1))
        elif template == E2_SKILL:
            radius = float(E2_BASE_CONTACT_RADIUS * ctx.get('scale', 1))
        elif template == TAM_KIEM_SKILL:
            radius = TAM_KIEM_CONTACT_RADIUS
        else:
            radius = 36
        return piercing_step(self, flight, now, self._skill_hit, contact_radius=radius)

    # Frontal R guard helpers
    def _frontal(self, dx, dy):
        angle = self.guard and self.guard['angle']
        if angle is None or (dx == 0 and dy == 0):
            return True
        return _off_axis(angle, dx, dy) <= math.radians(GUARD_ARC / 2) + 1e-9

    def parries(self, flight, now):
        """Only projectiles coming from Zoro's front are blocked by the guard."""
        if not self.guard or not flight:
            return True
        if flight.get('target') and flight.get('pos'):
            x, y = self.position_at(now)
            px, py = flight['pos']
            return self._frontal(px - x, py - y)
        start, end = flight.get('start'), flight.get('end')
        if start and end:
            return self._frontal(start[0] - end[0], start[1] - end[1])
        return True

    def _guards(self, source, now):
        if not self.guard or not self.has_buff(GUARD_BUFF, now) or source is None or source.id == self.id or source.camp == self.camp:
            return False
        (x, y), (sx, sy) = self.position_at(now), source.position_at(now)
        return self._frontal(sx - x, sy - y)

    def modify_incoming_damage(self, source, raw, school, basic, now):
        if getattr(self.arena, '_damage_periodic', False):
            return ()
        return (GUARD_REDUCTION,) if self._guards(source, now) else ()

    def reject_buff(self, row, source, now):
        if not self._guards(source, now):
            return False
        effect = int(row.get('nEffectType', 0) or 0)
        template = int(row.get('nBuffId', 0) or 0)
        is_cc = (effect in _CC_EFFECTS or template in _CC_TEMPLATES
                 or (effect == 201 and str(row.get('nTypeParam', '')) == '11' and D(row.get('fEffectValA', '0') or '0') < 0))
        return is_cc

    def block_hit(self, key, amount, now, *, basic=False, periodic=False, source=None):
        if amount > 0 and not periodic and self._guards(source, now):
            parried = self.guard['parried']
            entry = parried.get(source.id)
            if not entry or entry.get('end', 0) <= now:
                parried[source.id] = {'end': now + COUNTER_GAP_MS}
                self._queue(now, 'zoro_counter', dict(generation=self.generation, target=source.id,
                                                      target_generation=source.generation,
                                                      power=self.combat_stat('iAttack', now)))
        return super().block_hit(key, amount, now, basic=basic, periodic=periodic, source=source)

    def reflect_projectile(self, flight, now):
        if flight.get('reflected'):
            return
        volley = flight.get('attack_key')
        if self.guard:
            volleys = self.guard.setdefault('volleys', set())
            if volley is None or volley not in volleys:
                if volley is not None:
                    volleys.add(volley)
                self._queue(now, 'zoro_kiem_y', self.generation)
        self._queue(now, 'zoro_reflect', dict(generation=self.generation,
                                              power=self.combat_stat('iAttack', now),
                                              end=now + REFLECT_TIMEOUT_MS))

    def _event(self, now, kind, data):
        if kind == 'zoro_reflect':
            request, = data
            if not self.alive or self.generation != request['generation']:
                return []
            self.reflections.append(request)
            if human(self):
                return [private(self, (1590, b''))]
            dest = self.arena.bot_brains.get(self.id, {}).get('aim', self.position_at(now))
            return self._reflect_reply(dest, now)
        if kind == 'zoro_kiem_y':
            return self._add_kiem_y(1, now) if self.alive and self.generation == data[0] else []
        if kind == 'zoro_kiem_y_decay':
            gen, seq = data
            if not self.alive or self.generation != gen or self.kiem_y_seq != seq or self.kiem_y <= 0:
                return []
            self.kiem_y -= 1
            packets = []
            if self.kiem_y > 0:
                self.kiem_y_seq += 1
                self.kiem_y_decay_at = now + KIEM_Y_DECAY_MS
                self._queue(self.kiem_y_decay_at, 'zoro_kiem_y_decay', self.generation, self.kiem_y_seq)
                packets.extend(self._buff(KIEM_Y_BUFF, now, duration=KIEM_Y_DECAY_MS, stacks=self.kiem_y))
            else:
                self.kiem_y_decay_at = 0
                packets.extend(super().remove_buff(KIEM_Y_BUFF, now, expired=True))
            if self._sync_space_timer(now):
                packets.append(self._cooldown(2))
            return packets
        if kind == 'zoro_counter':
            request, = data
            if not self.alive or self.generation != request['generation']:
                return []
            packets = self._add_kiem_y(1, now)
            target = self.arena.actors.get(request['target'])
            start = self.position_at(now)
            if target and target.alive and target.generation == request['target_generation']:
                dest = target.position_at(now)
                if dest == start:
                    angle = self.guard['angle'] if self.guard else (self.facing or 0.0)
                    dest = (start[0] + round(100 * math.cos(angle)), start[1] + round(100 * math.sin(angle)))
                packets.extend(self.shoot(REFLECT_SKILL, start, dest, now, request['power'] * REFLECT_RATIO,
                                          school='physical', reflected=True, through_walls=True))
            return packets
        if kind == 'zoro_blink':
            cast, = data
            if self.ready is not cast or not self.alive:
                return []
            self.ready = None
            self.position, self.motion = self.blink_destination(cast['start'], cast['dest']), None
            packets = [scene(moves=(self._move_event(self.position, 0, 5),),
                             skills=(self._skill_event(SLOTS[1], cast['start'], self.position),))]
            hit_any = False
            strip_len = min(E1_STRIP_MAX, math.dist(cast['start'], self.position))
            for target in enemies(self, area=True):
                if in_strip(target.position_at(now), cast['start'], self.position, strip_len, E1_STRIP_WIDTH):
                    hit_any = True
                    packets.extend(self._buff(E1_HIT_BUFF, now, target.id) + self._mark(target, now, cast['generation']))
                    packets.extend(self.damage(cast['power'] * E1_RATIO, now, target=target)[0])
            if hit_any:
                packets.extend(self._add_kiem_y(1, now))
            for template in E1_SPEED_BUFFS:
                packets.extend(self._buff(template, now))
            self.e2_until = now + E2_WINDOW_MS
            packets.extend(self._e_button())
            return packets + self.sync_speed(now)
        return super()._event(now, kind, data)

    def _reflect_reply(self, dest, now):
        if not self.reflections:
            return []
        request = self.reflections.pop(0)
        start = self.position_at(now)
        if not self.alive or self.generation != request['generation'] or request['end'] < now or start == dest:
            return []
        return self.shoot(REFLECT_SKILL, start, dest, now, request['power'] * REFLECT_RATIO,
                          school='physical', reflected=True, through_walls=True)

    def handle(self, message, payload):
        if message == 510:
            packets = self.arena.tick(self.clock())
            if not self.arena.input_open(self.clock(), self):
                return packets
            if len(payload) >= 12 and struct.unpack_from('<I', payload)[0] == self.scene_id:
                _, _, _, x, y = struct.unpack_from('<Ihhhh', payload)
                packets.extend(self._reflect_reply((x, y), self.clock()))
            return packets
        return super().handle(message, payload)

    def _speed(self, now):
        return 0 if self.ready else super()._speed(now)

    def blocked(self, action, now):
        return bool(self.ready) or super().blocked(action, now)

    def interrupt(self, now):
        packets = []
        if self.ready:
            self.ready = None
            packets.append((1583, struct.pack('<II', self.id, SLOTS[1])))
        self.guard = None
        packets.extend(self.remove_buff(GUARD_BUFF, now))
        return packets + self.sync_speed(now)

    def update(self, now):
        packets = []
        if self._recharge_space(now):
            packets.append(self._cooldown(2))
        if self.e2_until and now >= self.e2_until:
            self.e2_until = 0
            packets.extend(self._e_button())
        if self.guard and not self.has_buff(GUARD_BUFF, now):
            self.guard = None
        if (self.ready and self.skill_sealed(1, now)) or (self.has_buff(GUARD_BUFF, now) and self.skill_sealed(10, now)):
            packets.extend(self.interrupt(now))
        self.marks = {key: value for key, value in self.marks.items() if value['end'] > now}
        packets.extend(super().update(now))
        if self.alive and self._slash_button(now) != self.space_shown:
            packets.extend(self._space_button())
        return packets

    def cast(self, slot, start, dest, target_id, now):
        if slot not in SLOTS or self.blocked('attack', now) or self.skill_sealed(slot, now):
            return []
        if slot == 1 and now < self.e2_until:
            if start == dest or not self._inside(dest):
                return []
            return self._cast_e2(start, dest, self.combat_stat('iAttack', now), now)
        if self.cooldowns[slot] > now:
            return []
        if slot != 10 and (start == dest or not self._inside(dest)):
            return []
        power = self.combat_stat('iAttack', now)
        if start != dest:
            self.facing = math.atan2(dest[1] - start[1], dest[0] - start[0])
        if slot == 2:
            return self._cast_space(start, dest, power, now)
        if slot == 0:
            self.cooldowns[0] = now + self.skill_cooldown(self.fire_interval(now), 0)
            aim = aimed(start, dest, BASIC_RANGE, fixed=True)
            return [self._cooldown(0)] + self.shoot(SLOTS[0], start, aim, now, power, school='physical', basic=True)
        if slot == 10:
            self.cooldowns[10] = now + self.skill_cooldown(R_COOLDOWN_MS, 10)
            angle = self.facing if self.facing is not None else 0.0
            self.guard = dict(angle=angle, parried={}, volleys=set())
            return ([self._cooldown(10)]
                    + self._buff(GUARD_BUFF, now, duration=GUARD_MS))
        # E1: dash 456
        self.cooldowns[1] = now + self.skill_cooldown(E_COOLDOWN_MS, 1)
        body, stopped = prepare_displacement(self, now, interrupt=False)
        self.position, self.motion = body if stopped else start, None
        self.ready = dict(slot=1, start=start, dest=aimed(start, dest, E1_DASH_RANGE, fixed=True),
                          power=power, generation=self.generation)
        self._queue(now + E1_WINDUP_MS, 'zoro_blink', self.ready)
        return ([self._cooldown(1), scene(skills=(self._skill_event(SLOTS[1], start, self.ready['dest'], ready=1),))]
                + self.sync_speed(now) + stopped)

    def _cast_e2(self, start, dest, power, now):
        self.e2_until = 0
        self.facing = math.atan2(dest[1] - start[1], dest[0] - start[0])
        scale = D(1) + E2_KIEM_Y_STEP * self.kiem_y_stacks(now)
        end = aimed(start, dest, round(D(E2_BASE_RANGE) * scale), fixed=True)
        packets = self._e_button()
        packets.append(scene(skills=(self._skill_event(E2_SKILL, start, end),)))
        packets.extend(self.shoot(E2_SKILL, start, dest, now, power * E2_BASE_RATIO * scale,
                                  school='physical', through_walls=True, range_multiplier=scale,
                                  context=dict(scale=scale)))
        return packets

    def _cast_space(self, start, dest, power, now):
        if self._tam_kiem_active(now):
            packets = []
            if not getattr(self, 'borrowed_tam_kiem', False):
                self.last_tam_kiem_at = now
                self.sat_kiem = 0
                self.sat_kiem_end = 0
                packets.extend(super().remove_buff(SAT_KIEM_BUFF, now))
                packets.extend(super().remove_buff(TAM_KIEM_BUFF, now))
                self.cooldowns[2] = now + SPACE_GAP_MS
                packets.extend(self._space_button())
            angle = math.atan2(dest[1] - start[1], dest[0] - start[0])
            swing_dest = (start[0] + round(TAM_KIEM_RANGE * math.cos(angle)),
                          start[1] + round(TAM_KIEM_RANGE * math.sin(angle)))
            packets.append(scene(skills=(self._skill_event(TAM_KIEM_SKILL, start, swing_dest),)))
            hits = set()
            for offset in TAM_KIEM_ANGLES:
                direction = angle + math.radians(offset)
                aim = (start[0] + round(TAM_KIEM_RANGE * math.cos(direction)),
                       start[1] + round(TAM_KIEM_RANGE * math.sin(direction)))
                packets.extend(self.shoot(TAM_KIEM_SKILL, start, aim, now, power * TAM_KIEM_RATIO,
                                          school='physical', through_walls=True, shared_hits=hits))
            return packets
        tier = self.next_space_tier()
        if tier is None:
            return []
        self.space_charges[tier] = False
        size, ratio, reach = self.space_stats(tier, self.kiem_y_stacks(now))
        self.cooldowns[2] = now + SPACE_GAP_MS
        self._sync_space_timer(now)
        packets = self._space_button()
        packets.extend(self.shoot(SLOTS[2], start, dest, now, power * ratio,
                                  school='physical', through_walls=True,
                                  range_multiplier=reach / D(SPACE_BASE_RANGE),
                                  context=dict(size=size, sat_kiem_granted=False)))
        return packets
