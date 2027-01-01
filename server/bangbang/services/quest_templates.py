"""Read-only template loader, condition classification, and audit registry for M14."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import threading
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bangbang.application.paths import GAMEPLAY_DATA_DIR
from bangbang.gameplay.modes.pve import pve_catalog
from bangbang.gameplay.modifiers import skin_catalog_overrides
from bangbang.persistence import storage, template_repo
from bangbang.persistence.roster_policy import is_retired_tank
from bangbang.services import mail_rewards, reward_icons
from bangbang.services.bot_setup_service import AI_TANKS
from bangbang.services.display_locale import item_name as display_item_name

try:
    VN_TZ = ZoneInfo('Asia/Ho_Chi_Minh')
except ZoneInfoNotFoundError:  # pragma: no cover - Windows fallback without tzdata
    VN_TZ = timezone(timedelta(hours=7))

# The original templates are Chinese. 'q<id>' and 'a<id>' give [name, goal], 'h<id>' a title.
MISSION_TEXTS_PATH = GAMEPLAY_DATA_DIR / 'mission_texts.json'

CHAPTER_HARD_MAPS: dict[int, tuple[int, ...]] = {
    5: tuple(pve_catalog.NORMAL_TO_HARD[m] for m in pve_catalog.CHAPTER5),
    6: tuple(pve_catalog.NORMAL_TO_HARD[m] for m in pve_catalog.CHAPTER6),
    7: tuple(pve_catalog.NORMAL_TO_HARD[m] for m in pve_catalog.CHAPTER7),
    8: tuple(pve_catalog.NORMAL_TO_HARD[m] for m in pve_catalog.CHAPTER8),
}

UNSUPPORTED_CHECK_REASONS: dict[int, str] = {
    4: 'unsupported_lucky_wheel_login',
    17: 'unsupported_recharge_payment',
    18: 'unsupported_friends_system',
    26: 'unsupported_friend_invite',
    34: 'unsupported_paid_battle_revive',
    54: 'unsupported_guild_daily_rank',
    55: 'unsupported_missing_tutorial_maps',
    59: 'unsupported_chat_horn',
    76: 'unsupported_facebook_share',
    91: 'unsupported_vip_system',
    92: 'unsupported_challenge_arena',
    93: 'unsupported_challenge_arena',
    94: 'unsupported_challenge_arena',
    97: 'unsupported_event_specific_tank',
    98: 'unsupported_event_crafting',
    104: 'unsupported_romance_system',
    105: 'unsupported_gacha_mystery_ball',
    107: 'unsupported_helper_transfer',
    110: 'unsupported_event_drop_display',
    111: 'unsupported_lucky_wheel',
    123: 'unsupported_event_exchange',
    126: 'unsupported_adventure_treasure',
    127: 'unsupported_event_points',
    138: 'unsupported_event_specific_tank',
    139: 'unsupported_event_campfire',
}

SUPPORTED_UI_ACTIONS: dict[int, str] = {
    2: 'leaderboard_view',
    20: 'guild_join',
}

SUPPORTED_CATEGORY_TYPES = frozenset((1, 3, 4, 6, 7, 9, 10, 11, 21, 24, 41))

_LOCK = threading.Lock()
_CACHE: dict[str, 'QuestCatalog'] = {}


def _num(value, default=0) -> int:
    if value in (None, ''):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def today_key(now: int | float | None = None) -> str:
    """Return YYYY-MM-DD in Asia/Ho_Chi_Minh."""
    dt = datetime.fromtimestamp(float(now) if now is not None else datetime.now(VN_TZ).timestamp(), tz=VN_TZ)
    return dt.strftime('%Y-%m-%d')


def seconds_since_midnight(now: int | float | None = None) -> int:
    dt = datetime.fromtimestamp(float(now) if now is not None else datetime.now(VN_TZ).timestamp(), tz=VN_TZ)
    return dt.hour * 3600 + dt.minute * 60 + dt.second


def parse_template_time(text: str | None) -> int | None:
    raw = (text or '').strip()
    if not raw or raw == '0000-00-00 00:00:00':
        return None
    # Handle legacy typo '23:59:60' seen in 28037.
    if raw.endswith(':60'):
        raw = raw[:-3] + ':59'
    try:
        dt = datetime.strptime(raw, '%Y-%m-%d %H:%M:%S').replace(tzinfo=VN_TZ)
        return int(dt.timestamp())
    except ValueError:
        return None


@dataclass(frozen=True)
class QuestReward:
    kind: str  # 'currency' | 'item' | 'exp' | 'stamina' | 'fizz'
    id: str | int
    quantity: int
    name: str
    category: str
    icon_url: str = ''
    choice_group: int = 0


@dataclass(frozen=True)
class QuestTemplate:
    quest_id: int
    raw_type: int
    category: str  # 'main' | 'daily' | 'event'
    reset_kind: str  # 'lifetime' | 'daily'
    name: str
    desc: str
    check_desc: str
    check_type: int | None
    check_id: int | None
    check_count: int
    pre_quest_id: int | None
    raw_pre_quest_id: int | None
    start_level: int
    start_time: int | None
    end_time: int | None
    rewards: tuple[QuestReward, ...]
    choice_rewards: tuple[QuestReward, ...]
    supported: bool
    unsupported_reason: str | None = None

    def is_active_at(self, now: int) -> bool:
        if not self.supported:
            return False
        if self.start_time is not None and now < self.start_time:
            return False
        if self.end_time is not None and now > self.end_time:
            return False
        return True

    def is_expired_at(self, now: int) -> bool:
        if self.end_time is not None and now > self.end_time:
            return True
        if self.start_time is not None and now < self.start_time:
            return True
        return False


@dataclass(frozen=True)
class AchievementTemplate:
    achievement_id: int
    raw_type: int
    category: str  # 'battle' | 'combat' | 'social' | 'tank'
    name: str
    desc: str
    check_type: int | None
    check_id: int | None
    check_count: int
    score: int
    honor_id: int | None
    honor_name: str
    icon: str
    is_core: bool
    supported: bool
    unsupported_reason: str | None = None


@dataclass(frozen=True)
class BattleQuestTemplate:
    quest_id: int
    map_id: int
    quest_type: int | None
    rand_rate: int
    tank_id: int | None
    check_type_a: int | None
    check_param_a: int | None
    check_count_a: int
    check_time_a: int
    title_a: str
    desc_a: str
    check_type_b: int | None
    check_param_b: int | None
    check_count_b: int
    check_time_b: int
    title_b: str
    desc_b: str
    award_type: int | None
    award_param_a: int
    award_param_b: int
    award_desc: str
    supported: bool
    unsupported_reason: str | None = None


@dataclass(frozen=True)
class QuestCatalog:
    quests: dict[int, QuestTemplate]
    achievements: dict[int, AchievementTemplate]
    battle_quests: dict[int, BattleQuestTemplate]
    char_level_exp: dict[int, int]
    honors: dict[int, dict]
    item_catalog: dict[str, dict]
    guides: dict[int, list[dict]]


def _read_rows(db, filename: str) -> list[dict]:
    rec = db.execute('SELECT sql_table FROM template_sources WHERE filename=?', (filename,)).fetchone()
    if rec is None:
        return []
    base = [dict(row) for row in db.execute('SELECT * FROM ' + storage.quote(rec[0]) + ' ORDER BY _ordinal')]
    return [dict(r) for r in template_repo.merge_overlay_rows(filename, base)]


def _build_item_catalog(db) -> dict[str, dict]:
    """Extend mail_rewards.catalog with safe stackable container 2/3 materials."""
    cat = dict(mail_rewards.catalog(db))
    items = {_num(r.get('nItemId')): r for r in _read_rows(db, 'ItemTemplate_table.xml')}
    items = skin_catalog_overrides.effective_items(db, items)
    for ident, row in items.items():
        key = f'item:{ident}'
        if key in cat:
            continue
        kind, cont = _num(row.get('nType')), _num(row.get('nContType'))
        maximum = _num(row.get('iStackMax'))
        if _num(row.get('nAutoUse')) or not 1 <= maximum <= mail_rewards.MAX_INT:
            continue
        # Allow standard material / shard / honor-medal items in cont 2/3 (excluding gacha/mystery/chest/egg).
        if cont in (2, 3) and kind in (26, 40):
            entry = dict(
                key=key, kind='item', id=ident, category='material',
                name=display_item_name(ident, row.get('szName')) or f'Vật phẩm {ident}',
                max_quantity=1_000_000, unique=False, level=0,
                container=cont, stack_max=maximum,
            )
            entry['icon_url'] = reward_icons.resolve_icon(entry, sz_icon_path=row.get('szIconPath'))
            cat[key] = entry
    return cat


def _classify_quest_condition(row: dict) -> tuple[bool, str | None]:
    qid = _num(row.get('nQuestId'))
    qtype = _num(row.get('nType'))
    ct = _num(row.get('nCheckType'), -1) if row.get('nCheckType') not in (None, '') else None
    cid = _num(row.get('nCheckId'), 0) or None
    cnt = _num(row.get('nCheckCount'), 0)

    if qtype not in SUPPORTED_CATEGORY_TYPES:
        return False, f'unsupported_quest_type_{qtype}'
    if qid == 1016 and ct is None:
        return True, None
    if ct is None:
        return False, 'missing_check_type'
    if ct in UNSUPPORTED_CHECK_REASONS:
        return False, UNSUPPORTED_CHECK_REASONS[ct]

    # Condition-specific parameter validation.
    if ct == 1:
        if cid not in (None, 2, 9):
            return False, f'unsupported_win_mode_{cid}'
        return True, None
    if ct == 5:
        if qtype == 4:
            return (True, None) if cnt >= 1 else (False, 'invalid_level_target')
        if cid not in (None, 2, 5, 9, 100):
            return False, f'unsupported_match_mode_{cid}'
        if cid == 5:
            return False, 'unsupported_guild_war_mode'
        return True, None
    if ct in (2, 3, 7, 10, 13, 15, 16, 19, 24, 31, 44, 49, 52, 62, 64, 66, 74, 75, 83, 113):
        if ct == 13 and cid not in (None, 100):
            return False, f'unsupported_placement_mode_{cid}'
        if ct == 62 and cid not in (None, 1):
            return False, f'unsupported_spend_currency_{cid}'
        return True, None
    if ct == 27:
        if cid in SUPPORTED_UI_ACTIONS:
            return True, None
        return False, f'unsupported_ui_action_{cid}'
    if ct == 33:
        if cid in (4, 6):
            return True, None
        return False, f'unsupported_destroy_target_{cid}'
    if ct == 36:
        if qid in (8041, 8042) or cnt >= 16:
            return False, 'unsupported_feature_unlock_flag'
        return True, None
    if ct == 37:
        if cid and cid in AI_TANKS and not is_retired_tank(cid):
            return True, None
        return False, f'unsupported_or_retired_tank_{cid}'
    if ct == 45:
        return (True, None) if cid in (None, 1) else (False, f'unsupported_base_mode_{cid}')
    if ct in (46, 63):
        if cid and cid in pve_catalog.REQUEST_MAPS:
            return True, None
        return False, f'missing_pve_map_{cid}'
    if ct == 85:
        if cid in CHAPTER_HARD_MAPS:
            return True, None
        return False, f'missing_pve_chapter_{cid}'
    if ct == 106:
        if cnt in (39600, 61200):
            return True, None
        return False, 'unsupported_login_or_signin_window'
    return False, f'unknown_check_type_{ct}'


def _parse_quest_rewards(row: dict, item_catalog: dict[str, dict]) -> tuple[tuple[QuestReward, ...], tuple[QuestReward, ...], str | None]:
    rewards: list[QuestReward] = []
    choices: list[QuestReward] = []
    has_raw_item = False
    unsupported_item = False

    golden = _num(row.get('nRewardGolden'))
    gift = _num(row.get('nRewardGift'))
    exp = _num(row.get('nRewardExp'))
    thew = _num(row.get('iThew'))
    fizz = _num(row.get('iFizz'))

    if golden > 0:
        rewards.append(QuestReward('currency', 'golden', golden, 'Bạc', 'currency',
                                   item_catalog['currency:golden']['icon_url']))
    if gift > 0:
        rewards.append(QuestReward('currency', 'gift', gift, 'Xu khóa', 'currency',
                                   item_catalog['currency:gift']['icon_url']))
    if exp > 0:
        rewards.append(QuestReward('exp', 'exp', exp, 'Kinh nghiệm', 'exp'))
    if thew > 0:
        rewards.append(QuestReward('stamina', 'thew', thew, 'Thể lực', 'stamina'))
    if fizz > 0:
        rewards.append(QuestReward('fizz', 'fizz', fizz, 'Năng động', 'fizz'))

    for idx in range(1, 6):
        iid = _num(row.get(f'nItemId{idx}'))
        icnt = _num(row.get(f'nItemCount{idx}'))
        if iid > 0 and icnt > 0:
            has_raw_item = True
            meta = item_catalog.get(f'item:{iid}')
            if meta is None:
                unsupported_item = True
            else:
                rewards.append(QuestReward('item', iid, icnt, meta['name'], meta['category'],
                                           meta.get('icon_url', '')))

    for idx in range(1, 3):
        iid = _num(row.get(f'nChoItemId{idx}'))
        icnt = _num(row.get(f'nChoItemCount{idx}'))
        if iid > 0 and icnt > 0:
            meta = item_catalog.get(f'item:{iid}')
            if meta is not None:
                choices.append(QuestReward('item', iid, icnt, meta['name'], meta['category'],
                                           meta.get('icon_url', ''), choice_group=idx))

    if not rewards and not choices:
        if has_raw_item and unsupported_item:
            return (), (), 'unsupported_reward_item'
        return (), (), 'empty_reward'
    # If the ONLY rewards were unsupported items (no currency/exp/thew/fizz), reject.
    if unsupported_item and not any(r.kind in ('currency', 'exp', 'stamina', 'fizz', 'item') for r in rewards):
        return (), (), 'unsupported_reward_item'
    return tuple(rewards), tuple(choices), None


def _classify_achievement(row: dict) -> tuple[bool, str | None]:
    ct = _num(row.get('nCheckType'), -1) if row.get('nCheckType') not in (None, '') else None
    cid = _num(row.get('nCheckId'), 0) or None
    if ct in (17, 18, 92, 105):
        return False, UNSUPPORTED_CHECK_REASONS.get(ct, f'unsupported_check_type_{ct}')
    if ct == 46:
        if cid and cid in pve_catalog.REQUEST_MAPS:
            return True, None
        return False, f'missing_pve_map_{cid}'
    if ct == 36:
        if cid and cid in AI_TANKS and not is_retired_tank(cid):
            return True, None
        return False, f'unsupported_or_retired_tank_{cid}'
    if ct in (1, 2, 3, 5, 6, 7, 10, 11, 14, 15, 16, 19, 72):
        return True, None
    return False, f'unsupported_check_type_{ct}'


def _classify_battle_quest(row: dict) -> tuple[bool, str | None]:
    qt = _num(row.get('nQuestType'), -1) if row.get('nQuestType') not in (None, '') else None
    mid = _num(row.get('nMapId'))
    if qt is None:
        if mid == 122:
            return False, 'missing_map_122_and_challenge_chest'
        return False, 'unsupported_challenge_chest_4050079'
    if qt == 1 and mid in (1, 12, 170):
        return True, None
    return False, f'unsupported_battle_quest_type_{qt}_map_{mid}'


def load_catalog(db=None, *, force_reload: bool = False) -> QuestCatalog:
    key = str(storage.database_path())
    if not force_reload:
        with _LOCK:
            cached = _CACHE.get(key)
            if cached is not None:
                return cached
    if db is None:
        with storage.connection() as opened:
            return load_catalog(opened, force_reload=force_reload)

    texts = json.loads(MISSION_TEXTS_PATH.read_text(encoding='utf-8'))
    item_catalog = _build_item_catalog(db)
    en_map = {_num(r.get('nQuestId')): r for r in _read_rows(db, 'QuestTemplate_table_en_US.xml')}
    honors = {_num(r.get('nId')): r for r in _read_rows(db, 'HonorTemplate_table.xml') if _num(r.get('nId')) > 0}
    for hid, row in honors.items():
        row['szName'] = texts.get(f'h{hid}', row.get('szName'))

    char_level_exp: dict[int, int] = {}
    for idx, r in enumerate(_read_rows(db, 'CharLevelTemplate_table.xml')):
        lvl = _num(r.get('nLevel'), idx)
        need = _num(r.get('iNeedExp'), 0)
        if need > 0:
            char_level_exp[lvl] = need

    guides: dict[int, list[dict]] = {}
    for r in _read_rows(db, 'QuestGuideTemplet_table.xml'):
        qid = _num(r.get('nQuestId'))
        if qid:
            guides.setdefault(qid, []).append(r)

    # First pass: parse & classify quests.
    raw_quests: dict[int, QuestTemplate] = {}
    for r in _read_rows(db, 'QuestTemplate_table.xml'):
        qid = _num(r.get('nQuestId'))
        if not qid:
            continue
        qtype = _num(r.get('nType'))
        en = en_map.get(qid, {})
        name = str(r.get('szName') or en.get('szName') or f'Nhiệm vụ {qid}')
        desc = str(r.get('szDesc') or en.get('szDesc') or r.get('szCheckDesc') or name)
        check_desc = str(r.get('szCheckDesc') or en.get('szCheckDesc') or desc)
        if f'q{qid}' in texts:
            name, desc = texts[f'q{qid}']
            check_desc = desc
        ct = _num(r.get('nCheckType'), -1) if r.get('nCheckType') not in (None, '') else None
        cid = _num(r.get('nCheckId'), 0) or None
        cnt = max(1, _num(r.get('nCheckCount'), 1))
        raw_pre = _num(r.get('szPreQuestId'), 0) or None
        start_lvl = max(1, _num(r.get('nStartLevel'), 1))
        start_ts = parse_template_time(r.get('szStartTime'))
        end_ts = parse_template_time(r.get('szEndTime'))

        cond_ok, cond_reason = _classify_quest_condition(r)
        rewards, choices, rew_reason = _parse_quest_rewards(r, item_catalog)
        supported = cond_ok and rew_reason is None
        reason = cond_reason or rew_reason

        category = 'daily' if qtype in (1, 10) else 'main' if qtype in (3, 9) else 'event'
        reset_kind = 'daily' if qtype in (1, 10) else 'lifetime'

        raw_quests[qid] = QuestTemplate(
            quest_id=qid, raw_type=qtype, category=category, reset_kind=reset_kind,
            name=name, desc=desc, check_desc=check_desc,
            check_type=ct, check_id=cid, check_count=cnt,
            pre_quest_id=raw_pre, raw_pre_quest_id=raw_pre,
            start_level=start_lvl, start_time=start_ts, end_time=end_ts,
            rewards=rewards, choice_rewards=choices,
            supported=supported, unsupported_reason=reason,
        )

    # Second pass: resolve effective pre_quest_id across unsupported tutorial/legacy gaps.
    quests: dict[int, QuestTemplate] = {}
    for qid, qt in raw_quests.items():
        eff_pre = qt.raw_pre_quest_id
        visited = {qid}
        while eff_pre is not None:
            if eff_pre in visited:
                eff_pre = None
                break
            visited.add(eff_pre)
            parent = raw_quests.get(eff_pre)
            if parent is None:
                eff_pre = None
                break
            if parent.supported:
                break
            eff_pre = parent.raw_pre_quest_id
        quests[qid] = QuestTemplate(
            quest_id=qt.quest_id, raw_type=qt.raw_type, category=qt.category,
            reset_kind=qt.reset_kind, name=qt.name, desc=qt.desc,
            check_desc=qt.check_desc, check_type=qt.check_type,
            check_id=qt.check_id, check_count=qt.check_count,
            pre_quest_id=eff_pre, raw_pre_quest_id=qt.raw_pre_quest_id,
            start_level=qt.start_level, start_time=qt.start_time, end_time=qt.end_time,
            rewards=qt.rewards, choice_rewards=qt.choice_rewards,
            supported=qt.supported, unsupported_reason=qt.unsupported_reason,
        )

    achievements: dict[int, AchievementTemplate] = {}
    ach_cat = {1: 'battle', 2: 'combat', 3: 'social', 4: 'tank'}
    for r in _read_rows(db, 'AchievementTemplate_table.xml'):
        aid = _num(r.get('nAchievementId'))
        if not aid:
            continue
        atype = _num(r.get('nType'), 1)
        ct = _num(r.get('nCheckType'), -1) if r.get('nCheckType') not in (None, '') else None
        cid = _num(r.get('nCheckId'), 0) or None
        cnt = max(1, _num(r.get('nCheckCount'), 1))
        hid = _num(r.get('nHonorId'), 0) or None
        h_name = str((honors.get(hid) or {}).get('szName') or '') if hid else ''
        ok, reason = _classify_achievement(r)
        name, goal = texts.get(f'a{aid}') or (r.get('szName'), r.get('szCheckDesc'))
        achievements[aid] = AchievementTemplate(
            achievement_id=aid, raw_type=atype,
            category=ach_cat.get(atype, 'battle'),
            name=str(name or f'Thành tựu {aid}'),
            desc=str(goal or ''),
            check_type=ct, check_id=cid, check_count=cnt,
            score=max(0, _num(r.get('nScore'), 0)),
            honor_id=hid, honor_name=h_name,
            icon=str(r.get('szIcoin') or ''),
            is_core=bool(_num(r.get('nIsCore'), 0)),
            supported=ok, unsupported_reason=reason,
        )

    battle_quests: dict[int, BattleQuestTemplate] = {}
    for r in _read_rows(db, 'BattleQuestTemplate_table.xml'):
        bqid = _num(r.get('nQuestId'))
        if not bqid:
            continue
        ok, reason = _classify_battle_quest(r)
        battle_quests[bqid] = BattleQuestTemplate(
            quest_id=bqid,
            map_id=_num(r.get('nMapId')),
            quest_type=_num(r.get('nQuestType'), -1) if r.get('nQuestType') not in (None, '') else None,
            rand_rate=max(1, _num(r.get('nRandRate'), 100)),
            tank_id=_num(r.get('nTankId'), 0) or None,
            check_type_a=_num(r.get('nCheckTypeA'), -1) if r.get('nCheckTypeA') not in (None, '') else None,
            check_param_a=_num(r.get('nCheckParamA'), 0) or None,
            check_count_a=max(1, _num(r.get('nCheckCountA'), 1)),
            check_time_a=max(0, _num(r.get('nCheckTimeA'), 0)),
            title_a=str(r.get('szTitleA') or ''),
            desc_a=str(r.get('szQuestDescA') or ''),
            check_type_b=_num(r.get('nCheckTypeB'), -1) if r.get('nCheckTypeB') not in (None, '') else None,
            check_param_b=_num(r.get('nCheckParamB'), 0) or None,
            check_count_b=max(1, _num(r.get('nCheckCountB'), 1)),
            check_time_b=max(0, _num(r.get('nCheckTimeB'), 0)),
            title_b=str(r.get('szTitleB') or ''),
            desc_b=str(r.get('szQuestDescB') or ''),
            award_type=_num(r.get('nAwardType'), -1) if r.get('nAwardType') not in (None, '') else None,
            award_param_a=_num(r.get('nAwardParamA'), 0),
            award_param_b=_num(r.get('nAwardParamB'), 0),
            award_desc=str(r.get('szAwardDesc') or ''),
            supported=ok, unsupported_reason=reason,
        )

    catalog = QuestCatalog(
        quests=quests,
        achievements=achievements,
        battle_quests=battle_quests,
        char_level_exp=char_level_exp,
        honors=honors,
        item_catalog=item_catalog,
        guides=guides,
    )
    with _LOCK:
        _CACHE[key] = catalog
    return catalog


def audit_summary(db=None, *, now: int | None = None) -> dict:
    """Return exact counts of supported, expired, and unsupported templates."""
    now_ts = int(datetime.now(VN_TZ).timestamp()) if now is None else int(now)
    cat = load_catalog(db)

    q_supported = [q for q in cat.quests.values() if q.is_active_at(now_ts)]
    q_expired = [q for q in cat.quests.values() if q.supported and q.is_expired_at(now_ts)]
    q_unsupported = [q for q in cat.quests.values() if not q.supported]
    q_unsup_reasons: dict[str, int] = {}
    for q in q_unsupported:
        r = q.unsupported_reason or 'unknown'
        q_unsup_reasons[r] = q_unsup_reasons.get(r, 0) + 1

    a_supported = [a for a in cat.achievements.values() if a.supported]
    a_unsupported = [a for a in cat.achievements.values() if not a.supported]
    a_unsup_reasons: dict[str, int] = {}
    for a in a_unsupported:
        r = a.unsupported_reason or 'unknown'
        a_unsup_reasons[r] = a_unsup_reasons.get(r, 0) + 1

    b_supported = [b for b in cat.battle_quests.values() if b.supported]
    b_unsupported = [b for b in cat.battle_quests.values() if not b.supported]
    b_unsup_reasons: dict[str, int] = {}
    for b in b_unsupported:
        r = b.unsupported_reason or 'unknown'
        b_unsup_reasons[r] = b_unsup_reasons.get(r, 0) + 1

    return {
        'quests': {
            'total': len(cat.quests),
            'active_supported': len(q_supported),
            'expired_supported': len(q_expired),
            'unsupported': len(q_unsupported),
            'by_category': {
                c: sum(1 for q in q_supported if q.category == c)
                for c in ('main', 'daily', 'event')
            },
            'unsupported_reasons': dict(sorted(q_unsup_reasons.items())),
        },
        'achievements': {
            'total': len(cat.achievements),
            'supported': len(a_supported),
            'unsupported': len(a_unsupported),
            'unsupported_reasons': dict(sorted(a_unsup_reasons.items())),
        },
        'battle_quests': {
            'total': len(cat.battle_quests),
            'supported': len(b_supported),
            'unsupported': len(b_unsupported),
            'unsupported_reasons': dict(sorted(b_unsup_reasons.items())),
        },
    }
