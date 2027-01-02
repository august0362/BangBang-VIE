"""How long finding a match takes at each hour of the day, Vietnam time.

Every match the queue starts leaves one wait per player. Once a day each hour's mean of up to
SAMPLES random waits moves that hour's average by SMOOTHING (an exponential moving average, so a
strange day cannot take over). Neighbouring hours with similar averages are then read as one time slot.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from bangbang.persistence import storage

VN = timezone(timedelta(hours=7))
DAY_MS = 86_400_000
SAMPLES = 100
SMOOTHING = .3
SIMILAR = 1.35  # hours whose averages differ by less than this factor belong together
KEEP_DAYS = 30
# What the "ranked" number of a wait stands for. Events keep averages of their own.
EVENTS = {'happy': 2, 'firepower': 3, 'fireball': 4, 'clone': 5}


def kind(ranked, event=None):
    """0 an ordinary match, 1 a ranked one, above that one number per event."""
    return EVENTS[event] if event else int(ranked)


def _ensure_tables(db) -> None:
    db.execute('CREATE TABLE IF NOT EXISTS match_wait_samples_v1 ('
               'day INTEGER NOT NULL, hour INTEGER NOT NULL, team_size INTEGER NOT NULL, '
               'ranked INTEGER NOT NULL, waited_ms INTEGER NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS idx_match_wait_day ON match_wait_samples_v1(day)')
    db.execute('CREATE TABLE IF NOT EXISTS match_wait_hours_v1 ('
               'team_size INTEGER NOT NULL, ranked INTEGER NOT NULL, hour INTEGER NOT NULL, '
               'average_ms REAL NOT NULL, last_day INTEGER NOT NULL, PRIMARY KEY(team_size, ranked, hour))')


def _day_hour(wall_ms):
    moment = datetime.fromtimestamp(wall_ms / 1000, VN)
    return moment.toordinal(), moment.hour


def time_slots(hours):
    """Merge neighbouring hours, closest averages first: [(hours, mean wait)] around the clock."""
    slots = [([hour], hours[hour]) for hour in sorted(hours)]
    while len(slots) > 1:
        pairs = []
        for i, (left, a) in enumerate(slots):
            j = (i + 1) % len(slots)
            right, b = slots[j]
            if (left[-1] + 1) % 24 == right[0]:
                pairs.append((max(a, b, 1) / max(1, min(a, b)), i, j))
        if not pairs or min(pairs)[0] > SIMILAR:
            break
        _, i, j = min(pairs)
        joined = slots[i][0] + slots[j][0]
        slots[i] = (joined, math.fsum(hours[hour] for hour in joined) / len(joined))
        del slots[j]
    return slots


def estimates(db):
    """{(team size, kind): [expected wait in ms at each of the 24 hours]}"""
    _ensure_tables(db)
    known = {}
    for row in db.execute('SELECT team_size, ranked, hour, average_ms FROM match_wait_hours_v1'):
        known.setdefault((row['team_size'], row['ranked']), {})[row['hour']] = row['average_ms']
    result = {}
    for key, hours in known.items():
        day = [math.fsum(hours.values()) / len(hours)] * 24  # an hour nobody has played in yet
        for members, mean in time_slots(hours):
            for hour in members:
                day[hour] = mean
        result[key] = [round(value) for value in day]
    return result


def update(waits, wall_ms, *, rng=random, path=None):
    """Store new waits, take in every day that has ended, and return the estimates.

    waits: (wall clock ms at the start of the match, team size, kind, waited ms).
    """
    with storage.connection(path, write=True) as db:
        _ensure_tables(db)
        db.executemany('INSERT INTO match_wait_samples_v1(day,hour,team_size,ranked,waited_ms) VALUES(?,?,?,?,?)',
                       [(*_day_hour(at), size, int(ranked), max(0, int(waited))) for at, size, ranked, waited in waits])
        today = _day_hour(wall_ms)[0]
        groups = {}
        for row in db.execute(
                'SELECT s.day, s.team_size, s.ranked, s.hour, s.waited_ms FROM match_wait_samples_v1 s '
                'LEFT JOIN match_wait_hours_v1 h ON h.team_size=s.team_size AND h.ranked=s.ranked AND h.hour=s.hour '
                'WHERE s.day<? AND s.day>COALESCE(h.last_day,0) ORDER BY s.day', (today,)).fetchall():
            groups.setdefault(tuple(row)[:4], []).append(row['waited_ms'])
        for (day, size, ranked, hour), values in groups.items():
            values = rng.sample(values, min(SAMPLES, len(values)))
            mean = math.fsum(values) / len(values)
            db.execute('INSERT INTO match_wait_hours_v1(team_size,ranked,hour,average_ms,last_day) VALUES(?,?,?,?,?) '
                       'ON CONFLICT(team_size,ranked,hour) DO UPDATE SET '
                       'average_ms=average_ms+(excluded.average_ms-average_ms)*?, last_day=excluded.last_day',
                       (size, ranked, hour, mean, day, SMOOTHING))
        db.execute('DELETE FROM match_wait_samples_v1 WHERE day<?', (today - KEEP_DAYS,))
        return estimates(db)


class WaitClock:
    """Runs next to the telemetry: hands the hub's finished waits to the database, off the game's own threads."""
    def __init__(self, hub, path=None):
        self.hub, self.path, self.day = hub, path, None

    def tick(self, wall_ms):
        waits, day = self.hub.take_waits(), _day_hour(wall_ms)[0]
        if not waits and day == self.day:
            return
        try:
            self.hub.expected_waits = update(waits, wall_ms, path=self.path)
        except Exception:
            self.hub.finished_waits.extendleft(reversed(waits))  # Tried again at the next tick.
            raise
        self.day = day
