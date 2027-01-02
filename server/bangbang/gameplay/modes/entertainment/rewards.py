"""Server-authoritative, transactional, idempotent rewards for entertainment modes."""
from __future__ import annotations

from copy import deepcopy
import json
import time
from typing import Any

from bangbang.persistence import storage
from bangbang.services import inventory_service, mail_rewards, normal_shop_service
from bangbang.services.crystal_service import bag_updates

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entertainment_reward_claims (
    match_uuid TEXT NOT NULL,
    profile_id INTEGER NOT NULL,
    mode_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    granted_ms INTEGER NOT NULL,
    PRIMARY KEY(match_uuid, profile_id)
)
"""


def _ensure_schema(db) -> None:
    db.execute(_SCHEMA)


def _compute_rewards(mode_id: str, outcome: str, placement: int) -> dict[str, Any]:
    xu_khoa = 120 if outcome == "win" else 80 if outcome == "draw" else 60
    exp = 40 if outcome == "win" else 25
    items: list[dict[str, int]] = []
    if mode_id == "happy":
        if placement == 1:
            xu_khoa, exp = 160, 60
            items.append({"item_id": 2004063, "count": 1})
        elif placement <= 3:
            xu_khoa, exp = 120, 45
            items.append({"item_id": 2004062, "count": 1})
        else:
            xu_khoa, exp = 80, 30
        items.append({"item_id": 3000052, "count": 2 if placement <= 3 else 1})
        items.append({"item_id": 3000001, "count": 3})
    elif mode_id in ("fireball", "firepower", "clone"):
        items.append({"item_id": 3000052, "count": 2 if outcome == "win" else 1})
        items.append({"item_id": 3000001, "count": 3 if outcome == "win" else 2})
    return {"xu_khoa": xu_khoa, "exp": exp, "items": items}


def _grant_inventory_items(db, profile_id: int, items: list[dict[str, int]],
                           lost: list[dict[str, int]]) -> list[tuple[int, bytes]]:
    """Grant ``items``; what does not fit in the bag moves from ``items`` to ``lost``."""
    if not items:
        return []
    key = storage.setting_key(inventory_service.SETTING, int(profile_id))
    row = db.execute("SELECT value FROM settings WHERE name=?", (key,)).fetchone()
    if row is None:
        return []
    containers = json.loads(row[0])
    before = deepcopy(containers)
    with storage.for_profile(int(profile_id)):
        capacities = {**mail_rewards.CAPACITIES, 2: inventory_service.grocery_capacity(db)}
    # The reviewed catalog knows the bag tab and stack limit of each item.
    known = normal_shop_service.catalog()["rewards"]

    def give(item_id: int, count: int) -> bool:
        row = dict(known[f"item:{item_id}"], quantity=count)
        key = str(row["container"])
        held = deepcopy(containers.get(key, []))
        try:
            mail_rewards._grant_item(containers, row, capacities)
        except mail_rewards.RewardError:
            containers[key] = held
            return False
        return True

    # Older matches put materials in the Vật phẩm tab; move them to their own tab.
    for stack in list(containers.get("2", [])):
        home = known.get(f"item:{int(stack.get('template_id', 0))}", {})
        if (home.get("container", 2) == 2 or not str(stack.get("uuid", "")).startswith("m15-")
                or int(stack.get("count", 0)) <= 0):
            continue
        if give(int(stack["template_id"]), int(stack["count"])):
            containers["2"] = [it for it in containers["2"] if it is not stack]
    for entry in list(items):
        # A full bag must not get a slot it cannot show: every later reward would fail.
        if int(entry["count"]) > 0 and not give(int(entry["item_id"]), int(entry["count"])):
            items.remove(entry)
            lost.append(entry)
    changed_containers = {int(key) for key in containers if containers[key] != before.get(key, [])}
    if not changed_containers:
        return []
    db.execute(
        "INSERT INTO settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
        (key, json.dumps(containers, ensure_ascii=False, separators=(",", ":"))),
    )
    return bag_updates(before, containers, sorted(changed_containers))


def grant_match_rewards(
    db,
    state: dict[str, Any],
    arena,
    summary: dict[str, Any],
    *,
    now_ms: int | None = None,
    packets_out: list[tuple[int, bytes]] | None = None,
) -> dict[str, Any] | None:
    """Idempotently grant entertainment match rewards (Xu khóa + EXP + items) inside caller's tx."""
    room = state.get("room") or {}
    battle = state.get("battle") or {}
    if (
        getattr(arena, "tank_test", False)
        or room.get("tank_test")
        or room.get("mode") == "test_desert"
        or room.get("mode_key") == "test_desert"
        or summary.get("forfeit")
        or battle.get("forfeit")
    ):
        return None
    mode_id = getattr(arena, "entertainment_mode", None) or room.get("entertainment_mode")
    if not mode_id:
        return None
    _ensure_schema(db)
    match_uuid = str(summary.get("match_uuid") or battle.get("match_uuid") or "")
    profile_id = int(state.get("char_id") or 0)
    if not match_uuid or not profile_id:
        return None

    existing = db.execute(
        "SELECT payload FROM entertainment_reward_claims WHERE match_uuid=? AND profile_id=?",
        (match_uuid, profile_id),
    ).fetchone()
    if existing is not None:
        return json.loads(existing[0])

    placement = int(summary.get("placement") or (1 if summary.get("outcome") == "win" else 2))
    reward = _compute_rewards(str(mode_id), str(summary.get("outcome") or "draw"), placement)
    reward["mode_id"] = str(mode_id)
    reward["placement"] = placement

    from bangbang.services import match_rewards
    _, wallet_packets = match_rewards.credit_wallet(db, profile_id, xu_khoa=int(reward["xu_khoa"]))
    match_rewards.grant_exp(db, profile_id, state, int(reward["exp"]))
    lost: list[dict[str, int]] = []
    item_packets = _grant_inventory_items(db, profile_id, reward["items"], lost)
    if lost:
        reward["items_bag_full"] = lost
    if packets_out is not None:
        packets_out.extend(wallet_packets)
        packets_out.extend(item_packets)

    granted_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    db.execute(
        "INSERT INTO entertainment_reward_claims(match_uuid,profile_id,mode_id,payload,granted_ms) VALUES(?,?,?,?,?)",
        (match_uuid, profile_id, str(mode_id), json.dumps(reward, ensure_ascii=False), granted_ms),
    )
    return reward
