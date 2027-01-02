"""Battle-only progression for approved base mode; garage levels stay separate."""
from bangbang.engine.viewers import human, private
import math
import struct
from functools import lru_cache

from bangbang.persistence.template_repo import table_row, tank_stats
from bangbang.engine.combat_math import D
from bangbang.persistence.storage import database_path


@lru_cache(maxsize=80)
def _row(database, level):
    return table_row('BattleExpTemplate_table.xml',nMode=1,nLevel=level)


def row(level):
    return _row(str(database_path()),level)


def enabled(actor):
    return actor.arena.geometry.id in (12,14,50,169,174) and not actor.info.get('npc_template')


def refresh_stats(actor):
    """Rebuild excluded static stats after checkpoint load, without healing."""
    if not enabled(actor):return
    level=actor.info.get('battle_level',1)
    if level==1:return
    bonus=row(level)
    base=tank_stats(actor.info['tank_id'],actor.info['tank_level'],actor.info.get('tank_strength',0))
    from bangbang.ai.loadouts import eligible
    if eligible(actor.id,actor.info):
        from bangbang.gameplay.modifiers.crystal_combat import apply_flat
        apply_flat(base,actor.info)
        from bangbang.services.military_rank import apply_flat as apply_military, equipped as military_equipped
        if military_equipped(actor.id, actor.info):
            apply_military(base,actor.info)
        from bangbang.gameplay.modifiers.guild_combat import apply_passives
        apply_passives(base,actor.info)
    for key,field in (('iHp','fMaxHpAddRate'),('iAttack','fAtkAddRate'),('iEgAtk','fAtkAddRate')):
        actor.stats[key]=str(D(base[key])*(1+D(bonus[field])))


SKILL_SLOTS = (1, 2, 4, 10)
SKILL_MAX = {1: 5, 2: 5, 4: 5, 10: 3}
SKILL_UNLOCK = {1: 1, 2: 1, 4: 1, 10: 6}
SKILL_DMG_PER_RANK = D('.05')
SKILL_CDR_PER_RANK = D('.03')
BOT_UPGRADE_ORDER = (10, 2, 1, 4)


def skill_upgrade_enabled(actor):
    return actor.arena.geometry.id == 174 and enabled(actor)


def skill_ranks(actor):
    ranks = actor.info.get('skill_ranks')
    if not isinstance(ranks, dict):
        return {str(s): 0 for s in SKILL_SLOTS}
    return {str(s): int(ranks.get(str(s), 0)) for s in SKILL_SLOTS}


def skill_rank(actor, slot):
    if not skill_upgrade_enabled(actor) or slot not in SKILL_SLOTS:
        return 0
    ranks = actor.info.get('skill_ranks')
    return int(ranks.get(str(slot), 0)) if isinstance(ranks, dict) else 0


def skill_points(actor):
    return int(actor.info.get('skill_points', 0)) if skill_upgrade_enabled(actor) else 0


def skill_damage_multiplier(actor, slot):
    rank = skill_rank(actor, slot)
    return 1 + SKILL_DMG_PER_RANK * rank if rank > 0 else D(1)


def skill_cdr_rate(actor, slot):
    rank = skill_rank(actor, slot)
    return SKILL_CDR_PER_RANK * rank if rank > 0 else D(0)


def skill_ranks_packet(actor):
    from bangbang.network.combat_codecs import skill_ranks_notice
    return private(actor, skill_ranks_notice(
        actor.info.get('battle_level', 1),
        int(actor.info.get('skill_points', 0)),
        skill_ranks(actor),
    ))


def can_upgrade_skill(actor, slot):
    if not skill_upgrade_enabled(actor) or slot not in SKILL_SLOTS:
        return False
    if int(actor.info.get('skill_points', 0)) <= 0:
        return False
    if actor.info.get('battle_level', 1) < SKILL_UNLOCK[slot]:
        return False
    if skill_rank(actor, slot) >= SKILL_MAX[slot]:
        return False
    if slot == 10 and 10 not in actor.cooldowns:
        return False
    if slot == 4:
        from bangbang.gameplay.modifiers.guild_combat import active
        if active(actor) is None:
            return False
    return True


def auto_spend_skill_points(actor):
    if not skill_upgrade_enabled(actor) or human(actor):
        return False
    changed = False
    ranks = skill_ranks(actor)
    while int(actor.info.get('skill_points', 0)) > 0:
        chosen = next((s for s in BOT_UPGRADE_ORDER if can_upgrade_skill(actor, s)), None)
        if chosen is None:
            break
        key = str(chosen)
        ranks[key] += 1
        actor.info['skill_ranks'] = ranks
        actor.info['skill_points'] = int(actor.info['skill_points']) - 1
        changed = True
    return changed


def upgrade_skill(actor, slot, now):
    if not can_upgrade_skill(actor, slot):
        return []
    ranks = skill_ranks(actor)
    key = str(slot)
    ranks[key] += 1
    actor.info['skill_ranks'] = ranks
    actor.info['skill_points'] = int(actor.info.get('skill_points', 0)) - 1
    return [skill_ranks_packet(actor)] if human(actor) else []


def cooldown(actor,duration,slot=None):
    if not enabled(actor) or slot==0:return duration
    # A charged slot's action lock is its use interval, not its refill timer.
    # Refills call with no slot; ordinary active skills pass their actual slot.
    charge={1:'e_next_charge',2:'space_next_charge',10:'r_next_charge'}.get(slot)
    if charge and hasattr(actor,charge):return duration
    owner=vars(actor).get('_host',actor)
    rate=D(row(owner.info.get('battle_level',1))['fSkillCoolTimeReduceRate'])
    if actor.arena.geometry.id==174:
        from bangbang.gameplay.modes.pvp.jungle_mode import BLUE
        if owner.has_buff(BLUE,actor.arena.clock()):duration=D(duration)*D('.8')
        eff_slot=slot if slot in SKILL_SLOTS else getattr(actor.arena,'current_slot',None)
        if eff_slot in (1,2,10):
            rank_cdr=skill_cdr_rate(owner,eff_slot)
            if rank_cdr>0:duration=D(duration)*(1-rank_cdr)
    return max(0,round(D(duration)*(1-rate)))


def grant(actor,amount,now,position=None,*,kill=False):
    if not enabled(actor) or amount<=0:return []
    level=actor.info.get('battle_level',1)
    if level>=20:return []
    exp=actor.info.get('battle_exp',0)+int(amount)
    packets=[];old_level=level
    while level<20 and exp>=int(row(level)['nExp']):
        exp-=int(row(level)['nExp']);level+=1
        packets.append((1595,struct.pack('<IB',actor.id,level)))
        if human(actor):
            pos=position or actor.position_at(now)
            packets.append(private(actor,(1585,struct.pack('<HhhB',0,*(round(v) for v in pos),int(kill)))))
    actor.info.update(battle_exp=exp if level<20 else 0,battle_level=level)
    if level!=old_level:
        factor=(1+D(row(level)['fMaxHpAddRate']))/(1+D(row(old_level)['fMaxHpAddRate']))
        actor.max_hp*=factor;actor.hp*=factor
        # Nezha restores a captured untransformed maximum at Space end.
        # Advance that baseline too, so ending the form cannot erase levels.
        if actor.info['tank_id']==10000082 and getattr(actor,'form',None):
            actor.form['max_hp']*=factor
        refresh_stats(actor)
        actor.info.update(hp=math.ceil(actor.hp),max_hp=math.ceil(actor.max_hp))
        if actor.arena.geometry.id==174:
            actor.info['skill_points']=int(actor.info.get('skill_points',0))+(level-old_level)
            actor.info.setdefault('skill_ranks',{str(s):0 for s in SKILL_SLOTS})
            if not human(actor):
                auto_spend_skill_points(actor)
        packets+=[(1560,struct.pack('<IBi',actor.info['acct_id'],3,math.ceil(actor.max_hp))),
                  actor._hp_packet(actor.id,actor.hp)]
        if actor.arena.geometry.id==174 and human(actor):
            packets.append(skill_ranks_packet(actor))
    if human(actor):
        # Native TankModel consumes level first, then current EXP. This packet
        # is self-only; other players' progress is carried by level snapshots.
        pos=position or actor.position_at(now)
        packets.append(private(actor,(1585,struct.pack('<HhhB',actor.info['battle_exp'],*(round(v) for v in pos),int(kill)))))
    return packets


def reward_death(victim,now):
    arena=victim.arena
    if arena.geometry.id not in (12,14,50,169,174) or arena.pk['finished']:return []
    credit=getattr(victim,'damage_credit',None)
    source=arena.actors.get(credit[0]) if credit else None
    if not source or source.generation!=credit[1] or source.camp not in (1,2) or source.camp==victim.camp:return []
    blessings=[]
    if arena.geometry.id==174:
        from bangbang.gameplay.modes.pvp.jungle_mode import boss_reward,give_buffs,reward as creep_reward
        if victim.camp==0 and victim.info.get('creep'):
            boss_packets,handled=boss_reward(victim,source,now)
            if handled:return boss_packets
        blessings=give_buffs(victim,source,now)
    if not victim.info.get('npc_template'):
        return blessings+grant(source,50,now,victim.position_at(now),kill=True)
    if victim.info.get('map_object'):
        reward=table_row('NpcTemplate_table.xml',nTemplateId=victim.info['npc_template'])
    elif victim.info.get('creep'):
        reward=creep_reward(victim)
    elif victim.info.get('base_robot'):
        reward=table_row('AINpcTemplate_table.xml',nTemplateId=victim.info['npc_template'])
    else:return []
    common=int(reward.get('nCampBattleExp') or 0)
    single=int(reward.get('nSingleBattleExp') or 0)
    radius=int(reward.get('nCampBattleRadius') or (900 if arena.geometry.id==174 else 0))
    targets=sorted((a for a in arena.actors.values() if enabled(a) and a.alive and a.camp==source.camp
                    and math.dist(a.position_at(now),victim.position_at(now))<=radius),key=lambda a:a.id)
    packets=blessings
    if common and targets:
        share,remainder=divmod(common,len(targets))
        for i,a in enumerate(targets):packets+=grant(a,share+int(i<remainder),now,victim.position_at(now))
    packets+=grant(source,single,now,victim.position_at(now),kill=True)
    return packets
