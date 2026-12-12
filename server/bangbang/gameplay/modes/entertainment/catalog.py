"""Authoritative entertainment mode catalog, schedules, rules, and missing-resource metadata."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from bangbang.persistence import template_repo

ENTERTAINMENT_MODES = ("happy", "firepower", "fireball", "clone")
ENTERTAINMENT_MAP_IDS = frozenset((80, 81, 130))
DISABLED_MODES = ("happy_tutorial", "phoenix_2002")


def _safe_activity_rows() -> dict[int, dict[str, Any]]:
    try:
        rows = template_repo.table_rows_merged("ActivityTemplate_table.xml")
    except Exception:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            nid = int(row.get("nId") or 0)
        except ValueError:
            continue
        if nid:
            out[nid] = dict(row)
    return out


def _safe_rule_rows() -> dict[int, dict[str, Any]]:
    try:
        rows = template_repo.table_rows_merged("RuleDescriptionTemplate_table.xml")
    except Exception:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            rid = int(row.get("nRuleId") or 0)
        except ValueError:
            continue
        if rid:
            out[rid] = dict(row)
    return out


def _safe_map_rows() -> dict[int, dict[str, Any]]:
    try:
        rows = template_repo.table_rows_merged("MapTemplate_table.xml")
    except Exception:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            mid = int(row.get("nMapId") or 0)
        except ValueError:
            continue
        if mid:
            out[mid] = dict(row)
    return out


def is_entertainment_mode(mode: Any) -> bool:
    return isinstance(mode, str) and mode in ENTERTAINMENT_MODES


def is_entertainment_map(map_id: Any) -> bool:
    try:
        return int(map_id) in ENTERTAINMENT_MAP_IDS
    except (TypeError, ValueError):
        return False


def _clean_rule_text(raw: str) -> str:
    return (
        raw.replace("#ENTER#", "\n")
        .replace("#COLOR_ffd74b_", "")
        .replace("#COLOR_00ff00_", "")
        .replace("_END#", "")
        .strip()
    )


@lru_cache(maxsize=1)
def get_entertainment_catalog() -> dict[str, Any]:
    """Build the entertainment & event mode catalog from SQLite XML templates."""
    activities = _safe_activity_rows()
    rules = _safe_rule_rows()
    maps = _safe_map_rows()

    def _schedules(activity_ids: tuple[int, ...]) -> list[dict[str, Any]]:
        out = []
        for aid in activity_ids:
            row = activities.get(aid)
            if not row:
                continue
            out.append({
                "activityId": aid,
                "activityType": int(row.get("nType") or 0),
                "timeDesc": row.get("szTimeDesc") or "",
                "startTime": row.get("szStartTime") or "",
                "durationMin": int(row.get("nDuration") or 0),
                "dayWeek": int(row.get("nDayWeek") or 0),
                "hourMask": int(row.get("nHour") or 0),
                "minLevel": int(row.get("nLevel") or 1),
            })
        return out

    modes = [
        {
            "id": "happy",
            "name": "Giải Đấu Vui Vẻ",
            "originalName": "全民欢乐赛",
            "enabled": True,
            "alwaysOpenInDev": True,
            "enforceSchedule": False,
            "activityType": 3,
            "ruleId": 1,
            "defaultTeamSize": 3,
            "scheduleLabel": "Mở tự do (gốc: 13:00–14:00 & 19:00–20:00 hằng ngày)",
            "tagline": "FFA tính điểm cá nhân · Phá hộp quà & săn hạng cao",
            "description": "Thi đấu tự do tính điểm cá nhân. Phá vật cản nhặt thẻ điểm, vòng quay may mắn và tiêu diệt người chơi hạng cao hơn để giành điểm thưởng.",
            "ruleHighlights": [
                "Xếp hạng thưởng theo điểm số cá nhân (FFA, đánh cả cùng phe).",
                "Phá hộp quà nhặt thẻ +5/+10/+20/+30/+40 điểm và vòng quay may mắn.",
                "Hạ gục người chơi đang đứng hạng cao hơn nhận điểm thưởng vượt cấp.",
            ],
            "originalRule": _clean_rule_text(rules.get(1, {}).get("szRule", "")),
            "schedules": _schedules((3, 5)),
            "cardArt": {
                "active": "/entertainment-assets/ui/img_happy_active_t.png",
                "inactive": "/entertainment-assets/ui/img_happy_no_active_t.png",
                "icon": "/entertainment-assets/ui/ico_happy.png",
                "banner": "/entertainment-assets/maps/huanlesai_t.jpg",
            },
            "maps": [
                {
                    "mapId": 80,
                    "modeKey": "happy_farm",
                    "name": "Nông Trại Vui Vẻ",
                    "originalName": maps.get(80, {}).get("szMapName", "欢乐农场"),
                    "durationSec": int(maps.get(80, {}).get("iTime") or 240),
                    "preview": "/entertainment-assets/maps/stage80_small.jpg",
                    "minimap": "/entertainment-assets/maps/stage80_small.jpg",
                    "background": "/entertainment-assets/maps/stage80.jpg",
                    "sky": "/entertainment-assets/maps/stage80_sky.png",
                },
                {
                    "mapId": 81,
                    "modeKey": "happy_christmas",
                    "name": "Giáng Sinh Vui Vẻ",
                    "originalName": maps.get(81, {}).get("szMapName", "欢乐圣诞"),
                    "durationSec": int(maps.get(81, {}).get("iTime") or 240),
                    "preview": "/entertainment-assets/maps/stage81_small.jpg",
                    "minimap": "/entertainment-assets/maps/stage81_small.jpg",
                    "background": "/entertainment-assets/maps/stage81.jpg",
                    "sky": "/entertainment-assets/maps/stage81_sky.png",
                },
            ],
            "allowDuplicateTeamTanks": True,
            "supportsBotAI": ["legacy", "elite_v1"],
            "teamSizes": [1, 3, 5],
            "rewards": [
                {"itemId": 2004063, "name": "Trứng Vui Vẻ (Lớn)", "condition": "Hạng 1"},
                {"itemId": 2004062, "name": "Trứng Vui Vẻ (Nhỏ)", "condition": "Top 3"},
                {"itemId": 3000052, "name": "Hồng Bảo Thạch", "condition": "Hoàn thành trận"},
                {"itemId": 3000001, "name": "Mảnh Giáp Sắt", "condition": "Hoàn thành trận"},
            ],
            "fidelityNotes": "Original 1656x1656 artwork & HUD badges restored; collision rectangles traced from stage80/81 art because data80.map/data81.map are absent.",
        },
        {
            "id": "fireball",
            "name": "Đấu Cầu Lửa",
            "originalName": "火球赛",
            "enabled": True,
            "alwaysOpenInDev": True,
            "enforceSchedule": False,
            "activityType": 32,
            "ruleId": 5,
            "defaultTeamSize": 3,
            "scheduleLabel": "Mở tự do (gốc: T2, T4, T6 · 12:00–13:00 & 17:00–18:00)",
            "tagline": "Q Cầu Lửa đẩy vào dung nham · Máu thấp đẩy càng xa",
            "description": "Kỹ năng Q đồng bộ thành Cầu Lửa đẩy lùi đối thủ vào dung nham. Máu bản thân càng thấp, đẩy càng xa; nhặt tiếp tế để nâng cấp Cầu Lửa và kỹ năng Space.",
            "ruleHighlights": [
                "Kỹ năng Q đồng bộ thành Cầu Lửa đẩy lùi đối thủ về phía dung nham.",
                "Máu bản thân càng thấp, lực đẩy Cầu Lửa càng xa; chạm 25 điểm để thắng.",
                "Nhặt tiếp tế để nâng cấp Cầu Lửa (Khổng Lồ/Chùm/Siêu/Liên Thanh) hoặc Space.",
                "Rơi xuống dung nham chịu sát thương theo % máu, làm chậm và khóa chiêu (trừ Q).",
            ],
            "originalRule": _clean_rule_text(rules.get(5, {}).get("szRule", "")),
            "schedules": _schedules((403, 404)),
            "cardArt": {
                "active": "/entertainment-assets/ui/img_fireball_active_t.png",
                "inactive": "/entertainment-assets/ui/img_fireball_no_active_t.png",
            },
            "maps": [
                {
                    "mapId": 130,
                    "modeKey": "fireball_lava",
                    "name": "Đấu Trường Dung Nham",
                    "originalName": maps.get(130, {}).get("szMapName", "火球赛"),
                    "durationSec": int(maps.get(130, {}).get("iTime") or 300),
                    "winKills": int(maps.get(130, {}).get("iWinParam") or 25),
                    "preview": "/entertainment-assets/maps/happy_gui_s_t.jpg",
                    "proceduralArena": True,
                },
            ],
            "allowDuplicateTeamTanks": True,
            "supportsBotAI": ["legacy", "elite_v1"],
            "teamSizes": [1, 3, 5],
            "rewards": [
                {"itemId": 3000052, "name": "Hồng Bảo Thạch", "condition": "Thắng / Hoàn thành"},
                {"itemId": 3000001, "name": "Mảnh Giáp Sắt", "condition": "Hoàn thành trận"},
            ],
            "fidelityNotes": "Server rules & Buff/Skill/Effect templates 10400311-10401811 restored; procedural volcanic island & lava rendering used because data130.map/stage130.jpg are absent.",
        },
        {
            "id": "firepower",
            "name": "Đấu Hỏa Lực",
            "originalName": "全民火力赛",
            "enabled": True,
            "alwaysOpenInDev": True,
            "enforceSchedule": False,
            "activityType": 28,
            "ruleId": 2,
            "defaultTeamSize": 3,
            "scheduleLabel": "Mở tự do (gốc: T3, T5, T7 · 12:00–13:00 & 17:00–18:00)",
            "tagline": "-80% hồi chiêu · +50% máu & tốc bắn · Cấm trùng xe cùng phe",
            "description": "Chế độ hỏa lực siêu cấp trên bản đồ PvP: giảm 80% hồi chiêu (bao gồm kỹ năng Quân đoàn), +50% máu, +50% tốc độ bắn, giảm 50% thời gian khống chế và hồi sinh nhanh.",
            "ruleHighlights": [
                "Giảm 80% thời gian hồi chiêu (bao gồm cả kỹ năng Quân đoàn Q).",
                "+50% Máu tối đa, +50% Tốc độ bắn và giảm 50% thời gian chịu khống chế.",
                "Thời gian hồi sinh giảm một nửa; đồng đội cùng phe không chọn trùng xe.",
            ],
            "originalRule": _clean_rule_text(rules.get(2, {}).get("szRule", "")),
            "schedules": _schedules((401, 402)),
            "cardArt": {
                "active": "/entertainment-assets/ui/img_fire_active_t.png",
                "inactive": "/entertainment-assets/ui/img_fire_no_active_t.png",
            },
            "usesPvpMaps": True,
            "allowDuplicateTeamTanks": False,
            "supportsBotAI": ["legacy", "elite_v1"],
            "teamSizes": [1, 3, 5],
            "rewards": [
                {"itemId": 3000052, "name": "Hồng Bảo Thạch", "condition": "Thắng / Hoàn thành"},
                {"itemId": 3000001, "name": "Mảnh Giáp Sắt", "condition": "Hoàn thành trận"},
            ],
            "fidelityNotes": "Full original rules from BuffTemplate 10400234-10400237 & RuleDescription #2 on verified PvP maps.",
        },
        {
            "id": "clone",
            "name": "Đấu Nhân Bản",
            "originalName": "克隆赛",
            "enabled": True,
            "alwaysOpenInDev": True,
            "enforceSchedule": False,
            "activityType": 0,
            "ruleId": 25,
            "defaultTeamSize": 5,
            "scheduleLabel": "Mở tự do trong bản thử nghiệm",
            "tagline": "Bỏ phiếu chọn xe · Cả đội cùng ra trận một loại tank",
            "description": "Mỗi phe bỏ phiếu theo đa số thành viên trong màn chọn xe; nếu không có ít nhất 2 thành viên trùng nhau (hoặc hòa phiếu) hệ thống sẽ chọn ngẫu nhiên một tank trong phe.",
            "ruleHighlights": [
                "Mỗi thành viên bỏ phiếu bằng cách chọn và khóa tank ở màn chọn xe.",
                "Mỗi phe lấy tank có đa số phiếu (từ 2 thành viên trùng nhau trở lên); nếu không có ít nhất 2 thành viên trùng nhau hoặc hòa phiếu sẽ chọn ngẫu nhiên.",
                "Toàn bộ thành viên cùng phe đồng loạt xuất trận bằng đúng 1 mẫu tank.",
            ],
            "originalRule": _clean_rule_text(rules.get(25, {}).get("szRule", "")),
            "schedules": [],
            "cardArt": {
                "active": "/entertainment-assets/ui/img_waiting_for_t.png",
                "inactive": "/entertainment-assets/ui/img_waiting_for_t.png",
            },
            "usesPvpMaps": True,
            "allowDuplicateTeamTanks": True,
            "supportsBotAI": ["legacy", "elite_v1"],
            "teamSizes": [1, 3, 5],
            "rewards": [
                {"itemId": 3000052, "name": "Hồng Bảo Thạch", "condition": "Thắng / Hoàn thành"},
                {"itemId": 3000001, "name": "Mảnh Giáp Sắt", "condition": "Hoàn thành trận"},
            ],
            "fidelityNotes": "RuleDescription #25 voting implemented; reuses img_waiting_for_t.png because a dedicated clone card image is absent.",
        },
    ]

    disabled = [
        {
            "id": "happy_tutorial",
            "name": "Hướng Dẫn Vui Vẻ (Map 82)",
            "originalName": maps.get(82, {}).get("szMapName", "欢乐教学"),
            "enabled": False,
            "mapId": 82,
            "blocker": "Thiếu bản đồ gốc data82.map, ảnh nền stage82.jpg/_sky/_small (chỉ có ảnh placeholder 154x70) và kịch bản hướng dẫn.",
        },
        {
            "id": "phoenix_2002",
            "name": "Sự Kiện Phượng Hoàng (Map 2002)",
            "originalName": maps.get(2002, {}).get("szMapName", "冰火战场"),
            "enabled": False,
            "mapId": 2002,
            "blocker": "Thiếu bản đồ gốc data2002.map, ảnh preview và kịch bản boss Phượng Hoàng.",
        },
    ]

    return {
        "schemaVersion": 1,
        "alwaysOpenInDev": True,
        "modes": modes,
        "disabledModes": disabled,
    }
