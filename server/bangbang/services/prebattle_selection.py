"""Native select/lock packets; the Garage primary UUID never changes here."""
import math
import struct

from bangbang.persistence.roster_policy import (
    ensure_active_selected_tank,
    is_retired_tank,
    resolve_active_tank_record,
)

SELECT_SECONDS = 60
ALL_LOCKED_SECONDS = 10  # countdown left once every player has locked


def use_tank(state, record):
    state.update(tank_id=record['tank_id'], tank_level=record['level'],
                 tank_strength=record.get('stth_level', 0),
                 tank_ext=record.get('external_id', 0), halo_id=record.get('halo_id', 0),
                 skin_frame_type=record.get('skin_frame_type', 0))


def begin(state, records):
    primary = ensure_active_selected_tank(state, records)
    if primary is None:
        raise ValueError('Không có tank khả dụng để vào trận.')
    state['match_tank_uuid'] = primary['uuid']
    state['tank_selection'] = {'remaining': SELECT_SECONDS}


def tank_for_battle(state, records):
    match_uuid = state.get('match_tank_uuid')
    if match_uuid:
        record = next((r for r in records if r['uuid'] == match_uuid
                       and r.get('cont_type', 0) == 0 and not is_retired_tank(r['tank_id'])), None)
        if record is not None:
            use_tank(state, record)
            return record
    return ensure_active_selected_tank(state, records)


def restore_primary(state, records):
    if state.pop('match_tank_uuid', None) is not None:
        primary = resolve_active_tank_record(state, records)
        if primary is not None:
            state['selected_tank_uuid'] = primary['uuid']
            use_tank(state, primary)
    state.pop('tank_selection', None)


def select(state, payload, records, supported):
    if not state.get('tank_selection') or state.get('battle'):
        return None
    if state['tank_selection'].get('locked'):
        raise ValueError('Tank already locked for this match')
    if len(payload) < 13 or any(payload[13:]):
        raise ValueError('Invalid C215 select-tank packet')
    scene, tank, container, room_type = struct.unpack_from('<IIIB', payload)
    room = state['room']
    if scene != room['room_id'] or room_type != room['room_type']:
        raise ValueError('Select-tank scene/type mismatch')
    record = next((r for r in records if r['tank_id'] == tank
                   and r.get('cont_type', 0) == container), None)
    if container != 0 or is_retired_tank(tank) or tank not in supported or record is None:
        raise ValueError('Select-tank requires an owned, supported tank')
    use_tank(state, record)
    state['match_tank_uuid'] = record['uuid']
    return record


def pair_payload(state, char_data, locked_ids):
    room = state['room']
    seconds = max(0, math.ceil(state['tank_selection']['remaining']))
    return (struct.pack('<IIBH', room['room_id'], room['map_id'], room['room_type'], len(char_data))
            + b''.join(char_data) + struct.pack('<H', len(locked_ids))
            + b''.join(struct.pack('<I', ident) for ident in locked_ids)
            + struct.pack('<I', seconds))


def selected_payload(ident, tank, external, skin_frame=0, command=0):
    return struct.pack('<6I', ident, tank, 0, external, skin_frame, command)


def select_supplementary(state, group, *, db=None, profile=None, ruleset=None):
    """Freely choose any of the 16 competitive supplementary skills before match start; locked in battle."""
    if state.get('battle'):
        raise ValueError('Supplementary skill is locked after match start')
    from bangbang.engine.ruleset import CombatRuleset, get_arena_ruleset
    rs = CombatRuleset.from_dict(ruleset) if ruleset is not None else get_arena_ruleset(state)
    if not rs.competitive_supplementary:
        raise ValueError('Competitive supplementary selection is only available in competitive rulesets')
    from bangbang.gameplay.modifiers import guild_combat
    group = int(group)
    if db is not None:
        from bangbang.services import guild_service
        chosen = guild_service.select_competitive_supplementary(db, group, profile=profile, state=state)
    elif group == 0:
        chosen = {}
    else:
        spec = guild_combat.supplementary_spec(group)
        if spec is None:
            raise ValueError(f'Invalid supplementary skill group: {group}')
        lvl = int(guild_combat.supplementary_catalog().get('competitive_level', 9))
        chosen = {'1': dict(group=int(spec['group']), level=lvl, skill=int(spec['competitive_skill_id']))}
    build = dict(state.get('guild_build') or {})
    if '1' in chosen:
        build['1'] = dict(chosen['1'])
    else:
        build.pop('1', None)
    state['guild_build'] = build
    return guild_combat.command(build)


def supplementary_command(state):
    from bangbang.gameplay.modifiers import guild_combat
    return guild_combat.command(state.get('guild_build') or {})
