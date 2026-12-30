"""Zoro (10000077): Kiem Y, 3-tier Space sword waves, Sat Kiem / Dai Tram Thien, E dash, frontal R guard."""
import math
import struct

from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.collision import TANK_CONTACT_RADIUS, actor_contact, circle_contact, point_at
from bangbang.engine.combat_math import D
from bangbang.engine.viewers import human, private
from bangbang.gameplay.tanks._melee_common import aimed, enemies, in_strip, piercing_step, prepare_displacement
from bangbang.network.combat_codecs import props, scene
from bangbang.persistence.template_repo import ZORO_SPACE_RECHARGE_MS as SPACE_RECHARGE_MS

# Skill and buff IDs
SLOTS = {0: 351100, 1: 351201, 2: 351301, 10: 351401}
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
WAVE_CENTER = D('1.20')
WAVE_EDGE = D('0.50')
SPACE_BASE_HALF_WIDTH = 64  # bright crest spans ~128 px at size 1 on all three skins
SPACE_MISSING_HP_TRUE = D('0.05')

# Sat Kiem (buff 351432) & Dai Tram Thien (buff 351433, skill 351321)
SAT_KIEM_MAX = 5
SAT_KIEM_MS = 15000
SAT_KIEM_LIFESTEAL_PER_STACK = D('0.02')
SAT_KIEM_MAX_HP_PER_STACK = D('0.03')
SAT_KIEM_CRIT_PER_STACK = D('0.10')
SAT_KIEM_SPEED_PER_STACK = D('0.05')

DAI_TRAM_RATIO = 2 * SPACE_MAX_RATIO
TAM_KIEM_RANGE = 960
TAM_KIEM_SPEED = SPACE_SPEED
TAM_KIEM_KNOCKUP_MS = 1000
DAI_TRAM_ANGLE = 60
HALF_ARC = math.radians(DAI_TRAM_ANGLE / 2)
HALF_ARC_TAN = math.tan(HALF_ARC)
ARC_TIP_X, ARC_TIP_Y = math.cos(HALF_ARC), math.sin(HALF_ARC)
CONTACT_EPSILON = 1e-7  # keep tangencies inclusive despite floating-point rotation/interpolation

# E (dash)
E_COOLDOWN_MS = 10000
E1_WINDUP_MS = 50
E1_DASH_RANGE = 456
E1_STRIP_MAX = 432
E1_STRIP_WIDTH = 96
E1_RATIO = D('2.07')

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


def _wave_radius(flight):
    if flight['template'] == SLOTS[2]:
        return float(SPACE_BASE_HALF_WIDTH * (flight.get('context') or {}).get('size', 1))
    return TANK_CONTACT_RADIUS


def _wave_multiplier(flight, position):
    """Relative distance from the centreline across a straight wave or a growing arc."""
    x, y = flight['start']
    dx, dy = flight['end'][0] - x, flight['end'][1] - y
    px, py = position[0] - x, position[1] - y
    length = math.hypot(dx, dy)
    if not length or not (px or py):
        return WAVE_CENTER
    cross = abs(dx * py - dy * px)
    if flight['template'] == TAM_KIEM_SKILL:
        fraction = math.atan2(cross, dx * px + dy * py) / HALF_ARC
    else:
        fraction = cross / (length * _wave_radius(flight))
    return WAVE_CENTER - (WAVE_CENTER - WAVE_EDGE) * D(str(min(1.0, fraction)))


def _space_contact(flight, start, end, target, previous, now, half_width):
    """Sweep the wider Space wave without extending its original forward reach."""
    depth = half_width * TANK_CONTACT_RADIUS / SPACE_BASE_HALF_WIDTH
    if getattr(target, 'map_rect', None) is not None:
        # Static structures already have a full footprint instead of a tank centre.
        return actor_contact(start, end, target, previous, now, depth)
    dx = flight['end'][0] - flight['start'][0]
    dy = flight['end'][1] - flight['start'][1]
    length = math.hypot(dx, dy)
    if not length:
        return None
    ux, uy = dx / length, dy / length

    def relative(point, wave):
        x, y = point[0] - wave[0], point[1] - wave[1]
        # Normalize the ellipse to a circle for the continuous collision test.
        return x * ux + y * uy, (y * ux - x * uy) * depth / half_width

    a = relative(target.position_at(previous), start)
    b = relative(target.position_at(now), end)
    return circle_contact(a, b, (0, 0), (0, 0), depth + CONTACT_EPSILON)


def _arc_contact(flight, start, end, target, previous, now, radius):
    """First crossing of a moving target and the expanding 60 degree front."""
    origin = flight['start']
    dx, dy = flight['end'][0] - origin[0], flight['end'][1] - origin[1]
    length = math.hypot(dx, dy)
    if not length:
        return None
    ux, uy = dx / length, dy / length
    r0, r1 = math.dist(origin, start), math.dist(origin, end)

    def local(point):
        x, y = point[0] - origin[0], point[1] - origin[1]
        return x * ux + y * uy, y * ux - x * uy

    # Static map targets can overlap a tip even when their centre is outside.
    rect = getattr(target, 'map_rect', None)
    if rect is not None:
        left, top, right, bottom = rect
        points = [local(p) for p in ((left, top), (right, top), (right, bottom), (left, bottom))]
        for side in (-1, 1):
            clipped = []
            for a, b in zip(points, points[1:] + points[:1]):
                da = HALF_ARC_TAN * a[0] + side * a[1]
                db = HALF_ARC_TAN * b[0] + side * b[1]
                if da >= 0:
                    clipped.append(a)
                if (da >= 0) != (db >= 0):
                    t = da / (da - db)
                    clipped.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            points = clipped
        if not points or max(math.hypot(*p) for p in points) < r0:
            return None
        nearest = min(math.hypot(*p) for p in points)
        for a, b in zip(points, points[1:] + points[:1]):
            vx, vy = b[0] - a[0], b[1] - a[1]
            if vx or vy:
                t = max(0, min(1, -(a[0] * vx + a[1] * vy) / (vx * vx + vy * vy)))
                nearest = min(nearest, math.hypot(a[0] + t * vx, a[1] + t * vy))
        return max(0, (nearest - r0) / max(1e-9, r1 - r0)) if nearest <= r1 else None

    x, y = local(target.position_at(previous))
    ex, ey = local(target.position_at(now))
    if max(x, ex) < 0:
        return None
    hit = _arc_face_contact(x, y, ex, ey, r0, r1, radius)

    # Outside the sector the nearest part of the arc is a moving tip. A tank
    # can graze it before its centre enters the sector, even during a dash.
    for side in (-1, 1):
        if side * y <= HALF_ARC_TAN * x and side * ey <= HALF_ARC_TAN * ex:
            continue
        tip_start = (r0 * ARC_TIP_X, side * r0 * ARC_TIP_Y)
        tip_end = (r1 * ARC_TIP_X, side * r1 * ARC_TIP_Y)
        tip = circle_contact(tip_start, tip_end, (x, y), (ex, ey), radius + CONTACT_EPSILON)
        if tip is not None and (hit is None or tip < hit):
            hit = tip
    return hit


def _arc_face_contact(x, y, ex, ey, r0, r1, radius):
    # Constrain the relative motion to the two sides of the aiming sector.
    vx, vy, dr = ex - x, ey - y, r1 - r0
    lo, hi = 0.0, 1.0
    for side in (-1, 1):
        a, b = HALF_ARC_TAN * x + side * y, HALF_ARC_TAN * ex + side * ey
        if max(a, b) < -1e-8:
            return None
        if a < -1e-8:
            lo = max(lo, a / (a - b))
        elif b < -1e-8:
            hi = min(hi, a / (a - b))
    if lo > hi:
        return None
    if vx == vy == 0:
        distance = math.hypot(x, y)
        if distance + radius < r0 or distance - radius > r1:
            return None
        return max(0, (distance - radius - r0) / max(dr, 1e-9))

    # A dash can cross both faces between ticks. Solve |p+t*v| = r(t) +/- radius.
    times = [lo, hi]
    a = vx * vx + vy * vy - dr * dr
    for r in (r0 - radius, r0 + radius):
        b = x * vx + y * vy - r * dr
        c = x * x + y * y - r * r
        disc = b * b - a * c
        if abs(a) < 1e-9:
            if b:
                times.append(-c / (2 * b))
        elif disc >= 0:
            root = math.sqrt(disc)
            times.extend(((-b - root) / a, (-b + root) / a))
    for t in sorted(times):
        if lo <= t <= hi and abs(math.hypot(x + vx * t, y + vy * t) - r0 - dr * t) <= radius + CONTACT_EPSILON:
            return t
    return None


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

    @property
    def space_count(self):
        return sum(self.space_charges)

    def _reset_combat_state(self):
        self.ready = None
        self.guard = None
        self.reflections = []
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
        if slot == 2:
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

    def bonus_true_damage(self, target, now, *, school='physical', basic=False, reflected=False, periodic=False):
        if periodic or getattr(target, 'ordinary_obstacle', False):
            return _ZERO
        return target.max_hp * SAT_KIEM_MAX_HP_PER_STACK * self.sat_kiem_stacks(now)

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

    def _skill_hit(self, flight, target, now, hit_fraction=1.0):
        template = flight['template']
        raw = flight['raw']
        if template in (SLOTS[2], TAM_KIEM_SKILL, REFLECT_SKILL):
            # Use the same swept motion as collision detection, even during a dash.
            position = point_at(target.position_at(flight['previous']), target.position_at(now), hit_fraction)
            raw *= _wave_multiplier(flight, position)
        missing = target.max_hp - target.hp
        # Attach mark before damage so a lethal hit still awards E reset.
        packets = self._mark(target, now, flight['source_generation'])
        packets.extend(self.damage(raw, now, target=target, reflected=flight.get('reflected', False))[0])
        if template == SLOTS[2]:
            # The physical hit already triggered Sat Kiem for this target. Keep lifesteal on both parts.
            packets.extend(self.damage(missing * SPACE_MISSING_HP_TRUE, now, target=target, school='true',
                                       trigger_bonus_true=False)[0])
            packets.extend(self._buff(SPACE_SLOW_BUFF, now, target.id))
            ctx = flight.get('context')
            if (ctx is not None and not ctx.get('sat_kiem_granted')
                    and self._is_real_enemy(target) and self.alive and self.generation == flight['source_generation']):
                ctx['sat_kiem_granted'] = True
                packets.extend(self._gain_sat_kiem(now))
        elif template == TAM_KIEM_SKILL:
            packets.extend(self._buff(TAM_KIEM_KNOCKUP, now, target.id, duration=TAM_KIEM_KNOCKUP_MS))
            packets.append(scene(skills=(self._skill_event(TAM_KIEM_SKILL, flight['start'], target.position_at(now), target.id),)))
        return packets

    def _flight(self, flight, now):
        template = flight['template']
        if template == SLOTS[0]:
            return piercing_step(self, flight, now, self._basic_hit, pierce=False)
        contact = None
        if template == SLOTS[2]:
            contact = _space_contact
        elif template == TAM_KIEM_SKILL:
            contact = _arc_contact
        return piercing_step(self, flight, now, self._skill_hit, contact_radius=_wave_radius(flight),
                             contact=contact, with_hit_fraction=True)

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
        if kind == 'unbuff' and data[0][1] == TAM_KIEM_KNOCKUP:
            # Follow the actual landing time, including control resistance. A dispelled
            # or replaced knockup no longer owns this expiry event.
            key, ident = data
            active = self.active_buffs.get(key)
            packets = super()._event(now, kind, data)
            if active and active[0] == ident and active[1] <= now:
                packets.extend(self._buff(SPACE_SLOW_BUFF, now, key[0]))
            return packets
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
            enemies_hit = 0
            strip_len = min(E1_STRIP_MAX, math.dist(cast['start'], self.position))
            for target in enemies(self, area=True):
                if in_strip(target.position_at(now), cast['start'], self.position, strip_len, E1_STRIP_WIDTH):
                    if self._is_real_enemy(target):
                        enemies_hit += 1
                    packets.extend(self._buff(E1_HIT_BUFF, now, target.id) + self._mark(target, now, cast['generation']))
                    packets.extend(self.damage(cast['power'] * E1_RATIO, now, target=target)[0])
            packets.extend(self._add_kiem_y(max(1, enemies_hit), now))
            for template in E1_SPEED_BUFFS:
                packets.extend(self._buff(template, now))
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
        # E: dash 456
        self.cooldowns[1] = now + self.skill_cooldown(E_COOLDOWN_MS, 1)
        body, stopped = prepare_displacement(self, now, interrupt=False)
        self.position, self.motion = body if stopped else start, None
        self.ready = dict(slot=1, start=start, dest=aimed(start, dest, E1_DASH_RANGE, fixed=True),
                          power=power, generation=self.generation)
        self._queue(now + E1_WINDUP_MS, 'zoro_blink', self.ready)
        return ([self._cooldown(1), scene(skills=(self._skill_event(SLOTS[1], start, self.ready['dest'], ready=1),))]
                + self.sync_speed(now) + stopped)

    def _cast_space(self, start, dest, power, now):
        if self._tam_kiem_active(now):
            packets = []
            if not getattr(self, 'borrowed_tam_kiem', False):
                self.last_tam_kiem_at = now
                self.sat_kiem = 0
                self.sat_kiem_end = 0
                packets.extend(super().remove_buff(SAT_KIEM_BUFF, now))
                packets.extend(super().remove_buff(TAM_KIEM_BUFF, now))
                packets.extend(self._space_button())
            angle = math.atan2(dest[1] - start[1], dest[0] - start[0])
            swing_dest = (start[0] + round(TAM_KIEM_RANGE * math.cos(angle)),
                          start[1] + round(TAM_KIEM_RANGE * math.sin(angle)))
            packets.append(scene(skills=(self._skill_event(TAM_KIEM_SKILL, start, swing_dest),)))
            packets.extend(self.shoot(TAM_KIEM_SKILL, start, swing_dest, now, power * DAI_TRAM_RATIO,
                                      school='physical', through_walls=True))
            return packets
        tier = self.next_space_tier()
        if tier is None:
            return []
        self.space_charges[tier] = False
        size, ratio, reach = self.space_stats(tier, self.kiem_y_stacks(now))
        # Only the charge pool limits consecutive inputs. Keep the first recharge deadline.
        self._sync_space_timer(now)
        packets = self._space_button()
        packets.extend(self.shoot(SLOTS[2], start, dest, now, power * ratio,
                                  school='physical', through_walls=True,
                                  range_multiplier=reach / D(SPACE_BASE_RANGE),
                                  context=dict(size=size, sat_kiem_granted=False)))
        return packets
