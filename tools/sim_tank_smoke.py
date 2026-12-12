"""Headless smoke test: one player tank spams every skill against bots on several maps.

Catches server exceptions that would otherwise only show in the run_online console
(a crash inside a battle tick drops the player and makes the client reload the battle
in a loop).

Usage (from the project root):
    runtime\\python\\python.exe -B -X utf8 tools\\sim_tank_smoke.py <tank_id> [db_copy]

Use a COPY of data\\bangbang.sqlite3 when the game server is running.
Example: Ichigo = 10000064.
"""
import math
import os
import random
import struct
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
TANK = int(sys.argv[1]) if len(sys.argv) > 1 else 10000064
os.environ['BB_DATABASE'] = sys.argv[2] if len(sys.argv) > 2 else str(ROOT / 'data/bangbang.sqlite3')

from bangbang.engine.headless import SimulationWorld, HeadlessMatchConfig  # noqa: E402

MAPS = (12, 14, 50, 169, 70, 19)
STEPS = 9000  # 20 ms each = 3 minutes per map


def main():
    world = SimulationWorld()
    failed = 0
    for map_id in MAPS:
        try:
            world.reset(HeadlessMatchConfig(map_id=map_id, team_size=2, rl_actors_camp1=1, rl_actors_camp2=0,
                                            camp1_tanks=(TANK,), max_steps=STEPS), seed=map_id)
            rid = world.rl_actor_ids[0]
            actor = world.arena.actors[rid]
            slots = sorted(actor.cooldowns)
            rng = random.Random(map_id)
            casts = 0
            for i in range(STEPS):
                cmds = None
                if i % 10 == 0:
                    now = world.clock.now
                    foes = [o for o in world.arena.actors.values() if o.camp != actor.camp]
                    px, py = actor.position_at(now)
                    if foes:
                        foe = min(foes, key=lambda o: math.dist(o.position_at(now), (px, py)))
                        (fx, fy), tid = foe.position_at(now), foe.id
                    else:
                        fx, fy, tid = px + 50, py, 0
                    slot = rng.choice(slots + [0, 0])
                    opt = b'\x01' if slot == 0 and rng.random() < .3 else b''  # auto-fire basic
                    cmds = {rid: [(503, struct.pack('<IIBhh', actor.scene_id, tid, slot, int(fx), int(fy)) + opt),
                                  (501, struct.pack('<HHBI', int(px), int(py), rng.randrange(8), actor.scene_id))]}
                    casts += 1
                result = world.step(cmds)
                if result.done or result.truncated:
                    break
            print(f'OK   map {map_id}: {i + 1} ticks, {casts} inputs, winner {result.winner}')
        except Exception:
            failed += 1
            print(f'FAIL map {map_id}:')
            traceback.print_exc()
    print('KẾT QUẢ:', 'LỖI' if failed else 'ỔN', f'({failed}/{len(MAPS)} map lỗi)')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
