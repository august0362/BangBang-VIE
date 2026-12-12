"""Multi-agent RL environment built on SimulationWorld (M8)."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from bangbang.ai.rl_adapter.spaces import (
    AgentAction,
    OBS_DIM,
    RewardConfig,
    action_to_commands,
    build_observations_batch,
)
from bangbang.engine.headless import HeadlessMatchConfig, SimulationWorld, StepResult


class BangBangMultiAgentEnv:
    """Synchronous multi-agent RL environment wrapping an isolated SimulationWorld.

    Multiple instances operate in complete isolation with zero shared mutable
    match state and zero SQLite/socket I/O after SimulationWorld.warmup().
    """

    def __init__(
        self,
        config: HeadlessMatchConfig | None = None,
        reward_config: RewardConfig | None = None,
        *,
        world: SimulationWorld | None = None,
    ) -> None:
        self.config: HeadlessMatchConfig = config or HeadlessMatchConfig()
        self.reward_config: RewardConfig = reward_config or RewardConfig()
        self._world: SimulationWorld = world if world is not None else SimulationWorld()
        self._prev_stats: dict[int, list[int]] = {}
        self._terminal_awarded: bool = False
        self._last_step: StepResult | None = None

    @property
    def world(self) -> SimulationWorld:
        return self._world

    @property
    def arena(self) -> Any:
        return self._world.arena

    @property
    def agents(self) -> list[int]:
        return list(self._world.rl_actor_ids)

    @property
    def obs_dim(self) -> int:
        return OBS_DIM

    def reset(
        self,
        *,
        seed: int = 0,
        config: HeadlessMatchConfig | None = None,
    ) -> tuple[dict[int, list[float]], dict[str, Any]]:
        if config is not None:
            self.config = config
        step_res = self._world.reset(self.config, seed=seed)
        self._last_step = step_res
        self._terminal_awarded = False
        self._prev_stats = self._capture_stats()

        obs = build_observations_batch(self._world.arena, self._world.rl_actor_ids)
        info: dict[str, Any] = {
            "tick": step_res.tick,
            "time_ms": step_res.time_ms,
            "winner": step_res.winner,
            "scores": dict(step_res.scores),
            "done": step_res.done,
            "truncated": step_res.truncated,
            "rl_actor_ids": self._world.rl_actor_ids,
            "bot_actor_ids": self._world.bot_actor_ids,
            "actor_camps": self._world.actor_camps,
        }
        return obs, info

    def step(
        self,
        actions: Mapping[int, AgentAction] | None = None,
    ) -> tuple[
        dict[int, list[float]],
        dict[int, float],
        dict[int, bool],
        dict[int, bool],
        dict[str, Any],
    ]:
        if self._world.arena is None:
            raise RuntimeError("BangBangMultiAgentEnv.reset() must be called before step()")

        commands_by_actor: dict[int, list[tuple[int, bytes]]] = {}
        if actions:
            arena = self._world.arena
            for aid in sorted(actions):
                if aid not in self._world.rl_actor_ids:
                    continue
                cmds = action_to_commands(arena, aid, actions[aid])
                if cmds:
                    commands_by_actor[aid] = cmds

        step_res = self._world.step(commands_by_actor)
        self._last_step = step_res

        rewards = self._compute_rewards(step_res)
        obs = build_observations_batch(self._world.arena, self._world.rl_actor_ids)

        terminated = bool(step_res.done and not step_res.truncated)
        truncated = bool(step_res.truncated)
        terminateds = {aid: terminated for aid in self._world.rl_actor_ids}
        truncateds = {aid: truncated for aid in self._world.rl_actor_ids}

        info: dict[str, Any] = {
            "tick": step_res.tick,
            "time_ms": step_res.time_ms,
            "winner": step_res.winner,
            "scores": dict(step_res.scores),
            "done": step_res.done,
            "truncated": step_res.truncated,
            "packet_count": len(step_res.packets),
        }
        return obs, rewards, terminateds, truncateds, info

    def snapshot(self) -> dict[str, Any]:
        return {
            "world": self._world.snapshot(),
            "prev_stats": deepcopy(self._prev_stats),
            "terminal_awarded": self._terminal_awarded,
            "reward_config": self.reward_config,
        }

    def restore_snapshot(self, snap: Mapping[str, Any]) -> None:
        self._world.restore_snapshot(snap["world"])
        self._prev_stats = deepcopy(snap["prev_stats"])
        self._terminal_awarded = bool(snap["terminal_awarded"])
        self.reward_config = snap["reward_config"]
        self.config = self._world.config or self.config

    def _capture_stats(self) -> dict[int, list[int]]:
        pk = self._world.arena.pk if self._world.arena is not None else None
        stats_map = pk.get("stats", {}) if pk else {}
        captured: dict[int, list[int]] = {}
        for aid in self._world.rl_actor_ids:
            row = stats_map.get(aid)
            captured[aid] = list(row) if row is not None else [0] * 21
        return captured

    def _compute_rewards(self, step_res: StepResult) -> dict[int, float]:
        rc = self.reward_config
        pk = self._world.arena.pk if self._world.arena is not None else None
        stats_map = pk.get("stats", {}) if pk else {}
        rewards: dict[int, float] = {}

        award_terminal = bool(step_res.done and not step_res.truncated and not self._terminal_awarded)
        if award_terminal:
            self._terminal_awarded = True

        for aid in self._world.rl_actor_ids:
            cur = stats_map.get(aid)
            prev = self._prev_stats.get(aid)
            if cur is not None and prev is not None and len(cur) >= 14:
                d_deaths = cur[0] - prev[0]
                d_kills = cur[1] - prev[1]
                d_assists = cur[3] - prev[3]
                d_hero_dmg = cur[6] - prev[6]
                d_struct_dmg = cur[7] - prev[7]
                d_dmg_taken = cur[13] - prev[13]
                r = (
                    d_kills * rc.kill
                    + d_deaths * rc.death
                    + d_assists * rc.assist
                    + d_hero_dmg * rc.hero_damage_scale
                    + d_struct_dmg * rc.structure_damage_scale
                    + d_dmg_taken * rc.damage_taken_scale
                    + rc.step_penalty
                )
                self._prev_stats[aid] = list(cur)
            else:
                r = rc.step_penalty

            if award_terminal:
                actor = self._world.arena.actors.get(aid)
                actor_camp = actor.camp if actor is not None else self._world.actor_camps.get(aid, 0)
                if step_res.winner == 0:
                    r += rc.draw
                elif step_res.winner == actor_camp:
                    r += rc.win
                else:
                    r += rc.loss

            rewards[aid] = float(r)

        return rewards
