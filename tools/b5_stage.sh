#!/bin/bash
# Run one B5 active-combat stage against the isolated server.
set -e
PLAYERS=${1:-10}
TEAM=${2:-5}
MODE=${3:-occupy_desert}
DURATION=${4:-60}
WARMUP=${5:-20}
NAME=${6:-stage}
INPUT_HZ=${7:-8}
RECONNECT=${8:-0}
SLOW=${9:-0}
cd /home/ubuntu/b5
timeout $((DURATION + WARMUP + 360)) python3 b5_active_combat.py \
  --players "$PLAYERS" --team-size "$TEAM" --mode "$MODE" \
  --idle-seconds 10 --warmup "$WARMUP" --duration "$DURATION" \
  --input-hz "$INPUT_HZ" --reconnect-percent "$RECONNECT" \
  --slow-client-seconds "$SLOW" \
  --connect-workers 16 --json-out "$NAME.json" > "$NAME.log" 2>&1
python3 - "$NAME.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for phase in d['phases']:
    s = phase['server']; h = s['histograms']; c = s['counters']
    def g(name, key='p99'):
        return h.get(name, {}).get(key)
    print(phase['phase'], 'wall', phase['wall_s'], 'rss', s['rss_mb'],
          'tick_p99', g('battle.room_tick_ms'), 'lag_p99', g('battle.tick_lag_ms'),
          'work_p99', g('battle.worker_work_ms'),
          'publish_p99', g('battle.publish_ms'),
          'ticks', c.get('battle.ticks'), 'missed', c.get('battle.missed_ticks'),
          'inputs', c.get('battle.inputs_dispatched'),
          'fanout', c.get('battle.fanout_packets'),
          'resync', c.get('battle.mailbox_resyncs'),
          'async_p99', g('battle.async_snapshot_ms'),
          'client_p95', phase['client']['request_ms'].get('p95'),
          'errors', phase['client']['errors'])
print('connect_wall', d['connect_wall_s'], 'errors', d['errors'][:3])
PY
