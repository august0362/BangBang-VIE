"""Frozen player / opted-in bot crystals; ruleset-aware competitive & PvE combat rules."""
from bangbang.engine.combat_math import D
from bangbang.ai.loadouts import eligible

_ZERO = D(0)
_ONE = D(1)

COMPETITIVE_CDR_CAP = D('0.45')
PVE_CDR_CAP = D('0.50')
MAX_CRIT_CHANCE = D('1')
MAP_HASTE_BUFF_ID = 30113
MAP_HASTE_CDR = D('0.15')
COMPETITIVE_SLOT_LIMIT = 30

FLAT = {2: ('iArmor', 'iEgArmor'), 4: ('iAttack',), 5: ('iEgAtk',),
        6: ('iArmor',), 7: ('iEgArmor',), 8: ('iCentesis',), 9: ('iEgCtsis',), 12: ('iHp',)}

_COMPETITIVE_MAX_BY_ATTR = None


def _competitive_max_by_attr():
    global _COMPETITIVE_MAX_BY_ATTR
    if _COMPETITIVE_MAX_BY_ATTR is None:
        from bangbang.services.crystal_service import competitive_catalog
        cat = competitive_catalog()
        _COMPETITIVE_MAX_BY_ATTR = {
            int(entry['attr_type']): (int(entry['value_type']), abs(D(str(entry['base_lv3_value']))))
            for entry in cat['types'].values()
        }
    return _COMPETITIVE_MAX_BY_ATTR


def _ruleset_is_competitive(ruleset):
    if ruleset is None:
        return False
    if isinstance(ruleset, dict):
        if 'competitive_crystals' in ruleset:
            return bool(ruleset['competitive_crystals'])
        return bool(ruleset.get('competitive', False))
    if isinstance(ruleset, str):
        return ruleset == 'pvp_competitive'
    if hasattr(ruleset, 'competitive_crystals'):
        return bool(getattr(ruleset, 'competitive_crystals'))
    return bool(getattr(ruleset, 'competitive', False))


def is_competitive(actor_or_info):
    """Check whether combat is running under the competitive PvP ruleset.

    Delegates to `bangbang.engine.ruleset.is_competitive_arena` when available,
    with a safe standalone fallback inspecting `arena.pk['ruleset']` or `info['ruleset']`.
    """
    if isinstance(actor_or_info, dict):
        if 'ruleset' in actor_or_info:
            return _ruleset_is_competitive(actor_or_info.get('ruleset'))
        return bool(actor_or_info.get('competitive_crystals') is not None and not actor_or_info.get('crystals'))
    try:
        from bangbang.engine.ruleset import is_competitive_arena
        return bool(is_competitive_arena(actor_or_info))
    except ImportError:
        pass
    arena = getattr(actor_or_info, 'arena', None)
    pk = getattr(arena, 'pk', None) if arena is not None else None
    if isinstance(pk, dict) and 'ruleset' in pk:
        return _ruleset_is_competitive(pk.get('ruleset'))
    info = getattr(actor_or_info, 'info', None)
    if isinstance(info, dict) and 'ruleset' in info:
        return _ruleset_is_competitive(info.get('ruleset'))
    return False


def _clamp_competitive_entries(entries):
    limits = _competitive_max_by_attr()
    clamped = []
    for attr, kind, value in list(entries)[:COMPETITIVE_SLOT_LIMIT]:
        attr_id = 6 if int(attr) == 2 else int(attr)
        spec = limits.get(attr_id)
        if spec is None:
            continue
        expected_kind, max_mag = spec
        if int(kind) != expected_kind:
            continue
        val = D(value)
        if val > max_mag:
            val = max_mag
        elif val < -max_mag:
            val = -max_mag
        clamped.append((attr_id, int(kind), val))
    return clamped


def _resolve_crystals(info, *, competitive=False):
    if not competitive:
        return info.get('crystals') or ()
    comp_entries = info.get('competitive_crystals')
    if comp_entries is not None:
        return _clamp_competitive_entries(comp_entries)
    board = info.get('crystal_board')
    if board:
        from bangbang.services.crystal_service import competitive_build_from_legacy_board
        return _clamp_competitive_entries(competitive_build_from_legacy_board(board))
    raw = info.get('crystals')
    if not raw:
        return ()
    return _clamp_competitive_entries(raw)


def bonus(actor, attributes, value_type=2):
    if not eligible(actor.id, actor.info):
        return _ZERO
    comp = is_competitive(actor)
    source = (actor.info.get('competitive_crystals') if comp and actor.info.get('competitive_crystals') is not None
              else actor.info.get('crystal_board') if comp and actor.info.get('crystal_board')
              else actor.info.get('crystals'))
    if not source:
        return _ZERO
    cache = getattr(actor, '_crystal_cache', None)
    key = (id(source), len(source), comp)
    if cache is None or cache[0] != key:
        entries = _resolve_crystals(actor.info, competitive=comp)
        sums = {}
        for attr, kind, value in entries:
            k = (int(kind), int(attr))
            sums[k] = sums.get(k, _ZERO) + D(value)
        cache = (key, sums)
        actor._crystal_cache = cache
    else:
        sums = cache[1]
    total = _ZERO
    for attr in attributes:
        val = sums.get((value_type, attr))
        if val is not None:
            total += val
    return total


def apply_flat(stats, info, *, competitive=None):
    comp = is_competitive(info) if competitive is None else bool(competitive)
    for attr, kind, value in _resolve_crystals(info, competitive=comp):
        if int(kind) == 1:
            for field in FLAT.get(int(attr), ()):
                stats[field] = str(D(stats[field]) + D(value))
    return stats


def _haste_cdr(actor):
    has_buff = getattr(actor, 'has_buff', None)
    clock = getattr(actor, 'clock', None)
    if callable(has_buff) and callable(clock) and has_buff(MAP_HASTE_BUFF_ID, clock()):
        return MAP_HASTE_CDR
    return _ZERO


def cooldown(actor, duration, slot):
    if slot == 0 or (slot in (1, 2, 10) and hasattr(actor, {1: 'e_next_charge', 2: 'space_next_charge', 10: 'r_next_charge'}[slot])):
        return duration
    comp = is_competitive(actor)
    crystal_rate = bonus(actor, (16,))
    if comp:
        military_rate = _ZERO
    else:
        from bangbang.services.military_rank import cooldown_rate
        military_rate = cooldown_rate(actor)
    from bangbang.gameplay.modifiers.battle_levels import SKILL_SLOTS, enabled, row, skill_cdr_rate
    owner = vars(actor).get('_host', actor)
    level_rate = D(row(owner.info.get('battle_level', 1))['fSkillCoolTimeReduceRate']) if enabled(actor) else _ZERO
    haste_rate = _haste_cdr(actor)
    total_cdr = level_rate - crystal_rate - military_rate + haste_rate
    cap = COMPETITIVE_CDR_CAP if comp else PVE_CDR_CAP
    result = D(duration) * (_ONE - min(cap, total_cdr)) if total_cdr > _ZERO else D(duration)
    if actor.arena.geometry.id == 174:
        from bangbang.gameplay.modes.pvp.jungle_mode import BLUE
        if owner.has_buff(BLUE, actor.arena.clock()):
            result *= D('.8')
        eff_slot = 1 if actor is not owner else (slot if slot in SKILL_SLOTS else getattr(actor.arena, 'current_slot', None))
        if eff_slot in (1, 2, 10):
            rank_cdr = skill_cdr_rate(owner, eff_slot)
            if rank_cdr > _ZERO:
                result *= (_ONE - rank_cdr)
    return max(0, round(result))


def critical(actor, key, *, basic, school, handled, reflected, resolved, extra_rate=_ZERO):
    rate = min(MAX_CRIT_CHANCE, max(_ZERO, bonus(actor, (27,)) + D(extra_rate)))
    if not basic or school == 'true' or handled or reflected or resolved or rate <= _ZERO:
        return False
    cache = actor.crystal_crits
    if key not in cache:
        cache[key] = actor.arena.rng.random() < float(rate)
    return cache[key]


def vamp(actor, target, *, basic, reflected, resolved, allowed):
    if not allowed or reflected or resolved or target.camp == actor.camp:
        return _ZERO
    return bonus(actor, (28 if basic else 29,))


def regenerate(actor, now):
    amount = bonus(actor, (26,), 1)
    if not amount:
        return []
    if not actor.alive or actor.in_stasis():
        actor.crystal_heal_at = now + 5000
        return []
    packets = []
    while actor.crystal_heal_at <= now:
        packets += actor.restore_hp(amount, actor.crystal_heal_at)
        actor.crystal_heal_at += 5000
    return packets
