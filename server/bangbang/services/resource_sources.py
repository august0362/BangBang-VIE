"""Authoritative lookup registry: where each upgrade/progression resource drops and when it appears."""
from __future__ import annotations

from functools import lru_cache
import re
from typing import Any

from bangbang.gameplay.modes.entertainment.catalog import get_entertainment_catalog
from bangbang.gameplay.modes.entertainment.rewards import _compute_rewards as entertainment_compute_rewards
from bangbang.gameplay.modes.pve import pve_catalog
from bangbang.persistence import storage, template_repo
from bangbang.services import normal_shop_service, quest_templates
from bangbang.services.display_locale import item_name as display_item_name
from bangbang.services.pve_progress import REWARD_V3 as PVE_REWARD_V3, SECOND_PET
from bangbang.services.world_boss_service import ACTIVITY as WB_ACTIVITY, DURATION as WB_DURATION_MS, INTERMISSION as WB_INTERMISSION_MS

_COIN_NAMES = {1: 'Xu', 2: 'Bạc', 3: 'Xu Khóa'}
_TAB_NAMES = {
    1: 'Cửa hàng · Đề cử',
    2: 'Cửa hàng · Tank',
    4: 'Cửa hàng · Vật phẩm',
    5: 'Cửa hàng · Nguyên liệu',
    6: 'Cửa hàng · Trợ thủ',
    7: 'Cửa hàng · Skin',
}


def _price_text(pay: dict[str, Any]) -> str:
    text = ' + '.join(f"{int(price):,} {_COIN_NAMES.get(coin, 'Xu')}" for coin, price in normal_shop_service.payment_parts(pay))
    return text + (f" / {int(pay['quantity'])} cái" if int(pay.get('quantity', 1)) > 1 else '')


_ENTERTAINMENT_DROP_MODES: dict[int, tuple[str, ...]] = {}
for _mode in ('happy', 'fireball', 'firepower', 'clone'):
    _seen_items: set[int] = set()
    for _outcome, _placement in (('win', 1), ('win', 2), ('lose', 5)):
        for _entry in entertainment_compute_rewards(_mode, _outcome, _placement).get('items', []):
            _seen_items.add(int(_entry['item_id']))
    for _iid in _seen_items:
        _ENTERTAINMENT_DROP_MODES[_iid] = _ENTERTAINMENT_DROP_MODES.get(_iid, ()) + (_mode,)

_CHINESE_SOURCE_HINTS = (
    ('远征', 'Phó bản / Viễn chinh', 'Theo lượt mở Viễn chinh (tham khảo lịch gốc)'),
    ('挑战赛', 'Đấu Thử Thách / Rank', 'Mở theo khung giờ sự kiện (gốc: 10:00–22:00)'),
    ('签到', 'Điểm danh / Nhiệm vụ', 'Hằng ngày lúc 00:00 (GMT+7)'),
    ('商城', 'Cửa hàng', 'Mở 24/7 tại Cửa hàng'),
    ('活跃度', 'Nhiệm vụ năng động', 'Hằng ngày lúc 00:00 (GMT+7)'),
    ('神秘商店', 'Chợ Thần Bí', 'Mở theo khung giờ làm mới Chợ Thần Bí'),
    ('欢乐赛', 'Giải Đấu Vui Vẻ', 'Mở tự do 24/7 (gốc: 13:00–14:00 & 19:00–20:00)'),
    ('宝箱', 'Rương / Hộp quà', 'Mở khi có rương trong Túi đồ hoặc Cửa hàng'),
    ('粉碎之锤', 'Chiết xuất / Rương sự kiện', 'Đổi từ vật phẩm chuyên cấp Lv6 hoặc rương quà'),
)

_LEVEL_TIER_DESC = {
    3000001: 'Nguyên liệu cường hóa & nâng cấp cơ bản (cấp 1).',
    3000003: 'Nguyên liệu cường hóa & nâng cấp trung cấp (cấp 2).',
    3000004: 'Nguyên liệu cường hóa & nâng cấp cao cấp (cấp 3).',
    3000005: 'Nguyên liệu cường hóa & nâng cấp (cấp 4).',
    3000006: 'Nguyên liệu nâng cấp tối thượng (cấp 5).',
    3000051: 'Đá quý nâng cấp cơ bản (cấp 1).',
    3000052: 'Đá quý nâng cấp trung cấp (cấp 2).',
    3000053: 'Đá quý nâng cấp cao cấp (cấp 3).',
    3000054: 'Đá quý nâng cấp hiếm (cấp 4).',
    3000055: 'Đá quý nâng cấp cực hiếm (cấp 5).',
    3000147: 'Thủy Tinh Moonlight — nguyên liệu nâng cấp tank & chế tạo.',
    3000148: 'Thạch Anh Mặt Trời — nguyên liệu nâng cấp tank & chế tạo.',
    4050011: 'Hạt Nhân Nguyên Năng — nâng sao tank 2 đến 5 sao.',
    4050013: 'Hợp Kim Nano — nâng sao & tiến hóa tank.',
    4050014: 'Hợp Kim Thiên Thạch — nâng sao & tiến hóa tank cao cấp.',
}

_NON_ASCII = re.compile(r'[\u4e00-\u9fff]')


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ''
    cleaned = (
        str(raw)
        .replace('#ENTER#', '\n')
        .replace('_END#', '')
    )
    cleaned = re.sub(r'#COLOR_[0-9a-fA-F]{6}_', '', cleaned)
    return cleaned.strip()


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _collect_upgrade_item_ids() -> set[int]:
    ids: set[int] = set(PVE_REWARD_V3) | {SECOND_PET} | set(_ENTERTAINMENT_DROP_MODES.keys()) | set(_LEVEL_TIER_DESC.keys())
    for row in template_repo.table_rows_merged('TankStrengthenTemplate_table.xml'):
        for col in ('nItemId1', 'nItemId2'):
            iid = _safe_int(row.get(col))
            if iid > 0:
                ids.add(iid)
    for row in template_repo.table_rows_merged('TankUpTemplate_table.xml'):
        for col in ('nItemId1', 'nItemId2', 'nItemId3', 'nItemId4'):
            iid = _safe_int(row.get(col))
            if iid > 0:
                ids.add(iid)
    try:
        for row in storage.template_rows('TankSoulUpgradeTemplate_table.xml'):
            for col in ('nConsumeItem1', 'nConsumeItem2'):
                iid = _safe_int(row.get(col))
                if iid > 0:
                    ids.add(iid)
    except Exception:
        pass
    return ids


@lru_cache(maxsize=1)
def get_resource_sources_catalog() -> dict[str, Any]:
    """Build read-only map of item_id -> {name, description_vi, sources[]}."""
    item_rows: dict[int, dict[str, Any]] = {}
    for row in template_repo.table_rows_merged('ItemTemplate_table.xml'):
        iid = _safe_int(row.get('nItemId') or row.get('nId'))
        if iid > 0:
            item_rows[iid] = row

    shop_cat = normal_shop_service.public_catalog()
    shop_offers_by_item: dict[int, list[dict[str, Any]]] = {}
    for offer in shop_cat.get('offers', []):
        iid = int(offer['itemId'])
        shop_offers_by_item.setdefault(iid, []).append(offer)

    boxes_by_item: dict[int, list[str]] = {}
    for box in shop_cat.get('boxes', {}).values():
        contained: set[int] = set()
        for grp in ('main_rewards', 'material_rewards', 'fixed_rewards'):
            for rw in box.get(grp) or []:
                contained.add(int(rw['id']))
        for iid in contained:
            boxes_by_item.setdefault(iid, []).append(str(box.get('name') or f"Hộp #{box['itemId']}"))

    ent_cat = get_entertainment_catalog()
    ent_modes_by_id = {m['id']: m for m in ent_cat.get('modes', [])}

    qcat = quest_templates.load_catalog()
    quests_by_item: dict[int, dict[str, list[str]]] = {}
    for q in qcat.quests.values():
        if not q.supported:
            continue
        for rw in list(q.rewards) + list(q.choice_rewards):
            if rw.kind == 'item' and _safe_int(rw.id) > 0:
                iid = _safe_int(rw.id)
                quests_by_item.setdefault(iid, {}).setdefault(q.category, []).append(str(q.name))

    map_names_xml: dict[int, str] = {}
    for row in template_repo.table_rows_merged('MapTemplate_table.xml'):
        mid = _safe_int(row.get('nMapId'))
        if mid > 0:
            map_names_xml[mid] = pve_catalog.NAMES.get(mid) or str(row.get('szMapName') or f'Map {mid}')

    map_drops_by_item: dict[int, list[tuple[int, str, bool]]] = {}
    try:
        for row in storage.template_rows('MapDropTemplate_table.xml'):
            mid = _safe_int(row.get('nMapId'))
            mname = pve_catalog.NAMES.get(mid) or map_names_xml.get(mid) or f'Phó bản #{mid}'
            is_solo_pve = mid in pve_catalog.MAPS or mid in pve_catalog.HARD_TO_NORMAL
            for col in ('nItemId1', 'nItemId2', 'nItemId3', 'nItemId4', 'nItemId5', 'nItemId6'):
                iid = _safe_int(row.get(col))
                if iid > 0:
                    map_drops_by_item.setdefault(iid, []).append((mid, mname, is_solo_pve))
    except Exception:
        pass

    target_ids = (
        _collect_upgrade_item_ids()
        | set(shop_offers_by_item.keys())
        | set(boxes_by_item.keys())
        | set(quests_by_item.keys())
    )

    wb_min = WB_DURATION_MS // 60000
    wb_gap_s = WB_INTERMISSION_MS // 1000
    pve_reward_counts = {}
    for iid in PVE_REWARD_V3:
        pve_reward_counts[iid] = pve_reward_counts.get(iid, 0) + 1

    entries: dict[str, dict[str, Any]] = {}
    for iid in sorted(target_ids):
        raw_row = item_rows.get(iid, {})
        raw_name = str(raw_row.get('szName') or f'Vật phẩm {iid}')
        vi_name = display_item_name(iid, raw_name)
        raw_desc = _clean_text(raw_row.get('szDescribe') or raw_row.get('sDesc') or raw_row.get('szDesc'))
        desc_vi = _LEVEL_TIER_DESC.get(iid) or ('' if _NON_ASCII.search(raw_desc) else raw_desc)
        if not desc_vi:
            desc_vi = f'Nguyên liệu dùng trong nâng cấp và phát triển tank ({vi_name}).'

        sources: list[dict[str, Any]] = []

        # 1. Direct Shop offers
        for offer in shop_offers_by_item.get(iid, []):
            tab = int(offer['tab'])
            tab_label = _TAB_NAMES.get(tab, 'Cửa hàng')
            price_str = ' hoặc '.join(_price_text(pay) for pay in offer['payments'])
            sources.append({
                'kind': 'shop',
                'status': 'live',
                'title': tab_label,
                'location': f"Mua trực tiếp trong {tab_label} ({price_str}).",
                'schedule': 'Mở 24/7 — Có sẵn bất kỳ lúc nào.',
                'nav': {'screen': 'shop', 'shopType': f'normal:{tab}', 'query': vi_name},
            })

        # 2. Shop Gift Boxes
        if iid in boxes_by_item:
            box_names = boxes_by_item[iid]
            sample = ', '.join(box_names[:3]) + (f' (+{len(box_names) - 3} rương khác)' if len(box_names) > 3 else '')
            sources.append({
                'kind': 'shop_box',
                'status': 'live',
                'title': 'Mở Rương / Gói Quà',
                'location': f'Rơi khi mở: {sample}. Mua rương tại Cửa hàng rồi mở trong Túi đồ.',
                'schedule': 'Mở 24/7 — Có thể mua và mở ngay.',
                'nav': {'screen': 'shop', 'shopType': 'normal:1'},
            })

        # 3. Entertainment Modes
        for mode_id in _ENTERTAINMENT_DROP_MODES.get(iid, ()):
            mode = ent_modes_by_id.get(mode_id)
            if not mode:
                continue
            mode_name = mode['name']
            schedule = mode.get('scheduleLabel') or 'Mở tự do (bản thử nghiệm)'
            if mode.get('alwaysOpenInDev', True):
                schedule = f'Bản thử nghiệm: Mở 24/7 ({schedule})'
            sources.append({
                'kind': f'entertainment_{mode_id}',
                'status': 'live',
                'title': f'Đấu Trường · {mode_name}',
                'location': f'Nhận thưởng cuối trận khi tham gia chế độ {mode_name} (Đấu trường PK → Sự kiện).',
                'schedule': schedule,
                'nav': {'screen': 'hall', 'hallKind': 'entertainment'},
            })

        # 4. Solo PvE & World Boss
        if iid in pve_reward_counts or iid == SECOND_PET:
            cnt = pve_reward_counts.get(iid, 1)
            sources.append({
                'kind': 'pve',
                'status': 'live',
                'title': 'PvE Đơn (Phó Bản 9 Chương)',
                'location': f'Thưởng khi chiến thắng màn PvE Đơn (nhận ×{cnt} mỗi lượt thắng).',
                'schedule': 'Mở 24/7 — Hồi Thể lực tự động theo thời gian.',
                'nav': {'screen': 'pve'},
            })
        if iid in pve_reward_counts:
            sources.append({
                'kind': 'worldboss',
                'status': 'live',
                'title': 'Boss Thế Giới',
                'location': 'Thưởng tổng kết mỗi đợt tham gia gây sát thương lên Boss Thế Giới.',
                'schedule': f'Mở theo đợt liên tục: {wb_min} phút đánh Boss · nghỉ {wb_gap_s} giây mở đợt mới (Lịch gốc: Thứ 5 & Thứ 7, 18:00–19:00).',
                'nav': {'screen': 'worldboss'},
            })

        # 5. Quests (Daily / Main / Event)
        q_groups = quests_by_item.get(iid, {})
        for cat_key, cat_title, cat_schedule in (
            ('daily', 'Nhiệm Vụ Hàng Ngày', 'Làm mới mỗi ngày lúc 00:00 (GMT+7).'),
            ('main', 'Nhiệm Vụ Chính Tuyến', 'Mở 24/7 — Hoàn thành theo tiến trình tài khoản.'),
            ('event', 'Nhiệm Vụ Sự Kiện', 'Theo khung thời gian sự kiện đang hoạt động.'),
        ):
            q_names = q_groups.get(cat_key)
            if not q_names:
                continue
            sample = ', '.join(q_names[:2]) + (f' (+{len(q_names) - 2} nhiệm vụ khác)' if len(q_names) > 2 else '')
            sources.append({
                'kind': f'quest_{cat_key}',
                'status': 'live',
                'title': cat_title,
                'location': f'Phần thưởng từ {len(q_names)} nhiệm vụ: {sample}.',
                'schedule': cat_schedule,
                'nav': {'screen': 'quests'},
            })

        # 6. Map drops from template table
        mdrops = map_drops_by_item.get(iid, [])
        if mdrops:
            solo_maps = [mname for _, mname, is_solo in mdrops if is_solo]
            other_maps = [mname for _, mname, is_solo in mdrops if not is_solo and not _NON_ASCII.search(mname)]
            if solo_maps:
                sample = ', '.join(dict.fromkeys(solo_maps[:4]))
                sources.append({
                    'kind': 'map_drop_pve',
                    'status': 'live',
                    'title': 'Rơi Trong Phó Bản / Bản Đồ',
                    'location': f'Bảng rơi gốc ghi nhận tại: {sample}.',
                    'schedule': 'Mở 24/7 trong Phó bản PvE.',
                    'nav': {'screen': 'pve'},
                })
            elif not sources:
                sample = ', '.join(dict.fromkeys(other_maps[:3])) if other_maps else f'{len(mdrops)} màn phó bản/đấu trường'
                sources.append({
                    'kind': 'map_drop_legacy',
                    'status': 'scheduled',
                    'title': 'Rơi Phó Bản / Đấu Trường (Bảng dữ liệu gốc)',
                    'location': f'Bảng rơi gốc ghi nhận ở: {sample}. (Có thể bổ sung thêm tại Cửa hàng / Sự kiện khi mở rộng.)',
                    'schedule': 'Theo lịch mở Phó bản đồng đội / Sự kiện.',
                })

        # 7. Native obtaining hints (#COLOR_fff333_获取途径_END# etc.)
        for kw, hint_loc, hint_sched in _CHINESE_SOURCE_HINTS:
            if kw in raw_desc and not any(hint_loc.split(' ')[0] in s['title'] for s in sources):
                sources.append({
                    'kind': 'template_hint',
                    'status': 'scheduled',
                    'title': f'Nguồn gợi ý: {hint_loc}',
                    'location': f'Ghi chú nguồn gốc: {hint_loc}.',
                    'schedule': hint_sched,
                })

        # 8. Fallback for tank-specific Lv6 or tier items not yet dropped
        if not sources:
            if 3000200 <= iid <= 3001999:
                sources.append({
                    'kind': 'tank_special',
                    'status': 'scheduled',
                    'title': 'Nguyên liệu chuyên biệt nâng cấp Tank',
                    'location': 'Nhận qua Sự kiện đặc biệt, Rương sự kiện hoặc mở bán luân phiên tại Cửa hàng → Nguyên liệu.',
                    'schedule': 'Theo đợt sự kiện / cập nhật Cửa hàng.',
                    'nav': {'screen': 'shop', 'shopType': 'normal:5', 'query': vi_name},
                })
            else:
                sources.append({
                    'kind': 'general_source',
                    'status': 'scheduled',
                    'title': 'Cửa hàng / Sự kiện / Nhiệm vụ',
                    'location': 'Kiểm tra tab Nguyên liệu tại Cửa hàng, Nhiệm vụ Hàng ngày hoặc Hòm thư sự kiện.',
                    'schedule': 'Làm mới 00:00 hằng ngày hoặc theo lịch sự kiện.',
                    'nav': {'screen': 'shop', 'shopType': 'normal:5'},
                })

        entries[str(iid)] = {
            'itemId': iid,
            'name': vi_name,
            'descriptionVi': desc_vi,
            'sources': sources,
        }

    return {'v': 1, 'items': entries}
