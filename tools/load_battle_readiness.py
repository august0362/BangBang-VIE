#!/usr/bin/env python3
"""Reproducible battle-asset readiness load test (control plane).

This exercises the real RoomHub lifecycle and the real build-time asset index
in-process. It does not open sockets, touch SQLite, or run a battle simulation;
it measures dependency resolution, room initialization, and readiness gating.

Example:
    python3 tools/load_battle_readiness.py --players 100
    python3 tools/load_battle_readiness.py --players 500 --json out.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from bangbang.services import asset_manifest  # noqa: E402
from bangbang.services.room_service import RoomHub  # noqa: E402

ROOM_CONFIG = {
    "map_id": 19, "mode": 3, "mode_key": "pk_robo", "team_size": 5,
    "room_type": 2, "name": "load", "bot_ai": "legacy",
    "bot_ai_camps": {"1": "legacy", "2": "legacy"},
}
FALLBACK_TANKS = [10000002, 10000003, 10000008, 10000019, 10000029,
                  10000030, 10000031, 10000033, 10000034, 10000044]


def percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def run(players: int, rooms: int | None = None) -> dict:
    team = ROOM_CONFIG["team_size"]
    per_room = team * 2
    room_count = rooms or max(1, players // per_room)
    now = [1000.0]
    hub = RoomHub(clock=lambda: now[0])
    resolver = asset_manifest.RESOLVER
    tanks = sorted(int(key) for key in (resolver._load().get("tanks") or {})) or FALLBACK_TANKS

    accounts = []
    for index in range(players):
        profile = index + 1
        tank = tanks[index % len(tanks)]
        generation = hub.register(profile, {"name": f"p{profile}", "tank_id": tank}, {})
        hub.command(profile, generation, {"v": 1, "request_id": f"h{profile}",
                                          "action": "asset_hello", "protocol": 1})
        accounts.append((profile, generation, tank))

    resolve_ms = []
    readiness_ms = []
    ok_rooms = 0
    started = 0
    cursor = 0
    for room_index in range(room_count):
        members = accounts[cursor:cursor + per_room]
        cursor += per_room
        if len(members) < 2:
            break
        owner, owner_gen, _ = members[0]
        room_code = str(500000 + room_index)
        hub._code_factory = lambda code=room_code: int(code)
        hub.create(owner, owner_gen, dict(ROOM_CONFIG))
        for profile, generation, _tank in members[1:]:
            hub.join(profile, generation, room_code)
        for profile, generation, _tank in members:
            hub.command(profile, generation, {"v": 1, "request_id": f"r{profile}",
                                              "action": "ready", "ready": True})
        hub.begin_selection(owner, owner_gen, seconds=30)
        for profile, generation, _tank in members:
            hub.lock(profile, generation)

        begin = time.perf_counter()
        claims = hub.claim_selection_starts()
        resolve_ms.append((time.perf_counter() - begin) * 1000)
        if claims:
            # No readiness-declared clients should never happen here.
            ok_rooms += 1
            continue
        payload = hub.snapshot(owner, owner_gen)["assets"]
        for profile, generation, _tank in members:
            hub.command(profile, generation, {
                "v": 1, "request_id": f"a{profile}", "action": "battle_ready",
                "manifest": payload["manifest"], "config": payload["config"], "ready": True,
            })
        begin = time.perf_counter()
        claims = hub.claim_selection_starts()
        readiness_ms.append((time.perf_counter() - begin) * 1000)
        if claims:
            hub.start_battle(claims[0]["room_id"], claims[0]["claim_id"])
            started += 1
            ok_rooms += 1

    stats = resolver.stats()
    return {
        "players": players,
        "rooms": room_count,
        "started_rooms": started,
        "asset_index_version": resolver.version(),
        "resolve_ms": {"p50": percentile(resolve_ms, .50), "p95": percentile(resolve_ms, .95),
                       "p99": percentile(resolve_ms, .99), "max": max(resolve_ms or [0])},
        "readiness_ms": {"p50": percentile(readiness_ms, .50), "p95": percentile(readiness_ms, .95),
                         "p99": percentile(readiness_ms, .99), "max": max(readiness_ms or [0])},
        "resolver": stats,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--players", type=int, default=100)
    parser.add_argument("--rooms", type=int, default=None)
    parser.add_argument("--json", default=None)
    args = parser.parse_args(argv)
    started = time.perf_counter()
    result = run(args.players, args.rooms)
    result["wall_ms"] = (time.perf_counter() - started) * 1000
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
