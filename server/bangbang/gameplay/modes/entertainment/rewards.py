"""Server-authoritative, transactional, idempotent rewards for entertainment modes."""
from __future__ import annotations

import json
import time
from typing import Any

from bangbang.persistence import storage
from bangbang.services import inventory_service

_ITEM_CONTAINERS = {
    2004063: "2",
    2004062: "2",
    3000052: "2",
    3000001: "2",
}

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
    gold = 120 if outcome == "win" else 80 if outcome == "draw" else 60
    exp = 40 if outcome == "win" else 25
    items: list[dict[str, int]] = []
    if mode_id == "happy":
        if placement == 1:
            gold, exp = 160, 60
            items.append({"item_id": 2004063, "count": 1})
        elif placement <= 3:
            gold, exp = 120, 45
            items.append({"item_id": 2004062, "count": 1})
        else:
            gold, exp = 80, 30
        items.append({"item_id": 3000052, "count": 2 if placement <= 3 else 1})
        items.append({"item_id": 3000001, "count": 3})
    elif mode_id in ("fireball", "firepower", "clone"):
        items.append({"item_id": 3000052, "count": 2 if outcome == "win" else 1})
        items.append({"item_id": 3000001, "count": 3 if outcome == "win" else 2})
    return {"gold": gold, "exp": exp, "items": items}


def _grant_inventory_items(db, profile_id: int, items: list[dict[str, int]]) -> None:
    if not items:
        return
    key = storage.setting_key(inventory_service.SETTING, int(profile_id))
    row = db.execute("SELECT value FROM settings WHERE name=?", (key,)).fetchone()
    if row is None:
        return
    containers = json.loads(row[0])
    now_sec = int(time.time())
    changed = False
    for entry in items:
        item_id = int(entry["item_id"])
        count = int(entry["count"])
        if count <= 0:
            continue
        container_id = _ITEM_CONTAINERS.get(item_id, "2")
        bucket = containers.setdefault(container_id, [])
        existing = next((it for it in bucket if int(it.get("template_id", 0)) == item_id), None)
        if existing is not None:
            existing["count"] = int(existing.get("count", 0)) + count
        else:
            occupied = {int(it.get("slot_no", 0)) for it in bucket}
            slot = 0
            while slot in occupied:
                slot += 1
            rec = {k: 0 for k in inventory_service.FIELDS}
            rec.update(
                uuid=f"m15-{profile_id}-{item_id}",
                template_id=item_id,
                count=count,
                create_time=now_sec,
                slot_no=slot,
            )
            bucket.append(rec)
        changed = True
    if changed:
        db.execute(
            "INSERT INTO settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (key, json.dumps(containers, ensure_ascii=False, separators=(",", ":"))),
        )


def grant_match_rewards(
    db,
    state: dict[str, Any],
    arena,
    summary: dict[str, Any],
    *,
    now_ms: int | None = None,
) -> dict[str, Any] | None:
    """Idempotently grant entertainment match rewards inside caller's transaction."""
    mode_id = getattr(arena, "entertainment_mode", None) or (state.get("room") or {}).get("entertainment_mode")
    if not mode_id:
        return None
    _ensure_schema(db)
    match_uuid = str(summary.get("match_uuid") or (state.get("battle") or {}).get("match_uuid") or "")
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

    state["gold"] = int(state.get("gold") or 0) + int(reward["gold"])
    state["exp"] = int(state.get("exp") or 0) + int(reward["exp"])
    _grant_inventory_items(db, profile_id, reward["items"])

    granted_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    db.execute(
        "INSERT INTO entertainment_reward_claims(match_uuid,profile_id,mode_id,payload,granted_ms) VALUES(?,?,?,?,?)",
        (match_uuid, profile_id, str(mode_id), json.dumps(reward, ensure_ascii=False), granted_ms),
    )
    return reward
