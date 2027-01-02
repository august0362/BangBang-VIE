"""Who helped with a kill, and who earns the medals of a PvP match.

An assist goes to everybody who, within 7 s before the kill, hurt the victim (a hit on its shield
and the hits of own summons count), controlled or slowed it, or used a heal, shield or buff on the killer.
MVP is the best share of the own team in kills, fighting and damage taken, minus one point per death.
"""
from bangbang.engine.combat_math import D

ASSIST_MS = 7000
ACTIVE_SLOTS = (1, 2, 4, 10)  # Auras and passives run all match long: they are no help with one kill.
SUPPORT, MVP = 16, 17  # Unused places of the native 21-int score row, read by battle_insights.js.
ASSIST_SHARE = .7
CONTROL_HP = 200  # One second of control is worth this much damage.
BASE_MAPS = (12, 14, 50, 169, 174)
OBJECTIVE_MAPS = (*BASE_MAPS, 7, 9, 10, 37, 170, 70)  # Bases, capture points, escort.


def _player(arena, ident):
    """The tank on the score board behind a source; what a summon does belongs to its owner."""
    actor = arena.actors.get(ident)
    if actor is None:
        return None
    if ident not in arena.pk['stats']:
        owner = arena.actors.get(actor.info.get('owner'))
        actor = owner if owner and owner.camp == actor.camp and owner.id in arena.pk['stats'] else None
    return actor


def _running(arena):
    pk = arena.pk
    return bool(pk) and not pk['finished'] and not pk.get('happy_mode') and 'stats' in pk


def _add(arena, ident, key, amount):
    row = arena.pk.setdefault('effort', {}).setdefault(ident, {})
    row[key] = row.get(key, 0) + amount


def _note(arena, book, target, helper, now):
    arena.pk.setdefault(book, {}).setdefault(target.id, {})[helper.id] = dict(
        generation=helper.generation, target_generation=target.generation, hit_at=now)


def _pair(arena, target, source, *, allied):
    """The tank on the board that helped or hurt the target, or None when it does not count."""
    if source is None or not _running(arena) or target.id not in arena.pk['stats']:
        return None
    helper = _player(arena, source.id)
    if helper is None or helper.id == target.id or (helper.camp == target.camp) != allied:
        return None
    return helper


def hurt(arena, target, source, amount, now):
    """HP or shield taken from a tank by an enemy."""
    helper = _pair(arena, target, source, allied=False) if amount > 0 else None
    if helper:
        _add(arena, helper.id, 'damage', amount)
        _add(arena, target.id, 'taken', amount)
        _note(arena, 'harmed', target, helper, now)


def absorbed(arena, target, source, before, after, now):
    """Shield HP used up by one hit: a hit for the enemy, protection for who gave the shield."""
    left = {shield.shield_id: D(shield.remaining) for shield in after}
    total = D(0)
    for shield in before:
        used = D(shield.remaining) - left.get(shield.shield_id, D(0))
        if used <= 0 or shield.expires_ms <= now:
            continue
        total += used
        if source is not None and source.camp != target.camp:
            helper = _pair(arena, target, arena.actors.get(target.buff_sources.get(int(shield.shield_id))), allied=True)
            if helper:
                _add(arena, helper.id, 'shield', used)
    hurt(arena, target, source, total, now)


def healed(arena, target, source, amount, now):
    helper = _pair(arena, target, source, allied=True) if amount > 0 else None
    if helper:
        _add(arena, helper.id, 'heal', amount)
        _note(arena, 'helped', target, helper, now)


def buffed(arena, target, source, now):
    action = getattr(arena, 'recap_action', None)
    if action and action[0] == source.id and action[2] in ACTIVE_SLOTS:
        helper = _pair(arena, target, source, allied=True)
        if helper:
            _note(arena, 'helped', target, helper, now)


def controlled(arena, target, source, duration, now, *, slow):
    helper = _pair(arena, target, source, allied=False)
    if not helper:
        return
    _note(arena, 'harmed', target, helper, now)
    if slow or duration <= 0:
        return
    held = arena.pk.setdefault('control', {})
    until = max(now, held.get(target.id, {}).get('end', now))
    if now + duration > until:  # Control on top of control adds only what it adds in time.
        _add(arena, helper.id, 'control_ms', now + duration - until)
        held[target.id] = dict(source=helper.id, end=now + duration)


def objective(arena, actor, amount):
    if _running(arena) and actor.id in arena.pk['stats']:
        _add(arena, actor.id, 'objective', amount)


def assistants(arena, victim, killer, now):
    """Ids of the tanks that get an assist for this kill; the notes of this life are used up."""
    pk = arena.pk
    held = pk.get('control', {}).pop(victim.id, None)
    if held and held['end'] > now and held['source'] in pk.get('effort', {}):
        _add(arena, held['source'], 'control_ms', now - held['end'])
    notes = [(victim, pk.get('harmed', {}).pop(victim.id, {}))]
    if killer is not None and killer.camp != victim.camp:
        notes.append((killer, pk.get('helped', {}).get(killer.id, {})))
    pk.get('helped', {}).pop(victim.id, None)
    found = []
    for target, records in notes:
        for ident, note in records.items():
            actor = arena.actors.get(ident)
            if (actor and actor is not killer and ident not in found and actor.camp != victim.camp
                    and actor.generation == note['generation'] and target.generation == note['target_generation']
                    and now - note['hit_at'] <= ASSIST_MS):
                found.append(ident)
    return found


def support_points(pk, ident):
    row = pk.get('effort', {}).get(ident, {})
    return (10 * pk['stats'][ident][3] + float(row.get('heal', 0) + row.get('shield', 0)) / 100
            + 2 * row.get('control_ms', 0) / 1000)


def mvp_points(arena):
    """{id: points}; every share is taken within the own team, so both teams are comparable."""
    pk = arena.pk
    stats, effort = pk['stats'], pk.get('effort', {})
    teams = {}
    for ident in stats:
        if ident in arena.actors:
            teams.setdefault(arena.actors[ident].camp, []).append(ident)
    buildings = pk.get('structure_damage', {}) if arena.geometry.id in BASE_MAPS else None
    points = {}
    for members in teams.values():
        parts = {}
        for ident in members:
            row = effort.get(ident, {})
            damage = max(float(row.get('damage', 0)), stats[ident][6])
            goal = (buildings.get(ident, 0) if buildings is not None else
                    row.get('objective', 0) if arena.geometry.id in OBJECTIVE_MAPS else 0)
            parts[ident] = (stats[ident][1] + ASSIST_SHARE * stats[ident][3],
                            damage + float(row.get('heal', 0) + row.get('shield', 0))
                            + CONTROL_HP * row.get('control_ms', 0) / 1000,
                            float(row.get('taken', 0)), float(goal))
        totals = [sum(column) for column in zip(*parts.values())]
        weights = (35, 35, 10, 20) if totals[3] > 0 else (45, 45, 10, 0)
        for ident, values in parts.items():
            points[ident] = sum(weight * value / total for weight, value, total in zip(weights, values, totals)
                                if total > 0) - stats[ident][0]
    return points


def update_row(arena):
    """Put the current points on the score row for the medals shown during the match."""
    pk = arena.pk
    if not _running(arena):
        return
    for ident, value in mvp_points(arena).items():
        pk['stats'][ident][SUPPORT] = round(support_points(pk, ident) * 10)
        pk['stats'][ident][MVP] = round(value * 10)


def medals(arena, winner=None):
    """{'kill', 'assist', 'mvp', 'best_loser', 'destroyer'}: id of the holder or None."""
    pk = arena.pk
    stats, winner = pk['stats'], winner or pk.get('winner', 0)
    ids = [ident for ident in stats if ident in arena.actors]
    best = lambda found, value: max(found, key=lambda i: (value(i), stats[i][6], -i), default=None)
    points = mvp_points(arena)
    support = {ident: support_points(pk, ident) for ident in ids}
    buildings = pk.get('structure_damage', {}) if arena.geometry.id in BASE_MAPS else {}
    rounded = lambda ident: round(points[ident], 6)
    return dict(
        kill=best([i for i in ids if stats[i][1] > 0], lambda i: stats[i][1]),
        assist=best([i for i in ids if support[i] > 0], support.get),
        mvp=best([i for i in ids if arena.actors[i].camp == winner], rounded) if winner else None,
        best_loser=best([i for i in ids if arena.actors[i].camp == 3 - winner], rounded) if winner else None,
        destroyer=best([i for i in ids if buildings.get(i, 0) > 0], buildings.get))
