"""Clone Mode (RuleDescription #25): per-camp tank voting and uniform tank assignment."""
from __future__ import annotations

import hashlib
import secrets
import struct
from collections import Counter
from typing import Iterable


def _default_tank_ext(tank_id: int) -> int:
    try:
        from bangbang.services.bot_setup_service import AI_EXTERNALS
        return int(AI_EXTERNALS.get(int(tank_id), 0) or 0)
    except Exception:
        return 0


def _tank_display_name(tank_id: int) -> str:
    tid = int(tank_id)
    try:
        from bangbang.services.bot_setup_service import AI_TANKS
        if tid in AI_TANKS:
            return str(AI_TANKS[tid])
    except Exception:
        pass
    try:
        from bangbang.persistence.template_repo import table_row
        row = table_row("TankBaseTemplate_table.xml", nTankId=tid)
        if row and row.get("szName"):
            return str(row["szName"])
    except Exception:
        pass
    return f"Tank {tid}"


def patch_other_brief_tank(ob: bytes, tank_id: int, tank_level: int = 5, tank_ext: int = 0) -> bytes:
    """Patch tank_id (offset 0) and tank_external (offset 25) inside serialized OTHER_BRIEF."""
    if not isinstance(ob, (bytes, bytearray)) or len(ob) < 29:
        return ob
    tid = int(tank_id)
    ext = int(tank_ext or 0)
    if ext == 0:
        try:
            from bangbang.persistence.template_repo import table_row
            row = table_row("TankUpTemplate_table.xml", nTankId=tid, nLevel=int(tank_level or 5))
            if row and row.get("nExternal"):
                ext = int(row["nExternal"])
        except Exception:
            ext = 0
    buf = bytearray(ob)
    struct.pack_into("<I", buf, 0, tid)
    struct.pack_into("<I", buf, 25, ext)
    return bytes(buf)


def resolve_camp_votes(
    votes_by_camp: dict[int, Iterable[int]],
    *,
    seed: str | int = 0,
    fallback_tank_id: int = 10000019,
) -> dict[int, int]:
    """Resolve winning tank per camp: majority (>= 2 matching votes) or random among votes."""
    winners: dict[int, int] = {}
    for camp in (1, 2):
        votes = [int(t) for t in votes_by_camp.get(camp, ()) if int(t) > 0]
        if not votes:
            winners[camp] = int(fallback_tank_id)
            continue
        counts = Counter(votes)
        top_count = max(counts.values())
        if top_count >= 2:
            candidates = sorted(tid for tid, cnt in counts.items() if cnt == top_count)
        else:
            candidates = sorted(counts.keys())
        if len(candidates) == 1:
            winners[camp] = candidates[0]
        else:
            digest = hashlib.sha256(f"{seed}:{camp}".encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % len(candidates)
            winners[camp] = candidates[idx]
    return winners


def apply_room_clone(room: dict, *, fallback_tank_id: int = 10000019) -> dict[int, int]:
    """Resolve per-camp Clone Mode votes across all members and clone every seat uniformly."""
    config = room["config"]
    selection_id = str(room.get("selection_id") or "")
    if config.get("_clone_resolved_selection_id") == selection_id and config.get("clone_tanks"):
        return {int(k): int(v) for k, v in config["clone_tanks"].items()}

    votes: dict[int, list[int]] = {}
    for camp in (1, 2):
        camp_votes = [
            int(
                s["public"].get("tank_id")
                or (s["private"].get("state") or {}).get("tank_id")
                or s["private"].get("tank_id")
                or 0
            )
            for s in room["seats"]
            if s and s["camp"] == camp
        ]
        votes[camp] = [t for t in camp_votes if t > 0]

    vote_seed = f"{room['room_id']}:{selection_id or secrets.token_hex(8)}"
    winners = resolve_camp_votes(
        votes,
        seed=vote_seed,
        fallback_tank_id=fallback_tank_id,
    )
    winner_names = {str(k): _tank_display_name(v) for k, v in winners.items()}
    config["clone_tanks"] = {str(k): int(v) for k, v in winners.items()}
    config["clone_tank_names"] = winner_names
    config["_clone_resolved_selection_id"] = selection_id

    bot_counters = {1: 0, 2: 0}
    for seat in room["seats"]:
        if not seat:
            continue
        camp = int(seat["camp"])
        win_tid = int(winners[camp])
        win_name = winner_names[str(camp)]
        default_ext = _default_tank_ext(win_tid)
        if seat["kind"] == "human":
            st = seat["private"].get("state") if isinstance(seat.get("private"), dict) else None
            prev_tid = int((st or {}).get("tank_id") or seat["public"].get("tank_id") or 0)
            keep_ext = prev_tid == win_tid
            seat["public"]["tank_id"] = win_tid
            if not keep_ext:
                seat["public"]["external_id"] = default_ext
            if isinstance(st, dict):
                st["tank_id"] = win_tid
                if not keep_ext:
                    st["tank_ext"] = default_ext
                    st.setdefault("match_tank_uuid", st.get("selected_tank_uuid") or "clone-override")
                tank_level = int(st.get("tank_level") or seat["public"].get("tank_level") or 5)
                tank_ext = int(st.get("tank_ext") or 0)
                seat["private"]["other_brief"] = patch_other_brief_tank(
                    seat["private"].get("other_brief", b""),
                    win_tid,
                    tank_level,
                    tank_ext,
                )
        elif seat["kind"] == "bot":
            from bangbang.ai import cosmetics

            bot_counters[camp] += 1
            clone_bot_name = f"{win_name} {bot_counters[camp]}"
            bot = seat["private"]
            if bot["tank_id"] != win_tid:
                bot["tank_id"] = win_tid
                cosmetics.roll(bot, skin_only=True)
            seat["public"]["tank_id"] = win_tid
            seat["public"]["external_id"] = bot["tank_ext"]
            seat["public"]["name"] = clone_bot_name
            bot["name"] = clone_bot_name

    return winners
