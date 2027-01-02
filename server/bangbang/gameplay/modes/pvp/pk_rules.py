"""Shared PK score/time rules and native settlement packets. No rewards."""
import struct
from bangbang.gameplay.modes.pve.pve_catalog import MAPS as PVE_MAPS
from fractions import Fraction
from bangbang.persistence.template_repo import table_row


BASE_MAPS=(12,14,50,169)
# User-approved 8-second gap; assists retain their independent 5-second window.
MULTI_KILL_WINDOW_MS = 8000


def record_structure_hp(arena,target,before):
    """Native STAT_HARM_BASE: actual enemy turret/base HP loss, not overkill."""
    pk=arena.pk
    if (not pk or pk['finished'] or arena.geometry.id not in BASE_MAPS
            or target.camp not in (1,2)
            or not (target.info.get('base') or target.info.get('map_turret'))):return
    loss=max(0,before-target.hp)
    credit=getattr(target,'damage_credit',None)
    source=arena.actors.get(credit[0]) if credit else None
    if not loss or not source or source.generation!=credit[1] or source.camp==target.camp:return
    # Summon damage belongs to its player for this award only. Map turrets and
    # wave Robots have no player owner; do not infer one from their tank ID.
    owner=source if source.id in pk['stats'] else arena.actors.get(source.info.get('owner'))
    if not owner or owner.id not in pk['stats'] or owner.camp!=source.camp:return
    totals=pk.setdefault('structure_damage',{})
    totals[owner.id]=totals.get(owner.id,0)+loss
    # Keep fractional damage across hits/checkpoints; round only the wire stat.
    pk['stats'][owner.id][7]=round(totals[owner.id])


def initialize(arena,now):
    ent_mode = getattr(arena, 'entertainment_mode', None)
    if ent_mode == 'happy' or arena.geometry.id in (80, 81):
        from bangbang.gameplay.modes.entertainment.happy_mode import initialize as happy_init
        return happy_init(arena, now)
    if ent_mode == 'fireball' or arena.geometry.id == 130:
        from bangbang.gameplay.modes.entertainment.fireball_mode import initialize as fireball_init
        return fireball_init(arena, now)
    duration=150 if arena.geometry.id in (30,40) else 900 if arena.geometry.id in (12,14,50,70,169) else 600 if arena.geometry.id in (7,9,10,37,170) else 210 if arena.geometry.id in (18,34) else 240
    arena.pk=dict(begin=now,end=now+duration*1000,finished=False,winner=0,
                  scores={1:0,2:0},stats={a.id:[0]*21 for a in arena.actors.values()
                                        if not a.info.get('npc_template')})
    arena.bot_brains={}


# The native 21-int score row reserves 6 for tank damage, 7 for structures
# and 13 for damage taken. Keep those awards separate from the new totals.
HP_RESTORED = 14
OTHER_DAMAGE = 15


def add_combat_total(pk, ident, index, amount):
    # Preserve sub-HP ticks across checkpoints. Only the wire value is rounded.
    totals = pk.setdefault('combat_totals', {}).setdefault(ident, {})
    row = pk['stats'][ident]
    totals[index] = totals.get(index, row[index]) + amount
    row[index] = round(totals[index])


def record_hp(arena,target,before,now):
    """Credit resolved HP changes before death is scored, excluding respawns."""
    pk = arena.pk
    if not pk or pk['finished']:
        return
    if target.hp >= before:
        if target.hp > before > 0 and target.id in pk['stats']:
            add_combat_total(pk, target.id, HP_RESTORED, target.hp - before)
        return
    if arena.geometry.id == 40002:
        from bangbang.gameplay.modes.world_boss.mode import record_hp as boss_hp
        return boss_hp(arena,target,before)
    if arena.geometry.id in PVE_MAPS:
        from bangbang.gameplay.modes.pve.pve_rules import record_hp as pve_hp
        return pve_hp(arena,target,before)
    loss = before - target.hp
    credit=getattr(target,'damage_credit',None)
    source=arena.actors.get(credit[0]) if credit else None
    if target.id in pk['stats']:
        add_combat_total(pk, target.id, 13, loss)
    if not source or source.camp==target.camp or source.generation!=credit[1]:return
    if target.id not in pk['stats'] or source.id not in pk['stats']:
        # Include summons and enemy units without changing assist/MVP rules.
        owner = source if source.id in pk['stats'] else arena.actors.get(source.info.get('owner'))
        if owner and owner.camp == source.camp and owner.id in pk['stats']:
            add_combat_total(pk, owner.id, OTHER_DAMAGE, loss)
        return
    add_combat_total(pk, source.id, 6, loss)
    records=pk.setdefault('contributors',{}).setdefault(target.id,{})
    records[source.id]=dict(generation=source.generation,victim_generation=target.generation,hit_at=now)


def score_packets(arena):
    pk=arena.pk
    rows=[]
    for ident,stats in pk['stats'].items():
        a=arena.actors[ident]
        rows.append(struct.pack('<IH21iB',a.info['acct_id'],21,*stats,a.info['tank_level']))
    packets=[(1731 if arena.geometry.id in (7,9,10,37,170) else 1710,struct.pack('<II',pk['scores'][1],pk['scores'][2])),
            (1561,struct.pack('<H',len(rows))+b''.join(rows))]
    if arena.geometry.id in (30,40):
        from bangbang.gameplay.modes.pvp.death_mode import alive_packet
        return [(1733,struct.pack('<II',pk['scores'][1],pk['scores'][2])),alive_packet(arena)]+packets[1:]
    return packets[1:] if arena.geometry.id in BASE_MAPS else packets


def death(arena,victim,now):
    if arena.geometry.id == 40002:
        from bangbang.gameplay.modes.world_boss.mode import death as boss_death
        return boss_death(arena,victim,now)
    if arena.geometry.id in PVE_MAPS:
        from bangbang.gameplay.modes.pve.pve_rules import death as pve_death
        return pve_death(arena,victim,now)
    pk=arena.pk
    if pk and pk.get('happy_mode'):
        from bangbang.gameplay.modes.entertainment.happy_mode import on_tank_death
        if victim.info.get('npc_template'):
            return []
        credit=getattr(victim,'damage_credit',None)
        killer=arena.actors.get(credit[0]) if credit else None
        if killer and killer.generation!=credit[1]:
            killer=None
        return on_tank_death(arena, victim, killer, now) + score_packets(arena)
    if not pk or pk['finished'] or (victim.info.get('npc_template') and not (victim.info.get('robo') or victim.info.get('mascot') or victim.info.get('totem'))):
        return []
    credit=getattr(victim,'damage_credit',None)
    killer=arena.actors.get(credit[0]) if credit else None
    if killer and killer.generation!=credit[1]:killer=None
    camp=3-victim.camp
    if camp not in (1,2):return []
    if arena.geometry.id not in (7,9,10,12,14,30,40,37,50,70,169,170):pk['scores'][camp]+=1
    if victim.id in pk['stats']:pk['stats'][victim.id][0]+=1
    if killer and killer.camp==camp and killer.id in pk['stats']:
        stats=pk['stats'][killer.id]
        stats[1]+=not victim.info.get('npc_template')
        stats[2]+=1
    packets=[]
    if arena.geometry.id==1 and victim.info.get('chieftain'):
        from bangbang.gameplay.maps.maya_map import chieftain_death
        packets+=chieftain_death(arena,victim,now)
    streaks=pk.setdefault('streaks',{})
    dead_streak=streaks.pop(victim.id,0)
    assistants=[];multi=streak=first=0
    if not victim.info.get('npc_template'):
        records=pk.setdefault('contributors',{}).pop(victim.id,{})
        # Friendly/self map blasts retain the object as attribution source.
        # They award no assists either, even after an earlier enemy hit.
        uncredited_blast=bool(killer and killer.info.get('map_object') and getattr(killer,'explosion',None))
        for ident,hit in ({} if uncredited_blast else records).items():
            actor=arena.actors.get(ident)
            if (actor and actor is not killer and actor.camp==camp and actor.generation==hit['generation']
                    and hit['victim_generation']==victim.generation and now-hit['hit_at']<=5000):
                assistants.append(ident)
                pk['stats'][ident][3]+=1
                on_assist=getattr(actor,'on_assist',None)
                if on_assist and not arena.disable_passives:
                    packets.extend(on_assist(victim,now))
        if killer and killer.id in pk['stats']:
            streak=streaks[killer.id]=streaks.get(killer.id,0)+1
            chains=pk.setdefault('multi',{})
            old=chains.get(killer.id,{})
            multi=old.get('count',0)+1 if now-old.get('kill_at',0)<=MULTI_KILL_WINDOW_MS else 1
            chains[killer.id]=dict(count=multi,kill_at=now)
            first=int(not pk.get('first_blood',False));pk['first_blood']=True
            if hasattr(arena, '_quest_metrics'):
                qm = arena._quest_metrics.setdefault(killer.id, {})
                qm['max_multikill'] = max(qm.get('max_multikill', 0), multi)
                qm['max_streak'] = max(qm.get('max_streak', 0), streak)
                if first and getattr(arena, '_quest_first_blood', None) is None:
                    arena._quest_first_blood = killer.id
                if arena._quest_last_killer.get(killer.id) == victim.id:
                    qm['revenge_count'] = qm.get('revenge_count', 0) + 1
                arena._quest_last_killer[victim.id] = killer.id
        pk.setdefault('multi',{}).pop(victim.id,None)
    elif killer and killer.camp == camp and killer.id in pk['stats'] and hasattr(arena, '_quest_metrics'):
        npc_tmpl = int(victim.info.get('npc_template') or victim.info.get('template') or 0)
        qm = arena._quest_metrics.setdefault(killer.id, {})
        if victim.info.get('map_turret') or npc_tmpl in (406, 407, 1102, 1103):
            qm['turret_kills'] = qm.get('turret_kills', 0) + 1
        elif npc_tmpl in (1008, 1009):
            qm['repair_box_kills'] = qm.get('repair_box_kills', 0) + 1
    if killer and killer.camp==camp:
        flight=getattr(arena,'current_flight',None) or {}
        # Direct/DOT executors can lack a projectile template; a valid base
        # attack template still lets the native client identify the killer.
        skill=flight.get('template') or (1000114 if killer.info.get('electric_tower') else 1000062 if killer.info.get('map_spider') else killer.shot_skill if killer.info.get('robo') else
               int(table_row('TankBaseTemplate_table.xml',nTankId=killer.info['tank_id'])['nBullet']))
        packets.append((1566,struct.pack('<IIIhhBBBBH',killer.id,victim.id,skill,
                         *victim.position_at(now),min(255,multi),min(255,streak),min(255,dead_streak),first,len(assistants))
                         +b''.join(struct.pack('<I',i) for i in sorted(assistants))))
    packets+=score_packets(arena)
    if pk.get('battle_quest') and not pk['finished']:
        from bangbang.gameplay.modes.pvp import battle_quests
        packets += battle_quests.on_death(arena, victim, killer, now)
        if not pk['finished']:
            packets += battle_quests.on_score_change(arena, now)
    if arena.geometry.id not in (7,9,10,12,14,30,40,37,50,70,169,170) and max(pk['scores'].values())>=25:packets+=finish(arena,now)
    return packets


def finish(arena,now):
    if arena.geometry.id == 40002:
        from bangbang.gameplay.modes.world_boss.mode import finish as boss_finish
        return boss_finish(arena,now)
    if arena.geometry.id in PVE_MAPS:
        from bangbang.gameplay.modes.pve.pve_rules import finish as pve_finish
        return pve_finish(arena,now)
    pk=arena.pk
    if pk and pk.get('happy_mode'):
        from bangbang.gameplay.modes.entertainment.happy_mode import finish as happy_finish
        return happy_finish(arena, now)
    if pk['finished']:return []
    pk['finished']=True
    pk['elapsed']=max(0,min((pk['end']-pk['begin'])//1000,(now-pk['begin'])//1000))
    if arena.geometry.id in (30,40):pk['elapsed']=max(0,(now-pk['match_started_at'])//1000)
    a,b=pk['scores'][1],pk['scores'][2]
    if arena.geometry.id==70:
        from bangbang.gameplay.modes.pvp.escort_mode import progress, timeout_scores
        if now>=pk['end']:
            a,b=timeout_scores(arena)
        else:
            carts={v.camp:v for v in arena.actors.values() if v.info.get('bomb_cart')}
            a,b=((pk['scores'][c],progress(carts[c],now)) for c in (1,2))
    elif arena.geometry.id in (12,14,50,169):
        bases={a.camp:a for a in arena.actors.values() if a.info.get('base')}
        a,b=(bases[c].hp/bases[c].max_hp for c in (1,2))
    pk['winner']=1 if a>b else 2 if b>a else 0
    pk.pop('air_drop_pending', None)
    # Freeze all simulation; keep the final snapshot for reconnect/result retry.
    for actor in arena.actors.values():
        actor.position=actor.position_at(now)
        actor.motion=None
    arena.pending.clear()
    return [settlement(arena)]


def _granted(arena, acct_id):
    """EXP, Bạc, Xu khóa and items this match really paid to one human (zeros before the result is saved)."""
    summaries = getattr(arena, 'result_summaries', None)
    if summaries is None:
        state = arena.state or {}
        summaries = {state.get('char_id'): (state.get('battle') or {}).get('result_summary')}
    summary = summaries.get(acct_id) or {}
    paid = summary.get('match_rewards') or summary.get('entertainment_rewards') or {}
    lost = {row['item_id']: row['count'] for row in paid.get('items_bag_full', ())}
    items = [(row['item_id'], row['count'] - lost.get(row['item_id'], 0)) for row in paid.get('items', ())]
    return (*(int(paid.get(key) or 0) for key in ('exp', 'golden', 'xu_khoa')), [row for row in items if row[1] > 0])


def settlement(arena):
    if arena.geometry.id in PVE_MAPS:
        from bangbang.gameplay.modes.pve.pve_rules import settlement as pve_settlement
        return pve_settlement(arena)
    pk=arena.pk; winner=pk['winner'];rows=[]
    for ident,stats in pk['stats'].items():
        a=arena.actors[ident]
        rank=(arena.state.get('battle') or {}).get('rank_result',{}).get(str(a.info['acct_id']),{})
        exp,golden,xu_khoa,items=_granted(arena,a.info['acct_id'])
        stats=[*stats[:10],exp,golden,*stats[12:]]
        # Vectors: EXP, Bạc, Xu khóa (in the unused tank EXP list), items.
        paid=b''.join(struct.pack('<Hii',1,0,value) if value else bytes(2) for value in (exp,golden,xu_khoa))
        paid+=struct.pack('<H',len(items))+b''.join(struct.pack('<IiBi',item_id,count,1,0) for item_id,count in items)
        rows.append(struct.pack('<IIH21i4hi7B',a.info['acct_id'],a.info['tank_id'],21,*stats,
            0,rank.get('old',0),rank.get('new',0),0,0,0,int(winner==a.camp),int(not a.info.get('human',ident==1)),rank.get('section',0),a.info['tank_level'],
            sum(v.camp==a.camp and not v.info.get('npc_template') for v in arena.actors.values()),a.camp)+paid+bytes(5))
    uid=((arena.state.get('battle') or {}).get('match_uuid') or f'local-pk-{arena.scene_id}').encode()
    header=struct.pack('<IIIBBBhhH',arena.scene_id,arena.geometry.id,pk.get('elapsed',(pk['end']-pk['begin'])//1000),9 if (arena.state.get('room') or {}).get('ranked') else 2,winner,
                       4 if not winner else 1,pk['scores'][1],pk['scores'][2],len(rows))
    def best(index):
        candidates=[i for i,s in pk['stats'].items() if s[index]>0]
        return max(candidates,key=lambda i:(pk['stats'][i][index],pk['stats'][i][6],-i)) if candidates else None
    winners=[i for i in pk['stats'] if arena.actors[i].camp==winner]
    mvp=max(winners,key=lambda i:(Fraction(pk['stats'][i][1]+pk['stats'][i][3],max(1,pk['stats'][i][0])),
                                 pk['stats'][i][6],-i)) if winners else None
    totals=pk.get('structure_damage',{}) if arena.geometry.id in BASE_MAPS else {}
    destroyer=max((i for i in pk['stats'] if totals.get(i,0)>0),
                  key=lambda i:(totals[i],pk['stats'][i][6],-i),default=None)
    account=lambda ident:arena.actors[ident].info['acct_id'] if ident is not None else 0
    tail=struct.pack('<HffB7IH',0,1.,1.,0,0,account(best(1)),account(best(3)),account(mvp),account(destroyer),account(mvp),0,len(uid))+uid
    return 1708,header+b''.join(rows)+tail


def static_packets(arena):
    # Type3 static objects use the same ObjInfo wire layout as existing summons.
    # HP-bearing objects use their live state; immortal decorations stay static.
    packets=[]
    for npc in arena.geometry.data['npcs']:
        if npc.get('script_only'):continue
        ident=(3<<26)|npc['instance']
        actor=arena.actors.get(ident)
        if actor:
            if actor.alive:packets.append(actor.snapshot(arena.clock()))
            continue
        body=struct.pack('<IIhhiBiIiH',ident,npc['template'],npc['x'],npc['y'],npc['hp'],
                         npc['camp'],npc['hp'],0,0,0)
        packets.append((1556,struct.pack('<I',arena.scene_id)+body))
    return packets
