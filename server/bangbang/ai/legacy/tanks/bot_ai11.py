"""AI11: native forms, changing buttons and resources; delayed enemy samples."""
import math

from bangbang.ai.legacy.tanks.bot_ai01 import ratio,aim_in_range
from bangbang.ai.legacy.tanks.bot_ai04 import mobility,mobility_goal_ok,near
from bangbang.gameplay.tanks._melee_common import aimed,in_strip
from bangbang.gameplay.tanks.songoku_data import FORMS, ki_range

TANKS=frozenset((10000051,10000042,10000064,10000062,10000082))
LAST_STAND={10000051:(2,10),10000042:(1,2),10000064:(2,10),10000062:(1,10),10000082:(2,10)}


def observation(actor,target,now):
    result={'ai11_tank':not bool(target.info.get('npc_template'))}
    if actor.info['tank_id']==10000064:
        result['ichigo_mark']=target.has_buff(339210,now) and target.buff_sources.get(339210)==actor.id
    return result


def basic_range(actor,now):
    if actor.info['tank_id']==10000042:return ki_range(actor.stage)
    if actor.info['tank_id']==10000064 and actor.has_buff(339111,now):return 408
    if actor.info['tank_id']==10000062 and actor.form:return 216
    return int(actor.stats['nFireRange'])


def desired_range(actor,now):
    tank=actor.info['tank_id']
    if tank==10000062:return 150 if actor.form else 330
    return min({10000051:340,10000042:280,10000064:300,10000082:330}[tank],basic_range(actor,now)-36)


def recast(actor,slot,now):
    # Ichigo's Bankai Space chain (slash 339302, Gai Hac Luu 339303) ignores the 25 s cooldown.
    return (actor.info['tank_id']==10000064 and slot==2 and (actor.has_buff(339303,now) or actor.has_buff(339302,now)) or
            actor.info['tank_id']==10000082 and slot==1 and actor.e_follow and actor.e_follow['end']>now)


def cleanse(actor,slot,now):
    # Initial Bankai explicitly bypasses native attack/seal guards; its second
    # activation does not. Cooldown and preparation guards still apply.
    return actor.info['tank_id']==10000064 and slot==2 and actor._skill(2,now)==339301


def can_recover(actor):
    return not (actor.info['tank_id']==10000051 and actor.form or
                actor.info['tank_id']==10000064 and actor.vanish or
                actor.info['tank_id']==10000082 and actor._vanished())


def safe_endpoint(actor,brain,seen,end,now):
    pos=actor.position_at(now)
    friends=sum(a.alive and a.camp==actor.camp and not a.info.get('npc_template')
                and math.dist(end,a.position_at(now))<=480 for a in actor.arena.actors.values())
    return mobility_goal_ok(brain,pos,end) and near(end,seen,360)<=friends+1


def ally_escape(actor,allies,seen,brain,now):
    pos=actor.position_at(now);goal=brain.get('goal',pos)
    candidates=[]
    for ally in allies:
        point=ally.position_at(now)
        if ally.id==actor.id or not ally.alive or ally.is_untargetable() or math.dist(pos,point)>getattr(actor,'teleport_range',432):continue
        end=actor.blink_destination(pos,point)
        if math.dist(end,goal)>math.dist(pos,goal)-72:continue
        if seen and min(math.dist(end,s['pos']) for s in seen)<min(math.dist(pos,s['pos']) for s in seen)+72:continue
        if safe_endpoint(actor,brain,seen,end,now):candidates.append((math.dist(end,goal),ally.id,point))
    if not candidates:return None
    _,ident,point=min(candidates)
    return (1,point,ident)


def support_choices(actor,allies,seen,now,brain=None,recovering=False):
    brain=brain or {};tank=actor.info['tank_id'];pos=actor.position_at(now);hp=ratio(actor)
    if getattr(actor,'ready',None) or getattr(actor,'vanish',None):return []
    if tank==10000042 and actor.evolution_available(now):
        return [(10,pos,0)]
    if tank==10000042 and actor.burst_available(now) and (recovering or hp<0.65) and near(pos,seen,actor.burst_radius)>=1:
        return [(10,pos,0)]
    # Support decisions also run when no ordinary enemy is visible.
    if tank==10000064 and actor.has_buff(339303,now) and not recovering and not brain.get('target'):
        choice=airborne_choice(actor,brain,seen,now)
        if choice:return [choice]
    if tank==10000064 and not actor.has_buff(339308,now):
        if actor.blocked('attack',now) or actor.mp<70 and near(pos,seen,600):return [(2,pos,actor.id)]
    if tank in (10000042,10000064) and (recovering or hp<.3) and near(pos,seen,600):
        choice=ally_escape(actor,allies,seen,brain,now)
        if choice:return [choice]
        if tank==10000042 and not getattr(actor,'teleport',None):
            threat=min(seen,key=lambda s:math.dist(pos,s['pos']),default=None)
            if threat is not None:
                away=(2*pos[0]-threat['pos'][0],2*pos[1]-threat['pos'][1])
                end=actor.blink_destination(pos,aimed(pos,away,actor.teleport_range,fixed=True))
                if math.dist(end,pos)>=96 and safe_endpoint(actor,brain,seen,end,now):
                    return [(1,end,0)]
    return []


def airborne_choice(actor,brain,seen,now):
    pos=actor.position_at(now)
    target=actor.gai_target(pos,now)
    if target is None:return None
    center=target.position_at(now)
    end=actor.gai_landing(center,now)
    return (2,center,target.id) if end is not None and safe_endpoint(actor,brain,seen,end,now) else None


def sword_endpoint(actor,dest,now):
    pos=actor.position_at(now)
    swords=[s for s in actor.swords if s['end']>now and s['generation']==actor.generation
            and in_strip(s['pos'],pos,dest,480,72)]
    if not swords:return None
    chosen=min(swords,key=lambda s:math.dist(pos,s['pos']))
    return actor.move_destination(pos,chosen['pos'])


def structure_choices(actor,brain,target,seen,dest,now):
    tank=actor.info['tank_id'];pos=actor.position_at(now)
    if tank==10000051 and not actor.rage_until:return [(1,dest,target['id'])]
    if tank==10000042 and math.dist(pos,target['pos'])<=FORMS[actor.stage][3]:
        return [(2,dest,target['id'])]
    if tank==10000062 and actor.mp>=25 and math.dist(pos,target['pos'])<=216:
        return [(2,pos,actor.id)]
    return []


def choices(actor,brain,target,seen,dest,retreat,blocked,now):
    tank=actor.info['tank_id'];pos=actor.position_at(now);ident=target['id']
    distance=math.dist(pos,target['pos']);result=[]
    if getattr(actor,'ready',None) or getattr(actor,'vanish',None):return []
    if tank==10000051:
        if actor.form and actor.form['phase']!='active':return []
        if not actor.form and (ratio(actor)<.6 or near(target['pos'],seen,168)>=2 or distance<220):
            point=mobility(actor,brain,target,seen,dest,retreat,now,480,blink=True)
            if point is not None:result.append((2,point,ident))
        if not actor.rage_until and distance<=basic_range(actor,now) and not blocked:result.append((1,dest,ident))
        if distance<=540:result.append((10,aim_in_range(actor,dest,480,now),ident))
    elif tank==10000042:
        if actor.burst_available(now) and distance<=actor.burst_radius:
            result.append((10,pos,0))
        if not retreat and not actor.teleport and 144<distance<=actor.teleport_range:
            end=actor.blink_destination(pos,target['pos'])
            if safe_endpoint(actor,brain,seen,end,now):result.append((1,dest,ident))
        if not actor.teleport and distance<=FORMS[actor.stage][3]:
            result.append((2,dest,ident))
    elif tank==10000064:
        if not retreat and actor.has_buff(339303,now):
            choice=airborne_choice(actor,brain,seen,now)
            if choice:result.append(choice)
        # Bankai Space step 2: the knock-up slash (339305) opens Gai Hac Luu.
        if actor._skill(2,now)==339305 and actor.mp>=40 and distance<=600:
            result.append((2,dest,ident))
        if actor.has_buff(339111,now) and in_strip(target['pos'],pos,dest,408,72):
            result.append((0,dest,ident))
        if not retreat and 180<distance<=432 and not target.get('ichigo_mark'):
            end=actor.blink_destination(pos,target['pos'])
            if safe_endpoint(actor,brain,seen,end,now):result.append((1,dest,ident))
        if distance<=600:result.append((10,dest,ident))
        if not actor.has_buff(339308,now) and distance<=600:result.append((2,pos,actor.id))
    elif tank==10000062:
        if actor.dash:return []
        if actor.mp>=25 and distance<=216:result.append((2,pos,actor.id))
        if distance<=480:
            # Place R first, then use native E's nearest intersected own sword.
            if not actor.swords:result.append((10,aim_in_range(actor,dest,480,now),ident))
            end=sword_endpoint(actor,dest,now)
            if end is None or safe_endpoint(actor,brain,seen,end,now) and (not retreat or math.dist(end,target['pos'])>distance):
                result.append((1,dest,ident))
        if distance<=540:result.append((10,aim_in_range(actor,dest,480,now),ident))
    elif tank==10000082:
        if actor._vanished() or actor.motion and actor.motion_kind==3 and actor.motion[3]>now:return []
        if not actor.form and (ratio(actor)<.65 or distance<380 or near(target['pos'],seen,216)>=2):
            point=mobility(actor,brain,target,seen,dest,retreat,now,720,blink=True)
            if point is not None:result.append((2,point,ident))
        if recast(actor,1,now):
            if retreat or distance>260:
                point=mobility(actor,brain,target,seen,dest,retreat,now,240,fixed=True)
                if point is not None:result.append((1,point,ident))
        elif distance<=480:result.append((1,dest,ident))
        if distance<=480:result.append((10,dest,ident))
    return result
