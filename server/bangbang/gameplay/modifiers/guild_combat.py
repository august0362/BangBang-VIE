"""Frozen player / opted-in bot Guild & Competitive Supplementary skills. No database writes in combat."""
from functools import lru_cache
import json
import math
import struct

from bangbang.persistence.template_repo import table_row, buff_row_ro
from bangbang.engine.combat_math import D, clamp_cooldown_floor
from bangbang.ai.loadouts import eligible
from bangbang.engine.collision import rect_contact
from bangbang.network.combat_codecs import props, scene, stop_move
from bangbang.gameplay.tanks._melee_common import prepare_displacement

PASSIVE_ATTRIBUTES = {4:'iAttack',5:'iEgAtk',6:'iArmor',7:'iEgArmor',
                      8:'iCentesis',9:'iEgCtsis',10:'iFireInterv',11:'iSpeed',12:'iHp'}

SEQUENTIAL_BUFFS = tuple(range(510301, 510310))
SPREAD_BUFFS = tuple(range(510401, 510410))
INDOMITABLE_BUFFS = tuple(range(511601, 511610))
ALL_MULTI_SHOT_BUFFS = frozenset((203, 204, *SEQUENTIAL_BUFFS, *SPREAD_BUFFS))

_ONE = D(1)
_ZERO = D(0)


@lru_cache(maxsize=1)
def supplementary_catalog():
    from bangbang.application.paths import GAMEPLAY_DATA_DIR
    return json.loads((GAMEPLAY_DATA_DIR / 'supplementary_skills.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def _specs_by_group():
    return {int(entry['group']): entry for entry in supplementary_catalog()['skills']}


def supplementary_spec(group):
    return _specs_by_group().get(int(group))


def supplementary_groups():
    return tuple(sorted(_specs_by_group()))


def is_competitive_supplementary(actor):
    arena = getattr(actor, 'arena', None)
    rs = getattr(arena, 'ruleset', None)
    if rs is not None:
        return bool(rs.competitive_supplementary)
    from bangbang.engine.ruleset import get_arena_ruleset
    return bool(get_arena_ruleset(actor).competitive_supplementary)


def build(actor):
    if not eligible(actor.id, actor.info):
        return {}
    return actor.info.get('guild', {})


def passive_ids(info):
    return tuple(v['skill'] for k,v in info.get('guild',{}).items() if k != '1')


def passive_buff(template):
    return 500101 <= template <= 508109


def weaken_buff(template):
    return 510801 <= template <= 510839


def weaken_factor(actor, attributes, now):
    if not actor.buff_started:
        return _ONE
    comp = is_competitive_supplementary(actor)
    factor=_ONE
    for buff in actor.buff_started:
        if not (510801 <= buff <= 510839) or not actor.has_buff(buff,now):continue
        row=buff_row_ro(buff)
        if int(row['nTypeParam']) in attributes:
            delta = D('-0.30') if comp else D(row['fEffectValA'])
            factor*=max(_ZERO,_ONE+delta)
    return factor


def apply_passives(stats, info):
    for skill in passive_ids(info):
        row = table_row('BuffTemplate_table.xml',nBuffId=skill)
        attr = int(row['nTypeParam'])
        field = PASSIVE_ATTRIBUTES[attr]
        value, amount = D(stats[field]), D(row['fEffectValA'])
        if attr == 10:
            stats[field] = str(max(1,round(value/(1+amount))))
        elif attr in (8,9):
            # Native tooltip: own penetration + percentage, plus flat points.
            stats[field] = str(value*(1+D(row['fFixParam']))+amount)
        elif int(row['iValType']) == 1:
            stats[field] = str(value+amount)
        else:
            stats[field] = str(value*(1+amount))


def spawn_passives(actor, now):
    cache = getattr(actor, '_guild_passives_cache', None)
    if cache is None:
        if not build(actor):
            actor._guild_passives_cache = ()
            return []
        cache = passive_ids(actor.info)
        actor._guild_passives_cache = cache
    if not cache:
        return []
    packets = []
    for template in cache:
        if not actor.has_buff(template,now):
            packets += actor._buff(template,now)
    return packets


def active(actor):
    item = build(actor).get('1')
    if not item:
        return None
    if is_competitive_supplementary(actor):
        spec = supplementary_spec(item['group'])
        if spec is not None:
            # Fixed Balance V1 competitive power (level scaling disabled in PvP).
            return dict(
                group=int(spec['group']),
                level=int(supplementary_catalog().get('competitive_level', 9)),
                skill=int(spec['competitive_skill_id']),
            )
        return item
    if item.get('competitive_only'):
        return item.get('pve_fallback')
    return item


def command(build):
    item=build.get('1')
    return (item['group'] << 4) | item['level'] if item else 0


def slot(actor, now):
    item=active(actor)
    if not item:return None
    skill,end=item['skill'],getattr(actor,'guild_ready_at',0)
    if item['group']==2750 and actor.has_buff(511201,now):
        skill,end=511210,actor.buff_started[511201]+1000
    return props(skill,4,end=end)


def notify(actor, now, changed=False):
    body=slot(actor,now)
    return [] if body is None else [(1579,body) if changed and actor.id==1 else (1572,body+struct.pack('<I',actor.id))]


def line(actor, target, now):
    start,end=actor.position_at(now),target.position_at(now)
    exclude=(target.map_rect,) if hasattr(target,'map_rect') else ()
    return (actor.arena.geometry.wall_contact(start,end,exclude=exclude) is None
            and rect_contact(start,end,actor.arena.water_rects(now)) is None)


def target_for(actor, ident, radius, now):
    from bangbang.ai.legacy_policy import team_visible
    target=actor.arena.actors.get(ident)
    if (not target or not target.alive or target.camp==actor.camp or target.is_untargetable()
            or math.dist(actor.position_at(now),target.position_at(now))>radius
            or not line(actor,target,now) or not team_visible(actor.arena,actor,target,now)):
        return None
    return target


def nearby(actor, radius, now, allies=False, tanks=False):
    return [a for a in list(actor.arena.actors.values()) if a.alive
            and (a.camp==actor.camp)==allies and (not tanks or not a.info.get('npc_template'))
            and (not a.in_stasis() if allies else a.is_area_targetable())
            and math.dist(actor.position_at(now),a.position_at(now))<=radius and line(actor,a,now)]


def mobile_npc(target):
    return (target.info.get('npc_template') and not any(target.info.get(k)
            for k in ('map_object','map_turret','totem','cow','bomb_cart','base_main'))
            and int(target.stats.get('iSpeed',0))>0)


def clear_multi_shot_buffs(actor, now):
    """Refresh/replace rule: clear supplementary and map multi-shot buffs so they never stack."""
    packets = []
    for buff in (*SEQUENTIAL_BUFFS, *SPREAD_BUFFS, 203, 204):
        if actor.has_buff(buff, now):
            packets += actor.remove_buff(buff, now)
    if getattr(actor, 'map_ammo', None) is not None:
        actor.map_ammo = None
    return packets


def _base_e_cooldown_ms(actor):
    try:
        base = table_row('TankBaseTemplate_table.xml', nTankId=actor.info['tank_id'])
        skill_id = int(base.get('nSkill1') or 0)
        if skill_id:
            return int(table_row('SkillTemplate_table.xml', nId=skill_id).get('iCoolTime') or 0)
    except (ValueError, KeyError, TypeError):
        pass
    return 0


def cast(actor, dest, ident, now):
    item=active(actor)
    if not item or not actor.alive or actor.in_stasis():return []
    if getattr(actor,'dracula_ritual',None) or getattr(actor,'caocao_hostage',None):return []
    if 4 in getattr(actor.arena, 'disabled_slots', ()):return []
    group,skill=item['group'],item['skill']
    if group==2750 and actor.has_buff(511201,now):
        if now<actor.buff_started[511201]+1000:return []
        packets=[]
        for buff in (511201,511202,511203,511204):packets+=actor.remove_buff(buff,now)
        return packets+notify(actor,now,True)
    if now<getattr(actor,'guild_ready_at',0):return []
    # Purify is explicitly usable while controlled, but never during suppression.
    if group!=2300 and (actor.blocked('attack',now) or actor.skill_sealed(4,now)):return []
    row=table_row('SkillTemplate_table.xml',nId=skill)
    target=None
    if group in (2000,2400,3200):
        target=target_for(actor,ident,int(row['iRange']),now)
        if target is None:return []
        if group==3200 and target.info.get('npc_template') and not mobile_npc(target):return []
    if group==3000 and actor.blocked('move',now):return []
    comp = is_competitive_supplementary(actor)
    spec = supplementary_spec(group) if comp else None
    if comp and spec is not None:
        # Competitive Balance V1: fixed cooldown, immune to all CDR, persists across death.
        cd = int(spec['cooldown_ms'])
    else:
        from bangbang.services.military_rank import cooldown_rate
        cd = max(0,round(D(row['iCoolTime'])*max(D(0),1+cooldown_rate(actor))))
    if actor.arena.geometry.id == 174:
        from bangbang.gameplay.modifiers.battle_levels import skill_cdr_rate
        rank_cdr = skill_cdr_rate(actor, 4)
        if rank_cdr > 0:
            cd = max(0, round(D(cd) * (1 - rank_cdr)))
    actor.guild_ready_at = now + cd
    start=actor.position_at(now)
    packets=[scene(skills=(actor._skill_event(skill,start,target.position_at(now) if target else dest if group==3000 else start,
                                             target.id if target else actor.id,ready=int(row.get('iReadyTime',0))>0),))]
    effect=int(row['fEffect'])
    if group==1100:
        ratio = D(spec['heal_max_hp_ratio']) if comp and spec else D('.15')
        speed_dur = int(spec['duration_ms']) if comp and spec else None
        for ally in nearby(actor,192,now,allies=True,tanks=True):
            packets+=ally.restore_hp(ally.max_hp*ratio,now,actor)+actor._buff(510110,now,ally.id,duration=speed_dur)
    elif group==1500:
        if comp and spec:
            packets+=actor.add_shield(effect,actor.max_hp*D(spec['shield_max_hp_ratio']),now,
                                      duration=int(spec['duration_ms']))
        else:
            shield=table_row('BuffTemplate_table.xml',nBuffId=effect)
            packets+=actor.add_shield(effect,D(shield['fEffectValA'])+D(shield['fFixParam'])*actor.max_hp,now)
    elif group in (1800,1900):
        # Non-stacking: replace any active multi-shot supplementary or map ammo buff.
        packets+=clear_multi_shot_buffs(actor,now)
        dur = int(spec['duration_ms']) if comp and spec else None
        packets+=actor._buff(effect,now,duration=dur)
    elif group==2000:
        dur = int(spec['duration_ms']) if comp and spec else None
        packets+=actor._buff(effect,now,target.id,duration=dur)+actor._buff(510610,now,target.id,duration=dur)
        if target.has_buff(effect,now):
            ticks = int(spec['ticks']) if comp and spec else 5
            tick_ratio = (D(spec['total_max_hp_true_damage']) / D(ticks)) if comp and spec else D('.03')
            for tick in range(1,ticks+1):
                actor._queue(now+1000*tick,'guild_bleed',target.id,target.generation,effect,
                             target.buff_versions[effect],actor.generation,target.max_hp*tick_ratio)
    elif group==2300:
        dur = int(spec['duration_ms']) if comp and spec else None
        packets+=actor.cleanse(now)+actor._buff(510711,now,duration=dur)+actor._buff(510720,now,duration=dur)
    elif group==2400:
        dur = int(spec['duration_ms']) if comp and spec else None
        for buff in (effect,effect+10,effect+20,effect+30,510841):
            packets+=actor._buff(buff,now,target.id,duration=dur)
    elif group==2600:
        dur = int(spec['duration_ms']) if comp and spec else None
        packets+=actor._buff(510901,now,duration=dur)+actor._buff(510911,now,duration=dur)
    elif group==2700:
        if comp and spec:
            self_buff = int(spec['self_speed_buff_id'])
            self_dur = int(spec['self_speed_duration_ms'])
            phase_dur = int(spec['phase_duration_ms'])
            enemy_buff = int(spec['enemy_slow_buff_id'])
            enemy_dur = int(spec['enemy_slow_duration_ms'])
            packets+=actor._buff(self_buff,now,duration=self_dur)+actor._buff(511111,now,duration=phase_dur)
        else:
            enemy_buff, enemy_dur = 511113, None
            packets+=actor._buff(511101,now)+actor._buff(511111,now)
        for enemy in nearby(actor,240,now):
            if not enemy.cc_immune(now) and not enemy.effect_blocked():
                origin,stopped=prepare_displacement(enemy,now)
                packets+=stopped
                length=math.dist(start,origin)
                end=tuple(round(a+(b-a)*(1+240/length)) for a,b in zip(start,origin)) if length else (origin[0]+240,origin[1])
                enemy.forced_until=now+enemy._set_motion(origin,end,720,now,kind=1)
                packets.append(scene(moves=(enemy._move_event(enemy.motion[1],720,1),)))
            packets+=actor._buff(enemy_buff,now,enemy.id,duration=enemy_dur)
    elif group==2750:
        dur = int(spec['duration_ms']) if comp and spec else 3000
        for buff in (511201,511202,511203,511204):
            packets+=actor._buff(buff,now,duration=(1000 if buff==511204 else dur))
        actor._queue(now+dur,'guild_stasis_end',actor.generation)
    elif group==2900:
        dur = int(spec['duration_ms']) if comp and spec else None
        packets+=actor._buff(510501,now,duration=dur)+actor._buff(510510,now,duration=dur)
    elif group==3000:
        from bangbang.gameplay.tanks._melee_common import aimed
        blink_range = int(spec['range']) if comp and spec else 288
        dest=actor.blink_destination(start,aimed(start,dest,blink_range))
        actor._queue(now+50,'guild_blink',actor.generation,dest)
    elif group==3100:
        ratio = D(spec['missing_hp_true_damage']) if comp and spec else D('.2')
        for enemy in nearby(actor,192,now,tanks=True):
            packets+=actor.damage(max(D(0),enemy.max_hp-enemy.hp)*ratio,now,target=enemy,school='true')[0]
    elif group==3200:
        packets+=actor._buff(511501,now,target.id)
        if not target.info.get('npc_template'):
            slow_dur = int(spec['slow_duration_ms']) if comp and spec else None
            packets+=actor._buff(511511,now,target.id,duration=slow_dur)
        pvp_ratio = D(spec['pvp_max_hp_true_damage']) if comp and spec else D('.05')
        packets+=actor.damage(D(2000) if target.info.get('npc_template') else target.max_hp*pvp_ratio,
                              now,target=target,school='true')[0]
    elif group==3300:
        reduction = int(spec['e_reduction_ms']) if comp and spec else 10000
        base_ms = _base_e_cooldown_ms(actor) if comp else 0
        # Clamp at now; in competitive mode also respect the global 55% effective cooldown floor.
        if hasattr(actor,'e_next_charge'):
            if actor.e_next_charge and actor.e_next_charge > now:
                if comp and base_ms > 0:
                    expected_cd = actor.skill_cooldown(base_ms, slot=1)
                    cast_at = min(now, actor.e_next_charge - expected_cd)
                    floor_ms = clamp_cooldown_floor(base_ms, 0, allow_full_reset=False)
                    min_ready = cast_at + floor_ms
                    actor.e_next_charge = min(actor.e_next_charge, max(now, max(actor.e_next_charge - reduction, min_ready)))
                else:
                    actor.e_next_charge=max(now,actor.e_next_charge-reduction)
            packets+=actor.update(now)
        else:
            ready_at = actor.cooldowns.get(1, 0)
            if ready_at > now:
                if comp and base_ms > 0:
                    expected_cd = actor.skill_cooldown(base_ms, slot=1)
                    cast_at = min(now, ready_at - expected_cd)
                    actor.reduce_cooldown(1, reduction, now, base_ms=base_ms, cast_at=cast_at, allow_full_reset=False)
                else:
                    actor.cooldowns[1]=max(now,ready_at-reduction)
        packets.append(actor._cooldown(1))
    elif group==3400:
        # Bất Khuất (Indomitable): 4s universal 40% DR + 240u enemy -20% outgoing aura.
        # No CC immunity, no shield; caster moves/attacks/casts normally.
        dur = int(spec['duration_ms']) if comp and spec else 4000
        packets+=actor._buff(effect,now,duration=dur)
    else:
        raise ValueError(f'Unknown Guild skill group {group}')
    return packets+notify(actor,now,group==2750)


def event(actor, now, kind, data):
    if kind=='guild_bleed':
        ident,generation,buff,version,source_generation,raw=data
        target=actor.arena.actors.get(ident)
        if (target and target.alive and target.generation==generation
                and target.buff_versions.get(buff)==version):
            return actor.damage(raw,now,target=target,school='true',periodic=True,source_generation=source_generation)[0]
    elif kind=='guild_blink':
        generation,dest=data
        if actor.alive and actor.generation==generation and not actor.blocked('move',now) and not actor.skill_sealed(4,now):
            actor.position,actor.motion=actor.blink_destination(actor.position_at(now),dest),None
            return [stop_move(actor.scene_id,actor.id,actor.position)]
    elif kind=='guild_stasis_end' and actor.generation==data[0]:
        return notify(actor,now,True)
    elif kind=='guild_extra':
        from bangbang.gameplay.maps.map_objects import launch_extra
        return launch_extra(actor,data[0],now)
    return []


def break_stealth(actor, now):
    packets=[]
    for buff in (510501,510510):
        if actor.has_buff(buff,now):packets+=actor.remove_buff(buff,now)
    return packets


def extra_shots(actor, flight, now):
    # P0 fix: check ALL levels 1..9 (510301..510309 and 510401..510409), not only Lv1.
    has_spread = any(actor.has_buff(b, now) for b in SPREAD_BUFFS)
    has_seq = any(actor.has_buff(b, now) for b in SEQUENTIAL_BUFFS)
    mode = 105 if has_spread else 106 if has_seq else None
    if mode is None or not actor.alive or actor.info.get('npc_template'):return []
    if (not flight['basic'] or flight['proc'] or flight.get('proc_extra') or flight.get('no_proc')
            or flight['reflected'] or flight['target'] is not None
            or flight['hits'] or flight['template']==386100):return []
    if not actor.is_multi_shot_basic(flight['template']):return []
    for buff in actor.buff_started:
        if buff in ALL_MULTI_SHOT_BUFFS or not actor.has_buff(buff,now):continue
        if int(buff_row_ro(buff)['nEffectType']) in (24,25,52):return []
    # Non-stacking guard: never trigger on the same basic attack as map ammo.
    if getattr(actor,'guild_shot',None)==flight['attack_key'] or getattr(actor,'map_ammo_shot',None)==flight['attack_key']:
        return []
    actor.guild_shot=flight['attack_key']
    comp = is_competitive_supplementary(actor)
    scale = (D('0.60') if mode == 105 else D('0.50')) if comp else None
    from bangbang.gameplay.maps.map_objects import launch_extra
    packets=[]
    for i in (1,2):
        extra=dict(flight,id=actor._new_id(2),hits=set(),source_generation=actor.generation)
        if comp:
            extra['damage_scale'] = scale
            extra['proc'] = True
            extra['proc_extra'] = True
            extra['no_proc'] = True
        if mode==105:
            angle=math.atan2(flight['end'][1]-flight['start'][1],flight['end'][0]-flight['start'][0])+math.radians(-15 if i==1 else 15)
            length=math.dist(flight['start'],flight['end'])
            extra['end']=tuple(round(v) for v in (flight['start'][0]+length*math.cos(angle),flight['start'][1]+length*math.sin(angle)))
            packets+=launch_extra(actor,extra,now)
        else:actor._queue(now+i*100,'guild_extra',extra)
    return packets
