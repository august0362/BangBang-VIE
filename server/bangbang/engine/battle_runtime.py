"""Shared local arena: actor state, event order, projectiles and two-way damage.

Map 101 and radius36 remain the documented local test setup. Tank mechanics
live in their action classes; this module does not interpret raw Effect bytecode.
"""
from __future__ import annotations
from bangbang.gameplay.modes.pve.pve_catalog import MAPS as PVE_MAPS

import heapq
from hashlib import blake2b
import math
import random
import struct
import time

from bangbang.engine import battle_recap
from bangbang.services.battle_entry import _tank_info, self_snapshot_packets
from bangbang.engine.geometry import BattleMap
from bangbang.persistence.template_repo import table_row, buff_row_ro, tank_stats, active_buff_effect_types
from bangbang.engine.collision import actor_contact, circle_contact, point_at, rect_contact
from bangbang.engine.combat_math import (
    D,
    Shield,
    apply_damage,
    cap_shield_amount,
    clamp_cooldown_floor,
    cooldown_ms,
    damage_amount,
    heal,
    heal_window_remaining,
    quantize,
)
from bangbang.engine.ruleset import (
    CombatRuleset,
    get_arena_ruleset,
    normalize_actor_info,
    resolve_ruleset,
)
_ZERO = D(0)
INDOMITABLE_BUFFS = frozenset(range(511601, 511610))
INDOMITABLE_UNIVERSAL_DR = D('0.40')
INDOMITABLE_AURA_RADIUS = 240
INDOMITABLE_AURA_PENALTY = D('0.20')
MAP_BUFF_FURY = 30111
MAP_BUFF_PROTECTION = 30112
MAP_BUFF_HASTE = 30113
# Dark Knight poison tiers; buff_stacks carries 1-5 (owner rework).
DARK_POISON_BUFFS = (305100, 305101, 305102)
DARK_POISON_MAX_STACKS = 5
_V1_FALLBACK_BUFFS = {
    MAP_BUFF_FURY: {'nBuffId': '30111', 'nEffectType': '0', 'iPersistTime': '30000', 'iStackCount': '1', 'iAspect': '1'},
    MAP_BUFF_PROTECTION: {'nBuffId': '30112', 'nEffectType': '0', 'iPersistTime': '30000', 'iStackCount': '1', 'iAspect': '1'},
    MAP_BUFF_HASTE: {'nBuffId': '30113', 'nEffectType': '0', 'iPersistTime': '30000', 'iStackCount': '1', 'iAspect': '1'},
    342104: {'nBuffId': '342104', 'nEffectType': '0', 'iPersistTime': '3000', 'iStackCount': '1', 'iAspect': '0'},
    **{
        b: {'nBuffId': str(b), 'nEffectType': '0', 'iPersistTime': '4000', 'iStackCount': '1', 'iAspect': '1'}
        for b in range(511601, 511610)
    },
    # Ichigo display-only counter of Kiem Sieu Ap charges (client row in ui_asset_registry).
    339131: {'nBuffId': '339131', 'nEffectType': '0', 'iPersistTime': '-1', 'iStackCount': '2', 'iAspect': '1'},
}
# Native rows whose stack cap was raised by a user rule (Ichigo holds 2 Kiem Ap
# charges, Kakashi up to 20 blink-shocks).
_STACK_CAP_OVERRIDES = {339111: '2', 330111: '20', 334111: '4'}


def _buff_row(template):
    try:
        return buff_row_ro(template)
    except ValueError:
        fallback = _V1_FALLBACK_BUFFS.get(template)
        if fallback is not None:
            return fallback
        raise
from bangbang.network.combat_codecs import map_ping_notice, move_event, read_map_ping, skill_event, scene, stop_move
from bangbang.engine.viewers import friendly, human, private, other_viewers
from bangbang.gameplay.tanks.registry import REGISTRY
from bangbang.persistence.roster_policy import RETIRED_TANKS

ALL_SUPPORTED_TANKS = REGISTRY.all_tank_ids()
SUPPORTED_TANKS = set(REGISTRY.active_tank_ids())
DIRECTIONS = ((-1,-1), (0,-1), (1,-1), (1,0), (1,1), (0,1), (-1,1), (-1,0), (0,0))


def _sync_runtime_tank_pools() -> None:
    global ALL_SUPPORTED_TANKS
    ALL_SUPPORTED_TANKS = REGISTRY.all_tank_ids()
    SUPPORTED_TANKS.clear()
    SUPPORTED_TANKS.update(REGISTRY.active_tank_ids())


REGISTRY.subscribe(_sync_runtime_tank_pools)


def tank_action_classes():
    return REGISTRY.action_classes()


_quanvu_sync_fn = None
_map_objects_mod = None
_quicksand_map_mod = None
_base_mode_mod = None
_battle_quests_mod = None
_happy_mode_mod = None
_fireball_mode_mod = None
_firepower_mode_mod = None
_legacy_policy_mod = None
_guild_combat_mod = None
_crystal_combat_mod = None
_pk_rules_mod = None


def _get_quanvu_sync():
    global _quanvu_sync_fn
    if _quanvu_sync_fn is None:
        from bangbang.gameplay.tanks.borrowing.quanvu_hint import sync
        _quanvu_sync_fn = sync
    return _quanvu_sync_fn


def _get_map_objects():
    global _map_objects_mod
    if _map_objects_mod is None:
        from bangbang.gameplay.maps import map_objects
        _map_objects_mod = map_objects
    return _map_objects_mod


def _get_quicksand_map():
    global _quicksand_map_mod
    if _quicksand_map_mod is None:
        from bangbang.gameplay.maps import quicksand_map
        _quicksand_map_mod = quicksand_map
    return _quicksand_map_mod


def _get_base_mode():
    global _base_mode_mod
    if _base_mode_mod is None:
        from bangbang.gameplay.modes.pvp import base_mode
        _base_mode_mod = base_mode
    return _base_mode_mod


def _get_battle_quests():
    global _battle_quests_mod
    if _battle_quests_mod is None:
        from bangbang.gameplay.modes.pvp import battle_quests
        _battle_quests_mod = battle_quests
    return _battle_quests_mod


def _get_happy_mode():
    global _happy_mode_mod
    if _happy_mode_mod is None:
        from bangbang.gameplay.modes.entertainment import happy_mode
        _happy_mode_mod = happy_mode
    return _happy_mode_mod


def _get_fireball_mode():
    global _fireball_mode_mod
    if _fireball_mode_mod is None:
        from bangbang.gameplay.modes.entertainment import fireball_mode
        _fireball_mode_mod = fireball_mode
    return _fireball_mode_mod


def _get_firepower_mode():
    global _firepower_mode_mod
    if _firepower_mode_mod is None:
        from bangbang.gameplay.modes.entertainment import firepower_mode
        _firepower_mode_mod = firepower_mode
    return _firepower_mode_mod


def _get_legacy_policy():
    global _legacy_policy_mod
    if _legacy_policy_mod is None:
        from bangbang.ai import legacy_policy
        _legacy_policy_mod = legacy_policy
    return _legacy_policy_mod


def _get_guild_combat():
    global _guild_combat_mod
    if _guild_combat_mod is None:
        from bangbang.gameplay.modifiers import guild_combat
        _guild_combat_mod = guild_combat
    return _guild_combat_mod


def _get_crystal_combat():
    global _crystal_combat_mod
    if _crystal_combat_mod is None:
        from bangbang.gameplay.modifiers import crystal_combat
        _crystal_combat_mod = crystal_combat
    return _crystal_combat_mod


def _get_pk_rules():
    global _pk_rules_mod
    if _pk_rules_mod is None:
        from bangbang.gameplay.modes.pvp import pk_rules
        _pk_rules_mod = pk_rules
    return _pk_rules_mod


class BattleArena:
    def __init__(self, state, clock=None, rng=None, *, bot_attacks=False, serial_start=0):
        self.bot_attacks = bot_attacks
        classes = tank_action_classes()
        self.state = state
        self.human_states = {p['object_id']:p['state'] for p in state.get('multiplayer_players', [])}
        self.clock = clock or (lambda: time.time_ns() // 1_000_000)
        self.rng = rng or random.Random()
        self.scene_id = state['battle']['scene_id']
        self.geometry = BattleMap(state['room'].get('map_id', 101))
        room_cfg = state.get('room') or {}
        battle_cfg = state.get('battle') or {}
        ent_mode = room_cfg.get('entertainment_mode') or battle_cfg.get('entertainment_mode')
        if not ent_mode:
            if self.geometry.id in (80, 81):
                ent_mode = 'happy'
            elif self.geometry.id == 130:
                ent_mode = 'fireball'
        self.entertainment_mode = ent_mode
        self._is_happy_ffa = (ent_mode == 'happy')
        self._is_firepower = (ent_mode == 'firepower')
        self._actor_part_cache = None
        self.event_now = None
        self._shared_input_dispatch = False
        raw_ruleset = battle_cfg.get('ruleset') or room_cfg.get('ruleset')
        if raw_ruleset is not None:
            self.ruleset = CombatRuleset.from_dict(raw_ruleset)
        else:
            from bangbang.services import starter_profile
            self.ruleset = resolve_ruleset(
                self.geometry.id,
                room_type=room_cfg.get('room_type'),
                mode=room_cfg.get('mode'),
                competitive_tank_level=starter_profile.competitive_tank_level(),
            )
        raw_ablations = battle_cfg.get('ablations') or room_cfg.get('ablations') or {}
        self.ablations = dict(raw_ablations) if raw_ablations else {}
        self.disable_skills = bool(self.ablations.get('disable_skills', False))
        disabled_slots = self.ablations.get('disabled_slots') or ()
        self.disabled_slots = frozenset(int(s) for s in disabled_slots) | (
            frozenset((1, 2, 10, 4)) if self.disable_skills else frozenset()
        )
        self.disable_passives = bool(self.ablations.get('disable_passives', False))
        self.disable_map_buffs = bool(self.ablations.get('disable_map_buffs', False))
        self.custom_base_stats = self.ablations.get('custom_base_stats') or None
        self.tank_test = self.geometry.id==7 and state['room'].get('tank_test',False)
        self.bot_attacks = bot_attacks and not self.tank_test
        self.serial, self.event_serial = serial_start, 0
        self.pending = []
        self.active_buffs = {}
        self._buff_rev = 0
        self._actor_buff_revs = {}
        self.objects = {}  # Live ObjInfo payloads for reconnect snapshots.
        self.pk = None
        self._last_map_pings = {}
        self._quest_metrics = {}
        self._quest_first_blood = None
        self._quest_last_killer = {}
        self.bot_brains = {}
        camp = state['room'].get('camp', 1)
        spawns = {1: (444,612), 2: (780,804)}
        info = dict(acct_id=state['char_id'], name=state['name'],
                    tank_id=state['tank_id'], tank_level=state['tank_level'],
                    tank_strength=state.get('tank_strength',0), human=True,
                    human_profile_id=state['char_id'], tank_ext=state.get('tank_ext',0),
                    in_room=not state.get('multiplayer_left',False))
        if state.get('crystal_build'):
            info['crystals'] = state['crystal_build']
        if state.get('military_build'):
            info['military'] = state['military_build']
        if state.get('guild_build'):
            info['guild'] = state['guild_build']
        if state.get('booster_build'):
            info['booster'] = state['booster_build']
        info = normalize_actor_info(info, self.ruleset, copy=False)
        if 4 in self.disabled_slots:
            info.pop('guild', None)
        if self.geometry.id in (1,4,7,9,10,12,14,17,18,19,20,21,30,40,34,35,36,37,50,70,80,81,130,169,170,174):
            spawns={c:self.geometry.spawn(c) for c in (1,2)}
        if self.geometry.id in PVE_MAPS or self.geometry.id == 40002:
            if state['room'].get('room_type') != (7 if self.geometry.id == 40002 else 4) or camp != 1:
                raise ValueError('Map PvE chỉ nhận phòng PvE đơn, phe 1.')
            spawns={1:self.geometry.spawn(1)}
        self.player = classes[info['tank_id']](self, 1, info, camp, spawns[camp])
        self.apply_custom_base_stats(self.player)
        if self.geometry.id == 40002:
            from bangbang.gameplay.modes.world_boss.mode import install
            self.actors={1:self.player}
            self.bot=None
            self.bot_attacks=False
            install(self,self.clock())
            if self.pk is not None:
                self.pk['ruleset'] = self.ruleset.to_dict()
                if self.ablations:
                    self.pk['ablations'] = dict(self.ablations)
            return
        if self.geometry.id in PVE_MAPS:
            from bangbang.gameplay.modes.pve.pve_rules import install as install_pve
            self.actors={1:self.player}
            self.bot=None
            self.bot_attacks=False  # NPC scripts use the map tick, never the PvP roster.
            install_pve(self,self.clock())
            if self.pk is not None:
                self.pk['ruleset'] = self.ruleset.to_dict()
                if self.ablations:
                    self.pk['ablations'] = dict(self.ablations)
            return
        if self.geometry.id in (1,4,7,9,10,12,14,17,18,19,20,21,30,40,34,35,36,37,50,70,80,81,130,169,170,174):
            from bangbang.services.bot_setup_service import room_bots
            from bangbang.gameplay.modes.pvp.pk_rules import initialize
            from bangbang.gameplay.tanks.robo import RoboActions,MayaChieftain
            self.actors={1:self.player}
            indices={camp:1,3-camp:0}
            for member in state.get('multiplayer_players', []):
                ident, side, member_state = member['object_id'], member['camp'], member['state']
                if ident == 1:continue
                member_info = dict(acct_id=member_state['char_id'], name=member_state['name'],
                    tank_id=member_state['tank_id'], tank_level=member_state['tank_level'],
                    tank_strength=member_state.get('tank_strength',0), tank_ext=member_state.get('tank_ext',0),
                    human=True, human_profile_id=member_state['char_id'], in_room=not member_state.get('multiplayer_left',False), object_id=ident,
                    spawn_index=indices[side])
                for source,target in (('crystal_build','crystals'),('military_build','military'),
                                      ('guild_build','guild'),('booster_build','booster')):
                    if member_state.get(source):member_info[target]=member_state[source]
                member_info = normalize_actor_info(member_info, self.ruleset, copy=False)
                if 4 in self.disabled_slots:
                    member_info.pop('guild', None)
                actor=classes[member_info['tank_id']](self,ident,member_info,side,self.geometry.spawn(side,indices[side]))
                self.apply_custom_base_stats(actor)
                indices[side]+=1
                self.actors[ident]=actor
            for bot in room_bots(state):
                side=bot.get('camp',camp if bot['side']=='allies' else 3-camp)
                spawn=tuple(bot['test_spawn']) if self.tank_test else self.geometry.spawn(side,indices[side])
                bot_info = normalize_actor_info(bot, self.ruleset, copy=True)
                if 4 in self.disabled_slots:
                    bot_info.pop('guild', None)
                actor=classes[bot_info['tank_id']](self,bot_info['object_id'],bot_info,side,spawn)
                self.apply_custom_base_stats(actor)
                actor.info['spawn_index']=indices[side]
                indices[side]+=1
                self.actors[actor.id]=actor
            self.bot=next((a for a in self.actors.values() if a.camp!=camp),None)
            for definition in self.geometry.data['robos']:
                ident=self.new_id(5)
                npc_class=MayaChieftain if self.geometry.id==1 else RoboActions
                robo=npc_class(self,ident,dict(definition),definition['camp'],tuple(definition['position']))
                self.actors[ident]=robo
            if self.geometry.id==17:
                from bangbang.gameplay.maps.fastfood_map import install as install_mascots
                install_mascots(self)
            initialize(self,self.clock())
            self.pk['ruleset'] = self.ruleset.to_dict()
            if self.ablations:
                self.pk['ablations'] = dict(self.ablations)
            if self.geometry.id in (12,14,50,169,174):
                from bangbang.gameplay.modes.pvp.base_mode import install as install_base
                install_base(self)
            if self.geometry.id in (1,4,9,10,12,14,17,21,30,40,34,35,36,37,50,70,169,170,174):
                self.pk['intro_until']=self.clock()+3000
                # Presentation-only native locks; the arena gate below is the
                # authority, unaffected by tank CC immunity or cleanse skills.
                self.pk['intro_buffs']=[(a.id,self.new_id(6),self.new_id(6),self.new_id(6))
                    for a in self.actors.values() if not a.info.get('npc_template')]
            if self.geometry.id in (7,9,10,37,170):
                from bangbang.gameplay.modes.pvp.occupy_rules import install as install_flags
                install_flags(self)
            if self.geometry.id==18:
                from bangbang.gameplay.modes.pvp.totem_objectives import install as install_totems
                install_totems(self)
            if self.geometry.id==70:
                from bangbang.gameplay.modes.pvp.escort_mode import install as install_escort
                install_escort(self)
            if self.geometry.id in (20,36):
                from bangbang.gameplay.modes.pvp.cow_objectives import install as install_cows
                install_cows(self)
            from bangbang.gameplay.maps.map_objects import install
            install(self)
            if self.geometry.id in (35,40):
                from bangbang.gameplay.maps.map_portals import install as install_portals
                install_portals(self)
            if self.geometry.id==21:
                from bangbang.gameplay.maps.lightning_map import install as install_lightning
                install_lightning(self)
            if self.geometry.id in (4,12,14,17,21,30,40,34,35,36,50,70,169,174):
                self.pk['air_drop_due_at']=(2**63-1) if self.disable_map_buffs else (self.pk['begin']+60000)
            if self.geometry.id==1:
                from bangbang.gameplay.maps.maya_map import install as install_maya
                install_maya(self)
            if self.geometry.id==170:
                from bangbang.gameplay.maps.quicksand_map import install as install_quicksand
                install_quicksand(self)
            if self.geometry.id in (30,40):
                from bangbang.gameplay.modes.pvp.death_mode import install as install_death
                install_death(self,self.clock())
            if self.geometry.id in (1, 12, 170) and not self.tank_test:
                from bangbang.gameplay.modes.pvp import battle_quests
                battle_quests.install(self)
            ready=self.pk.get('intro_until',self.clock())
            self.queue(ready if self.geometry.id in (1,4,9,10,12,14,17,21,30,40,34,35,36,37,50,70,169,170,174) else ready+50,self._map_tick)
            for actor in self.actors.values():
                if self.entertainment_mode == 'firepower':
                    from bangbang.gameplay.modes.entertainment.firepower_mode import apply_spawn_stats
                    apply_spawn_stats(actor)
                elif self.entertainment_mode == 'fireball':
                    from bangbang.gameplay.modes.entertainment.fireball_mode import on_spawn as fireball_spawn
                    fireball_spawn(self, actor, self.clock())
                if not (self.disable_passives and not actor.info.get('npc_template')):
                    self.queue(ready,actor.on_spawn)
            if self.bot_attacks:self.queue(ready+200,self._pk_tick)
            return
        bot_info = normalize_actor_info(state['bot'], self.ruleset, copy=True)
        if 4 in self.disabled_slots:
            bot_info.pop('guild', None)
        self.bot = None
        self.actors = {1: self.player}
        if bot_info.get('in_room', True):
            self.bot = classes[bot_info['tank_id']](self, 2, bot_info, 3-camp, spawns[3-camp])
            self.apply_custom_base_stats(self.bot)
            self.actors[2] = self.bot
        ally = state.get('ally_bot')
        if ally and ally.get('in_room', True):
            ally_info = normalize_actor_info(ally, self.ruleset, copy=True)
            if 4 in self.disabled_slots:
                ally_info.pop('guild', None)
            self.actors[3] = classes[10000019](self,3,ally_info,camp,
                                          (660,804) if camp==1 else (540,612))
            self.apply_custom_base_stats(self.actors[3])
        for actor in self.actors.values():
            if not (self.disable_passives and not actor.info.get('npc_template')):
                self.queue(self.clock(),actor.on_spawn)
        if bot_attacks and self.bot:
            self.queue(self.clock()+1000, self._bot_attack)

    def apply_custom_base_stats(self, actor):
        """Apply optional Phase 7 calibration overrides without mutating XML templates."""
        overrides_map = getattr(self, 'custom_base_stats', None)
        if not overrides_map or actor.info.get('npc_template'):
            return
        merged = {}
        for key in ('all', 0, f'camp{actor.camp}', actor.info.get('tank_id'), str(actor.info.get('tank_id')), actor.id, str(actor.id)):
            spec = overrides_map.get(key)
            if isinstance(spec, dict):
                merged.update(spec)
        if not merged:
            return
        for stat_key, stat_val in merged.items():
            actor.stats[stat_key] = str(stat_val)
        if 'iHp' in merged:
            actor.hp = actor.max_hp = D(actor.stats['iHp'])
            actor.info['hp'] = actor.info['max_hp'] = int(actor.hp)
        if 'iSpeed' in merged:
            actor.last_speed = int(actor.stats['iSpeed'])
        if 'iFireInterv' in merged:
            actor.last_interval = int(actor.stats['iFireInterv'])
        if 'iMp' in merged and hasattr(actor, 'mp'):
            actor.mp = int(actor.stats['iMp'])

    def _indomitable_actors(self):
        rev = self._buff_rev
        cached = getattr(self, '_indomitable_cache', None)
        if cached is not None and cached[0] == rev:
            return cached[1]
        ids = tuple({owner for owner, template in self.active_buffs if 511601 <= template <= 511609})
        self._indomitable_cache = (rev, ids)
        return ids

    def new_id(self, object_type):
        self.serial += 1
        return (object_type << 26) | self.serial

    def queue(self, due, callback, *args):
        self.event_serial += 1
        heapq.heappush(self.pending, (due, self.event_serial, callback, args))

    def _actor_partitions(self):
        actors = self.actors
        count = len(actors)
        last_key = next(reversed(actors)) if count else None
        cached = self._actor_part_cache
        if cached is not None and cached[0] == count and cached[1] == last_key:
            return cached[2], cached[3], cached[4], cached[5], cached[6]
        non_map = []
        borrowers = []
        aquamen = []
        water_casters = []
        map_objectives = []
        active_map_actors = []
        map_rect_bins = {}
        for a in actors.values():
            rect = getattr(a, 'map_rect', None)
            if rect is not None and a.info.get('map_object'):
                l, t, r, b = rect
                entry = (a, l, t, r, b)
                for bx in range(math.floor(l / 192), math.floor(r / 192) + 1):
                    for by in range(math.floor(t / 192), math.floor(b / 192) + 1):
                        map_rect_bins.setdefault((bx, by), []).append(entry)
                if a.info.get('base') or a.info.get('map_turret'):
                    map_objectives.append(a)
                if a.info.get('map_turret') or getattr(a, 'repair_box', False):
                    active_map_actors.append(a)
            else:
                non_map.append(a)
                if hasattr(a, 'borrowed_views'):
                    borrowers.append(a)
                tid = a.info.get('tank_id')
                if tid == 10000110:
                    aquamen.append(a)
                if tid == 10000079 or hasattr(a, 'water_wall'):
                    water_casters.append(a)
                if a.info.get('map_turret'):
                    active_map_actors.append(a)
        non_map_t = tuple(non_map)
        borrowers_t = tuple(borrowers)
        aquamen_t = tuple(aquamen)
        water_t = tuple(water_casters)
        bins_t = {k: tuple(v) for k, v in map_rect_bins.items()}
        map_obj_t = tuple(map_objectives)
        active_map_t = tuple(active_map_actors)
        self._actor_part_cache = (count, last_key, non_map_t, borrowers_t, aquamen_t, water_t, bins_t, map_obj_t, active_map_t)
        return non_map_t, borrowers_t, aquamen_t, water_t, bins_t

    def _non_map_actors(self):
        non_map, borrowers, _, _, _ = self._actor_partitions()
        return non_map, borrowers

    def _map_tick_actors(self):
        self._actor_partitions()
        c = self._actor_part_cache
        return c[2], c[8]

    def water_rects(self,now):
        _, borrowers, _, water_casters, _ = self._actor_partitions()
        if not water_casters and not borrowers:
            return ()
        has_wall = False
        for actor in water_casters:
            wall = getattr(actor, 'water_wall', None)
            if wall and wall['end'] > now:
                has_wall = True
                break
        if not has_wall and borrowers:
            for actor in borrowers:
                for view in actor.borrowed_views(current=False):
                    wall = getattr(view, 'water_wall', None)
                    if wall and wall['end'] > now:
                        has_wall = True
                        break
                if has_wall:
                    break
        if not has_wall:
            return ()
        out = []
        for actor in water_casters:
            wall = getattr(actor, 'water_wall', None)
            if wall and wall['end'] > now:
                out.extend((x-36,y-36,x+36,y+36) for _,(x,y) in wall['blocks'])
        if borrowers:
            for actor in borrowers:
                for view in actor.borrowed_views(current=False):
                    wall = getattr(view, 'water_wall', None)
                    if wall and wall['end'] > now:
                        out.extend((x-36,y-36,x+36,y+36) for _,(x,y) in wall['blocks'])
        return tuple(out)

    def clip_motion(self,start,dest,now,*,through_water=False):
        dest = self.geometry.clip_tank_motion(start,dest)
        water = self.water_rects(now)
        if through_water:
            return self.geometry.clear_tank_landing(self.geometry.clamp_tank_position(start),dest,water,through_water=True)
        hit = rect_contact(start,dest,water,36-.001)
        if hit is not None:
            dest = tuple(round(v) for v in point_at(start,dest,max(0,hit-.0001)))
        return self.geometry.clear_tank_landing(self.geometry.clamp_tank_position(start),dest,water)

    def free_position(self,pos,now,extra=(),occupied=()):
        """Nearest legal wall edge for a blink endpoint or a newly erected block."""
        pos = self.geometry.clamp_tank_position(pos)
        water = self.water_rects(now)
        rects = water+tuple(extra)
        candidates = {pos}
        for l,t,r,b in rects:
            candidates.update(((round(l-36),pos[1]),(round(r+36),pos[1]),
                               (pos[0],round(t-36)),(pos[0],round(b+36))))
        legal = [p for p in candidates if self.geometry.clamp_tank_position(p)==p
                 and self.geometry.in_playable_region(p)
                 and self.geometry.can_walk_to(p)
                 and rect_contact(p,p,rects,36-.001) is None
                 and self.geometry.wall_contact(p,p,36-.001) is None
                 and all(math.dist(p,q)>=72 for q in occupied)]
        if legal:
            return min(legal,key=lambda p:(math.dist(pos,p),p))
        return self.geometry.nearest_walkable_position(pos,water=water,extra=extra,occupied=occupied)

    def _water_blocked_flight(self,flight,due):
        if flight.get('kind')!='bullet':
            return None
        if flight.get('template')==352501:
            return None  # Mikasa's executor latches to water/static walls itself.
        if flight.get('template')==361501:
            return None  # User rule: Duong Tien's E runs through Thuy Tinh's wall.
        rects = self.water_rects(due)
        if not rects:
            return None
        previous,begin,finish = flight['previous'],flight['begin'],flight['finish']
        target = self.actors.get(flight.get('target'))
        if target:
            start,dest = flight['pos'],target.position_at(due)
            end = point_at(start,dest,min(1,flight['speed']*(due-previous)/1000/max(1,math.dist(start,dest))))
        else:
            start = point_at(flight['start'],flight['end'],(previous-begin)/max(1,finish-begin))
            end = point_at(flight['start'],flight['end'],min(1,(due-begin)/max(1,finish-begin)))
        hit = rect_contact(start,end,rects,96 if flight.get('template')==386301 else 0)
        # Stop before an endpoint callback can create a returning projectile
        # or detonate a projectile whose destination lies inside the wall.
        return max(previous,min(finish-1,previous+math.floor((due-previous)*hit))) if hit is not None else None

    def _aquaman_absorbs(self,owner,flight,now):
        if not flight or flight.get('kind')!='bullet':return False
        _, borrowers, aquamen, _, _ = self._actor_partitions()
        if not aquamen and not borrowers:return False
        previous=flight['previous'];source=self.actors[owner]
        absorbers=[a for a in aquamen if a.alive and a.camp!=source.camp and a.dash]
        if borrowers:
            absorbers.extend(v for a in borrowers if a.alive and a.camp!=source.camp
                             for v in a.borrowed_views() if v._session['tank']==10000110 and v.dash)
        if not absorbers:return False
        target=self.actors.get(flight.get('target'))
        if target:
            start=flight['pos'];dest=target.position_at(now)
            end=point_at(start,dest,min(1,flight['speed']*(now-previous)/1000/max(1,math.dist(start,dest))))
        else:
            start=point_at(flight['start'],flight['end'],(previous-flight['begin'])/max(1,flight['finish']-flight['begin']))
            end=point_at(flight['start'],flight['end'],min(1,(now-flight['begin'])/max(1,flight['finish']-flight['begin'])))
        for actor in absorbers:
            hit=actor_contact(start,end,actor,previous,now,96)
            if hit is None:continue
            wall=self.geometry.wall_contact(start,end) if not flight.get('through_walls') else None
            water=rect_contact(start,end,self.water_rects(now))
            if any(h is not None and h<hit for h in (wall,water)):continue
            earlier=any(t.alive and t.camp!=source.camp and source.projectile_targetable(flight,t,now)
                        and (not source.info.get('map_turret') or not target or t is target)
                        and (h:=actor_contact(start,end,t,previous,now)) is not None and h<hit
                        for t in self.actors.values())
            if not earlier:return True
        return False

    def tick(self, now=None):
        # Shared service already advanced this room once before its ordered
        # input frame. Legacy solo callers retain their original eager tick.
        if self._shared_input_dispatch:return []
        now = self.clock() if now is None else now
        sync_hint = _quanvu_sync_fn or _get_quanvu_sync()
        if self.pk and now<self.pk.get('intro_until',0):return []
        if self.pk and self.pk['finished']:return sync_hint(self,now)
        if self.geometry.id in (30,40) and self.pk.get('round_phase')=='result':
            from bangbang.gameplay.modes.pvp.death_mode import transition
            return transition(self,now)
        deadline=self.pk['end'] if self.pk and not self.tank_test else None
        if deadline is not None:now=min(now,deadline)
        packets = []
        while self.pending and self.pending[0][0] <= now and not (self.pk and self.pk['finished']):
            due, order, callback, args = heapq.heappop(self.pending)
            owner = getattr(callback.__self__,'id',0)
            self.recap_event_owner = owner
            if callback.__name__ == '_event' and len(args) == 3:
                self.recap_action = args[2]
                args = args[:2]
            flight = args[1][0] if args and args[0]=='flight' else None
            self.damage_context = flight.get('attack_key',(owner,order)) if flight else (owner,order)
            self.current_flight = flight
            self.event_now = due
            try:
                if flight is not None and self._aquaman_absorbs(owner,flight,due):
                    packets.append(scene(expired_bullets=(struct.pack('<I',flight['id']),)))
                    packets.extend(callback.__self__.flight_cancelled(flight,due))
                    continue
                wall_due = self._water_blocked_flight(flight,due) if flight else None
                # Process contacts before the wall using the existing executor,
                # then cancel only this projectile's remaining flight. Other
                # damage/timers and independent pellets retain their schedules.
                packets.extend(callback(wall_due if wall_due is not None else due, *args))
                if wall_due is not None:
                    remaining = [e for e in self.pending if not (e[2].__name__=='_event'
                                 and e[3][0]=='flight' and e[3][1][0] is flight)]
                    if len(remaining)!=len(self.pending):
                        self.pending = remaining
                        heapq.heapify(self.pending)
                        packets.append(scene(expired_bullets=(struct.pack('<I',flight['id']),)))
                        packets.extend(callback.__self__.flight_cancelled(flight,wall_due))
            finally:
                self.damage_context = None
                self.current_flight = None
                self.recap_action = self.recap_event_owner = None
                self.event_now = None
            if self.geometry.id in (30,40) and (not self.pending or self.pending[0][0]>due):
                from bangbang.gameplay.modes.pvp.death_mode import check_round
                result=check_round(self,due)
                if result:return packets+result
        if self.pk and self.pk['finished']:return packets+sync_hint(self,now)
        non_map, _ = self._non_map_actors()
        disable_passives = self.disable_passives
        for actor in non_map:
            if actor.noel_box is not None:
                box = self.actors.get(actor.noel_box)
                if box:
                    box.hold(actor,now)
            if disable_passives and not actor.info.get('npc_template'):
                packets.extend(TankActions.update(actor,now))
            else:
                packets.extend(actor.update(now))
        if self.geometry.id in (30,40):
            from bangbang.gameplay.modes.pvp.death_mode import check_round
            return packets+check_round(self,now)+sync_hint(self,now)
        if deadline is not None and now>=deadline:
            packets.extend((_pk_rules_mod or _get_pk_rules()).finish(self,deadline))
        return packets+sync_hint(self,now)

    def tactical_ping(self, actor, payload):
        if (not human(actor) or actor.camp not in (1, 2) or not actor.info.get('in_room', True)
                or (self.pk and self.pk['finished'])):
            return []
        try:
            scene_id, kind, x, y = read_map_ping(payload)
        except ValueError:
            return []
        if scene_id != self.scene_id or not self.geometry.inside((x, y)):
            return []
        now = time.monotonic()
        if now - self._last_map_pings.get(actor.id, -math.inf) < 1:
            return []
        self._last_map_pings[actor.id] = now
        return friendly(actor, map_ping_notice(scene_id, actor.id, kind, x, y))

    def input_open(self, now, actor=None):
        """Input may outlive a tick that settled the match or replaced actors.

        Call this again after advancing events, not only before dispatch.
        Result locks sent to the client are presentation, not server CC buffs.
        """
        # A copied channel reads aim on a view. Check the registered host and
        # reject a stale view after a reconnect, cancellation or generation change.
        if getattr(actor, '_session', None) is not None and hasattr(actor, '_host'):
            host = actor._host
            if not actor.alive or host.borrow_sessions.get(actor._session['serial']) is not actor._session:
                return False
            actor = host
        if actor is not None and self.actors.get(actor.id) is not actor:
            return False
        if self.pk and (self.pk['finished'] or now<self.pk.get('intro_until',0)):
            return False
        return self.geometry.id not in (30,40) or self.pk.get('round_phase')=='playing'

    def handle(self, message, payload):
        if not self.input_open(self.clock()):return []
        sync = _quanvu_sync_fn or _get_quanvu_sync()
        packets=self.player.handle(message, payload)
        if self.geometry.id in (30,40):
            from bangbang.gameplay.modes.pvp.death_mode import check_round
            packets+=check_round(self,self.clock())
        return packets+sync(self,self.clock())

    def handle_for(self, object_id, message, payload):
        """Authenticated shared-room input; object ownership is resolved upstream."""
        actor=self.actors.get(object_id)
        if actor is None or not human(actor) or not self.input_open(self.clock(),actor):return []
        packets=actor.handle(message,payload)
        if self.geometry.id in (30,40):
            from bangbang.gameplay.modes.pvp.death_mode import check_round
            packets+=check_round(self,self.clock())
        sync = _quanvu_sync_fn or _get_quanvu_sync()
        return packets+sync(self,self.clock())

    def _pk_tick(self,now):
        if self.tank_test:return []
        packets=(_legacy_policy_mod or _get_legacy_policy()).tick(self,now)
        if not self.pk['finished']:self.queue(now+50,self._pk_tick)
        return packets

    def _map_tick(self,now):
        map_objects = _map_objects_mod or _get_map_objects()
        packets=[(1559,struct.pack('<II',actor,ident))
                 for actor,*ids in self.pk.pop('intro_buffs',[]) for ident in ids]
        if self.disable_map_buffs and self.pk.get('drops'):
            self.pk['drops'].clear()
        packets+=map_objects.tick(self,now)
        if self.geometry.id == 40002 and not self.pk['finished']:
            from bangbang.gameplay.modes.world_boss.mode import tick as world_boss_tick
            packets+=world_boss_tick(self,now)
        if self.geometry.id in PVE_MAPS and not self.pk['finished']:
            from bangbang.gameplay.modes.pve.pve_rules import tick as pve_tick
            packets+=pve_tick(self,now)
        if self.geometry.id in (4,12,14,17,21,30,40,34,35,36,50,70,169,174) and not self.pk['finished'] and not self.disable_map_buffs:
            quicksand = _quicksand_map_mod or _get_quicksand_map()
            for actor in self.actors.values():packets+=quicksand.apply_bonuses(actor,now)
            packets+=map_objects.air_drop_tick(self,now)
        if self.geometry.id in (12,14,50,169,174) and not self.pk['finished']:
            packets+=(_base_mode_mod or _get_base_mode()).tick(self,now)
        if self.geometry.id in (30,40) and not self.pk['finished']:
            from bangbang.gameplay.modes.pvp.death_mode import hazard_tick
            packets+=hazard_tick(self,now)
        if self.geometry.id in (35,40) and not self.pk['finished']:
            from bangbang.gameplay.maps.map_portals import tick as portal_tick
            packets+=portal_tick(self,now)
        if self.geometry.id==21 and not self.pk['finished']:
            from bangbang.gameplay.maps.lightning_map import tick as lightning_tick
            packets+=lightning_tick(self,now)
        if self.geometry.id==1 and not self.pk['finished']:
            from bangbang.gameplay.maps.maya_map import tick as maya_tick
            packets+=maya_tick(self,now)
        if self.geometry.id==170 and not self.pk['finished']:
            packets+=(_quicksand_map_mod or _get_quicksand_map()).tick(self,now)
        if self.geometry.id in (7,9,10,37,170) and not self.pk['finished']:
            from bangbang.gameplay.modes.pvp.occupy_rules import tick as flag_tick
            packets+=flag_tick(self,now)
        if self.geometry.id==70 and not self.pk['finished']:
            from bangbang.gameplay.modes.pvp.escort_mode import tick as escort_tick
            packets+=escort_tick(self,now)
        if self.geometry.id in (20,36) and not self.pk['finished']:
            from bangbang.gameplay.modes.pvp.cow_objectives import tick as cow_tick
            packets+=cow_tick(self,now)
        if self._is_happy_ffa and not self.pk['finished']:
            packets+=(_happy_mode_mod or _get_happy_mode()).tick(self,now)
        if self.entertainment_mode == 'fireball' and not self.pk['finished']:
            packets+=(_fireball_mode_mod or _get_fireball_mode()).tick(self,now)
        if self.pk.get('battle_quest') and not self.pk['finished']:
            packets+=(_battle_quests_mod or _get_battle_quests()).tick(self,now)
        if not self.pk['finished']:self.queue(now+50,self._map_tick)
        return packets

    def _bot_attack(self, now):
        # Stationary test opponent. Uses the same normal attack as a player.
        bot, target = self.bot, self.player
        packets = []
        if bot.alive and target.alive and not target.is_untargetable() and not bot.blocked('attack', now):
            start, dest = bot.position_at(now), target.position_at(now)
            if (math.dist(start,dest) <= int(bot.stats['nFireRange'])
                    and self.geometry.wall_contact(start,dest) is None):
                packets = bot.cast(0, start, dest, target.id, now)
        self.queue(now+50, self._bot_attack)
        return packets


class TankActions:
    MULTI_SHOT_BASIC_TEMPLATES = ()
    auto_basic = False  # True only while handling a client auto-fire basic.
    SLOT_SKILLS: dict[int, int] = {}
    PERSISTENT_PRESENTATION_BUFFS: frozenset[int] = frozenset()
    HAS_MP_BAR: bool = False
    MAX_MP: int = 0
    BORROWABLE_E: bool = True
    last_skill = 1  # Slot of the last E or R used: Kakashi's tap copies that one.
    UNIVERSAL_INCOMING_REDUCTION: bool = False
    CONTROL_DODGE_CHANCE = 0
    _has_custom_projectile_block: bool = False
    _has_incoming_damage_hook: bool = False
    _has_damage_dealt_hook: bool = False
    noel_box = None
    dora_travel = None
    dracula_ritual = None
    caocao_hostage = None
    _has_map_rect: bool = False
    _buff_cache = None
    _actor_buffs_cache = None
    _speed_cache = None
    _interval_cache = None

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._has_custom_projectile_block = cls.blocks_projectile is not TankActions.blocks_projectile
        cls._has_incoming_damage_hook = cls.modify_incoming_damage is not TankActions.modify_incoming_damage
        cls._has_damage_dealt_hook = cls.on_damage_dealt is not TankActions.on_damage_dealt
        if '_speed' in cls.__dict__:
            orig_speed = cls.__dict__['_speed']
            if not getattr(orig_speed, '_bb_speed_clamped', False):
                def _clamped_speed(self, now, _orig=orig_speed):
                    if getattr(self.arena, 'disable_passives', False) and not self.info.get('npc_template'):
                        return TankActions._speed(self, now)
                    val = _orig(self, now)
                    if val <= 0:
                        return 0
                    return self.clamp_movement_speed(val, now)
                _clamped_speed._bb_speed_clamped = True
                cls._speed = _clamped_speed
        if 'cast' in cls.__dict__:
            orig_cast = cls.__dict__['cast']
            if not getattr(orig_cast, '_bb_cast_guarded', False):
                def _guarded_cast(self, slot, *args, _orig=orig_cast, **kwargs):
                    disabled = getattr(self.arena, 'disabled_slots', ())
                    if disabled and slot in disabled:
                        return []
                    return _orig(self, slot, *args, **kwargs)
                _guarded_cast._bb_cast_guarded = True
                cls.cast = _guarded_cast

    def __init__(self, arena, ident, info, camp, spawn):
        self.arena, self.state, self.clock = arena, getattr(arena,'human_states',{}).get(ident,arena.state), arena.clock
        self.id, self.info, self.camp = ident, info, camp
        self.scene_id = arena.scene_id
        rs = get_arena_ruleset(arena)
        self.stats = tank_stats(info['tank_id'],info['tank_level'],info.get('tank_strength',0))
        from bangbang.gameplay.modifiers.crystal_combat import apply_flat
        from bangbang.ai.loadouts import eligible
        if eligible(ident, info):
            apply_flat(self.stats, info, competitive=rs.competitive_crystals)
            if rs.allow_military_rank:
                from bangbang.services.military_rank import apply_flat as apply_military, equipped as military_equipped
                if military_equipped(ident, info, ruleset=rs):
                    apply_military(self.stats, info, ruleset=rs)
            if rs.allow_guild_passives:
                from bangbang.gameplay.modifiers.guild_combat import apply_passives
                apply_passives(self.stats, info)
            if rs.allow_pve_boosters and info.get('human',ident == 1) and not info.get('npc_template'):
                from bangbang.services.booster_service import apply_flat as apply_booster
                apply_booster(self.stats, info, self.state.get('room', {}), ruleset=rs)
        self.crystal_crits = {}
        self.crystal_heal_at = self.clock() + 5000
        self.position = self.spawn = spawn
        self.motion = None
        self.motion_kind = 0
        self.hp = self.max_hp = D(self.stats['iHp'])
        self.info['hp'] = self.info['max_hp'] = int(self.hp)
        if getattr(self.arena, 'entertainment_mode', None) == 'firepower':
            from bangbang.gameplay.modes.entertainment.firepower_mode import apply_spawn_stats
            apply_spawn_stats(self)
        elif getattr(self.arena, 'entertainment_mode', None) == 'fireball':
            from bangbang.gameplay.modes.entertainment.fireball_mode import on_spawn as fireball_spawn
            fireball_spawn(self.arena, self, self.clock())
        self.generation = 0
        self.forced_until = 0
        self.cooldowns = {0:0, 1:0, 2:0, 10:0}
        self.last_speed = int(self.stats['iSpeed'])
        self.speed_lock = None
        self.buffs = {}
        self.buff_started = {}
        self.buff_stacks = {}
        self.buff_versions = {}
        self.buff_sources = {}
        self.shields = ()
        self.athena_shield = None
        self.stat_loans = {}  # Groot links: signed flat modifiers, never base-stat edits.
        self.heal_window = []  # Rolling 3s actual restored HP entries: [(ts_ms, Decimal), ...].
        self.last_interval = int(self.stats['iFireInterv'])
        self.last_attack = None
        if self.HAS_MP_BAR:
            self.mp = int(self.MAX_MP or self.stats.get('iMp', 0))

    def slot_skill_id(self, slot):
        if getattr(self.arena, 'entertainment_mode', None) == 'fireball':
            if slot == 4:
                from bangbang.gameplay.modes.entertainment.fireball_mode import Q_VARIANT_CONFIG
                return Q_VARIANT_CONFIG.get(getattr(self, 'fireball_q', 'normal'), Q_VARIANT_CONFIG['normal'])['skill_id']
            if slot == 2 and getattr(self, 'fireball_space', None):
                from bangbang.gameplay.modes.entertainment.fireball_mode import SPACE_SKILL_IDS
                sid = SPACE_SKILL_IDS.get(self.fireball_space)
                if sid:
                    return sid
        skill = self.SLOT_SKILLS.get(slot)
        if skill:
            return int(skill)
        col = {0: 'nBullet', 1: 'nSkill1', 2: 'nSkill2', 10: 'nSkill3'}.get(slot)
        if col is None:
            return 0
        try:
            row = table_row_ro('TankBaseTemplate_table.xml', nTankId=self.info['tank_id'])
            return int(row.get(col) or 0)
        except Exception:
            return 0

    def is_multi_shot_basic(self, template):
        if self.MULTI_SHOT_BASIC_TEMPLATES:
            return template in self.MULTI_SHOT_BASIC_TEMPLATES
        base = table_row('TankBaseTemplate_table.xml', nTankId=self.info['tank_id'])
        return template == int(base['nBullet'])

    OPTION_SLOT = 2  # The only skill slot where this tank may receive an option byte, see _cast_input.

    def _cast_input(self, slot, start, dest, target, now, options):
        return [] if options else self.cast(slot,start,dest,target,now)

    def _cooldown(self, slot, changed=False):
        from bangbang.network.combat_codecs import props
        skill = self.slot_skill_id(slot)
        count = -1
        if getattr(self.arena, 'entertainment_mode', None) == 'fireball' and slot == 4:
            count = int(getattr(self, 'fireball_q_charges', 0)) if getattr(self, 'fireball_q', 'normal') != 'normal' else -1
        body = props(skill, slot, count, self.cooldowns.get(slot, 0), 0)
        is_human = bool(self.info.get('human', self.id == 1))
        return (1579, body) if changed and is_human else (1572, body + struct.pack('<I', self.id))

    def resume_slot_overrides(self, slot, now):
        return []

    @classmethod
    def borrowed_e_overrides(cls, slot=1):
        return {}

    def borrowed_form(self, now):
        """The form this tank's E is in, as actor state: Kakashi's copy keeps it."""
        return {}

    def blocks_projectile(self, flight, now):
        return False

    def attack_penetration_pct(self, school, now):
        return self.attr_bonus((34,), now)

    def modify_incoming_damage(self, source, raw, school, basic, now):
        return ()

    def bonus_crit_chance(self, now):
        return _ZERO

    def bonus_lifesteal(self, target, now, *, basic=False, school='physical', reflected=False, periodic=False):
        return _ZERO

    def lifesteal_rate(self, target, rate):
        return rate

    def bonus_healing_received(self, now):
        return _ZERO

    def bonus_true_damage(self, target, now, *, school='physical', basic=False, reflected=False, periodic=False):
        return _ZERO

    def on_damage_dealt(self, target, hit, now, *, school, basic, reflected):
        return []

    @property
    def enemy(self):
        if self.arena.pk:
            now=getattr(self.arena,'event_now',None) or self.clock()
            candidates=[a for a in self.arena.actors.values() if a.camp!=self.camp]
            return min(candidates,key=lambda a:(not a.alive,a.is_untargetable(),math.dist(self.position_at(now),a.position_at(now)),a.id))
        # Preserve the original two-tank target; summons/teammates use enemies.
        if self.id in (1,2):
            return self.arena.actors[3-self.id]
        return next(a for a in self.arena.actors.values() if a.camp!=self.camp)

    @property
    def alive(self):
        return self.hp > _ZERO and self.info.get('in_room',True)

    @property
    def active_buffs(self):
        return self.arena.active_buffs

    def _new_id(self, kind):
        return self.arena.new_id(kind)

    def _skill_event(self, skill, start, dest, target=0, *, ready=0):
        return skill_event(skill,start,dest,target,owner=self.id,ready=ready)

    def _move_event(self, position, speed, kind, owner=None):
        return move_event(position,speed,kind,self.id if owner is None else owner)

    def _queue(self, due, kind, *data):
        if kind=='flight' and data and isinstance(data[0],dict):
            flight=data[0]
            if flight.get('kind')=='bullet' and 'attacker_ap' not in flight:
                # Custom projectile constructors need the same launch snapshot as shoot().
                flight['attacker_ap']=self.combat_stat('iAttack',flight.get('begin',due))
        recap_action = getattr(self.arena, 'recap_action', None)
        if recap_action and recap_action[0] == self.id and kind not in ('respawn', 'unbuff'):
            self.arena.queue(due, self._event, kind, data, recap_action)
        else:
            self.arena.queue(due, self._event, kind, data)

    def tick(self, now=None):
        return self.arena.tick(now)

    def position_at(self, now):
        motion = self.motion
        if motion is None:
            return self.position
        start, dest, begin, end = motion
        if now >= end:
            return dest
        if now <= begin:
            return start
        f = (now - begin) / (end - begin)
        sx, sy = start
        return (round(sx + (dest[0] - sx) * f), round(sy + (dest[1] - sy) * f))

    def _inside(self,pos):
        return self.arena.geometry.inside(pos)

    def _set_motion(self, start, dest, speed, now, kind=0, *, through_water=False):
        if self.effect_blocked():
            dest = start
        start = self.arena.geometry.clamp_tank_position(start)
        dest = self.arena.clip_motion(start,dest,now,through_water=through_water)
        duration = max(1, round(math.dist(start,dest)*1000/speed))
        self.position, self.motion = dest, (start,dest,now,now+duration)
        self.motion_kind = kind
        return duration

    def stop_position(self, now, position=None):
        """A hit/CC can end a wall-crossing dash before its safe endpoint."""
        position = self.position_at(now) if position is None else position
        origin = self.motion[0] if self.motion else position
        return self.arena.clip_motion(origin, position, now, through_water=self.ignores_water_walls(now))

    def ignores_water_walls(self, now):
        return False

    def move_destination(self,start,dest):
        if self.effect_blocked():return start
        return self.arena.clip_motion(start,dest,self.clock())

    def blink_destination(self,start,dest):
        if self.effect_blocked():return start
        now = self.clock()
        water = self.arena.water_rects(now)
        clamped_start = self.arena.geometry.clamp_tank_position(start)
        clipped = self.arena.geometry.clip_tank_motion(start,dest)
        landed = self.arena.geometry.clear_tank_landing(clamped_start,clipped,water)
        if self.arena.geometry.can_walk_to(landed) and rect_contact(landed,landed,water,36-.001) is None:
            return landed
        return self.arena.free_position(landed,now) or self.arena.geometry.nearest_walkable_position(landed,water=water) or start

    def has_buff(self, template, now):
        return self.active_buffs.get((self.id,template),(0,0))[1] > now

    def dark_poison_stacks(self, now):
        """Live Dark Knight poison stacks on this actor; 0 once the poison expired."""
        return max((self.buff_stacks.get(t,1) for t in DARK_POISON_BUFFS if self.has_buff(t,now)), default=0)

    def effect_blocked(self):
        return self.in_stasis()

    def in_stasis(self):
        # A passive state check must not consume active counters such as fog.
        if self.noel_box or self.dora_travel:
            return True
        ab = self.arena.active_buffs
        if not ab:
            return False
        buff = ab.get((self.id, 357402))
        if buff is None:
            return False
        return buff[1] > (self.arena.event_now or self.clock())

    def is_untargetable(self):
        # Allied fog is independent of an actor's own form/stealth state.
        # Do not save/restore it over info['untargetable'] and erase a vanish.
        if self.noel_box or self.dora_travel or self.info.get('untargetable', False):
            return True
        ab = self.arena.active_buffs
        if not ab:
            return False
        sid = self.id
        b357 = ab.get((sid, 357402))
        b358 = ab.get((sid, 358902))
        if b357 is None and b358 is None:
            return False
        now = self.arena.event_now or self.clock()
        if b357 is not None and b357[1] > now:
            return True
        return b358 is not None and b358[1] > now and 32 not in self.buff_types(now)

    def cc_immune(self, now, *, slow=False):
        return (bool(self.dora_travel) or self.has_buff(311313,now) or self.has_buff(510711,now) or not slow and 54 in self.buff_types(now)
                or self.overlord_resists(now))

    def overlord_resists(self, now):
        """Duong Tien's Ba Vuong: each attack has a 30% chance not to control him.

        Rolled from the attack's own key, so every effect of one hit agrees and
        an AI that only asks neither spends a random number nor learns another answer.
        """
        if not self.has_buff(361621,now):
            return False
        key = repr((getattr(self.arena,'damage_context',None),self.id,self.buff_versions.get(361621),now))
        return int.from_bytes(blake2b(key.encode(),digest_size=4).digest(),'big')%100 < 30

    def is_area_targetable(self):
        # Keep each existing kit's protection policy unless it explicitly opts
        # into area hits while hidden (Stone God's approved burrow rule).
        return not self.is_untargetable()

    def _own_buff_rev(self):
        return self.arena._actor_buff_revs.get(self.id, 0)

    def _own_active_buffs(self):
        rev = self._own_buff_rev()
        cached = self._actor_buffs_cache
        if cached is not None and cached[0] == rev:
            return cached[1]
        sid = self.id
        own = tuple((t, end) for (owner, t), (_, end) in self.active_buffs.items() if owner == sid)
        self._actor_buffs_cache = (rev, own)
        return own

    def attr_bonus(self, attributes, now):
        value = (_crystal_combat_mod or _get_crystal_combat()).bonus(self, attributes)
        geom_id = self.arena.geometry.id
        comp_supp = self.arena.ruleset.competitive_supplementary
        for template, end in self._own_active_buffs():
            if geom_id == 40002 and 483 <= template <= 489:
                continue  # World Boss energy is a flat attack bonus plus 5%.
            if 500101 <= template <= 508109 or 510801 <= template <= 510839:
                continue  # Frozen Guild passives are already in base stats.
            if 511601 <= template <= 511609 or template in (MAP_BUFF_FURY, MAP_BUFF_PROTECTION, MAP_BUFF_HASTE, 510610):
                continue  # Handled via explicit V1 combat hooks (never double-counted from XML).
            if end<=now or template in (416412,416413,416415,416416,388112,336106,344207,358923,305110,305111,305112,305314,381203,381204,391103,391104,391105,330122):
                continue  # Borrowed values are in stat_loans, these buffs show stacks.
            if template == 334111 and 2 in attributes and self.buff_stacks.get(template, 0) >= 4:
                value -= D('.2')  # Phoenix's fourth burn tier weakens both armor types.
                continue
            if comp_supp and template in (510901, 510911):
                if (4 if template == 510901 else 5) in attributes:
                    value += D('.2')  # V1 Empower: +20% instead of legacy +30%.
                continue
            row = _buff_row(template)
            attribute = 10 if template==358607 else int(row.get('nTypeParam',0))
            if row.get('nEffectType')=='201' and attribute in attributes:
                amount = D(row.get('fEffectValA','0'))+D(row.get('iStackAdd','0'))*(self.buff_stacks.get(template,1)-1)
                if row.get('fTimeEffectValA') and int(row.get('iCoolTime',0))>0:
                    changed = amount+D(row['fTimeEffectValA'])*((now-self.buff_started[template])//int(row['iCoolTime']))
                    amount = max(D(0),changed) if amount>0 else min(D(0),changed)
                value += amount
        return value

    def combat_stat(self, key, now):
        attrs = {'iAttack':(1,4), 'iEgAtk':(1,5), 'iArmor':(2,6),
                 'iEgArmor':(2,7), 'iCentesis':(3,8), 'iEgCtsis':(3,9)}
        value = D(self.stats[key])*(1+self.attr_bonus(attrs[key],now))
        if self.arena.geometry.id == 40002 and key in ('iAttack','iEgAtk'):
            from bangbang.gameplay.modes.world_boss.mode import energy_level, ENERGY_FLAT
            energy = energy_level(self,now)
            if energy:
                value += D(ENERGY_FLAT[energy]) + D(self.stats[key])*D('.05')
        value += sum((link['values'].get(key,D(0)) for link in self.stat_loans.values()
                      if link['end']>now and self.has_buff(link['armor_buff' if key in ('iArmor','iEgArmor') else 'attack_buff'],now)),D(0))
        value*=(_guild_combat_mod or _get_guild_combat()).weaken_factor(self,attrs[key],now)
        return max(D(0),value) if key not in ('iArmor','iEgArmor') else value

    def fire_interval(self, now):
        rev = self._own_buff_rev()
        i_fire = self.stats['iFireInterv']
        cached = self._interval_cache
        if cached is not None and cached[0] == rev and cached[1] == i_fire and now < cached[2]:
            return cached[3]
        min_end = 2**63 - 1
        time_decay = False
        for template, end in self._own_active_buffs():
            if end <= now:
                continue
            if end < min_end:
                min_end = end
            if not (500101 <= template <= 508109 or 510801 <= template <= 510839 or 511601 <= template <= 511609 or template in (MAP_BUFF_FURY, MAP_BUFF_PROTECTION, MAP_BUFF_HASTE)):
                row = _buff_row(template)
                attribute = 10 if template == 358607 else int(row.get('nTypeParam', 0))
                if row.get('nEffectType') == '201' and attribute == 10 and row.get('fTimeEffectValA') and int(row.get('iCoolTime', 0)) > 0:
                    time_decay = True
                    break
        weaken_factor = (_guild_combat_mod or _get_guild_combat()).weaken_factor
        base_fire = int(i_fire)
        if base_fire <= 0:
            val = 1
        else:
            mult = (1 + self.attr_bonus((10,), now)) * weaken_factor(self, (10,), now)
            capped_mult = min(D('2'), max(D('.01'), mult))
            min_interval = max(1, (base_fire + 1) // 2)  # 200% attack speed cap: ceil(base / 2)
            val = max(min_interval, int((D(base_fire) / capped_mult).to_integral_value(rounding='ROUND_CEILING')))
        if self.arena._is_firepower and base_fire > 0:
            val = min(val, (_firepower_mode_mod or _get_firepower_mode()).fire_interval_override(base_fire))
        if not time_decay:
            self._interval_cache = (rev, i_fire, min_end, val)
        return val

    def projectile_blocked(self, target, now):
        if target._has_custom_projectile_block and target.blocks_projectile(getattr(self.arena, 'current_flight', None), now):
            return True
        tid = target.info['tank_id']
        if tid == 10000115 and target.dodge_projectile(now):return True
        if not target.buff_started:return False
        if target.has_buff(332206,now):
            flight=getattr(self.arena,'current_flight',None)
            if flight and flight.get('basic'):return True
        if tid in (10000111,10000055) and target.has_buff(386111,now):
            flight=getattr(self.arena,'current_flight',None)
            if flight and target.reflect_projectile(flight,now):return True
        if target.has_buff(351401,now):
            flight=getattr(self.arena,'current_flight',None)
            if flight and hasattr(target,'parries') and not target.parries(flight,now):
                return False
            if flight:
                target.reflect_projectile(flight,now)
            return True
        return any(target.has_buff(t,now) for t in (323401,382121,334212,341401,318402))

    def projectile_targetable(self,flight,target,now):
        return not target.is_untargetable()

    def cleanse(self, now):
        packets = []
        for template, _ in list(self._own_active_buffs()):
            if (_buff_row(template).get('iAspect')=='-1'
                    or template in (344207,344211,368305,368405) and self.buff_sources.get(template)!=self.id):
                packets.extend(self.remove_buff(template,now))
        # Naruto's approved hit counter survives CC immunity, independently
        # of the slow's presentation, but is still a cleansable enemy mark.
        for actor in self.arena.actors.values():
            # Summons retain their owner's tank ID for visuals/stats, but do
            # not own that tank's kit (including expired Kakashi wood).
            if actor.info.get('npc_template'):
                continue
            if actor.info['tank_id']==10000044:
                packets.extend(actor.clear_clone_hits(self))
            if actor.info['tank_id']==10000055:
                for view in actor.borrowed_views(current=False):
                    if view._session['tank']==10000044:
                        packets.extend(view.clear_clone_hits(self))
            if actor.info['tank_id']==10000057:
                if actor.link and self.id in (actor.id,actor.link['target']):packets.extend(actor._end_link(now,True))
                packets.extend(actor.clear_loans(self,now))
        return packets

    def add_object(self, template, position):
        ident = self._new_id(4)
        body = struct.pack('<IIhhiBiIiH',ident,template,*(round(v) for v in position),0,self.camp,0,self.id,0,0)
        self.arena.objects[ident] = body.hex()
        return ident,(1556,struct.pack('<I',self.scene_id)+body)

    def remove_object(self, ident, *, destroyed=False):
        if self.arena.objects.pop(ident,None) is None:
            return []
        vector = {'removed' if destroyed else 'expired_bullets':(struct.pack('<I',ident),)}
        return [scene(**vector)]

    @staticmethod
    def defense_buff(template):
        row = _buff_row(template)
        if template in (350302,367406,368302,314101,383323,381307):
            return True
        return (row.get('nEffectType')=='201' and int(row.get('nTypeParam',0)) in (2,6,7)
                and D(row.get('fEffectValA','0'))>0) or template in (331224,363309,304302,304312,307303,323122,321302,322214,322305,338105,338306,364303,365403,380147,380401,311312,347104,347303,339204,339113,318202,336401,336503,344110,344113,335315,8190103,8190421,8190422,356112,*range(328231,328236),*range(316311,316315),*range(316321,316325),*range(316331,316335))

    def strip_defenses(self, now):
        packets = []
        for (owner,template) in list(self.active_buffs):
            if owner==self.id and self.defense_buff(template):
                packets.extend(self.remove_buff(template,now))
        return packets

    def buff_types(self, now):
        rev = self._own_buff_rev()
        cached = self._buff_cache
        if cached is not None and cached[0] == rev and now < cached[1]:
            return cached[2]
        active = []
        min_end = 2**63 - 1
        for t, end in self._own_active_buffs():
            if end > now:
                active.append(t)
                if end < min_end:
                    min_end = end
        try:
            res = active_buff_effect_types(active)
        except ValueError:
            res = {int(_buff_row(t)['nEffectType']) for t in active}
        self._buff_cache = (rev, min_end, res)
        return res

    def clamp_movement_speed(self, speed, now=None):
        """Keep movement within 30–180% of base speed, or 25–180% during Zoro’s slow."""
        if speed <= 0:
            return 0
        base_speed = int(self.stats.get('iSpeed', 0))
        if base_speed <= 0:
            return 0
        lo = max(1, (base_speed * 30 + 50) // 100)
        hi = (base_speed * 180 + 50) // 100
        val = int(speed)
        if val < lo and self.has_buff(351303, self.clock() if now is None else now):
            lo = max(1, (base_speed * 25 + 50) // 100)
        return lo if val < lo else hi if val > hi else val

    def _speed(self, now):
        if self.in_stasis() or (getattr(self,'dracula_ritual',None) or getattr(self,'caocao_hostage',None)) or 36 in self.buff_types(now):
            # SelfTank movement uses S1560/selfSpeed, not the root buff alone.
            return 0
        rev = self._own_buff_rev()
        i_speed = self.stats['iSpeed']
        cached = self._speed_cache
        if cached is not None and cached[0] == rev and cached[1] == i_speed and now < cached[2]:
            return cached[3]
        base_speed = int(i_speed)
        if base_speed <= 0:
            self._speed_cache = (rev, i_speed, 2**63 - 1, 0)
            return 0
        bonuses, slows = [float((_crystal_combat_mod or _get_crystal_combat()).bonus(self, (11,)))], []
        flat = 0
        min_end = 2**63 - 1
        can_cache = True
        map_buffs_on = not self.arena.disable_map_buffs
        for template, end in self._own_active_buffs():
            if end <= now:
                continue
            if end < min_end:
                min_end = end
            if 500101 <= template <= 508109 or 510801 <= template <= 510839 or 511601 <= template <= 511609 or template in (MAP_BUFF_FURY, MAP_BUFF_PROTECTION, MAP_BUFF_HASTE):
                continue
            if template == 30106:
                if map_buffs_on:
                    bonuses.append(0.25)  # V1 map speed pickup: +25% MS instead of flat +72.
                continue
            row = _buff_row(template)
            source=self.arena.actors.get(self.buff_sources.get(template))
            if (template==50347 and source and row.get('nEffectType')=='201'
                    and row.get('nTypeParam')=='11' and row.get('iValType')=='1'):
                from bangbang.gameplay.modes.pve.pve_dooku import enabled as local_dooku_enabled
                if local_dooku_enabled(source):
                    # Dooku's native slow is flat -110, not -11000%. Scope
                    # this to the new-run source; legacy and other buffs keep
                    # their established speed aggregation and expiry rules.
                    flat+=float(row.get('fEffectValA',0))
                    continue
            if (template==247 and self.info.get('pve_npc') or template==50311 and source
                    and source.info.get('pve_npc') and getattr(source,'shot_skill',0)==1000065):
                flat-=min(100,base_speed)
                continue  # Source-approved flat slow of shield/nuclear PvE NPCs.
            if template in (391103,391104,391105,330122):continue  # V1 uses the explicit linear missing-HP bonus.
            if row.get('nEffectType')=='201' and (row.get('nTypeParam')=='11' or template==381203) and template!=358607:
                value = float(row.get('fEffectValA',0))
                value += float(row.get('iStackAdd',0))*(self.buff_stacks.get(template,1)-1)
                if template==310122:
                    value=-.4
                if template==341212:
                    value=-.3*min(2,self.buff_stacks.get(template,1))
                if template==384223:
                    value=-.5
                if template==362107:
                    value=-.5  # Q41: seven skill hits, constant slow for two seconds.
                if template==350112:
                    value=.05*self.buff_stacks.get(template,1)  # Q35, not the old 10% speed.
                if template not in (362107,384223) and row.get('fTimeEffectValA') and int(row.get('iCoolTime',0))>0:
                    can_cache = False
                    changed = value+float(row['fTimeEffectValA'])*\
                              ((now-self.buff_started[template])//int(row['iCoolTime']))
                    value = max(0,changed) if value>0 else min(0,changed)
                (slows if value < 0 else bonuses).append(value)
        raw_speed = round(max(0,base_speed*max(0,1+sum(bonuses)+min(slows,default=0))+flat)*float((_guild_combat_mod or _get_guild_combat()).weaken_factor(self,(11,),now)))
        res = self.clamp_movement_speed(max(1, raw_speed), now)
        if can_cache:
            self._speed_cache = (rev, i_speed, min_end, res)
        return res

    def blocked(self, action, now):
        if self.arena.geometry.id == 40002:
            from bangbang.gameplay.modes.world_boss.mode import beam_active
            if beam_active(self,now):return True
        if not self.alive or self.in_stasis() or (getattr(self,'dracula_ritual',None) or getattr(self,'caocao_hostage',None)):
            return True
        types = self.buff_types(now)
        forced_basic = action=='attack' and getattr(self.arena,'forced_basic_actor',None)==self.id
        charm = any(self.has_buff(t,now) and _buff_row(t)['nEffectType']=='62'
                    and not (forced_basic and t==314304) for t in self.buff_started) if forced_basic else 62 in types
        if 30 in types or charm:  # stun/knockup or server-controlled charm
            return True
        if action=='attack' and self.has_buff(320311,now):
            return True
        return action=='move' and (now < self.forced_until or 36 in types)

    def break_cast_stealth(self, now, stealth_version):
        from bangbang.gameplay.modifiers.guild_combat import break_stealth
        packets = []
        if self.has_buff(510501,now) and self.buff_versions.get(510501)==stealth_version:
            packets.extend(break_stealth(self,now))
        for template in (358902,30105):
            if self.has_buff(template,now):
                packets.extend(self.remove_buff(template,now))
        return packets

    def skill_sealed(self, slot, now):
        if slot in getattr(self.arena, 'disabled_slots', ()):
            return True
        if self.arena.geometry.id == 40002:
            from bangbang.gameplay.modes.world_boss.mode import beam_active
            if beam_active(self,now):return True
        if self.in_stasis() or (getattr(self,'dracula_ritual',None) or getattr(self,'caocao_hostage',None)):return True
        if self.has_buff(314303,now) and not (slot==0 and getattr(self.arena,'forced_basic_actor',None)==self.id):
            return True
        # SkillTool.getBanSlots: silence excludes common attack; masks E/Space/R.
        mask = {0:1, 1:2, 2:4, 10:8, 4:16}.get(slot,0)
        if not mask:
            return False
        types = self.buff_types(now)
        if 66 not in types and (slot == 0 or 35 not in types):
            return False
        for template, end in self._own_active_buffs():
            if end <= now:
                continue
            row = _buff_row(template)
            effect = int(row['nEffectType'])
            if effect==66 or effect==35 and slot!=0:
                bits = int(row.get('fEffectValB',0))
                if bits==0 or bits & mask:
                    return True
        return False

    def _buff(self, template, now, owner=None, *, duration=None, stacks=None, refresh=False):
        target = self if owner is None else self.arena.actors[owner]
        if not target.alive or target.in_stasis():
            return []
        try:
            row = table_row('BuffTemplate_table.xml',nBuffId=template)
        except ValueError:
            fallback = _V1_FALLBACK_BUFFS.get(template)
            if fallback is None:
                raise
            row = dict(fallback)
        if template in _STACK_CAP_OVERRIDES:
            row = dict(row, iStackCount=_STACK_CAP_OVERRIDES[template])
        if target.reject_buff(row,self,now):
            return []
        effect = int(row['nEffectType'])
        harmful = (self.id != target.id) if self.arena._is_happy_ffa else (self.camp != target.camp)
        is_cc = effect in (30,35,36,39,62,66,88) or template in (357402,381203) or (effect==201 and row.get('nTypeParam')=='11' and D(row.get('fEffectValA','0'))<0)
        silence_chu_channel = (effect in (35,66) and (not int(row.get('fEffectValB',0)) or int(row.get('fEffectValB',0)) & 8)
                               and target.info['tank_id']==10000112 and target.channel)
        if harmful and is_cc and not silence_chu_channel and target.cc_immune(now,slow=effect==201):
            return []
        if harmful and is_cc and target.CONTROL_DODGE_CHANCE and self.arena.rng.random() < target.CONTROL_DODGE_CHANCE:
            return []
        if self.defense_buff(template) and (target.has_buff(416315,now) or target.has_buff(416323,now)):
            return []
        duration = int(row['iPersistTime']) if duration is None else duration
        if harmful and is_cc and duration>0 and target.has_buff(357103,now):
            duration = round(duration*1.25)
        if harmful and is_cc and duration>0 and target.has_buff(323402,now):
            duration = round(duration*.5)
        if harmful and is_cc and duration>0 and target.has_buff(321304,now):
            duration = round(duration*.5)
        if harmful and is_cc and duration>0 and target.has_buff(326316,now):
            duration = round(duration*.25)
        if harmful and is_cc and duration>0 and target.has_buff(365404,now):
            duration = round(duration*.7)
        if harmful and is_cc and duration>0 and target.has_buff(308603,now):
            duration = round(duration*.5)
        if harmful and is_cc and duration>0 and target.has_buff(356111,now):
            duration = round(duration*.5)
        if harmful and is_cc and duration>0 and target.has_buff(318117,now):
            duration = round(duration*.75)
        if harmful and is_cc and duration>0 and target.has_buff(361621,now):
            duration = round(duration*.75)  # Duong Tien's Ba Vuong.
        if harmful and is_cc and duration>0 and target.has_buff(391308,now):
            duration=round(duration*.75)
        if harmful and is_cc and duration>0 and target.has_buff(367407,now):
            duration = round(duration*.5)
        if harmful and is_cc and duration>0:
            duration = target.incoming_cc_duration(row, effect, template, duration, now)
        if harmful and is_cc and duration>0 and self.arena._is_firepower:
            duration = (_firepower_mode_mod or _get_firepower_mode()).cc_duration_override(duration)
        end = now+duration if duration>=0 else 2**63-1
        ident = self._new_id(6)
        key = target.id, template
        packets = []
        if stacks is None:
            stacks = min(6 if template==327113 else int(row.get('iStackCount',1)),target.buff_stacks.get(template,0)+1) if target.has_buff(template,now) else 1
        else:
            cap = DARK_POISON_MAX_STACKS if template in DARK_POISON_BUFFS else int(row.get('iStackCount',1))
            stacks = max(1,min(cap,stacks))
        reuse=(refresh and target.has_buff(template,now) and target.buff_sources.get(template)==self.id
               and target.buff_stacks.get(template)==stacks)
        if reuse:
            ident=self.active_buffs[key][0]
        elif key in self.active_buffs:
            packets.append((1559,struct.pack('<II',target.id,self.active_buffs[key][0])))
        target.buff_stacks[template] = stacks
        target.buff_versions[template] = target.buff_versions.get(template,0)+1
        target.buff_started[template] = now
        target.buff_sources[template] = self.id
        self.active_buffs[key] = ident, end
        if harmful and is_cc and duration != 0:
            battle_recap.record_control(target, self, template, effect, duration, now)
            if self.arena.pk:
                (_pk_rules_mod or _get_pk_rules()).honors.controlled(self.arena, target, self, duration, now, slow=effect==201)
        elif not harmful and self.id != target.id and self.arena.pk:
            (_pk_rules_mod or _get_pk_rules()).honors.buffed(self.arena, target, self, now)
        self.arena._buff_rev = getattr(self.arena, '_buff_rev', 0) + 1
        revs = getattr(self.arena, '_actor_buff_revs', None)
        if revs is not None:
            revs[target.id] = revs.get(target.id, 0) + 1
        if duration>=0:
            self._queue(end,'unbuff',key,ident)
        if not reuse:
            packets.append((1558,struct.pack('<IIIBII',target.id,template,ident,stacks,self.id,duration & 0xffffffff)))
        elif human(target):
            # Native S1581 only updates the local buff timer/stack. Remote
            # buffs have no client timer; leave their existing visual intact.
            packets.append(private(target,(1581,struct.pack('<IIB',ident,duration & 0xffffffff,stacks))))
        if effect in (30,36) or template==357402:
            target.position, target.motion = target.stop_position(now), None
            packets.append(scene(moves=(move_event(target.position,0,5,target.id),)))
            if effect == 30 or template==357402:
                packets.extend(target.interrupt(now,stun=True) if effect==30 and target.info['tank_id']==10000115 else target.interrupt(now))
        packets.extend(target.sync_speed(now))
        received_control = effect in (30,36) or (effect in (35,66)
            and (not int(row.get('fEffectValB',0)) or int(row.get('fEffectValB',0)) & 8))
        if not getattr(self.arena, 'disable_passives', False) and harmful and (received_control or (target.info['tank_id'] in (10000106,10000111,10000054,10000057,10000080,10000091,10000115,10000055) and effect in (35,66))):
            packets.extend(target.on_control(self,template,now))
        cc_enemy = (self.id != target.id) if self.arena._is_happy_ffa else (self.camp != target.camp)
        if harmful and is_cc and cc_enemy and hasattr(self.arena, '_quest_metrics'):
            qm = self.arena._quest_metrics.setdefault(self.id, {})
            qm['cc_count'] = qm.get('cc_count', 0) + 1
        return packets

    def sync_speed(self, now):
        if type(self)._speed is TankActions._speed and type(self).fire_interval is TankActions.fire_interval:
            rev = self._own_buff_rev()
            sc = self._speed_cache
            ic = self._interval_cache
            if (sc is not None and ic is not None
                    and sc[0] == rev and ic[0] == rev
                    and sc[1] == self.stats['iSpeed'] and ic[1] == self.stats['iFireInterv']
                    and now < sc[2] and now < ic[2]
                    and sc[3] == self.last_speed and ic[3] == self.last_interval
                    and self.speed_lock is None
                    and not self.in_stasis()
                    and not self.dracula_ritual
                    and not self.caocao_hostage):
                return []
        speed = 0 if self.in_stasis() or (self.dracula_ritual or self.caocao_hostage) else self._speed(now)
        packets = []
        if speed != self.last_speed:
            self.last_speed = speed
            if speed==0 and self.alive:
                # SelfTank.moveEndHandle chains held walking without canMove().
                # A zero-speed attribute alone can run 24-unit steps to a wall.
                # S1554 itself retries the held key, so lock that retry first.
                if 45 not in self.buff_types(now):
                    packets.extend(self._buff(50353,now))
                    self.speed_lock=self.active_buffs.get((self.id,50353),(None,))[0]
                pos=self.position_at(now)
                if (self.motion and not self.motion_kind and self.forced_until>now
                        and self.motion[3]>now):
                    # A forced kind0 push is not ordinary grid walking. Keep
                    # the existing stop policy, but retain its safe origin.
                    pos=self.stop_position(now)
                packets.append(stop_move(self.scene_id,self.id,pos))
                if self.motion and self.motion_kind and self.motion[3]>now:
                    # Some kits report walking speed zero after starting a dash.
                    # Stop the old tween, then resume just its remaining path.
                    start,dest,begin,end=self.motion
                    velocity=max(1,round(math.dist(start,dest)*1000/max(1,end-begin)))
                    packets.append(scene(moves=(self._move_event(dest,velocity,self.motion_kind),)))
                elif self.motion:
                    self.position,self.motion=pos,None
            packets.append((1560,struct.pack('<IBi',self.info['acct_id'],1,speed)))
        if speed>0 and self.speed_lock and (not self.motion or self.motion[3]<=now):
            ident,self.speed_lock=self.speed_lock,None
            if self.active_buffs.get((self.id,50353),(None,))[0]==ident:
                # Removing BUT_AUTO_MOVE immediately calls onMoveEnd on Flash.
                # Its walking speed must already be positive before unlocking.
                packets.extend(self.remove_buff(50353,now))
        interval = self.fire_interval(now)
        if interval!=self.last_interval:
            self.last_interval = interval
            packets.append((1560,struct.pack('<IBi',self.info['acct_id'],4,interval)))
        return packets

    def _hp_packet(self, owner, hp):
        return scene(hp=(struct.pack('<Ii',owner,math.ceil(hp)),))

    def remove_buff(self, template, now, *, expired=False):
        old = self.active_buffs.pop((self.id,template),None)
        if old is not None:
            self.arena._buff_rev = getattr(self.arena, '_buff_rev', 0) + 1
            revs = getattr(self.arena, '_actor_buff_revs', None)
            if revs is not None:
                revs[self.id] = revs.get(self.id, 0) + 1
        if not expired:
            self.buff_versions[template] = self.buff_versions.get(template,0)+1
        self.buff_started.pop(template,None)
        self.buff_stacks.pop(template,None)
        self.shields = tuple(s for s in self.shields if s.shield_id!=str(template))
        packets = ([(1559,struct.pack('<II',self.id,old[0]))] if old else [])+self.sync_speed(now)
        if template==323301:
            for dependent in (323302,323303):
                packets.extend(self.remove_buff(dependent,now))
        if template==311201:
            for dependent in (311202,311203,311204):
                packets.extend(self.remove_buff(dependent,now))
        if template==359201:
            self.athena_shield = None
        if template==30101:self.map_shield_hits=0
        if template==30102:
            for dependent in (30108,30109):packets.extend(self.remove_buff(dependent,now))
        return packets

    def shield_packet(self, now):
        amount = sum(D(s.remaining) for s in self.shields if s.expires_ms>now)
        return scene(shields=(struct.pack('<Ii',self.id,math.ceil(amount)),))

    def add_shield(self, template, amount, now, *, caster=None, duration=None):
        if not self.alive or self.in_stasis():
            return []
        if self.has_buff(382213,now):
            return []  # Hikari E explicitly blocks received shields and healing.
        if self.has_buff(321114,now):
            amount *= D('.5')  # Pikachu explicitly reduces received shields too.
        if self.has_buff(375309,now):
            amount *= D('.5')  # Panther's original debuff explicitly covers shields.
        if self.has_buff(376421,now):
            amount *= D('.5')  # User: Sniper Space reduces both healing and shields.
        if self.has_buff(356322,now):
            amount *= D('.5')
        if self.has_buff(361112,now):
            amount *= D('.7')
        previous_version = self.buff_versions.get(template)
        packets = (caster or self)._buff(template,now,self.id,duration=duration)
        if self.buff_versions.get(template) == previous_version:
            return packets  # A rejected buff must not create/refresh shield HP.
        end = self.active_buffs[(self.id,template)][1]
        active_others = tuple(s for s in self.shields if s.expires_ms > now and s.shield_id != str(template))
        capped = cap_shield_amount(max(_ZERO, D(amount)), active_others, self.max_hp, now, replace_id=str(template))
        if capped > _ZERO:
            self.shields = active_others + (Shield(str(template), capped, expires_ms=end),)
            if hasattr(self.arena, '_quest_metrics'):
                qm = self.arena._quest_metrics.setdefault(self.id, {})
                qm['shield_gains'] = qm.get('shield_gains', 0) + 1
        else:
            self.shields = active_others
        return packets+[self.shield_packet(now)]

    def restore_hp(self, amount, now, source=None):
        # source: the tank that heals. Only needed when it heals somebody else.
        if not self.alive or self.in_stasis():
            return []  # Heal/late lifesteal cannot resurrect a dead tank.
        rs = self.arena.ruleset
        wounds = []
        if self.has_buff(510610, now):
            if rs.competitive_supplementary:
                wounds.append(D('.6'))  # V1 Guild Bleed wound: 60% instead of 100%.
            else:
                return []  # Legacy PvE Guild wound: 100%.
        if self.has_buff(510901, now):
            amount *= D('1.2') if rs.competitive_supplementary else D('1.3')
        # Burn and poison share one 30% wound pool, never one copy per stack.
        # Dark Knight poison scales 10%/stack (50% at 5) inside the same pool.
        poison_wound = D('.3') if any(self.has_buff(t,now) for t in (*range(343111,343121),364102,364105,364106,364107,334111,368102,368311,305301,*range(380121,380126))) else _ZERO
        poison_wound = max(poison_wound, D('.1')*self.dark_poison_stacks(now))
        if self.buff_stacks.get(334111, 0) >= 4 and self.has_buff(334111, now):
            poison_wound = max(poison_wound, D('.5'))  # Upgrade the shared wound, never stack it.
        if poison_wound > _ZERO:
            wounds.append(poison_wound)
        result = heal(amount*max(_ZERO,1+self.attr_bonus((21,),now)+self.bonus_healing_received(now)),self.hp,self.max_hp,
                      wound_reductions=wounds)
        if getattr(self,'ledger',None):return self.defer_heal(result.potential_heal,now)
        if result.effective_heal <= _ZERO:
            return []
        # Phase 4 rolling 3s healing cap (70% max HP of actual restored HP, never overheal).
        self.heal_window, remaining_budget = heal_window_remaining(self.max_hp, self.heal_window, now)
        allowed_heal = min(result.effective_heal, remaining_budget)
        if allowed_heal <= _ZERO:
            return []
        before_hp = self.hp
        packets = self.commit_hp(min(self.max_hp, before_hp + allowed_heal), now)
        actual_restored = max(_ZERO, self.hp - before_hp)
        if actual_restored > _ZERO:
            self.heal_window.append((now, actual_restored))
            if source is not None and self.arena.pk:
                (_pk_rules_mod or _get_pk_rules()).honors.healed(self.arena, self, source, actual_restored, now)
        return packets

    def map_haste_cdr(self, now=None):
        """Return Map Haste (30113) CDR fraction (0.15) if active and map buffs are enabled."""
        if getattr(self.arena, 'disable_map_buffs', False):
            return _ZERO
        t = (getattr(self.arena, 'event_now', None) or self.clock()) if now is None else now
        return D('0.15') if self.has_buff(MAP_BUFF_HASTE, t) else _ZERO

    def has_indomitable(self, now):
        """Return True if this actor has active Indomitable buff (511601..511609)."""
        if not self.buff_started:
            return False
        for t, end in self._own_active_buffs():
            if 511601 <= t <= 511609 and end > now:
                return True
        return False

    def indomitable_universal_dr(self, now):
        """Return universal DR factors (reduces true damage too) for this target."""
        return (INDOMITABLE_UNIVERSAL_DR,) if self.has_indomitable(now) else ()

    def indomitable_aura_penalty(self, target, now):
        """Return non-stacking -20% enemy outgoing penalty if attacker is within 240u of an enemy Indomitable caster."""
        if self.camp == target.camp:
            return ()
        holder_ids = self.arena._indomitable_actors()
        if not holder_ids:
            return ()
        self_pos = self.position_at(now)
        actors = self.arena.actors
        for hid in holder_ids:
            holder = actors.get(hid)
            if (holder is not None and holder.alive and holder.camp == target.camp
                    and holder.camp != self.camp and not holder.in_stasis()
                    and holder.has_indomitable(now)
                    and math.dist(self_pos, holder.position_at(now)) <= INDOMITABLE_AURA_RADIUS):
                return (INDOMITABLE_AURA_PENALTY,)
        return ()

    def skill_cooldown(self, duration, slot=None):
        if duration <= 0:
            return 0
        if self.arena._is_firepower:
            return (_firepower_mode_mod or _get_firepower_mode()).cooldown_override(duration, slot)
        if slot == 4:
            return int(duration)  # Supplementary active skills have fixed CD, immune to CDR.
        if slot == 0:
            return int(duration)
        if slot in (1, 2, 10) and hasattr(self, {1: 'e_next_charge', 2: 'space_next_charge', 10: 'r_next_charge'}[slot]):
            return int(duration)
        crystal_combat = _crystal_combat_mod or _get_crystal_combat()
        cd = crystal_combat.cooldown(self, duration, slot)
        if not hasattr(crystal_combat, 'MAP_HASTE_BUFF_ID') and not getattr(crystal_combat, 'APPLIES_MAP_HASTE', False):
            haste = self.map_haste_cdr()
            if haste > _ZERO:
                existing_cdr = max(_ZERO, D(1) - D(cd) / D(duration))
                cd = cooldown_ms(int(duration), (existing_cdr, haste))
        pk = self.arena.pk
        if pk and pk.get('battle_quest_buff'):
            bq_cdr = (_battle_quests_mod or _get_battle_quests()).cdr_bonus(self.arena, self.camp)
            if bq_cdr > _ZERO:
                existing_cdr = max(_ZERO, D(1) - D(cd) / D(duration))
                cd = cooldown_ms(int(duration), (existing_cdr, bq_cdr))
        return clamp_cooldown_floor(int(duration), int(cd))

    def reduce_cooldown(self, slot, delta_ms, now, *, base_ms=None, cast_at=None, allow_full_reset=False):
        """Apply flat CDR to a slot while respecting the 55% effective cooldown floor."""
        if slot == 4:
            return  # Supplementary skills are immune to CDR.
        ready_at = self.cooldowns.get(slot, 0)
        if ready_at <= now:
            return
        reduced = max(now, ready_at - int(delta_ms))
        if not allow_full_reset and base_ms is not None and base_ms > 0:
            floor_ms = clamp_cooldown_floor(int(base_ms), 0, allow_full_reset=False)
            if cast_at is not None:
                min_ready = int(cast_at) + floor_ms
                reduced = min(ready_at, max(reduced, min_ready))
            else:
                reduced = min(ready_at, max(reduced, now + floor_ms))
        self.cooldowns[slot] = reduced

    def _hp_change_packet(self, delta, critical):
        # S1605 styles: physical 0/1, true 2, energy 3/4 (normal/critical).
        # Keep the native 13-byte record and use only the resolved HP delta.
        credit = getattr(self, 'damage_credit', None)
        style = 0
        if delta < 0:
            school = getattr(self, 'damage_school', None)
            if school == 'true':
                style = 2
            else:
                style = (3 if school == 'energy' else 0) + int(bool(critical))
        return 1605, struct.pack('<HIiBI', 1, self.id, delta, style, credit[0] if credit else self.id)

    def commit_hp(self, hp, now, *, critical=False):
        if self.arena.pk and self.arena.pk['finished']:return []
        # Level/form max HP can have more precision than the 0.001 HP ledger.
        # Rounding a full heal upwards must never exceed that actual ceiling:
        # missing-HP skills (e.g. Quan Vu execute) would then request a negative heal.
        before, self.hp = self.hp, min(self.max_hp, quantize(hp))
        self.info['hp'] = math.ceil(self.hp)
        delta=math.ceil(self.hp)-math.ceil(before)
        credit=getattr(self,'damage_credit',None)
        packets = [self._hp_change_packet(delta, critical)] if delta else []
        packets.append(self._hp_packet(self.id,self.hp))
        if self.arena.pk:
            (_pk_rules_mod or _get_pk_rules()).record_hp(self.arena,self,before,now)
        battle_recap.record_hp(self, before-self.hp, now, credit)
        if before > 0 and self.hp == 0:
            packets.extend(battle_recap.finish(self, now))
            from bangbang.gameplay.modifiers.battle_levels import reward_death
            packets+=reward_death(self,now)
            self.map_ammo=None
            self.map_ammo_shot=None
            self.map_shield_hits=0
            self.heal_window.clear()
            self.position, self.motion = self.position_at(now), None
            packets.extend(self.interrupt(now))
            removed_any = False
            for key,(ident,end) in list(self.active_buffs.items()):
                if key[0] == self.id and not (end == 2**63 - 1 and key[1] in self.PERSISTENT_PRESENTATION_BUFFS):
                    packets.append((1559,struct.pack('<II',self.id,ident)))
                    del self.active_buffs[key]
                    removed_any = True
            if removed_any:
                self.arena._buff_rev = getattr(self.arena, '_buff_rev', 0) + 1
                revs = getattr(self.arena, '_actor_buff_revs', None)
                if revs is not None:
                    revs[self.id] = revs.get(self.id, 0) + 1
            self.on_death()
            # A death listener can deal secondary damage and create a rescue
            # actor. Notify only the recipients present when this dispatch
            # began; newborns must not receive an earlier death notification.
            if not self.arena.disable_passives:
                for actor in list(self.arena.actors.values()):
                    packets.extend(actor.on_target_death(self,now))
            self.shields = ()
            self.athena_shield = None
            self.buff_started.clear()
            self.buff_stacks.clear()
            packets.append(self.shield_packet(now))
            if self.arena.pk:
                packets.extend((_pk_rules_mod or _get_pk_rules()).death(self.arena,self,now))
            if self.info.get('pve_npc'):
                self.respawn_at=0
                return packets
            if self.arena.geometry.id in (30,40) and not self.info.get('npc_template'):
                self.respawn_at=0
                if human(self):
                    packets.append(private(self,(1588,b'')))
                return packets
            delay=10000 if self.info.get('bomb_cart') else 30000 if self.info.get('robo') or self.info.get('mascot') or self.info.get('totem') else 3000 if self.arena._is_happy_ffa and not self.info.get('npc_template') else 4000 if self.arena.entertainment_mode == 'fireball' and not self.info.get('npc_template') else 5000 if self.arena.pk and not self.info.get('npc_template') else 2000
            if self.arena.geometry.id in (12,14,50,70,169,174) and not self.info.get('npc_template'):
                from bangbang.gameplay.modes.pvp.base_mode import respawn_delay
                delay=respawn_delay(self.arena,now)
            if self.arena._is_firepower and not self.info.get('npc_template'):
                delay=(_firepower_mode_mod or _get_firepower_mode()).respawn_delay_override(delay)
            if (not self.arena.pk or not self.arena.pk['finished']) and not self.info.get('base_robot'):
                self.respawn_at=now+delay
                self._queue(now+delay,'respawn',self.generation)
                if not self.info.get('npc_template'):
                    packets.append((1553,struct.pack('<Ii',self.info['acct_id'],delay)))
        return packets

    def damage_immune(self, school, now, periodic=False):
        if self.arena.geometry.id == 40002:
            from bangbang.gameplay.modes.world_boss.mode import beam_active
            if beam_active(self,now):return True
        return (self.info.get('damage_immune',False)
                               or self.has_buff(511202,now)
                               or now<getattr(self,'pk_safe_until',0)
                               or now<getattr(self,'portal_safe_until',0)
                               or (school=='physical' and self.has_buff(332205,now))
                               or self.has_buff(330132,now)
                               or (school=='true' and self.has_buff(330305,now))
                               or self.has_buff(303136,now)
                               or self.has_buff(386312,now)
                               or self.has_buff(312111,now)
                               or self.has_buff(320101,now)
                               or self.has_buff(326341,now)
                               or self.has_buff(338103,now)
                               or self.has_buff(348202,now)
                               or self.has_buff(353121,now)
                               or self.has_buff(371111,now)
                               or self.has_buff(336108,now) or self.has_buff(336507,now)
                               or self.has_buff(336301,now) or self.has_buff(336311,now)
                               or self.has_buff(344103,now)
                               or self.has_buff(327222,now)
                               or self.has_buff(379202,now) or self.has_buff(379207,now)
                               or (school=='energy' and self.has_buff(333301,now))
                               or (not periodic and self.has_buff(303111,now)))

    def damage(self, raw, now, *, target=None, school='physical', basic=False,
               lifesteal=0, reflected=False, attacker_ap=None, periodic=False,
               ignore_armor=False, inverse_armor=False, hp_swap_loss=0, resolved_damage=None, source_generation=None,
               credit_override=None, allow_friendly=False, critical_handled=False, crystal_vamp=True,
               critical_display=False, ignore_reductions=False, no_proc=False, penetration_bonus=0,
               trigger_bonus_true=True, min_damage=0, finisher=False):
        if self.arena.pk and self.arena.pk['finished']:return [], False
        target = target or self.enemy
        if not allow_friendly and (target.info.get('map_object') or target.info.get('totem') or target.info.get('bomb_cart')) and target.camp==self.camp:return [],False
        if not target.alive or target.in_stasis():
            return [], False
        rs = self.arena.ruleset
        map_buffs_on = not self.arena.disable_map_buffs
        disable_passives = self.arena.disable_passives
        if no_proc:
            critical_handled = True
            crystal_vamp = False
            lifesteal = 0
        armor, pen = ('iArmor','iCentesis') if school=='physical' else ('iEgArmor','iEgCtsis')
        reductions = [D('.5')] if not basic and target.has_buff(331224,now) else []
        if not basic and target.has_buff(510720,now):
            reductions.append(D('.3') if rs.competitive_supplementary else D('.5'))
        if map_buffs_on and target.has_buff(MAP_BUFF_PROTECTION, now):
            reductions.append(D('.2'))  # V1 Map Protection buff: 20% incoming DR.
        if target.info.get('bomb_cart') and target.escorted(now):reductions.append(D('.9'))
        if not basic and getattr(target,'skill_damage_multiplier',1)!=1:
            reductions.append(1-D(str(target.skill_damage_multiplier)))
        if target.has_buff(330305,now):reductions.append(D('.99'))
        if self.has_buff(381204,now):reductions.append(D('.25'))
        if target.has_buff(381307,now):reductions.append(D('.25'))
        if not basic and target.has_buff(384101,now):
            reductions.append(D('.6')*(1-target.hp/target.max_hp))
        if target.has_buff(384205,now):reductions.append(D('.25'))
        if target.has_buff(383323,now):
            reductions.append(D('.1')*target.buff_stacks.get(383323,1))
        if self.has_buff(383404,now) and self.buff_sources.get(383404)==target.id:
            reductions.append(D('.25'))
        if basic and target.has_buff(358915,now):reductions.append(D('.15'))
        if self.has_buff(358923,now):reductions.append(D('.3'))
        if school=='energy' and target.has_buff(363309,now):
            reductions.append(D('.5'))
        if target.has_buff(304302,now):
            reductions.append(D('.5'))
        if not basic and target.has_buff(304312,now):
            reductions.append(D('.25'))
        if target.has_buff(307303,now):
            reductions.append(D('.25'))  # User chose description/V1 over raw .5.
        if basic and target.has_buff(323122,now):
            reductions.append(D('.25'))
        if target.has_buff(321302,now):
            reductions.append(D('.5'))
        if target.has_buff(322214,now):
            reductions.append(D('.25'))
        if target.has_buff(322305,now):
            reductions.append(D('.5'))  # User: all damage, not only skills.
        if not basic and target.has_buff(325202,now):
            reductions.append(D('.5'))
        if target.has_buff(325605,now):
            reductions.append(D('.5'))
        if target.has_buff(334252,now):
            reductions.append(D('.5'))
        if target.has_buff(310203,now):
            reductions.append(D('.5'))
        if target.has_buff(341313,now):
            reductions.append(D('.3'))
        if not basic and target.has_buff(342403,now):
            reductions.append(D('.5'))
        if not basic and target.has_buff(352504,now):
            reductions.append(D('.5'))
        if any(target.has_buff(t,now) for t in (374126,374207,374315,374412)):
            reductions.append(D('.75'))
        if target.has_buff(377122,now) and not target.has_buff(377325,now):
            reductions.append(D('.5'))
        if target.has_buff(339204,now):
            reductions.append(D('.25'))
        if not basic and target.has_buff(339113,now):
            reductions.append(D('.15')*target.buff_stacks.get(339113,1))
        if target.has_buff(335315,now):
            reductions.append(D('.25'))
        # Optimus: rage passive and sword area do not stack; the larger applies.
        optimus_dr=max(D('.5')*getattr(target,'mp',0)/200 if target.has_buff(8190103,now) else D(0),
                       D('.35') if target.has_buff(8190421,now) else D('.2') if target.has_buff(8190422,now) else D(0))
        if optimus_dr:reductions.append(optimus_dr)
        if not basic and target.has_buff(356112,now):
            reductions.append(D('.5'))
        if target.has_buff(318202,now):
            reductions.append(D('.5'))
        if target.has_buff(336401,now) or target.has_buff(336503,now):
            reductions.append(D('.25'))
        if target.has_buff(344110,now):
            reductions.append(D('.5'))
        if target.has_buff(344113,now):
            reductions.append(D('.15')*target.buff_stacks.get(344113,1))
        if self.has_buff(344207,now):
            reductions.append(D('.5'))
        if target.has_buff(367406,now):
            reductions.append(D('.5'))
        if target.has_buff(368302,now):
            reductions.append(D('.25'))
        if self.has_buff(367102,now) and self.buff_sources.get(367102)==target.id:
            reductions.append(D('.3'))
        for t,amount in zip(range(316321,316325),('.1','.2','.4','.6')):
            if target.has_buff(t,now):reductions.append(D(amount))
        if self.has_buff(355406,now) and self.buff_sources.get(355406)==target.id:
            reductions.append(D('.25'))
        if self.has_buff(351113,now) and self.buff_sources.get(351113)==target.id:
            reductions.append(D('.25'))
        for t in range(328231,328236):
            if target.has_buff(t,now):
                reductions.append(D('.15')*min(4,t-328230))
        if self.has_buff(360203,now) and self.buff_sources.get(360203)==target.id:
            reductions.append(D('.3'))
        if self.has_buff(334313,now) and self.buff_sources.get(334313)==target.id:
            reductions.append(D('.5'))
        if not basic and target.has_buff(338105,now):
            reductions.append(D('.5'))
        if target.has_buff(338306,now):
            reductions.append(D('.25'))
        if self.has_buff(321213,now) and self.buff_sources.get(321213)==target.id:
            reductions.append(D('.5'))
        if any(self.has_buff(t,now) and self.buff_sources.get(t)==target.id for t in range(343111,343121)):
            reductions.append(D('.2'))  # Poison weakens damage only toward its owner.
        if self.has_buff(343304,now) and self.buff_sources.get(343304)==target.id:
            reductions.append(D('.25'))
        if target.has_buff(364303,now):
            reductions.append(D('.25'))
        if target.has_buff(365403,now):
            reductions.append(D('.3'))
        if target.has_buff(311312,now):
            reductions.append(D('.25'))
        if target.has_buff(347104,now) or target.has_buff(347303,now):
            reductions.append(D('.5'))
        if self.has_buff(340104,now) and self.buff_sources.get(340104)==target.id:
            reductions.append(D('.25'))
        if not basic and self.has_buff(378302,now):
            reductions.append(D('.5'))
        if self.has_buff(388411,now) and self.buff_sources.get(388411)==target.id:
            reductions.append(D('.25'))
        if self.has_buff(361403,now) and self.buff_sources.get(361403)==target.id:
            reductions.append(D('.2'))
        if school=='physical' and self.has_buff(388112,now):
            reductions.append(D('.05')*self.buff_stacks[388112])
        if basic and target.has_buff(380401,now):
            reductions.append(D('.5'))
        if target.info['tank_id']==10000105 and target.has_buff(380147,now):
            reductions.append(min(D(1),D('.1')*target.burning_count(now)))
        if target.has_buff(387302,now):reductions.append(D('.25'))
        if target.has_buff(387314,now):reductions.append(D('.05')*target.buff_stacks.get(387314,1))
        if not basic and target.has_buff(389305,now):reductions.append(D('.25'))
        if target.has_buff(306341,now) or ignore_reductions:
            reductions = []  # Teddy suppresses reductions, never shields/immunity.
        bullet_prot_active = (
            map_buffs_on and basic and target.has_buff(30101, now)
            and getattr(target, 'map_shield_hits', 0) > 0
            and not self.has_buff(30102, now)
            and resolved_damage is None
        )
        if bullet_prot_active and not ignore_reductions:
            # V1 Bullet Protection: 80% DR on next 3 basic attacks instead of 100% block.
            reductions.append(D('.8'))
        universal_reductions = target.indomitable_universal_dr(now)
        if target.has_buff(377325,now):  # Serious Punch replaces the weaker Serious Mode reduction.
            universal_reductions += (D('.8'),)
        if target.has_buff(334303, now):  # Phoenix's egg, including Kakashi's copy.
            egg_reduction = D('.25') if school == 'true' else D('.70')
            universal_reductions += (egg_reduction,)
        if target._has_incoming_damage_hook and resolved_damage is None and not disable_passives and not ignore_reductions:
            prev_periodic = getattr(self.arena, '_damage_periodic', False)
            self.arena._damage_periodic = periodic
            try:
                extra_drs = target.modify_incoming_damage(self, raw, school, basic, now)
            finally:
                self.arena._damage_periodic = prev_periodic
            if extra_drs:
                if target.UNIVERSAL_INCOMING_REDUCTION:
                    universal_reductions += tuple(D(str(x)) for x in extra_drs)
                else:
                    reductions.extend(D(str(x)) for x in extra_drs)
        source_penalties = self.indomitable_aura_penalty(target, now)
        outgoing_bonus = D('.15') if map_buffs_on and self.has_buff(MAP_BUFF_FURY, now) else _ZERO
        if self.arena.geometry.id == 174 and self.has_buff(4099, now):
            outgoing_bonus += D('.15')
        armor_reduction = sum((D('.2') if t in (306101,306102) else D('.4'))
                              for t in ((306101,306311) if school=='physical' else (306102,306321))
                              if target.has_buff(t,now))
        if school=='physical':
            armor_reduction += D('.07')*target.dark_poison_stacks(now)  # Dark Knight poison: -7% armor/stack.
        key = getattr(self.arena,'damage_context',None)
        if reflected or not key or key[0]!=self.id:
            key = (self.id,self._new_id(2))
        from bangbang.gameplay.modifiers.crystal_combat import critical, vamp
        crit = critical(self,key,basic=basic,school=school,handled=critical_handled,
                        reflected=reflected,resolved=resolved_damage is not None,
                        extra_rate=self.bonus_crit_chance(now))
        src_cond_mult = D(1) if disable_passives else (
            self.damage_bonus(target)*(1+D('.1')*self.burning_count(now) if self.info['tank_id']==10000105 else 1)
        )
        if not basic and not reflected and resolved_damage is None and self.arena.geometry.id == 174:
            _slot = getattr(self.arena, 'current_slot', None)
            if _slot not in (1, 2, 4, 10):
                _recap = getattr(self.arena, 'recap_action', None)
                if _recap and _recap[0] == self.id and _recap[2] in (1, 2, 4, 10):
                    _slot = _recap[2]
            if _slot in (1, 2, 4, 10):
                from bangbang.gameplay.modifiers.battle_levels import skill_damage_multiplier
                _mult = skill_damage_multiplier(self, _slot)
                if _mult != 1:
                    raw = D(raw) * _mult
        amount = damage_amount(raw,school=school,armor=0 if ignore_armor else target.combat_stat(armor,now),
                               armor_constant=getattr(target,'pve_armor_constant',300),
                               critical=crit,can_critical=basic and school!='true',
                               reduction_pct=armor_reduction,
                               penetration_flat=self.combat_stat(pen,now),
                               penetration_pct=max(D(0),self.attack_penetration_pct(school,now)
                                                   +D(penetration_bonus)
                                                   -(D('.15') if school=='physical' and self.has_buff(358913,now) else D(0))
                                                   +(D('.5') if school=='physical' and self.has_buff(377121,now) else D(0))),
                               inverse_armor=inverse_armor,
                               source_condition_multiplier=src_cond_mult,
                               outgoing_bonus=outgoing_bonus,
                               incoming_bonus=(D('.3') if target.has_buff(303305,now) else D(0))
                                              +((D('.1') if rs.competitive_supplementary else D('.15')) if target.has_buff(510841,now) else D(0))
                                              +(D('.1') if ((target.has_buff(381131,now) and target.has_buff(381132,now))
                                                           or (target.has_buff(381412,now) and target.has_buff(381415,now))) else D(0))
                                              +(D('.25') if target.has_buff(321113,now) else D(0))
                                              +(D('.25') if basic and target.has_buff(379412,now) else D(0))
                                              +(D('.15') if target.has_buff(358505,now) else D(0))
                                              +(D('.5') if basic and target.has_buff(384337,now) else D(0)),
                               reductions=reductions,
                               source_penalties=source_penalties,
                               universal_reductions=universal_reductions,
                               immune=target.damage_immune(school,now,periodic))
        # Q58: the physical minimum is evaluated once, then only its deficit
        # beyond the direct HP swap enters shields/HP and spell-vamp.
        amount=max(D(0),amount-D(hp_swap_loss))
        if resolved_damage is not None:
            amount=D(0) if target.damage_immune(school,now,periodic) else D(resolved_damage)
        if min_damage and not finisher and amount>0:
            amount=max(amount,D(min_damage))  # Beats armor only: hit caps and shields below still work.
        if resolved_damage is None and not basic and target.has_buff(416313,now):
            return target.restore_hp(amount,now),False
        if resolved_damage is None and not disable_passives:amount = target.limit_hit(key,amount,now)
        if amount>0 and getattr(target,'ordinary_obstacle',False):amount=target.max_hp/4
        if amount>0 and not disable_passives:
            self.on_combat(now)
        blocked,ward_packets = (False,[]) if (resolved_damage is not None or disable_passives) else target.block_hit(key,amount,now,basic=basic,periodic=periodic,source=self)
        if blocked:
            return ward_packets,False
        transfer_packets=[]
        if resolved_damage is None and getattr(target,'hostage',None):
            amount,transfer_packets=target.redirect_damage(amount,school,now)
        if finisher and amount>0:
            # Goes through hit caps and every shield as well. Immunity, blocks,
            # HP floors and rescues still apply.
            amount=max(amount,D(min_damage)+sum((D(s.remaining) for s in target.shields),_ZERO))
        old_shields = target.shields
        hit = apply_damage(amount,target.hp,target.shields,school=school,now_ms=now,
                           hp_floor=min(target.hp,target.damage_hp_floor(now)))
        if getattr(target,'ledger',None):
            hit=target.defer_hit(hit,now,self,school,source_generation,transferred=resolved_damage is not None,
                                 credit_override=credit_override)
        protected = None if disable_passives else target.prevent_lethal_hit(hit,now)
        if protected is not None:
            return transfer_packets+protected,False
        target.shields = hit.shields
        # Athena refunds only absorption by her shield, before a break removes
        # its owner/threshold record. Other shields cannot fill this counter.
        shield_packets = []
        grant = target.athena_shield
        if grant and target.has_buff(359201,now):
            used = (sum((s.remaining for s in old_shields if s.shield_id=='359201' and s.expires_ms>now),D(0))
                    -sum((s.remaining for s in hit.shields if s.shield_id=='359201'),D(0)))
            caster = self.arena.actors.get(grant['owner'])
            if used>0 and caster and caster.alive and caster.generation==grant['generation']:
                grant['absorbed'] += used
                count = int(grant['absorbed']//grant['step'])
                grant['absorbed'] -= count*grant['step']
                if count:
                    shield_packets.extend(caster._resource(15*count))
        credit=credit_override or (self.id,self.generation if source_generation is None else source_generation)
        hold=getattr(target,'caocao_hostage',None)
        if hold and hold['end']>now:credit=(hold['owner'],hold['generation'])
        target.damage_credit=credit if hit.hp_loss>0 else None
        if hit.shield_absorbed>0 and self.arena.pk:
            striker = self.arena.actors.get(credit[0])
            (_pk_rules_mod or _get_pk_rules()).honors.absorbed(
                self.arena, target, striker if striker and striker.generation==credit[1] else None,
                old_shields, hit.shields, now)
        # Reuse the existing roll or a kit's already-applied critical.
        # critical_handled only suppresses a second roll; it is NOT a hit result.
        display_critical = bool(crit or critical_display) and school!='true' and not reflected and resolved_damage is None
        previous_recap = getattr(target, 'recap_damage', None)
        if hit.hp_loss > 0 and human(target):
            source = self.arena.actors.get(credit[0]) or self
            target.recap_damage = battle_recap.source_details(target, source, basic=basic, school=school, reflected=reflected)
        previous_school = getattr(target, 'damage_school', None)
        target.damage_school = school
        try:packets=transfer_packets+target.commit_hp(hit.hp_after,now,critical=display_critical)
        finally:
            target.damage_school = previous_school
            target.damage_credit=None
            if previous_recap is not None:
                target.recap_damage=previous_recap
            else:
                vars(target).pop('recap_damage',None)
        if bullet_prot_active and amount > 0 and not no_proc and target.alive and target.has_buff(30101, now):
            target.map_shield_hits -= 1
            if target.map_shield_hits <= 0:
                packets.extend(target.remove_buff(30101, now))
        if hit.hp_loss>0 and target.has_buff(358902,now) and not target.has_buff(377325,now):
            packets.extend(target.remove_buff(358902,now))
        if (hit.potential_damage>0 and target.has_buff(389202,now)
                and now-target.buff_started.get(389202,now)>=1000):
            packets.extend(target.remove_buff(389202,now)+target.remove_buff(389203,now))
        packets.extend(shield_packets)
        if old_shields!=target.shields:
            packets.append(target.shield_packet(now))
        for ident in hit.broken_shield_ids:
            packets.extend(target.remove_buff(int(ident),now))
            packets.extend(target.on_shield_break(int(ident),now))
        lifesteal = D(lifesteal) + vamp(self,target,basic=basic,reflected=reflected,
                                      resolved=resolved_damage is not None,allowed=crystal_vamp)
        if not no_proc and resolved_damage is None and not disable_passives and target.camp != self.camp:
            lifesteal += self.bonus_lifesteal(target,now,basic=basic,school=school,reflected=reflected,periodic=periodic)
        if lifesteal:
            packets.extend(self.restore_hp(hit.hp_loss * self.lifesteal_rate(target, D(lifesteal)), now))
        if resolved_damage is not None or disable_passives:return packets,hit.hp_loss>0
        packets.extend(target.on_damage(self,hit,now,school,reflected,
                                       self.combat_stat('iAttack',now) if attacker_ap is None else attacker_ap))
        if basic and not no_proc and hit.hp_loss>0:
            packets.extend(target.on_basic_damage(self,hit,now))
            if self.arena.geometry.id==174:
                from bangbang.gameplay.modes.pvp.jungle_mode import on_basic_hit
                packets.extend(on_basic_hit(self,target,now))
        if not basic and hit.potential_damage>0:
            packets.extend(target.on_skill_damage(self,hit,now))
        if self._has_damage_dealt_hook and not no_proc:
            packets.extend(self.on_damage_dealt(target, hit, now, school=school, basic=basic, reflected=reflected))
        if (trigger_bonus_true and not periodic and not no_proc and target.alive
                and target.camp != self.camp and hit.potential_damage > _ZERO):
            extra_true = self.bonus_true_damage(target, now, school=school, basic=basic,
                                                reflected=reflected, periodic=periodic)
            if extra_true > _ZERO:
                packets.extend(self.damage(extra_true, now, target=target, school='true',
                                           source_generation=source_generation, no_proc=True)[0])
        for actor in self.arena.actors.values():
            if actor.info['tank_id']==10000073:
                packets.extend(actor._emergency(now))
        return packets, hit.hp_loss > 0

    def on_shield_break(self, template, now):
        return []

    def damage_hp_floor(self, now):
        return max(D(self.info.get('death_floor',0)), D(1) if self.has_buff(359301,now) else _ZERO)

    def prevent_lethal_hit(self, hit, now):
        return None

    def on_damage(self, source, hit, now, school, reflected, attacker_ap):
        return []

    def on_basic_damage(self, source, hit, now):
        return []

    def on_skill_damage(self, source, hit, now):
        return []

    def on_control(self, source, template, now):
        return []

    def reject_buff(self, row, source, now):
        return False

    def incoming_cc_duration(self, row, effect, template, duration, now):
        return duration

    def block_hit(self, key, amount, now, *, basic=False, periodic=False, source=None):
        return False,[]

    def limit_hit(self, key, amount, now):
        return amount

    def on_combat(self, now):
        pass

    def on_target_death(self, target, now):
        return []

    def damage_bonus(self, target):
        return D(1)

    def _respawn(self, now, generation):
        if generation != self.generation or self.alive or not self.info.get('in_room',True):
            return []
        self.generation += 1
        self.respawn_at=0
        if self.arena.pk:
            self.pk_safe_until=now+2000
            self.mp=int(self.stats.get('iMp',0))
            if self.arena.tank_test and self.info.get('test_spawn'):
                self.spawn=tuple(self.info['test_spawn'])
            else:
                self.spawn=self.arena.geometry.spawn(self.camp,self.info.get('spawn_index',0),respawn=True)
                if getattr(self.arena, 'entertainment_mode', None) == 'happy':
                    from bangbang.gameplay.modes.entertainment.happy_mode import safest_respawn
                    self.spawn=safest_respawn(self.arena, self, now)
                from bangbang.gameplay.modes.pve.pve_catalog import CHAPTER2, CHAPTER3, CHAPTER4
                if self.id==1 and self.arena.geometry.id in CHAPTER2+CHAPTER3+CHAPTER4:
                    from bangbang.gameplay.modes.pve.pve_chapter2 import respawn_position
                    self.spawn=respawn_position(self.arena)
        if getattr(self.arena, 'entertainment_mode', None) == 'firepower':
            from bangbang.gameplay.modes.entertainment.firepower_mode import apply_spawn_stats
            apply_spawn_stats(self)
        elif getattr(self.arena, 'entertainment_mode', None) == 'fireball':
            from bangbang.gameplay.modes.entertainment.fireball_mode import on_spawn as fireball_spawn
            fireball_spawn(self.arena, self, now)
        self.hp = self.max_hp
        self.info['hp'] = int(self.hp)
        water = self.arena.water_rects(now)
        if not self.arena.geometry.can_walk_to(self.spawn) or rect_contact(self.spawn,self.spawn,water,35.999) is not None:
            self.spawn = self.arena.geometry.nearest_walkable_position(self.spawn,water=water) or self.spawn
        self.heal_window.clear()
        self.map_ammo = None
        self.map_ammo_shot = None
        self.map_shield_hits = 0
        self.position, self.motion, self.forced_until = self.spawn, None, 0
        self.last_speed = int(self.stats['iSpeed'])
        map_bonuses=[]
        if self.arena.geometry.id in (1,4,12,14,17,21,30,40,34,35,36,50,70,169,170,174) and not getattr(self.arena, 'disable_map_buffs', False):
            from bangbang.gameplay.maps.quicksand_map import apply_bonuses
            map_bonuses=apply_bonuses(self,now)
        spawn_packets = [] if (getattr(self.arena, 'disable_passives', False) and not self.info.get('npc_template')) else self.on_spawn(now)
        if human(self):
            packets = [private(self,p) for p in self_snapshot_packets(self.state,self)]
            for slot in self.cooldowns:
                if getattr(self.arena, 'entertainment_mode', None) == 'fireball' and (slot == 4 or (slot == 2 and getattr(self, 'fireball_space', None))):
                    packets.append(TankActions._cooldown(self, slot))
                else:
                    packets.append(self._cooldown(slot))
            if self.arena.state.get('multiplayer_players'):
                from bangbang.services.battle_entry import actor_info
                packets.append(other_viewers(self,(1552,actor_info(self,now))))
            return packets+map_bonuses+spawn_packets
        return [(1552,_tank_info(self.id,self.info['acct_id'],self.info['name'],
                                self.info['tank_level'],self.camp,self.spawn,
                                int(self.hp),int(self.stats.get('iMp',0)),
                                battle_level=self.info.get('battle_level',1),battle_exp=self.info.get('battle_exp',0)))]+map_bonuses+spawn_packets

    def on_spawn(self, now):
        return []

    def shoot(self, template, start, dest, now, raw, *, school, basic=False,
              target=None, speed_multiplier=1, proc=False, power=None, lifesteal=0, reflected=False,
              hit_ids=(), range_multiplier=1, through_walls=False, shared_hits=None, context=None, attack_key=None,
              fixed_destination=False, critical_display=False, damage_scale=None, proc_extra=False, no_proc=False,
              projectile_radius=0, splash=None, splash_effect=None):
        row = table_row('SkillTemplate_table.xml',nId=template)
        duration = int(row['iLifeTime'])
        launch_speed_factor = max(.01,float(1+self.attr_bonus((23 if basic else 37,),now)))
        speed_multiplier *= launch_speed_factor
        speed = max(1,round(int(row['iFlyRange'])*1000/duration*speed_multiplier))
        if fixed_destination:
            speed = max(1,round(math.dist(start,dest)*1000/duration*launch_speed_factor))
            duration = max(1,round(duration/launch_speed_factor))
        elif target is not None:
            duration = max(1,round(duration/launch_speed_factor))
        elif target is None:
            distance = float(D(row['iFlyRange'])*D(range_multiplier))
            aim_length = math.dist(start,dest)
            if not aim_length:
                # Displacement during windup can put the caster exactly on
                # the locked aim point. There is no direction to normalize;
                # do not launch an arbitrary shot or refund the accepted cast.
                return []
            dest = point_at(start,dest,distance/aim_length)
            duration = max(1,round(distance*1000/speed))
        dest = tuple(round(x) for x in dest)
        ident = self._new_id(2)
        packet = scene(fires=(struct.pack('<IIhhhhhI',ident,self.id,*start,*dest,speed,template),))
        flight = dict(kind='bullet',id=ident,start=start,end=dest,begin=now,
                      finish=now+duration,previous=now,raw=raw,school=school,basic=basic,
                      template=template,proc=proc or proc_extra or no_proc,source_generation=self.generation,
                      target=target.id if target else None,
                      target_generation=target.generation if target else None,
                      pos=start,speed=speed,
                      attacker_ap=self.combat_stat('iAttack',now),lifesteal=lifesteal,reflected=reflected,
                      power=self.combat_stat('iEgAtk',now) if power is None else power,
                      hits=set(hit_ids) if shared_hits is None else shared_hits,
                      through_walls=through_walls)
        if damage_scale is not None:
            flight['damage_scale'] = D(str(damage_scale))
        if projectile_radius:
            flight['projectile_radius'] = projectile_radius
        if splash:
            flight['splash'] = splash
            if splash_effect:
                flight['splash_effect'] = splash_effect
        if proc_extra:
            flight['proc_extra'] = True
        if no_proc:
            flight['no_proc'] = True
        if critical_display:
            flight['critical_display'] = True  # Persist the cosmetic tag with this projectile.
        # Simultaneous pellets share a firing action; procs/reflections are
        # independent attacks. Keep this identity through save/return flights.
        if attack_key is None:
            if not proc and not reflected and not proc_extra and not no_proc:
                if not self.last_attack or self.last_attack['begin']!=now or self.last_attack['template']!=template:
                    self.last_attack = dict(begin=now,template=template,id=ident)
                attack_id = self.last_attack['id']
            else:
                attack_id = ident
            # IDs remain stable when the battle clock is rebased after restart.
            attack_key = (self.id,self.generation,template,attack_id)
        flight['attack_key'] = attack_key
        if context is not None:
            flight['context'] = context  # Shared cast state survives checkpoints.
        self._queue(now+min(20,duration),'flight',flight)
        packets=[packet]
        if not (proc_extra or no_proc) and range_multiplier==1 and shared_hits is None and not fixed_destination:
            packets+=(_guild_combat_mod or _get_guild_combat()).extra_shots(self,flight,now)
        if self.arena.pk and not self.arena.disable_map_buffs and not (proc_extra or no_proc) and range_multiplier==1 and shared_hits is None and not fixed_destination:
            packets+=(_map_objects_mod or _get_map_objects()).enhance_shot(self,flight,now)
        return packets

    def _launch(self, kind, ident, start, dest, duration, raw, now):
        self._queue(now+min(20,duration),'flight',dict(kind=kind,id=ident,start=start,
                    end=dest,begin=now,finish=now+duration,previous=now,raw=raw,
                    school='physical',basic=False,source_generation=self.generation))

    def _flight(self, flight, now):
        if flight['kind']=='dash' and (flight['id']!=self.dash_id or not self.alive):
            return []
        previous, begin, finish = flight['previous'],flight['begin'],flight['finish']
        packets = []
        homing = self.arena.actors.get(flight.get('target'))
        if flight['kind']=='dash':
            # A newly created water wall can shorten an ongoing dash. Damage
            # must follow the actor's corrected motion, not its old endpoint.
            start,end = self.position_at(previous),self.position_at(now)
        elif homing:
            if not homing.alive or homing.generation != flight['target_generation']:
                return [scene(expired_bullets=(struct.pack('<I',flight['id']),))]
            start, dest = flight['pos'], homing.position_at(now)
            distance = math.dist(start,dest)
            end = point_at(start,dest,min(1,flight['speed']*(now-previous)/1000/max(1,distance)))
            if dest != flight['end']:
                packets.append((1562,struct.pack('<Ihhhh',flight['id'],*(round(x) for x in (*start,*dest)))))
                flight['end'] = dest
            flight['pos'] = end
        else:
            start = point_at(flight['start'],flight['end'],(previous-begin)/(finish-begin))
            end = point_at(flight['start'],flight['end'],min(1,(now-begin)/(finish-begin)))
        projectile_radius = flight.get('projectile_radius', 0)
        radius = 36 + projectile_radius
        if homing:
            contacts = [(h,homing.id,homing) for a in (homing,) if a.alive
                        if (h:=actor_contact(start,end,a,previous,now,radius)) is not None
                        and self.projectile_targetable(flight,a,now)]
        else:
            non_map, _, _, _, map_rect_bins = self.arena._actor_partitions()
            my_camp = self.camp
            sx, sy = start
            ex, ey = end
            min_x = sx if sx < ex else ex
            max_x = ex if sx < ex else sx
            min_y = sy if sy < ey else ey
            max_y = ey if sy < ey else sy
            contacts = []
            happy_ffa = self.arena._is_happy_ffa
            if not happy_ffa:
                for a in non_map:
                    if a.camp != my_camp and a.alive:
                        if a.motion is None and not a._has_map_rect:
                            ax, ay = a.position
                            if ax + radius < min_x or ax - radius > max_x or ay + radius < min_y or ay - radius > max_y:
                                continue
                        h = actor_contact(start,end,a,previous,now,radius)
                        if h is not None and self.projectile_targetable(flight,a,now):
                            contacts.append((h,a.id,a))
                if map_rect_bins:
                    if projectile_radius:
                        min_x -= projectile_radius
                        max_x += projectile_radius
                        min_y -= projectile_radius
                        max_y += projectile_radius
                    bx0 = math.floor(min_x / 192)
                    bx1 = math.floor(max_x / 192)
                    by0 = math.floor(min_y / 192)
                    by1 = math.floor(max_y / 192)
                    if bx0 == bx1 and by0 == by1:
                        bucket = map_rect_bins.get((bx0, by0))
                        if bucket:
                            for a, l, t, r, b in bucket:
                                if a.camp != my_camp and a.alive and r >= min_x and l <= max_x and b >= min_y and t <= max_y:
                                    h = actor_contact(start,end,a,previous,now,radius)
                                    if h is not None and self.projectile_targetable(flight,a,now):
                                        contacts.append((h,a.id,a))
                    else:
                        seen_objs = set()
                        for bx in range(bx0, bx1 + 1):
                            for by in range(by0, by1 + 1):
                                bucket = map_rect_bins.get((bx, by))
                                if not bucket:
                                    continue
                                for a, l, t, r, b in bucket:
                                    if a.camp != my_camp and a.alive and r >= min_x and l <= max_x and b >= min_y and t <= max_y:
                                        aid = a.id
                                        if aid in seen_objs:
                                            continue
                                        seen_objs.add(aid)
                                        h = actor_contact(start,end,a,previous,now,radius)
                                        if h is not None and self.projectile_targetable(flight,a,now):
                                            contacts.append((h,aid,a))
            else:
                my_id = self.id
                for a in non_map:
                    if a.id != my_id and a.alive:
                        if a.motion is None and not a._has_map_rect:
                            ax, ay = a.position
                            if ax + radius < min_x or ax - radius > max_x or ay + radius < min_y or ay - radius > max_y:
                                continue
                        h = actor_contact(start,end,a,previous,now,radius)
                        if h is not None and self.projectile_targetable(flight,a,now):
                            contacts.append((h,a.id,a))
                if map_rect_bins:
                    if projectile_radius:
                        min_x -= projectile_radius
                        max_x += projectile_radius
                        min_y -= projectile_radius
                        max_y += projectile_radius
                    bx0 = math.floor(min_x / 192)
                    bx1 = math.floor(max_x / 192)
                    by0 = math.floor(min_y / 192)
                    by1 = math.floor(max_y / 192)
                    if bx0 == bx1 and by0 == by1:
                        bucket = map_rect_bins.get((bx0, by0))
                        if bucket:
                            for a, l, t, r, b in bucket:
                                if a.id != my_id and a.alive and r >= min_x and l <= max_x and b >= min_y and t <= max_y:
                                    h = actor_contact(start,end,a,previous,now,radius)
                                    if h is not None and self.projectile_targetable(flight,a,now):
                                        contacts.append((h,a.id,a))
                    else:
                        seen_objs = set()
                        for bx in range(bx0, bx1 + 1):
                            for by in range(by0, by1 + 1):
                                bucket = map_rect_bins.get((bx, by))
                                if not bucket:
                                    continue
                                for a, l, t, r, b in bucket:
                                    if a.id != my_id and a.alive and r >= min_x and l <= max_x and b >= min_y and t <= max_y:
                                        aid = a.id
                                        if aid in seen_objs:
                                            continue
                                        seen_objs.add(aid)
                                        h = actor_contact(start,end,a,previous,now,radius)
                                        if h is not None and self.projectile_targetable(flight,a,now):
                                            contacts.append((h,aid,a))
        # A miss has no target callback; don't search/rank every enemy for it.
        hit,_,target = min(contacts,key=lambda item:item[:2]) if contacts else (None,0,None)
        # User-approved temporary rule: Gundam R also stops at walls. Its client
        # path/first-object flags do not prove original server wall behavior.
        # A stationary map gun fires from its own footprint. Exclude only
        # that rectangle for legacy shots; current map guns use through_walls.
        own_rect = (self.map_rect,) if self.info.get('map_turret') else ()
        wall = self.arena.geometry.wall_contact(start,end,padding=projectile_radius,exclude=own_rect) if flight['kind']=='bullet' and not flight.get('through_walls') else None
        contact = hit is not None and (wall is None or hit < wall)
        if contact and flight['kind']=='bullet' and self.projectile_blocked(target,now):
            return packets+[scene(expired_bullets=(struct.pack('<I',flight['id']),))]
        if contact:
            raw = target.max_hp*flight['hp_fraction'] if 'hp_fraction' in flight else flight['raw']
            damage_scale = flight.get('damage_scale')
            if damage_scale is not None:
                raw = D(raw) * D(str(damage_scale))
            is_extra = bool(flight.get('proc_extra') or flight.get('no_proc'))
            packets.extend(self.damage(raw,now,target=target,school=flight['school'],basic=flight['basic'],
                                       lifesteal=0 if is_extra else (flight.get('lifesteal',0) if flight['source_generation']==self.generation else 0),
                                       reflected=flight.get('reflected',False),
                                       attacker_ap=flight.get('attacker_ap'),source_generation=flight['source_generation'],
                                       no_proc=is_extra)[0])
            if flight.get('splash'):
                splash_radius, factor = flight['splash']
                center = target.position_at(now)
                if splash_effect := flight.get('splash_effect'):
                    packets.append(scene(skills=(self._skill_event(splash_effect, center, center, target.id),)))
                for other in list(self.arena.actors.values()):
                    if self.arena.pk and self.arena.pk['finished']:
                        break
                    other_enemy = (other.id != self.id) if happy_ffa else (other.camp != self.camp)
                    if (other is not target and other.alive and other_enemy
                            and other.is_area_targetable() and math.dist(center, other.position_at(now)) <= splash_radius):
                        packets.extend(self.damage(raw * factor, now, target=other, school=flight['school'],
                                                   basic=flight['basic'], attacker_ap=flight.get('attacker_ap'),
                                                   source_generation=flight['source_generation'], no_proc=True)[0])
            if flight['kind']=='dash':
                pos = tuple(round(x) for x in point_at(start,end,hit))
                packets = self.on_dash_hit(pos,target,now)+packets
            elif not is_extra and not getattr(self.arena, 'disable_passives', False):
                packets.extend(self.on_bullet_hit(flight,target,now))
        stopped = contact or wall is not None or now>=finish or (flight['kind']=='dash' and
                  (self.motion is None or now>=self.motion[3]))
        if stopped and flight['kind']=='bullet':
            ident = struct.pack('<I',flight['id'])
            packets.append(scene(blown_bullets=(ident,)) if contact or wall is not None
                           else scene(expired_bullets=(ident,)))
        if not stopped:
            flight['previous'] = now
            self._queue(min(now+20,finish),'flight',flight)
        return packets

    def _event(self, now, kind, data):
        if kind in ('world_boss_beam','world_boss_beam_end'):
            from bangbang.gameplay.modes.world_boss.mode import player_event
            return player_event(self,now,kind,data)
        if kind.startswith('guild_'):
            from bangbang.gameplay.modifiers.guild_combat import event
            return event(self,now,kind,data)
        if kind=='red_burn':
            from bangbang.gameplay.modes.pvp.jungle_mode import red_burn
            return red_burn(self,now,*data)
        if kind=='map_ammo_shot':
            from bangbang.gameplay.maps.map_objects import launch_extra
            return launch_extra(self,data[0],now)
        if kind=='object_expire':
            return self.remove_object(data[0])
        if kind=='flight':
            return self._flight(data[0],now)
        if kind=='damage':
            generation, raw, buff_id, version = data[:4]
            target = self.arena.actors.get(data[4]) if len(data)>4 else self.enemy
            # Include a scheduled final tick at expiry, but never after cleanse,
            # replacement or target respawn.
            valid = target and target.generation==generation and target.buff_versions.get(buff_id)==version
            return self.damage(raw,now,target=target,periodic=True,source_generation=data[5] if len(data)>5 else None)[0] if valid else []
        if kind=='respawn':
            return self._respawn(now,data[0])
        if kind=='unbuff':
            key,ident = data
            if self.active_buffs.get(key,(None,0))[0]==ident and self.active_buffs[key][1]<=now:
                target = self.arena.actors[key[0]]
                shield = any(s.shield_id==str(key[1]) for s in target.shields)
                packets = target.remove_buff(key[1],now,expired=True)
                return packets+([target.shield_packet(now)] if shield else [])
        return []

    def update(self, now):
        if self.stat_loans:
            self.stat_loans = {key:link for key,link in self.stat_loans.items() if link['end']>now}
        packets = self.sync_speed(now)
        if self.info.get('crystals'):
            packets.extend((_crystal_combat_mod or _get_crystal_combat()).regenerate(self,now))
        if self.info.get('guild') and self.arena.ruleset.allow_guild_passives:
            packets.extend((_guild_combat_mod or _get_guild_combat()).spawn_passives(self,now))
        return packets

    def interrupt(self, now):
        return []

    def on_death(self):
        pass

    def on_bullet_hit(self, flight, target, now):
        return []

    def flight_cancelled(self, flight, now):
        """A water wall or another tank's skill removed this projectile. Skills that wait for it must end here."""
        return []

    def _correct_walk_position(self, current, water, now):
        geometry = self.arena.geometry
        if (not geometry.can_walk_to(current) or not geometry.has_walk_exit(current)
                or rect_contact(current,current,water,35.999) is not None):
            occupied = [a.position_at(now) for a in self.arena.actors.values()
                        if a is not self and a.alive and not a.info.get('map_object')]
            repaired = geometry.recover_walk_position(current,water,occupied)
            if repaired is None or not geometry.has_walk_exit(repaired,water):
                repaired = geometry.nearest_walkable_position(
                    geometry.clamp_tank_position(current),water=water,occupied=occupied)
            if repaired is None and not geometry._walk_bounds(current):
                repaired = geometry.nearest_walkable_position(self.spawn,water=water,occupied=occupied)
            if repaired is not None:
                current = repaired
        self.position,self.motion = current,None
        return stop_move(self.scene_id,self.id,current)

    def handle(self, message, payload):
        now = self.clock()
        packets = self.arena.tick(now)
        if not self.arena.input_open(now,self):
            return packets
        if message==621:
            from bangbang.network.combat_codecs import read_skill_upgrade
            from bangbang.gameplay.modifiers.battle_levels import upgrade_skill
            try:
                scene_id, slot = read_skill_upgrade(payload)
            except ValueError:
                return packets
            if scene_id == self.scene_id:
                packets.extend(upgrade_skill(self, slot, now))
            return packets
        if message==501 and len(payload)>=9:
            x,y,direction,scene_id = struct.unpack_from('<HHBI',payload)
            if scene_id!=self.scene_id or direction>8 or self.blocked('move',now):
                return packets
            dx,dy = DIRECTIONS[direction]
            dest = x+24*dx,y+24*dy
            spd = self._speed(now)
            if spd > 0:
                start=(x,y)
                water=self.arena.water_rects(now)
                geometry=self.arena.geometry
                current=self.position_at(now)
                if (not geometry.can_walk_to(start) or not geometry.can_walk_to(current)
                        or rect_contact(start,start,water,35.999) is not None
                        or rect_contact(current,current,water,35.999) is not None):
                    # An old movement packet can arrive during a valid wall-crossing skill.
                    if not (self.motion and self.motion_kind and self.motion[3]>now):
                        packets.append(self._correct_walk_position(current,water,now))
                    return packets
                end=geometry.walk_end(start,dest,water)
                if end==start and not geometry.has_walk_exit(current):
                    packets.append(self._correct_walk_position(current,water,now))
                    return packets
                if end==dest:
                    duration=max(1,round(math.dist(start,end)*1000/spd))
                    self.position,self.motion=end,(start,end,now,now+duration)
                    self.motion_kind=0
                    if self.arena.state.get('multiplayer_players') and human(self):
                        packet=stop_move(self.scene_id,self.id,end) if direction==8 else scene(moves=(
                            struct.pack('<IhhhBB',self.id,*start,spd,direction,0),))
                        packets.append(other_viewers(self,packet))
                else:
                    # Correct genuinely blocked steps only. Walking uses the
                    # same grid rule as SelfTank, not the stricter dash landing.
                    if not self.arena.geometry.can_walk_to(end):
                        end=self.arena.clip_motion(start,end,now)
                    self.position,self.motion = end,None
                    packets.append(scene(moves=(self._move_event(self.position,0,5),)))
            return packets
        options = b''
        auto_basic = False
        if message==503 and len(payload)>=13:
            scene_id,target,slot,x,y = struct.unpack_from('<IIBhh',payload)
            start = self.position_at(now)
            options = payload[13:]
            # Client marks auto-fire basics with option byte 1 so tanks can
            # keep a click-only empowered basic (Ichigo) for a real click.
            auto_basic = slot==0 and options==b'\x01'
            if auto_basic:options = b''
            if options and (slot!=self.OPTION_SLOT or slot==2 and getattr(self.arena,'entertainment_mode',None)=='fireball'):
                return packets
        elif message==510 and len(payload)>=12:
            scene_id,sx,sy,x,y = struct.unpack_from('<Ihhhh',payload)
            if not self._inside((sx,sy)):
                return packets
            start,target,slot = self.arena.geometry.clamp_tank_position((sx,sy)),0,0
            if scene_id==self.scene_id and not self.blocked('attack',now):
                water=self.arena.water_rects(now)
                crossing=self.motion and self.motion_kind and self.motion[3]>now
                if crossing and not self.arena.geometry.in_playable_region(start):
                    # An airborne basic may name a point inside an ordinary
                    # wall, but never the explicit exterior strip. Reject the
                    # stale origin without cancelling the current valid dash
                    # or consuming the enhanced attack/cooldown/resources.
                    return packets
                if (not crossing and (not self.arena.geometry.can_walk_to(start)
                        or rect_contact(start,start,water,35.999) is not None)):
                    current=self.position_at(now)
                    if (self.arena.geometry.can_walk_to(current)
                            and rect_contact(current,current,water,35.999) is None):
                        # A delayed basic can still name a pose predating a
                        # safe stop. Enhanced basics may move the actor, so do
                        # not let that obsolete origin restore a wall overlap.
                        # Retry without spending the attack; native airborne
                        # attacks during an unfinished skill motion are intact.
                        self.position,self.motion=current,None
                        packets.append(stop_move(self.scene_id,self.id,current))
                        return packets
        else:
            return packets
        if scene_id==self.scene_id and slot not in getattr(self.arena, 'disabled_slots', ()) and (slot==4 or slot in self.cooldowns and not self.skill_sealed(slot,now)):
            self.arena.damage_context = (self.id,self.generation,0,self._new_id(2))
            self.arena.current_slot = slot
            self.arena.recap_action = battle_recap.action(self, slot)
            self.auto_basic = auto_basic
            try:
                from bangbang.gameplay.modifiers.guild_combat import cast as guild_cast
                stealth_version=self.buff_versions.get(510501)
                if self.arena.geometry.id == 40002 and slot==1 and self.arena.pk['world_boss']['energy']>=8:
                    from bangbang.gameplay.modes.world_boss.mode import cast_energy
                    cast_packets = cast_energy(self,(x,y),now)
                elif getattr(self.arena, 'entertainment_mode', None) == 'fireball' and slot in (2, 4):
                    from bangbang.gameplay.modes.entertainment.fireball_mode import cast_q_fireball, cast_space_skill
                    if slot == 4:
                        cast_packets = cast_q_fireball(self.arena, self, (x, y), now)
                    else:
                        cast_packets = cast_space_skill(self.arena, self, (x, y), now)
                else:
                    cast_packets = guild_cast(self,(x,y),target,now) if slot==4 else self._cast_input(slot,start,(x,y),target,now,options)
                if cast_packets:
                    self.pk_safe_until=0
                    if slot in (1,10):self.last_skill=slot
                if cast_packets and not self.has_buff(377325,now):
                    packets.extend(self.break_cast_stealth(now,stealth_version))
                packets.extend(cast_packets)
            finally:
                self.auto_basic = False
                self.arena.damage_context = None
                self.arena.current_slot = None
                self.arena.recap_action = None
        return packets
