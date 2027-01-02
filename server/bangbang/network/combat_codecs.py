"""Native battle packet layouts and HTML5 extensions."""
import struct

MAP_PING_REQUEST = 620
MAP_PING_NOTICE = 1780
MAP_PING_BODY = struct.Struct('<IBHH')
SKILL_UPGRADE_REQUEST = 621
SKILL_UPGRADE_NOTICE = 1998
SKILL_UPGRADE_BODY = struct.Struct('<IB')

# Optional C503 byte for Triệu Vân's second Space.
LONG_SAT_PRESS, LONG_SAT_TAP, LONG_SAT_DRAG = 1, 2, 3
LONG_SAT_INPUTS = (LONG_SAT_PRESS, LONG_SAT_TAP, LONG_SAT_DRAG)
# Optional C503 byte on slot 0: the client's auto-fire basic (not a click).
AUTO_BASIC_INPUT = 1
# Optional C503 byte on slot 1: Kakashi held E to give up the copied skill.
DROP_COPY_INPUT = 1
# ... or held E with nothing copied: start copying the target's ultimate.
COPY_ULT_INPUT = 2
# Distinct from hold-to-drop and hold-to-copy on Kakashi's E.
COPY_LONG_SAT_PRESS, COPY_LONG_SAT_DRAG = 3, 4
# Black Panther pressed E shortly with a charged suit: burst on the spot, no leap.
BURST_HERE_INPUT = 5


def read_map_ping(payload):
    if len(payload) != MAP_PING_BODY.size:
        raise ValueError('Map ping payload length')
    scene_id, kind, x, y = MAP_PING_BODY.unpack(payload)
    if not scene_id or not 1 <= kind <= 4:
        raise ValueError('Map ping scene or kind')
    return scene_id, kind, x, y


def map_ping_notice(scene_id, owner_id, kind, x, y):
    return MAP_PING_NOTICE, struct.pack('<IIBHH', scene_id, owner_id, kind, x, y)


def read_skill_upgrade(payload):
    if len(payload) != SKILL_UPGRADE_BODY.size:
        raise ValueError('Skill upgrade payload length')
    scene_id, slot = SKILL_UPGRADE_BODY.unpack(payload)
    if not scene_id or slot not in (1, 2, 4, 10):
        raise ValueError('Skill upgrade scene or slot')
    return scene_id, slot


def skill_ranks_notice(level, points, ranks):
    return SKILL_UPGRADE_NOTICE, struct.pack(
        '<BBBBBB', int(level), int(points),
        int(ranks.get('1', 0)), int(ranks.get('2', 0)),
        int(ranks.get('4', 0)), int(ranks.get('10', 0)),
    )


def props(skill, slot, count=-1, end=0, next_charge=0):
    return struct.pack('<IBbQQ', skill, slot, count, end, next_charge)


_PACK_H = struct.Struct('<H').pack
_PACK_SKILL_EVENT = struct.Struct('<IIIhhhhBB').pack
_PACK_MOVE_EVENT = struct.Struct('<IhhhBB').pack
_PACK_STOP_MOVE = struct.Struct('<IIhh').pack
_EMPTY_SCENE_VEC = b'\x00\x00'


def _pack_scene_vec(v):
    n = len(v)
    if n == 0:
        return _EMPTY_SCENE_VEC
    if n == 1:
        return _PACK_H(1) + v[0]
    return _PACK_H(n) + b''.join(v)


def scene(*, moves=(), fires=(), skills=(), hp=(), mp=(), blown_bullets=(), expired_bullets=(), shields=(), removed=()):
    return 1564, (
        _pack_scene_vec(moves)
        + _pack_scene_vec(fires)
        + _pack_scene_vec(skills)
        + _pack_scene_vec(hp)
        + _EMPTY_SCENE_VEC
        + _pack_scene_vec(mp)
        + _pack_scene_vec(blown_bullets)
        + _pack_scene_vec(removed)
        + _pack_scene_vec(expired_bullets)
        + _pack_scene_vec(shields)
    )


def skill_event(skill, start, dest, target=0, *, owner=1, ready=0):
    sx, sy = start
    dx, dy = dest
    return _PACK_SKILL_EVENT(owner, target, skill, round(sx), round(sy), round(dx), round(dy), ready, 1)


def move_event(position, speed, kind, owner=1):
    px, py = position
    return _PACK_MOVE_EVENT(owner, round(px), round(py), speed, 8, kind)


def stop_move(scene_id, owner, position):
    """NotifyStopMove: cancel the current client tween and set its position."""
    px, py = position
    return 1554, _PACK_STOP_MOVE(scene_id, owner, round(px), round(py))


def team_space_cooldowns(packets, arena, viewer=None):
    """Feed native teammate portraits only Space, never another slot's timer.

    BattleSkillModel.updateSelfCampSkill filters non-Space for self only.
    Other owners share one PropsInfo per portrait, so E/R/basic would overwrite
    Space. Keep self's full skill packets untouched for its own hotbar.
    """
    player = viewer or arena.player

    def teammate(actor):
        return (actor is not None and actor is not player
                and not actor.info.get('npc_template')
                and actor.info.get('in_room', True) and actor.camp == player.camp)

    def portrait(body):
        # The portrait reads only nEndTime. Match SkillTool.getEndTimeStmp:
        # no charges means wait for the later of the gap and next recharge.
        count, end, charge = struct.unpack_from('<bQQ', body, 5)
        if count == 0 and charge > end:
            return body[:6] + struct.pack('<Q', charge) + body[14:]
        return body

    result = []
    for mid, body in packets:
        if mid == 1572:
            owner, = struct.unpack_from('<I', body, 22)
            if owner != player.id:
                if body[4] != 2 or not teammate(arena.actors.get(owner)):
                    continue
                body = portrait(body)
        result.append((mid, body))
        if mid == 1550:
            # Self's portrait also needs a fresh value after initSkill().
            result.append(player._cooldown(2))
        elif mid == 1551:
            # Initial entry/new round: views now exist. Explicit zeros clear
            # the client's per-owner cache left over from the previous match.
            for actor in arena.actors.values():
                if teammate(actor):
                    _, cooldown = actor._cooldown(2)
                    result.append((1572, portrait(cooldown)))
        elif mid == 1552:
            actor = arena.actors.get(struct.unpack_from('<I', body)[0])
            if teammate(actor):
                _, cooldown = actor._cooldown(2)
                result.append((1572, portrait(cooldown)))
    return result


def immediate_positions(packets, scene_id):
    """Send authoritative snaps immediately, not into CTank's walking queue.

    MOVE_SERVER (5, direction NONE) is currently used for teleports/stops.
    Native NotifyStopMove expresses exactly that intent and clears old tweens.
    Leave timed pushes, dashes and every non-movement vector unchanged.
    """
    result=[]
    for mid,body in packets:
        if mid!=1564:
            result.append((mid,body));continue
        count,=struct.unpack_from('<H',body)
        if not count:
            result.append((mid,body));continue
        moves=[]
        for offset in range(2,2+12*count,12):
            owner,x,y,speed,direction,kind=struct.unpack_from('<IhhhBB',body,offset)
            if kind==5 and direction==8 and speed==0:
                if moves:
                    result.append(scene(moves=tuple(moves)));moves=[]
                packet=stop_move(scene_id,owner,(x,y))
                if not result or result[-1]!=packet:result.append(packet)
            else:moves.append(body[offset:offset+12])
        tail=body[2+12*count:]
        if moves or any(tail):
            result.append((mid,struct.pack('<H',len(moves))+b''.join(moves)+tail))
    return result
