"""Centralized, reversible tank retirement policy (M10).

Zero internal package imports so persistence, engine, services, AI, and network
layers can share this single source of truth without circular dependencies.
To reverse retirement, set ``RETIREMENT_ENABLED = False``.
"""
from __future__ import annotations

RETIREMENT_ENABLED = True

RETIRED_TANK_METADATA: dict[int, dict[str, object]] = {
    10000001: {
        "name": "Iron Man",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000032: {
        "name": "Teddy Bear",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000033: {
        "name": "Pea Shooter",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000040: {
        "name": "Werewolf",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000053: {
        "name": "Superman",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000060: {
        "name": "Minion",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000072: {
        "name": "Apocalypse / Strike",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000073: {
        "name": "Baymax",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000109: {
        "name": "Stone God",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
    10000111: {
        "name": "Tsubasa",
        "milestone": "M10",
        "reason": "roster_pruning",
        "reversible": True,
    },
}

RETIRED_TANKS: frozenset[int] = (
    frozenset(RETIRED_TANK_METADATA) if RETIREMENT_ENABLED else frozenset()
)


def is_retired_tank(tank_id) -> bool:
    """Return True if *tank_id* is retired under the active policy."""
    if tank_id is None:
        return False
    try:
        return int(tank_id) in RETIRED_TANKS
    except (TypeError, ValueError):
        return False


def is_active_tank(tank_id, *, all_tanks=None) -> bool:
    """Return True if *tank_id* is active (not retired, and in *all_tanks* if given)."""
    try:
        ident = int(tank_id)
    except (TypeError, ValueError):
        return False
    if ident in RETIRED_TANKS:
        return False
    if all_tanks is not None:
        return ident in all_tanks
    return True


def filter_active_tank_ids(tank_ids) -> list[int]:
    """Preserve order while removing retired tank IDs."""
    return [int(tid) for tid in tank_ids if not is_retired_tank(tid)]


def retired_skin_item_ids(item_rows) -> frozenset[int]:
    """Return ItemTemplate IDs for skins (nType == 29) bound to retired tanks."""
    if not RETIREMENT_ENABLED:
        return frozenset()
    result: set[int] = set()
    for row in item_rows:
        try:
            if int(row.get("nType") or 0) == 29 and int(row.get("iReuseA") or 0) in RETIRED_TANKS:
                result.add(int(row["nItemId"]))
        except (TypeError, ValueError, KeyError):
            continue
    return frozenset(result)


def resolve_active_tank_record(state: dict, records: list[dict]) -> dict | None:
    """Return the preferred active owned tank record, falling back deterministically."""
    active = [
        r for r in records
        if r.get("cont_type", 0) == 0 and not is_retired_tank(r.get("tank_id"))
    ]
    if not active:
        active = [r for r in records if not is_retired_tank(r.get("tank_id"))]
    if not active:
        return None
    selected_uuid = state.get("selected_tank_uuid")
    if selected_uuid:
        match = next((r for r in active if r.get("uuid") == selected_uuid), None)
        if match is not None:
            return match
    tank_id = state.get("tank_id")
    if tank_id is not None and not is_retired_tank(tank_id):
        match = next((r for r in active if int(r["tank_id"]) == int(tank_id)), None)
        if match is not None:
            return match
    return max(
        active,
        key=lambda r: (
            int(r.get("level", 1)),
            int(r.get("stth_level", 0)),
            -int(r["tank_id"]),
        ),
    )


def ensure_active_selected_tank(state: dict, records: list[dict]) -> dict | None:
    """Ensure in-memory *state* points to an active owned tank without mutating DB rows."""
    active_by_uuid = {
        r.get("uuid"): r for r in records if not is_retired_tank(r.get("tank_id"))
    }
    current_uuid = state.get("selected_tank_uuid")
    current_id = state.get("tank_id")
    if (
        current_uuid in active_by_uuid
        and not is_retired_tank(current_id)
        and int(active_by_uuid[current_uuid]["tank_id"]) == int(current_id)
    ):
        return active_by_uuid[current_uuid]
    chosen = resolve_active_tank_record(state, records)
    if chosen is None:
        return None
    state["selected_tank_uuid"] = chosen["uuid"]
    state["tank_id"] = int(chosen["tank_id"])
    state["tank_level"] = int(chosen.get("level", 1))
    state["tank_strength"] = int(chosen.get("stth_level", 0))
    state["tank_ext"] = int(chosen.get("external_id", 0))
    state["halo_id"] = int(chosen.get("halo_id", 0))
    state["skin_frame_type"] = int(chosen.get("skin_frame_type", 0))
    return chosen


def policy_payload() -> dict[str, object]:
    """Return authoritative JSON-serializable retirement policy for client sync."""
    return {
        "schemaVersion": 1,
        "retirementEnabled": bool(RETIREMENT_ENABLED),
        "retiredTankIds": sorted(RETIRED_TANKS),
        "retiredMetadata": {str(tid): dict(meta) for tid, meta in sorted(RETIRED_TANK_METADATA.items())},
    }
