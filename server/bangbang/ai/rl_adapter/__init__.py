"""Multi-agent RL adapter for BangBang's headless simulation engine (M8)."""
from __future__ import annotations

from bangbang.ai.rl_adapter.env import BangBangMultiAgentEnv
from bangbang.ai.rl_adapter.eval_harness import (
    RandomPolicy,
    ScriptedBaselinePolicy,
    run_benchmark,
    run_episode,
)
from bangbang.ai.rl_adapter.spaces import (
    AgentAction,
    OBS_DIM,
    RL_SKILL_TO_WIRE_SLOT,
    RewardConfig,
    action_to_commands,
    build_observation,
    build_observations_batch,
)

__all__ = [
    "AgentAction",
    "BangBangMultiAgentEnv",
    "OBS_DIM",
    "RL_SKILL_TO_WIRE_SLOT",
    "RandomPolicy",
    "RewardConfig",
    "ScriptedBaselinePolicy",
    "action_to_commands",
    "build_observation",
    "build_observations_batch",
    "run_benchmark",
    "run_episode",
]
