"""Read the existing client tables without substituting provisional V1 values.

SkillData and BulletExhibitTableData call HashMap.put in XML order, so the final
SkillTemplate/BulletExhibit entry for an ID wins. Other ambiguous tables need a verified parser policy;
in particular, this module does not guess how duplicate Effect IDs execute.
Missing fields remain absent. Consumers must not silently invent a stat/skill.
"""
from __future__ import annotations

from functools import lru_cache
import json
from typing import Any, Callable, Mapping, Sequence
from bangbang.persistence.storage import template_rows, database_path

_OVERLAY_KEYS = {
    'TankBaseTemplate_table.xml': ('nTankId',),
    'TankUpTemplate_table.xml': ('nTankId', 'nLevel'),
    'TankStrengthenTemplate_table.xml': ('nTankId', 'nTankLevel', 'nLevel'),
    'SkillTemplate_table.xml': ('nId',),
    'EffectTemplate_table.xml': ('nId',),
    'BuffTemplate_table.xml': ('nBuffId',),
    'BulletExhibit_table.xml': ('nBulletId',),
    'TankExternalTemplate_table.xml': ('nId',),
    'CrystalTankRmdTemplate_table.xml': ('nTankId',),
    'ItemTemplate_table.xml': ('nItemId',),
    'GuildSkillTemplate_table.xml': ('nGuildSkillId', 'nLevel'),
    'SceneItem_Templet.xml': ('nItemId',),
    'PropsTemplate_table.xml': ('nTemplateId',),
}
_OVERLAY_FILES = ('supplementary_skills.json', 'map_buffs_v1.json', 'songoku_v2.json', 'luffy_rework.json', 'wukong_rework.json')
_CUSTOM_OVERLAYS: dict[str, dict[str, list[dict[str, str]]]] = {}
_CACHE_LISTENERS: list[Callable[[], None]] = []


def add_cache_listener(callback: Callable[[], None]) -> None:
    if callback not in _CACHE_LISTENERS:
        _CACHE_LISTENERS.append(callback)


def clear_template_caches() -> None:
    """Invalidate merged template caches and dependent module caches."""
    _rows.cache_clear()
    _matching_row.cache_clear()
    for cb in list(_CACHE_LISTENERS):
        cb()


def register_custom_overlays(
    source_id: str,
    tables: Mapping[str, Sequence[Mapping[str, Any]]],
) -> None:
    """Register read-only in-memory template rows for a custom tank or extension."""
    cleaned: dict[str, list[dict[str, str]]] = {}
    for filename, entries in tables.items():
        if filename not in _OVERLAY_KEYS:
            raise ValueError(f'Unsupported overlay template table: {filename}')
        if not entries:
            continue
        cleaned[filename] = [{k: str(v) for k, v in entry.items() if v is not None} for entry in entries]
    _CUSTOM_OVERLAYS[str(source_id)] = cleaned
    clear_template_caches()


def unregister_custom_overlays(source_id: str) -> None:
    """Remove previously registered custom template overlays for *source_id*."""
    if _CUSTOM_OVERLAYS.pop(str(source_id), None) is not None:
        clear_template_caches()


def custom_overlay_sources() -> tuple[str, ...]:
    return tuple(_CUSTOM_OVERLAYS.keys())


@lru_cache(maxsize=8)  # One entry per _OVERLAY_FILES name.
def _load_overlay_json(name: str) -> dict:
    from bangbang.application.paths import GAMEPLAY_DATA_DIR
    return json.loads((GAMEPLAY_DATA_DIR / name).read_text(encoding='utf-8'))


def _merge_m10a_overlays(filename: str, rows: tuple[dict[str, str], ...]) -> tuple[dict[str, str], ...]:
    """Apply read-only in-memory M10A Balance V1 and custom overlays without mutating SQLite."""
    key_fields = _OVERLAY_KEYS.get(filename)
    if key_fields is None:
        return rows
    additions = []
    for name in _OVERLAY_FILES:
        entries = _load_overlay_json(name).get('template_overlays', {}).get(filename)
        if entries:
            additions.extend(entries)
    for overlay_tables in _CUSTOM_OVERLAYS.values():
        entries = overlay_tables.get(filename)
        if entries:
            additions.extend(entries)
    if not additions:
        return rows
    result = [dict(row) for row in rows]
    existing = {tuple(row.get(k) for k in key_fields) for row in result}
    for entry in additions:
        row = {k: str(v) for k, v in entry.items() if v is not None}
        key = tuple(row.get(k) for k in key_fields)
        if key not in existing:
            result.append(row)
            existing.add(key)
    return tuple(result)


def merge_overlay_rows(filename: str, base_rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, str], ...]:
    """Merge M10A + custom in-memory overlays onto caller-supplied rows."""
    normalized = tuple({k: str(v) for k, v in row.items() if v is not None} for row in base_rows)
    return _merge_m10a_overlays(filename, normalized)


class _TableRows(tuple):
    """Indexes belong to this loaded table, so clearing _rows drops them too."""
    def __init__(self, rows):
        self.indexes = {}

    def candidates(self, keys):
        if not keys:
            return self
        field, value = keys[0]
        if field not in self.indexes:
            index = {}
            for row in self:
                index.setdefault(row.get(field), []).append(row)
            self.indexes[field] = index
        return self.indexes[field].get(str(value), ())


@lru_cache(maxsize=32)
def _rows(filename: str, database: str) -> tuple[dict[str, str], ...]:
    from bangbang.gameplay.modes.world_boss.data import merge_rows
    merged = merge_rows(filename, template_rows(filename))
    return _TableRows(_merge_m10a_overlays(filename, merged))


def table_rows_merged(filename: str) -> tuple[dict[str, str], ...]:
    """Return read-only cached rows including World Boss and M10A in-memory overlays."""
    return _rows(filename, str(database_path()))


def preload():
    """Read static combat tables before accepting players, not on first hit."""
    for name in _OVERLAY_FILES:
        _load_overlay_json(name)
    database = str(database_path())
    # World Boss NPCs spawn after the native introduction. Warm their three
    # static tables here, before accepting sockets, rather than opening SQLite
    # for the first spawn/fireball inside a live combat tick.
    for table in ('TankBase', 'TankUp', 'TankStrengthen', 'Skill', 'Effect', 'Buff',
                  'GuildSkill', 'Props', 'AINpc', 'AINpcArms', 'AINpcLevel', 'BattleQuest'):
        _rows(table + 'Template_table.xml', database)
    _rows('SceneItem_Templet.xml', database)


# Server-added buffs absent from the native BuffTemplate table. Generic code
# (dispel, airborne checks, effect scans) reads every active buff's row, so a
# missing row would raise inside a live battle tick and drop the player.
EXTRA_BUFF_ROWS = {
    # Ichigo Space 2. The kit applies one speed modifier across overlapping skills.
    339348: {'nBuffId': '339348', 'nEffectType': '0', 'iPersistTime': '2000', 'iStackCount': '1', 'iAspect': '-1'},
    # Ichigo post-Gai weakness. Damage and fire interval are scaled by IchigoActions.
    339347: {'nBuffId': '339347', 'nEffectType': '0', 'iPersistTime': '2500', 'iStackCount': '1', 'iAspect': '-1'},
    # Ichigo display-only counter of Kiem Sieu Ap charges (client row in ui_asset_registry).
    339131: {'nBuffId': '339131', 'nEffectType': '0', 'iPersistTime': '-1', 'iStackCount': '2', 'iAspect': '1'},
    # Kakashi copying an ultimate: the tomoe under the target (one per 0.5 s), then those under
    # Kakashi while he holds a copy: 1 = E/R, 3 = ultimate (client rows in kakashi_shock.js).
    330211: {'nBuffId': '330211', 'nEffectType': '0', 'iPersistTime': '-1', 'iStackCount': '3', 'iAspect': '0'},
    330212: {'nBuffId': '330212', 'nEffectType': '0', 'iPersistTime': '-1', 'iStackCount': '4', 'iAspect': '0'},
    330213: {'nBuffId': '330213', 'nEffectType': '0', 'iPersistTime': '800', 'iStackCount': '1', 'iAspect': '0'},
    # Life drained by Kakashi's plain shock (drawn by kakashi_shock.js).
    330214: {'nBuffId': '330214', 'nEffectType': '0', 'iPersistTime': '500', 'iStackCount': '1', 'iAspect': '0'},
    # Kakashi's held shocks (client row in kakashi_shock.js).
    330112: {'nBuffId': '330112', 'nEffectType': '0', 'iPersistTime': '-1', 'iStackCount': '20', 'iAspect': '1'},
    # Duong Tien's Ba Vuong after an ultimate hit (client row in duong_tien.js). Its control
    # resistance is applied by TankActions._buff and TankActions.overlord_resists.
    361621: {'nBuffId': '361621', 'nEffectType': '0', 'iPersistTime': '3000', 'iStackCount': '1', 'iAspect': '1'},
    # Zoro rework buffs (client rows in zoro.js).
    351431: {'nBuffId': '351431', 'nEffectType': '201', 'nTypeParam': '11', 'iValType': '2', 'fEffectValA': '0.005', 'iStackAdd': '0.005', 'iPersistTime': '12000', 'iStackCount': '20', 'iAspect': '1'},
    351432: {'nBuffId': '351432', 'nEffectType': '201', 'nTypeParam': '11', 'iValType': '2', 'fEffectValA': '0.05', 'iStackAdd': '0.05', 'iPersistTime': '15000', 'iStackCount': '5', 'iAspect': '1'},
    351433: {'nBuffId': '351433', 'nEffectType': '0', 'iPersistTime': '15000', 'iStackCount': '1', 'iAspect': '1'},
    351312: {'nBuffId': '351312', 'nEffectType': '30', 'nLogicType': '18', 'nBuffShowType': '1', 'iPersistTime': '800', 'iStackCount': '1', 'iAspect': '-1', 'isShow': '1'},
}


EXTRA_SKILL_ROWS = {
    # Zoro E2 (pressed within 3 s after E1 dash) and Tam Kiem (Space at 5 Sat Kiem).
    351211: {'nId': '351211', 'nLevel': '1', 'nType': '1', 'nProperty': '2', 'fCondition': '8', 'fEffect': '351211', 'iCoolTime': '0', 'iFlyRange': '450', 'iLifeTime': '750', 'iRange': '450', 'iSRangeType': '1', 'iSType': '1', 'iSelectLimit': '3', 'iSelectRange': '450', 'iStackCount': '-1', 'iWidth': '100', 'isAssist': '1'},
    351321: {'nId': '351321', 'nLevel': '1', 'nType': '1', 'nProperty': '2', 'fCondition': '8', 'fEffect': '351321', 'iCoolTime': '7000', 'iFlyRange': '650', 'iLifeTime': '1300', 'iRange': '650', 'iSRangeType': '2', 'iSRangeParam': '40', 'iSType': '1', 'iSelectLimit': '3', 'iSelectRange': '650', 'iStackCount': '-1', 'iWidth': '120', 'isAssist': '1'},
    # Space button while the next slash is a maximum one. The slash itself stays 351301.
    351322: {'nId': '351322', 'nLevel': '1', 'nType': '1', 'nProperty': '2', 'fCondition': '8', 'fEffect': '351301', 'iCoolTime': '10000', 'iFlyRange': '480', 'iLifeTime': '600', 'iRange': '480', 'iSRangeType': '1', 'iSType': '1', 'iSelectLimit': '3', 'iSelectRange': '480', 'iStackCoolTime': '1500', 'iStackCount': '3', 'iWidth': '120', 'isAssist': '1'},
}


@lru_cache(maxsize=4096)
def _matching_row(filename: str, database: str, keys: tuple) -> dict:
    matches = [row for row in _rows(filename,database).candidates(keys)
               if all(row.get(key) == str(value) for key, value in keys)]
    if not matches:
        if filename == 'BuffTemplate_table.xml' and len(keys) == 1 and keys[0][0] == 'nBuffId':
            extra = EXTRA_BUFF_ROWS.get(int(keys[0][1]))
            if extra is not None:
                return dict(extra)
        if filename == 'SkillTemplate_table.xml' and len(keys) == 1 and keys[0][0] == 'nId':
            extra = EXTRA_SKILL_ROWS.get(int(keys[0][1]))
            if extra is not None:
                return dict(extra)
        raise ValueError(f"Missing battle template {filename}: {keys}")
    if len(matches) > 1 and filename not in ("SkillTemplate_table.xml", "BulletExhibit_table.xml"):
        raise ValueError(f"Ambiguous battle template {filename}: {keys}; "
                         "duplicate handling has not been verified")
    # BulletExhibitTableData.parseData likewise uses HashMap.put in XML order.
    # Return a copy so a live buff or caller cannot mutate cached source data.
    # A private dict supports a C-level copy instead of reconstructing every
    # field from a tuple on every buff/stat lookup. It is never returned by
    # table_row or exposed to mutable game state. Same cache keys/lifetime.
    return dict(matches[-1])


def table_row(filename: str, **keys: int) -> dict[str, str]:
    return _matching_row(filename,str(database_path()),tuple(sorted(keys.items()))).copy()


def table_row_ro(filename: str, **keys: int) -> dict[str, str]:
    """Read-only cached template row; callers MUST NOT mutate the returned dict."""
    return _matching_row(filename,str(database_path()),tuple(sorted(keys.items())))


def buff_row_ro(template: int) -> dict[str, str]:
    """Read-only fast lookup for BuffTemplate_table.xml; callers MUST NOT mutate."""
    return _matching_row('BuffTemplate_table.xml',str(database_path()),(('nBuffId',template),))


def active_buff_effect_types(templates):
    """Static template lookup only; callers still filter live owner/expiry.

    Resolve the database once per scan, not once per active buff. Do not cache
    active sets or permanently pin a training database into a gameplay server.
    Clearing _matching_row invalidates these reads exactly like table_row.
    """
    if not templates:
        return set()
    database = str(database_path())
    return {int(_matching_row('BuffTemplate_table.xml',database,(('nBuffId',template),))['nEffectType'])
            for template in templates}


def tank_stats(tank_id, level, strength=0):
    stats = table_row('TankUpTemplate_table.xml', nTankId=tank_id, nLevel=level)
    if strength:
        row = table_row('TankStrengthenTemplate_table.xml', nTankId=tank_id,
                        nTankLevel=level, nLevel=strength)
        # TankInstanceTool adds the current strengthening row, not all prior rows.
        for stat, bonus in (('iHp','nHpValue'),('iAttack','nAttackValue'),('iEgAtk','nAttackValue')):
            stats[stat] = str(int(stats.get(stat,0)) + int(row.get(bonus,0)))
    return stats
