"""Map 174: three lanes with minions, towers and a jungle that gives red and blue buffs.

Walls, lanes and camps come from the original map file (jungle_map.json). The
original server rules for the monsters are not available, so HP, damage and EXP
below are this project's own numbers.
"""
from functools import lru_cache
import json
import math
from pathlib import Path
import struct

from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.robo import RoboActions
from bangbang.network.combat_codecs import scene

MAP_ID = 174
RED, BLUE, BURN, SLOW, BOSS_BUFF = 4011, 4021, 4016, 4017, 4099
BUFF_MS, BOSS_BUFF_MS = 50000, 90000
LANES = ('top', 'mid', 'bot')
WAVE_START, WAVE_EVERY, SUPER_FROM = 10000, 35000, 150000
# hp, attack, range, interval, speed, shot template, EXP shared / last hit
KINDS = {
    'melee':    dict(name='Lính Cận Chiến', hp=900, attack=90, range=110, interval=1300, speed=105, shot=1000020, exp=(30, 12)),
    'ranged':   dict(name='Lính Bắn Xa', hp=620, attack=120, range=330, interval=1600, speed=105, shot=1000020, exp=(30, 12)),
    'super':    dict(name='Xe Công Thành', hp=2400, attack=260, range=300, interval=2200, speed=95, shot=1000165, exp=(60, 30)),
    'saw':      dict(name='Quái Răng Cưa', hp=2200, attack=130, range=110, interval=1300, speed=130, shot=1000020, exp=(50, 30), heal=D('.06')),
    'spitter':  dict(name='Quái Phun Đạn', hp=1700, attack=150, range=340, interval=1600, speed=120, shot=1000020, exp=(50, 30), heal=D('.06')),
    'red':      dict(name='Quái Lửa', hp=4600, attack=230, range=190, interval=1500, speed=120, shot=1000165, exp=(80, 50), gives=RED, heal=D('.10')),
    'blue':     dict(name='Quái Nước', hp=4600, attack=200, range=340, interval=1700, speed=115, shot=1000165, exp=(80, 50), gives=BLUE, heal=D('.10')),
    'dragonet': dict(name='Rồng Nhỏ', hp=12000, attack=320, range=210, interval=1500, speed=125, shot=1000165,
                     exp=(0, 0), team_exp=150, first_at=120000, pos=(3372, 3564), boss=True,
                     spawn_msg='Rồng Nhỏ đã xuất hiện ở hang phía dưới!',
                     kill_msg='Phe {camp} đã hạ gục Rồng Nhỏ! Cả đội nhận 150 EXP.'),
    'boss':     dict(name='Boss Mặt Quỷ', hp=30000, attack=450, range=440, interval=1600, speed=0, shot=1000165,
                     exp=(0, 0), team_exp=300, team_buff=BOSS_BUFF, first_at=300000, pos=(1716, 1524), boss=True,
                     aoe_every=3, aoe_radius=220, aoe_mult=D('1.3'),
                     spawn_msg='Boss Mặt Quỷ đã xuất hiện ở hang phía trên!',
                     kill_msg='Phe {camp} đã hạ gục Boss Mặt Quỷ! Cả đội nhận 300 EXP và +15% sát thương trong 90 giây.'),
}
TEMPLATES = {'melee': (5000000, 5000100), 'ranged': (5000001, 5000101), 'super': (5000012, 5000112)}
JUNGLE = {200: 'saw', 226: 'spitter', 202: 'red', 201: 'blue'}
JUNGLE_TEMPLATES = {'saw': 5000200, 'spitter': 5000226, 'red': 5000202, 'blue': 5000201}
BOSS_ORDER = ('dragonet', 'boss')
BOSS_TEMPLATES = {'dragonet': 5000214, 'boss': 5000213}
RESPAWN = {'saw': 60000, 'spitter': 60000, 'red': 120000, 'blue': 120000, 'dragonet': 180000, 'boss': 300000}
TOWER_ATTACK = {2: 650, 3: 500, 4: 450}
# Type 6 carries a walk destination. Type 0 only describes ONE cell on the client.
WALK_TO = 6
# Same order as the client's eight walking directions.
STEPS = ((-24, -24), (0, -24), (24, -24), (24, 0), (24, 24), (0, 24), (-24, 24), (-24, 0))


@lru_cache(maxsize=1)
def source():
    return json.loads((Path(__file__).parents[2] / 'maps' / 'jungle_map.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def geometry():
    from bangbang.persistence.template_repo import table_row
    raw = source()
    solid = [[l, t, r, b] for l, t, r, b, kind in raw['walls'] if kind == -1]
    low = [[l, t, r, b] for l, t, r, b, kind in raw['walls'] if kind != -1]
    unlocks = {int(k): [v] for k, v in raw['unlocks'].items()}
    npcs, bodies = [], []
    for instance, template, x, y, camp in raw['npcs']:
        row = table_row('NpcTemplate_table.xml', nTemplateId=template)
        npc = dict(instance=instance, template=template, x=x, y=y, camp=camp, hp=int(row['iHp']))
        if template in (1000001, 1000101):
            npc.update(hp=20000, base=True, armor=300, skill_damage_multiplier=0.1)
        elif int(row['iType']) == 4:
            npc.update(armor=50, attack=TOWER_ATTACK[template % 100], skill_damage_multiplier=0.1)
        if instance in unlocks:
            npc['unlocks'] = unlocks[instance]
        npcs.append(npc)
        w, h = int(row['iWidth']) / 2, int(row['iHeight']) / 2
        bodies.append([x - w, y - h, x + w, y + h])
    spawns = {camp: [list(p) for p in points] for camp, points in raw['spawns'].items()}
    return dict(width=raw['width'], height=raw['height'],
                bounds=[36, 36, raw['width'] - 36, raw['height'] - 36],
                walls=solid + bodies, movement_walls=solid + low + bodies,
                spawns=spawns, respawns=spawns, npcs=npcs, robos=[], base_waves=[],
                air_drops=[[2544, 2544]])


# --- lanes -----------------------------------------------------------------

@lru_cache(maxsize=None)
def lane(name, camp):
    """Waypoints from this camp's base to the other, with the distance walked at each."""
    points = [tuple(p) for p in source()['lanes'][name]]
    if camp == 2:
        points.reverse()
    walked = [0]
    for a, b in zip(points, points[1:]):
        walked.append(walked[-1] + math.dist(a, b))
    return tuple(points), tuple(walked)


def lane_point(name, camp, distance):
    points, walked = lane(name, camp)
    distance = max(0, min(walked[-1], distance))
    for i in range(1, len(points)):
        if distance <= walked[i]:
            f = (distance - walked[i - 1]) / (walked[i] - walked[i - 1])
            a, b = points[i - 1], points[i]
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
    return points[-1]


def lane_position(name, camp, pos):
    """(distance along the lane, distance away from it) of the closest lane point."""
    points, walked = lane(name, camp)
    best = (0, math.inf)
    for i in range(1, len(points)):
        a, b = points[i - 1], points[i]
        dx, dy = b[0] - a[0], b[1] - a[1]
        f = max(0, min(1, ((pos[0] - a[0]) * dx + (pos[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        off = math.dist(pos, (a[0] + dx * f, a[1] + dy * f))
        if off < best[1]:
            best = walked[i - 1] + (walked[i] - walked[i - 1]) * f, off
    return best


# --- monsters --------------------------------------------------------------

class Creep(RoboActions):
    def __init__(self, arena, ident, info, camp, spawn):
        info = dict(info)
        info.setdefault('point', 0)
        super().__init__(arena, ident, info, camp, spawn)
        self.info.pop('robo', None)
        self.setup()

    def setup(self):
        kind = KINDS[self.info['creep']]
        # Later waves are stronger, so minions stay useful against levelled tanks.
        scale = D(str(self.info.get('scale', 1)))
        hp, attack = D(kind['hp']) * scale, D(kind['attack']) * scale
        self.info.update(base_robot=True, name=kind['name'], hp=int(hp), max_hp=int(hp))
        self.stats.update(iHp=str(hp), iAttack=str(attack), iEgAtk=str(attack), iArmor='0', iEgArmor='0',
                          iSpeed=str(kind['speed']), nFireRange=str(kind['range']), iFireInterv=str(kind['interval']))
        self.hp = self.max_hp = hp
        self.last_speed = kind['speed']
        self.attack = attack
        self.target_id = None
        self.angry_at = None
        self.returning = False
        self.waypoint = 1
        self.think_at = self.shoot_at = self.dead_at = 0
        self.shot_count = 0
        self.boss_regen_at = 0

    def _respawn(self, now, generation):
        return []

    def revive(self, now, info, spawn):
        """Reuse a dead monster: its id stays valid for everything that refers to it."""
        self.generation += 1
        self.info.update(info)
        self.spawn = self.position = tuple(spawn)
        self.motion, self.forced_until = None, 0
        self.shields = ()
        self.setup()
        return [self.snapshot(now)]

    def on_death(self):
        self.dead_at = self.clock()

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        if self.camp == 0 and source.camp in (1, 2) and not self.returning and self.angry_at is None:
            self.angry_at = source.id
            self.think_at = 0
        return super().on_damage(source, hit, now, school, reflected, attacker_ap)

    def _event(self, now, kind, data):
        if kind == 'boss_aoe':
            ident, center, radius, mult, mine = data
            gone = [scene(blown_bullets=(struct.pack('<I', ident),))]
            if self.generation != mine:
                return gone
            packets = []
            raw = self.attack * mult
            for target in list(self.arena.actors.values()):
                if (target.camp not in (1, 2) or not target.alive or target.info.get('map_object')
                        or target.is_untargetable() or target.in_stasis()):
                    continue
                if math.dist(target.position_at(now), center) <= radius:
                    packets += self.damage(raw, now, target=target, school='physical', basic=False,
                                           source_generation=mine, attacker_ap=self.attack)[0]
            return packets + gone
        if kind != 'creep_hit':
            return super()._event(now, kind, data)
        ident, target_id, generation, aimed, mine = data
        gone = [scene(blown_bullets=(struct.pack('<I', ident),))]
        target = self.arena.actors.get(target_id)
        if (self.generation != mine or not target or not target.alive or target.generation != generation
                or target.is_untargetable()):
            return gone
        pos = target.position_at(now)
        # A tank that keeps moving can dodge; buildings and minions cannot.
        if not target.info.get('npc_template') and math.dist(pos, aimed) > 75:
            return gone
        if self.projectile_blocked(target, now):
            return gone
        return self.damage(self.attack, now, target=target, school='physical', basic=True,
                           source_generation=mine, attacker_ap=self.attack)[0] + gone

    def fire(self, target, now):
        kind = KINDS[self.info['creep']]
        start = tuple(round(v) for v in self.position_at(now))
        dest = tuple(round(v) for v in target.position_at(now))
        self.shoot_at = now + kind['interval']
        if start == dest:
            dest = (dest[0] + 1, dest[1])
        speed = 420 if kind['range'] > 150 else 600
        ident = self._new_id(2)
        self.shot_count += 1
        delay = max(60, round(math.dist(start, dest) * 1000 / speed))
        if kind.get('aoe_every') and self.shot_count % kind['aoe_every'] == 0:
            self._queue(now + delay, 'boss_aoe', ident, dest, kind['aoe_radius'], kind['aoe_mult'], self.generation)
        else:
            self._queue(now + delay, 'creep_hit', ident, target.id, target.generation, dest, self.generation)
        return [scene(fires=(struct.pack('<IIhhhhhI', ident, self.id, *start, *dest, speed, kind['shot']),))]

    def halt(self, now):
        if self.motion is None or self.motion_kind != 0:
            return []
        self.position = self.position_at(now)
        self.motion = None
        return [(1554, struct.pack('<IIhh', self.scene_id, self.id, *(round(v) for v in self.position)))]

    def step(self, goal, now, *, pursuit=None):
        """One straight run of up to five cells in the best legal direction."""
        if self.blocked('move', now):
            return []
        speed = self._speed(now)
        if speed <= 0:
            return []
        pos = tuple(round(v) for v in self.position_at(now))
        here = math.dist(pos, goal)
        if here < 20:
            return self.halt(now)
        # Face the closest sprite direction, but follow the actual line to the
        # waypoint. Only try eight-way detours when a wall blocks that line.
        dx, dy = goal[0] - pos[0], goal[1] - pos[1]
        direction = (round(math.atan2(dy, dx) * 4 / math.pi) + 3) % 8
        fraction = min(1, 120 / here)
        dest = round(pos[0] + dx * fraction), round(pos[1] + dy * fraction)
        if self.arena.geometry.walk_end(pos, dest) == dest:
            return self.walk_to(pos, dest, direction, speed, now)
        # At a blocked corner the offset firing spot moves when the attacker
        # moves. Don't alternate between two cells without closing on the target.
        toward = pursuit if pursuit is not None else goal
        distance = math.dist(pos, toward)
        best = []
        for i, (dx, dy) in enumerate(STEPS):
            unit = math.hypot(dx, dy)
            along = ((goal[0] - pos[0]) * dx + (goal[1] - pos[1]) * dy) / unit
            if along <= 0:
                continue
            count = max(1, min(5, int(along / unit)))
            dest = pos[0] + dx * count, pos[1] + dy * count
            if math.dist(dest, toward) >= distance:
                continue
            best.append((math.dist(dest, goal) - here + count * unit * .5, i, dest))
        for _, direction, dest in sorted(best):
            if self.arena.geometry.walk_end(pos, dest) == dest:
                return self.walk_to(pos, dest, direction, speed, now)
        return self.halt(now)

    def walk_to(self, pos, dest, direction, speed, now):
        # Arena._map_tick runs every 50 ms. Carry only the unused part of
        # this tick, never time spent stopped, rooted or knocked back.
        start = now
        if self.motion and self.motion_kind == 0 and 0 <= now - self.motion[3] < 50:
            start = self.motion[3]
        self.position = pos
        self.motion = (pos, dest, start, start + max(1, round(math.dist(pos, dest) * 1000 / speed)))
        self.motion_kind = 0
        return [scene(moves=(struct.pack('<IhhhBB', self.id, *dest, round(speed), direction, WALK_TO),))]

    def valid(self, target, now, reach):
        if target is None or not target.alive or target.camp == self.camp or target.is_untargetable() or target.in_stasis():
            return False
        if target.info.get('map_object') and target.turret_locked():
            return False
        types = target.buff_types(now)
        return not (26 in types and 32 not in types) and math.dist(self.position_at(now), target.position_at(now)) <= reach

    def engage(self, target, now):
        """Shoot when in range, otherwise walk closer."""
        pos, dest = self.position_at(now), target.position_at(now)
        reach = KINDS[self.info['creep']]['range']
        away = math.dist(pos, dest)
        exclude = (target.map_rect,) if target.info.get('map_object') else ()
        if away <= reach and self.arena.geometry.wall_contact(pos, dest, exclude=exclude) is None:
            packets = self.halt(now)
            if now >= self.shoot_at and not self.blocked('attack', now):
                packets += self.fire(target, now)
            return packets
        if self.motion and self.motion[3] > now:
            return []
        # Stand on separate points around the target instead of one pile.
        angle = math.atan2(pos[1] - dest[1], pos[0] - dest[0]) + ((self.id % 5) - 2) * .35
        stand = max(60, reach - 30)
        return self.step((dest[0] + math.cos(angle) * stand, dest[1] + math.sin(angle) * stand),
                         now, pursuit=dest)

    def think(self, now, enemies):
        if self.camp == 0:
            return self.think_jungle(now)
        target = self.arena.actors.get(self.target_id)
        if not self.valid(target, now, 430):
            pos = self.position_at(now)
            # Minions first, then buildings, then tanks.
            near = [((0 if a.info.get('creep') else 80 if a.info.get('map_object') else 140) + math.dist(pos, p), a.id, a)
                    for a, p in enemies if abs(p[0] - pos[0]) < 380 and abs(p[1] - pos[1]) < 380]
            target = next((a for _, _, a in sorted(near, key=lambda r: r[:2]) if self.valid(a, now, 380)), None)
            self.target_id = target.id if target else None
        if target:
            return self.engage(target, now)
        if self.motion and self.motion[3] > now:
            return []
        points, _ = lane(self.info['lane'], self.camp)
        pos = self.position_at(now)
        offset = self.info.get('offset', 0)
        while True:
            i = self.waypoint
            a, b = points[i - 1], points[i]
            length = math.dist(a, b)
            nx, ny = -(b[1] - a[1]) / length, (b[0] - a[0]) / length
            goal = b[0] + nx * offset, b[1] + ny * offset
            if math.dist(pos, goal) < 70 and i < len(points) - 1:
                self.waypoint += 1
                continue
            return self.step(goal, now)

    def think_jungle(self, now):
        kind = KINDS[self.info['creep']]
        pos = self.position_at(now)
        if kind['speed'] <= 0:
            # Stationary boss (Demon Boss): ranged + AoE attacks, never walks, heals when combat ends.
            target = self.arena.actors.get(self.angry_at)
            if self.angry_at is not None and not self.valid(target, now, kind['range'] + 100):
                self.angry_at = None
                target = None
                self.boss_regen_at = now + 5000
            if target is not None:
                self.boss_regen_at = 0
                if now >= self.shoot_at and not self.blocked('attack', now):
                    return self.fire(target, now)
                return []
            if self.boss_regen_at and now >= self.boss_regen_at and self.hp < self.max_hp:
                self.boss_regen_at = 0
                return self.restore_hp(self.max_hp - self.hp, now)
            return []
        target = self.arena.actors.get(self.angry_at)
        if self.angry_at is not None and (not self.valid(target, now, 560) or math.dist(pos, self.spawn) > 420):
            self.angry_at = None
            self.returning = True
        if self.angry_at is not None:
            return self.engage(target, now)
        if math.dist(pos, self.spawn) > 30:
            return [] if self.motion and self.motion[3] > now else self.step(self.spawn, now)
        packets = []
        if self.returning:
            self.returning = False
            packets = self.halt(now)
            if self.hp < self.max_hp:
                packets += self.restore_hp(self.max_hp - self.hp, now)
        return packets


# --- match rules -----------------------------------------------------------

def install(arena):
    begin = arena.pk['begin']
    arena.pk['jungle'] = dict(
        wave=0, wave_at=begin + WAVE_START,
        camps=[dict(respawn_at=begin + 20000, id=None) for _ in source()['camps']],
        bosses=[dict(kind=k, respawn_at=begin + KINDS[k]['first_at'], id=None) for k in BOSS_ORDER],
        heal_at=begin,
    )


def spawn(arena, now, info, camp, pos):
    for actor in arena.actors.values():
        if actor.info.get('creep') == info['creep'] and actor.camp == camp and not actor.alive and now - actor.dead_at > 4000:
            return actor, actor.revive(now, info, pos)
    ident = arena.new_id(5)
    actor = arena.actors[ident] = Creep(arena, ident, info, camp, tuple(pos))
    return actor, [actor.snapshot(now)]


def tick(arena, now):
    state, packets = arena.pk['jungle'], []
    if now >= state['wave_at']:
        elapsed = now - arena.pk['begin']
        kinds = ['melee', 'melee', 'ranged'] + (['super'] if elapsed >= SUPER_FROM and state['wave'] % 2 else [])
        scale = round(1 + min(1.5, elapsed / 600000), 2)
        for camp in (1, 2):
            for name in LANES:
                for i, kind in enumerate(kinds):
                    offset = (-46, 46, 0, 0)[i]
                    info = dict(template=TEMPLATES[kind][camp - 1], npc_template=TEMPLATES[kind][camp - 1],
                                creep=kind, lane=name, offset=offset, scale=scale)
                    x, y = lane_point(name, camp, (150, 150, 60, 0)[i])
                    packets += spawn(arena, now, info, camp, (round(x), round(y)))[1]
        state['wave'] += 1
        state['wave_at'] += WAVE_EVERY
    for (x, y, kind), slot in zip(source()['camps'], state['camps']):
        actor = arena.actors.get(slot['id'])
        if actor is not None and not actor.alive:
            slot.update(id=None, respawn_at=actor.dead_at + RESPAWN[JUNGLE[kind]])
        elif actor is None and now >= slot.get('respawn_at', slot.get('at', 0)):
            kind = JUNGLE[kind]
            scale = round(1 + min(1, (now - arena.pk['begin']) / 900000), 2)
            actor, more = spawn(arena, now, dict(template=JUNGLE_TEMPLATES[kind], npc_template=JUNGLE_TEMPLATES[kind],
                                                 creep=kind, scale=scale), 0, (x, y))
            slot['id'] = actor.id
            packets += more
    for slot in state.get('bosses', ()):
        actor = arena.actors.get(slot['id'])
        bkind = slot['kind']
        if actor is not None and not actor.alive:
            slot.update(id=None, respawn_at=actor.dead_at + RESPAWN[bkind])
        elif actor is None and now >= slot['respawn_at']:
            from bangbang.gameplay.maps.quicksand_map import notice
            cfg = KINDS[bkind]
            scale = round(1 + min(1, (now - arena.pk['begin']) / 900000), 2)
            actor, more = spawn(arena, now, dict(template=BOSS_TEMPLATES[bkind], npc_template=BOSS_TEMPLATES[bkind],
                                                 creep=bkind, scale=scale), 0, cfg['pos'])
            slot['id'] = actor.id
            packets += more + [notice(cfg['spawn_msg'])]
    sides = {1: [], 2: []}
    creeps = []
    for a in arena.actors.values():
        if not a.alive:
            continue
        if a.info.get('creep'):
            creeps.append(a)
        elif a.info.get('map_object') and not (a.info.get('map_turret') or a.info.get('base')):
            continue
        if a.camp in sides:
            sides[3 - a.camp].append((a, a.position_at(now)))
    for creep in creeps:
        if creep.alive and now >= creep.think_at:
            packets += creep.think(now, sides.get(creep.camp, ()))
            creep.think_at = now + 200 + creep.id % 3 * 20
            if creep.motion and creep.motion[3] > now:
                creep.think_at = min(creep.think_at, creep.motion[3])
            if arena.pk['finished']:
                return packets
    if now >= state['heal_at']:
        # Tanks repair at their own starting place.
        state['heal_at'] = now + 1000
        for a in arena.actors.values():
            if a.alive and not a.info.get('npc_template') and a.hp < a.max_hp and at_home(a, now):
                packets += a.restore_hp(a.max_hp * D('.08'), now)
    return packets


def at_home(actor, now):
    home = source()['spawns'][str(actor.camp)][0]
    return math.dist(actor.position_at(now), home) < 330


def reward(victim):
    shared, last = KINDS[victim.info['creep']]['exp']
    return dict(nCampBattleExp=shared, nSingleBattleExp=last, nCampBattleRadius=800)


def boss_reward(victim, killer, now):
    """Team EXP, optional team damage buff, and global notice for map 174 bosses."""
    from bangbang.gameplay.maps.quicksand_map import notice
    from bangbang.gameplay.modifiers.battle_levels import enabled, grant
    kind = victim.info.get('creep')
    cfg = KINDS.get(kind)
    if not cfg or not cfg.get('boss'):
        return [], False
    packets = []
    pos = victim.position_at(now)
    team_exp = cfg.get('team_exp', 0)
    team_buff = cfg.get('team_buff')
    for actor in sorted(victim.arena.actors.values(), key=lambda a: a.id):
        if enabled(actor) and actor.camp == killer.camp:
            if team_exp:
                packets += grant(actor, team_exp, now, pos, kill=(actor is killer))
            if team_buff and actor.alive:
                packets += actor._buff(team_buff, now, duration=BOSS_BUFF_MS)
    camp_name = 'Xanh' if killer.camp == 1 else 'Đỏ'
    packets.append(notice(cfg['kill_msg'].format(camp=camp_name)))
    return packets, True


def give_buffs(victim, killer, now):
    """The monster's blessing, jungle kill healing, or the ones a destroyed tank was carrying."""
    if killer.info.get('npc_template') or not killer.alive:
        return []
    kind = victim.info.get('creep')
    packets = []
    if kind:
        won = [KINDS[kind].get('gives')]
        heal = KINDS[kind].get('heal')
        if victim.camp == 0 and heal:
            packets += killer.restore_hp(killer.max_hp * heal, now)
    else:
        won = [b for b in (RED, BLUE) if victim.has_buff(b, now)]
    for buff in won:
        if buff:
            packets += killer._buff(buff, now, duration=BUFF_MS)
    return packets


def on_basic_hit(actor, target, now):
    """Red blessing: ordinary shots burn for 3 seconds and slow."""
    if target.info.get('map_object') or not target.alive or not actor.has_buff(RED, now):
        return []
    packets = actor._buff(BURN, now, target.id) + actor._buff(SLOW, now, target.id)
    if now >= getattr(target, 'red_burn_until', 0) - 1000:
        target.red_burn_until = now + 3000
        for i in (1, 2, 3):
            actor._queue(now + i * 1000, 'red_burn', actor.generation, target.id, target.generation)
    return packets


def red_burn(actor, now, generation, target_id, target_generation):
    target = actor.arena.actors.get(target_id)
    if actor.generation != generation or not target or not target.alive or target.generation != target_generation:
        return []
    return actor.damage(D(50), now, target=target, school='true', periodic=True, no_proc=True)[0]


# --- bots ------------------------------------------------------------------

def lane_for(arena, actor, now):
    order = ('mid', 'top', 'bot', 'top', 'bot')
    own = order[actor.info.get('spawn_index', 0) % 5]
    if now - arena.pk['begin'] < 300000:
        return own
    # Later the team pushes together where the fewest enemy towers are left.
    left = {name: 0 for name in LANES}
    for a in arena.actors.values():
        if a.alive and a.info.get('map_turret') and a.camp != actor.camp:
            left[min(LANES, key=lambda n: lane_position(n, 1, a.position)[1])] += 1
    fewest = min(left.values())
    return own if left[own] == fewest else min((n for n in ('mid', 'top', 'bot') if left[n] == fewest))


def along(actor, name, wanted, now):
    """A nearby point on the way to `wanted`, so that no bot searches the whole map."""
    pos = actor.position_at(now)
    here, off = lane_position(name, actor.camp, pos)
    if off > 500:
        # Spawned at home while holding another lane: walk back through the base first.
        name = min(LANES, key=lambda n: lane_position(n, actor.camp, pos)[1])
        here, off = lane_position(name, actor.camp, pos)
        wanted = 0
    gap = max(-330, min(330, wanted - here))
    return lane_point(name, actor.camp, here + gap)


def home_goal(arena, actor, now):
    if at_home(actor, now):
        return actor.position_at(now)
    name = min(LANES, key=lambda n: lane_position(n, actor.camp, actor.position_at(now))[1])
    here, _ = lane_position(name, actor.camp, actor.position_at(now))
    return tuple(source()['spawns'][str(actor.camp)][0]) if here < 250 else along(actor, name, 0, now)


def front(arena, camp, name, now):
    """How far this camp's minions have come on the lane."""
    best = None
    for a in arena.actors.values():
        if a.alive and a.camp == camp and a.info.get('lane') == name:
            here = lane_position(name, camp, a.position_at(now))[0]
            best = here if best is None else max(best, here)
    return best


def duel(arena, actor, seen, now):
    """Take a fair fight: enough HP, no fewer friends than enemies, away from enemy towers."""
    if actor.hp < actor.max_hp * D('.45'):
        return None
    pos = actor.position_at(now)
    foes = [s['pos'] for s in seen if not s.get('objective', s['robo']) and math.dist(pos, s['pos']) < 620]
    if not foes:
        return None
    friends = sum(a.alive and a.camp == actor.camp and not a.info.get('npc_template')
                  and math.dist(pos, a.position_at(now)) < 620 for a in arena.actors.values())
    foe = min(foes, key=lambda p: math.dist(pos, p))
    guarded = any(a.alive and a.camp != actor.camp and a.info.get('map_turret') and math.dist(a.position, foe) < 560
                  for a in arena.actors.values())
    return None if guarded or friends < len(foes) else foe


def goal(arena, actor, seen, now, brain=None):
    brain = {} if brain is None else brain
    brain.pop('siege_target', None)
    homes = {a.camp: a for a in arena.actors.values() if a.info.get('base')}
    home = homes[actor.camp]
    pos = actor.position_at(now)
    threats = [s for s in seen if not s.get('barrier') and not s.get('structure') and math.dist(s['pos'], home.position) < 560]
    if threats:
        return 'base_defend', min(threats, key=lambda s: math.dist(pos, s['pos']))['pos']
    foe = duel(arena, actor, seen, now)
    if foe:
        return 'base_push', foe
    name = lane_for(arena, actor, now)
    length = lane(name, actor.camp)[1][-1]
    ahead = front(arena, actor.camp, name, now)
    targets = [(lane_position(name, actor.camp, a.position), a) for a in arena.actors.values()
               if a.alive and a.camp != actor.camp and (a.info.get('map_turret') or a.info.get('base')) and not a.turret_locked()]
    targets = [(at, a) for (at, off), a in targets if off < 330]
    at, target = min(targets, key=lambda r: r[0]) if targets else (length, homes[3 - actor.camp])
    own = [lane_position(name, actor.camp, a.position) for a in arena.actors.values()
           if a.alive and a.camp == actor.camp and a.info.get('map_turret')]
    safe = max([d for d, off in own if off < 330], default=250)
    if ahead is not None and ahead > at - 520:
        # Our minions are taking the tower's shots: attack it with them.
        dest = firing_position(arena, actor, target, now)
        if dest is not None and math.dist(pos, dest) < 420:
            brain['siege_target'] = target.id
            return 'base_push', dest
        return 'base_push', along(actor, name, at, now)
    return 'lane', along(actor, name, min(at - 560, max(safe, (ahead or 0) - 90)), now)


def targets(arena, actor, seen, tanks, allies, objective, now):
    """Drop sleeping jungle monsters and far-away fights; tanks first, then minions."""
    from bangbang.gameplay.modes.pvp import base_mode
    awake = []
    for s in seen:
        other = arena.actors.get(s['id'])
        if other is not None and other.camp == 0 and getattr(other, 'angry_at', None) != actor.id:
            continue
        awake.append(s)
    brain = arena.bot_brains.get(actor.id, {})
    pos = actor.position_at(now)
    close = [s for s in tanks if math.dist(pos, s['pos']) <= 620]
    if objective and objective[0] == 'base_push' and not brain.get('siege_target') and close:
        return close
    found = base_mode.targets_near(actor, brain, awake, tanks, allies, objective, now)
    minions = [s for s in awake if s.get('objective') and not s.get('structure') and not s.get('barrier')
               and math.dist(pos, s['pos']) <= 520]
    return found or minions


def firing_position(arena, actor, target, now, *, reach=None):
    from bangbang.ai.legacy_policy import Navigation
    if not hasattr(arena, 'navigation'):
        arena.navigation = Navigation(arena.geometry)
    nav, geo = arena.navigation, arena.geometry
    reach = int(actor.stats['nFireRange']) if reach is None else reach
    cached = getattr(nav, 'siege_cells', None)
    if cached is None or cached[0] is not geo.walls:
        nav.siege_cells = (geo.walls, {})
    cache, key = nav.siege_cells[1], (target.id, reach)
    if key not in cache:
        # Cells in range that can be reached straight from a lane.
        anchors = [p for n in LANES for d in range(0, int(lane(n, 1)[1][-1]), 96)
                   if math.dist(p := tuple(round((v - 12) / 24) * 24 + 12 for v in lane_point(n, 1, d)), target.position) < reach + 260
                   and nav.clear(p, p)]
        cx, cy = (round((v - 12) / 24) * 24 + 12 for v in target.position)
        size, cells = math.ceil(reach / 48), []
        for dx in range(-size, size + 1):
            for dy in range(-size, size + 1):
                p = cx + dx * 48, cy + dy * 48
                if (reach * .55 <= math.dist(p, target.position) <= reach - 12 and nav.clear(p, p)
                        and geo.wall_contact(p, target.position, 12, exclude=(target.map_rect,), bullets=True) is None
                        and any(geo.walk_end(a, p) == p for a in anchors)):
                    cells.append(p)
        cache[key] = cells
    pos = actor.position_at(now)
    friends = [a.position_at(now) for a in arena.actors.values() if a is not actor and a.alive
               and a.camp == actor.camp and not a.info.get('npc_template')]
    if (math.dist(pos, target.position) <= reach - 12 and all(math.dist(pos, p) >= 64 for p in friends)
            and geo.wall_contact(pos, target.position, 12, exclude=(target.map_rect,), bullets=True) is None):
        return pos
    if not cache[key]:
        return None
    return min(cache[key], key=lambda p: math.dist(pos, p) + sum(max(0, 96 - math.dist(p, q)) * 4 for q in friends))
