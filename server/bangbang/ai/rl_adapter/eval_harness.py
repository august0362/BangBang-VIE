"""Baseline RL policies, episode evaluator, and CLI throughput benchmark (M8)."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import sys
import time
from typing import Any, Mapping, Sequence

_SERVER_DIR = str(Path(__file__).resolve().parents[3])
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

from bangbang.ai.rl_adapter.env import BangBangMultiAgentEnv
from bangbang.ai.rl_adapter.spaces import (
    AgentAction,
    ENEMY_FEAT_DIM,
    ENEMY_OFFSET,
    MAX_ENEMIES,
    OBJ_FEAT_DIM,
    OBJ_OFFSET,
    MAX_OBJECTIVES,
    action_to_commands,
)
from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld

# Matches battle_runtime.DIRECTIONS:
# 0:(-1,-1), 1:(0,-1), 2:(1,-1), 3:(1,0), 4:(1,1), 5:(0,1), 6:(-1,1), 7:(-1,0), 8:(0,0)
_COMPASS_VECTORS: tuple[tuple[int, float, float], ...] = (
    (0, -0.70710678, -0.70710678),
    (1, 0.0, -1.0),
    (2, 0.70710678, -0.70710678),
    (3, 1.0, 0.0),
    (4, 0.70710678, 0.70710678),
    (5, 0.0, 1.0),
    (6, -0.70710678, 0.70710678),
    (7, -1.0, 0.0),
)


def _vector_to_dir(dx: float, dy: float) -> int:
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return 8
    best_dir = 8
    best_dot = -2.0
    for d_idx, vx, vy in _COMPASS_VECTORS:
        dot = dx * vx + dy * vy
        if dot > best_dot:
            best_dot = dot
            best_dir = d_idx
    return best_dir


class RandomPolicy:
    """Seeded stochastic baseline policy with its own isolated RNG."""

    def __init__(self, seed: int = 0, *, attack_prob: float = 0.5, skill_prob: float = 0.15) -> None:
        self._rng = random.Random(seed)
        self._attack_prob = float(attack_prob)
        self._skill_prob = float(skill_prob)

    def act(self, obs: Sequence[float], *, actor_id: int = 0) -> AgentAction:
        move_dir = self._rng.randint(0, 8)
        attack = self._rng.random() < self._attack_prob
        skill = self._rng.randint(1, 4) if self._rng.random() < self._skill_prob else 0
        aim_dx = self._rng.uniform(-1.0, 1.0)
        aim_dy = self._rng.uniform(-1.0, 1.0)
        return AgentAction(
            move_dir=move_dir,
            attack=attack,
            skill=skill,
            aim_dx=aim_dx,
            aim_dy=aim_dy,
        )


class ScriptedBaselinePolicy:
    """Deterministic heuristic baseline driven purely by the RL observation vector."""

    def __init__(self, *, strafe_every: int = 20) -> None:
        self._strafe_every = max(1, int(strafe_every))
        self._step_counters: dict[int, int] = {}

    def act(self, obs: Sequence[float], *, actor_id: int = 0) -> AgentAction:
        step = self._step_counters.get(actor_id, 0)
        self._step_counters[actor_id] = step + 1

        if obs[4] < 0.5:
            return AgentAction(move_dir=8, attack=False, skill=0)

        cd_e = obs[12]
        cd_space = obs[13]
        cd_r = obs[14]
        camp_sign = obs[8]

        # Find nearest alive enemy hero from observation slots.
        best_dist = 999.0
        best_dx = 0.0
        best_dy = 0.0
        best_in_range = False
        found = False

        for i in range(MAX_ENEMIES):
            base = ENEMY_OFFSET + i * ENEMY_FEAT_DIM
            present = obs[base]
            alive = obs[base + 1]
            untargetable = obs[base + 8]
            if present > 0.5 and alive > 0.5 and untargetable < 0.5:
                dist = obs[base + 4]
                if dist < best_dist:
                    best_dist = dist
                    best_dx = obs[base + 2]
                    best_dy = obs[base + 3]
                    best_in_range = obs[base + 7] > 0.5
                    found = True

        # Fallback to nearest alive objective if no hero is alive/visible.
        if not found:
            for i in range(MAX_OBJECTIVES):
                base = OBJ_OFFSET + i * OBJ_FEAT_DIM
                if obs[base] > 0.5 and obs[base + 1] > 0.5:
                    dist = obs[base + 4]
                    if dist < best_dist:
                        best_dist = dist
                        best_dx = obs[base + 2]
                        best_dy = obs[base + 3]
                        best_in_range = dist < 0.25
                        found = True

        if not found:
            # Patrol toward map center / opponent side.
            move_dir = 3 if camp_sign > 0 else 7
            return AgentAction(move_dir=move_dir, attack=False, skill=0, aim_dx=camp_sign, aim_dy=0.0)

        norm = math.hypot(best_dx, best_dy)
        if norm > 1e-6:
            aim_dx = best_dx / norm
            aim_dy = best_dy / norm
        else:
            aim_dx, aim_dy = camp_sign, 0.0

        if best_in_range:
            # Strafe perpendicular to target to dodge incoming shots while firing.
            sign = 1.0 if ((step // self._strafe_every) % 2 == 0) else -1.0
            move_dir = _vector_to_dir(-aim_dy * sign, aim_dx * sign)
        else:
            move_dir = _vector_to_dir(aim_dx, aim_dy)

        attack = best_in_range
        skill = 0
        if best_in_range or best_dist < 0.35:
            if cd_r <= 0.0:
                skill = 3
            elif cd_e <= 0.0:
                skill = 1
            elif cd_space <= 0.0:
                skill = 2

        return AgentAction(
            move_dir=move_dir,
            attack=attack,
            skill=skill,
            aim_dx=aim_dx,
            aim_dy=aim_dy,
        )


def _pct(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * pct / 100.0))))
    return round(ordered[idx], 4)


def run_episode(
    env: BangBangMultiAgentEnv,
    policies: Mapping[int, Any],
    *,
    seed: int = 0,
    max_steps: int = 1000,
    action_repeat: int = 1,
) -> dict[str, Any]:
    """Run a single multi-agent episode and collect timing & combat metrics."""
    t_reset = time.perf_counter()
    obs, info = env.reset(seed=seed)
    reset_ms = round((time.perf_counter() - t_reset) * 1000.0, 3)

    repeat = max(1, int(action_repeat))
    step_times_ms: list[float] = []
    total_rewards: dict[int, float] = {aid: 0.0 for aid in env.agents}
    steps_run = 0
    done = False
    truncated = False

    t_start = time.perf_counter()
    while steps_run < max_steps and not done:
        actions: dict[int, AgentAction] | None = None
        if steps_run % repeat == 0:
            actions = {}
            for aid in env.agents:
                policy = policies.get(aid) or policies.get(env.world.actor_camps.get(aid, 1))
                if policy is not None:
                    actions[aid] = policy.act(obs[aid], actor_id=aid)

        t_step = time.perf_counter()
        obs, rewards, terminateds, truncateds, info = env.step(actions)
        step_times_ms.append((time.perf_counter() - t_step) * 1000.0)

        for aid, r in rewards.items():
            total_rewards[aid] = total_rewards.get(aid, 0.0) + r

        steps_run += 1
        done = bool(info.get("done"))
        truncated = bool(info.get("truncated"))

    elapsed_sec = max(1e-9, time.perf_counter() - t_start)

    pk = env.arena.pk or {}
    stats = pk.get("stats", {})
    total_kills = sum(row[1] for row in stats.values())
    total_deaths = sum(row[0] for row in stats.values())
    total_hero_damage = sum(row[6] for row in stats.values())

    return {
        "steps": steps_run,
        "action_repeat": repeat,
        "reset_ms": reset_ms,
        "elapsed_sec": round(elapsed_sec, 4),
        "ticks_per_sec": round(steps_run / elapsed_sec, 2),
        "step_p50_ms": _pct(step_times_ms, 50.0),
        "step_p95_ms": _pct(step_times_ms, 95.0),
        "step_p99_ms": _pct(step_times_ms, 99.0),
        "done": done,
        "truncated": truncated,
        "winner": int(info.get("winner", 0)),
        "scores": {str(k): int(v) for k, v in info.get("scores", {}).items()},
        "total_kills": int(total_kills),
        "total_deaths": int(total_deaths),
        "total_hero_damage": int(total_hero_damage),
        "total_reward_camp1": round(
            sum(v for aid, v in total_rewards.items() if env.world.actor_camps.get(aid) == 1), 4
        ),
        "total_reward_camp2": round(
            sum(v for aid, v in total_rewards.items() if env.world.actor_camps.get(aid) == 2), 4
        ),
    }


def run_benchmark(
    *,
    raw_ticks: int = 2000,
    env_ticks: int = 1500,
    hybrid_legacy_ticks: int = 600,
    hybrid_elite_ticks: int = 400,
    action_repeat: int = 5,
    seed: int = 42,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the full M8 headless RL benchmark suite."""
    warmup_info = SimulationWorld.warmup(map_ids=(19, 12), db_path=db_path)

    # 1. Raw SimulationWorld 5v5 headless RL throughput (10 RL agents, 50Hz sim / 10Hz native action cadence).
    world = SimulationWorld()
    cfg_5v5 = HeadlessMatchConfig(
        map_id=19,
        team_size=5,
        rl_actors_camp1=5,
        rl_actors_camp2=5,
        camp1_tanks=(10000002, 10000019, 10000003, 10000039, 10000056),
        camp2_tanks=(10000029, 10000041, 10000042, 10000034, 10000046),
        step_ms=20,
        max_steps=raw_ticks + 100,
    )
    t_r0 = time.perf_counter()
    world.reset(cfg_5v5, seed=seed)
    raw_reset_ms = round((time.perf_counter() - t_r0) * 1000.0, 3)

    # Pre-generate deterministic actions at native 100ms (action_repeat=5) walk cadence.
    rng = random.Random(seed + 7)
    action_cycle = [
        {
            aid: AgentAction(
                move_dir=(aid + k) % 8,
                attack=(k % 10 == 0),
                skill=((k // 30) % 4) if (k % 30 == 0) else 0,
                aim_dx=1.0 if aid <= 5 else -1.0,
                aim_dy=rng.uniform(-0.3, 0.3),
            )
            for aid in world.rl_actor_ids
        }
        for k in range(64)
    ]

    import gc
    gc.collect()

    repeat = max(1, int(action_repeat))
    raw_step_ms: list[float] = []
    t0 = time.perf_counter()
    completed_raw = 0
    for tick_idx in range(raw_ticks):
        if tick_idx % repeat == 0:
            act_map = action_cycle[(tick_idx // repeat) & 63]
            cmds = {
                aid: action_to_commands(world.arena, aid, act_map[aid])
                for aid in world.rl_actor_ids
            }
        else:
            cmds = None
        ts = time.perf_counter()
        res = world.step(cmds)
        raw_step_ms.append((time.perf_counter() - ts) * 1000.0)
        completed_raw += 1
        if res.done:
            break
    raw_elapsed = max(1e-9, time.perf_counter() - t0)
    raw_tps = round(completed_raw / raw_elapsed, 2)

    # Snapshot / restore timings on the 5v5 arena.
    snap_times: list[float] = []
    restore_times: list[float] = []
    last_snap = None
    for _ in range(5):
        ts = time.perf_counter()
        last_snap = world.snapshot()
        snap_times.append((time.perf_counter() - ts) * 1000.0)
        tr = time.perf_counter()
        world.restore_snapshot(last_snap)
        restore_times.append((time.perf_counter() - tr) * 1000.0)

    # 2. Full BangBangMultiAgentEnv 5v5 RL (ScriptedBaseline vs RandomPolicy).
    env_5v5 = BangBangMultiAgentEnv(
        HeadlessMatchConfig(
            map_id=19,
            team_size=5,
            rl_actors_camp1=5,
            rl_actors_camp2=5,
            step_ms=20,
            max_steps=env_ticks + 100,
        )
    )
    env_5v5_res = run_episode(
        env_5v5,
        {1: ScriptedBaselinePolicy(), 2: RandomPolicy(seed=seed + 101)},
        seed=seed,
        max_steps=env_ticks,
        action_repeat=repeat,
    )

    # 3. Hybrid 5v5 RL (camp 1) vs built-in legacy bots (camp 2).
    env_hybrid_legacy = BangBangMultiAgentEnv(
        HeadlessMatchConfig(
            map_id=19,
            team_size=5,
            rl_actors_camp1=5,
            rl_actors_camp2=0,
            bot_ai="legacy",
            step_ms=20,
            max_steps=hybrid_legacy_ticks + 100,
        )
    )
    hybrid_legacy_res = run_episode(
        env_hybrid_legacy,
        {1: ScriptedBaselinePolicy()},
        seed=seed + 1,
        max_steps=hybrid_legacy_ticks,
        action_repeat=repeat,
    )

    # 4. Hybrid 5v5 RL (camp 1) vs built-in elite_v1 bots (camp 2).
    env_hybrid_elite = BangBangMultiAgentEnv(
        HeadlessMatchConfig(
            map_id=19,
            team_size=5,
            rl_actors_camp1=5,
            rl_actors_camp2=0,
            bot_ai="elite_v1",
            step_ms=20,
            max_steps=hybrid_elite_ticks + 100,
        )
    )
    hybrid_elite_res = run_episode(
        env_hybrid_elite,
        {1: ScriptedBaselinePolicy()},
        seed=seed + 2,
        max_steps=hybrid_elite_ticks,
        action_repeat=repeat,
    )

    return {
        "milestone": "M8",
        "warmup": warmup_info,
        "raw_5v5_headless_rl": {
            "ticks": completed_raw,
            "action_repeat": repeat,
            "reset_ms": raw_reset_ms,
            "elapsed_sec": round(raw_elapsed, 4),
            "ticks_per_sec": raw_tps,
            "tick_p50_ms": _pct(raw_step_ms, 50.0),
            "tick_p95_ms": _pct(raw_step_ms, 95.0),
            "tick_p99_ms": _pct(raw_step_ms, 99.0),
            "snapshot_p50_ms": _pct(snap_times, 50.0),
            "restore_p50_ms": _pct(restore_times, 50.0),
            "snapshot_kb": round(len(last_snap["arena_json"].encode("utf-8")) / 1024.0, 2) if last_snap else 0.0,
            "gate_1000_tps_passed": raw_tps >= 1000.0,
        },
        "env_5v5_rl_scripted_vs_random": env_5v5_res,
        "hybrid_5v5_rl_vs_legacy": hybrid_legacy_res,
        "hybrid_5v5_rl_vs_elite_v1": hybrid_elite_res,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BangBang M8 Headless RL Benchmark Harness")
    parser.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parents[4] / "benchmarks" / "results" / "m8_headless_benchmark.json"),
        help="Path to write JSON benchmark report",
    )
    parser.add_argument("--raw-ticks", type=int, default=2000)
    parser.add_argument("--env-ticks", type=int, default=1500)
    parser.add_argument("--hybrid-legacy-ticks", type=int, default=600)
    parser.add_argument("--hybrid-elite-ticks", type=int, default=400)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--db-path", default=None)
    args = parser.parse_args(argv)

    db_path = args.db_path
    if db_path is None:
        import shutil
        import tempfile

        root_dir = Path(__file__).resolve().parents[4]
        src_db = root_dir / "data" / "bangbang.sqlite3"
        tmp_dir = Path(tempfile.gettempdir()) / "bangbang_benchmarks"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        dst_db = tmp_dir / "m8_headless_bench.sqlite3"
        for ext in ("", "-wal", "-shm", "-journal"):
            p = Path(str(dst_db) + ext)
            if p.exists():
                p.unlink()
        shutil.copy2(src_db, dst_db)
        db_path = dst_db

    report = run_benchmark(
        raw_ticks=args.raw_ticks,
        env_ticks=args.env_ticks,
        hybrid_legacy_ticks=args.hybrid_legacy_ticks,
        hybrid_elite_ticks=args.hybrid_elite_ticks,
        seed=args.seed,
        db_path=db_path,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["raw_5v5_headless_rl"]["gate_1000_tps_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
