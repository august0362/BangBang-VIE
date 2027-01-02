"""Authoritative HP loss and applied control for a player's last death."""

import json
import sys
from collections import defaultdict

from bangbang.engine.viewers import human, private
from bangbang.persistence.template_repo import table_row_ro

PACKET_ID = 1996
WINDOW_MS = 10_000
MAX_ROWS = 64
PASSIVE_SLOT = 3  # passiveSkill() in skill_icons.js gives the passive the same number.


def action(actor, slot):
    skill_id = actor.slot_skill_id(slot)
    if slot == 4 and not skill_id:
        from bangbang.gameplay.modifiers.guild_combat import active
        skill_id = (active(actor) or {}).get('skill', 0)
    elif not skill_id:
        # Legacy kits declare their native IDs in the same module as the class.
        slots = getattr(sys.modules[type(actor).__module__], 'SLOTS', {})
        if isinstance(slots, tuple) and hasattr(actor, 'weather'):
            slots = slots[actor.weather]
        skill_id = slots.get(slot, 0) if isinstance(slots, dict) else 0
        column = {0: 'nBullet', 1: 'nSkill1', 2: 'nSkill2', 10: 'nSkill3'}.get(slot)
        if not skill_id and column:
            try:
                row = table_row_ro('TankBaseTemplate_table.xml', nTankId=actor.info['tank_id'])
                skill_id = int(row.get(column) or 0)
            except ValueError:
                pass
    phase = 0
    if skill_id == 342301:
        recast = getattr(actor, 'space_recast', None)
        phase = recast.get('stage', 2) if recast else 1
    return actor.id, skill_id, slot, phase


def _passive(tank):
    try:
        return int(table_row_ro('TankBaseTemplate_table.xml', nTankId=tank.info['tank_id']).get('nSkill3') or 0)
    except (KeyError, ValueError):
        return 0


def source_details(victim, source, *, basic=False, school='', reflected=False):
    if source is None:
        return (0, '', 0, 0, 0, -1, 0, school, reflected)
    arena = victim.arena
    owner = arena.actors.get(source.info.get('owner'))
    # What a summon does belongs to the tank that called it.
    tank = owner if owner and not owner.info.get('npc_template') else source
    context = getattr(arena, 'recap_action', None)
    skill, slot, phase = context[1:] if context and context[0] in (source.id, tank.id) else (0, -1, 0)
    if basic and tank is source:
        skill, slot, phase = 0, 0, 0
    elif slot == -1 and not reflected and not tank.info.get('npc_template'):
        # Nothing was cast: orbs, cries, ghosts and other effects of the passive.
        skill = _passive(tank)
        slot = PASSIVE_SLOT if skill else -1
    flight = getattr(arena, 'current_flight', None) or {}
    projectile = flight.get('template', 0) if getattr(arena, 'recap_event_owner', None) == source.id else 0
    return (tank.id, str(tank.info.get('name') or '')[:80],
            (owner or source).info.get('tank_id') or 0, skill,
            projectile, slot, phase, school, reflected)


def _record(actor, now, source, *, hp=0, buff=0, effect=0, duration=0):
    entries = getattr(actor, 'recap_history', None)
    if entries is None:
        entries = actor.recap_history = []
    cutoff = now - WINDOW_MS
    if entries and entries[0]['hit_at'] < cutoff:
        entries[:] = [entry for entry in entries if entry['hit_at'] >= cutoff]
    entries.append(dict(hit_at=now, source=source, hp=hp, buff=buff, effect=effect, duration=duration))


def record_hp(actor, loss, now, credit):
    if not human(actor) or loss <= 0:
        return
    source = actor.arena.actors.get(credit[0]) if credit else None
    if source is None:
        context = getattr(actor.arena, 'recap_action', None)
        source = actor.arena.actors.get(context[0]) if context else None
    details = getattr(actor, 'recap_damage', None) or source_details(actor, source)
    _record(actor, now, details, hp=round(loss * 1000))


def record_control(actor, source, buff, effect, duration, now):
    if human(actor):
        _record(actor, now, source_details(actor, source), buff=buff, effect=effect, duration=duration)


def finish(actor, now):
    if not human(actor):
        return []
    entries = [entry for entry in getattr(actor, 'recap_history', ()) if 0 <= now - entry['hit_at'] <= WINDOW_MS]
    actor.recap_history = []
    damage = defaultdict(lambda: [0, 0, 0])
    control = defaultdict(lambda: [0, 0, 0])
    for entry in entries:
        elapsed = now - entry['hit_at']
        source = entry['source']
        if entry['hp']:
            row = damage[source]
            row[0] += entry['hp']
        else:
            row = control[(*source, entry['buff'], entry['effect'])]
            row[0] = max(row[0], entry['duration'])
        row[1] += 1
        row[2] = elapsed
    ordered_damage = sorted(damage.items(), key=lambda item: -item[1][0])
    ordered_control = sorted(control.items(), key=lambda item: item[1][2])
    actor.last_death_recap = dict(sceneId=actor.scene_id, deathId=actor.generation,
                                  windowMs=WINDOW_MS, total=sum(entry['hp'] for entry in entries),
                                  damage=[[*source, *row] for source, row in ordered_damage[:MAX_ROWS]],
                                  control=[[*source, *row] for source, row in ordered_control[:MAX_ROWS]])
    return snapshot(actor)


def snapshot(actor):
    data = getattr(actor, 'last_death_recap', None)
    if data is None:
        return []
    body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return [private(actor, (PACKET_ID, body))]
