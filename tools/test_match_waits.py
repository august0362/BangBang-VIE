"""Expected time to find a match: daily moving average per hour, grouped into time slots."""
import contextlib
import pathlib
import random
import sqlite3
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / 'server')):
    if path not in sys.path:
        sys.path.insert(0, path)

from bangbang.persistence import storage
from bangbang.services import match_waits
from bangbang.services.room_service import RoomHub


def at(day, hour):
    return int(datetime(2027, 1, day, hour, 30, tzinfo=match_waits.VN).timestamp() * 1000)


class MatchWaits(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = pathlib.Path(folder.name) / 'waits.sqlite3'
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            db.execute(f'PRAGMA user_version={storage.SCHEMA_VERSION}')

    def update(self, waits, now, **options):
        return match_waits.update(waits, now, path=self.path, **options)

    def waits(self, day, hour, *seconds, size=5, ranked=False):
        return [(at(day, hour), size, ranked, value * 1000) for value in seconds]

    def test_a_day_counts_once_and_only_after_it_has_ended(self):
        self.assertEqual(self.update(self.waits(2, 21, 30, 50), at(2, 22)), {})
        for _ in range(3):
            self.assertEqual(self.update([], at(3, 1))[(5, False)][21], 40_000)

    def test_moving_average(self):
        self.update(self.waits(2, 21, 40), at(3, 1))
        self.update(self.waits(3, 21, 140), at(3, 22))
        self.assertEqual(self.update([], at(4, 1))[(5, False)][21], 70_000)  # 40 + 30% of the way to 140

    def test_days_missed_while_the_server_was_off_are_taken_in_order(self):
        self.update(self.waits(2, 21, 40) + self.waits(3, 21, 140), at(3, 22))
        self.assertEqual(self.update([], at(6, 1))[(5, False)][21], 70_000)

    def test_at_most_100_random_waits_an_hour(self):
        seen = []
        class Spy(random.Random):
            def sample(self, values, k):
                seen.append((len(values), k))
                return super().sample(values, k)
        self.update(self.waits(2, 21, *range(250)) + self.waits(2, 22, 5, 6), at(3, 1), rng=Spy(1))
        self.assertEqual(sorted(seen), [(2, 2), (250, 100)])

    def test_queues_are_kept_apart(self):
        result = self.update(self.waits(2, 21, 10, size=1) + self.waits(2, 21, 90, ranked=True), at(3, 1))
        self.assertEqual({key: hours[21] for key, hours in result.items()}, {(1, False): 10_000, (5, True): 90_000})

    def test_similar_neighbouring_hours_form_one_slot(self):
        hours = {8: 200, 9: 210, 19: 60, 20: 50, 21: 40, 22: 44, 23: 45, 0: 42}
        self.assertEqual(sorted(sorted(members) for members, _ in match_waits.time_slots(hours)),
                         [[0, 20, 21, 22, 23], [8, 9], [19]])
        same = match_waits.time_slots(dict.fromkeys(range(24), 30))
        self.assertEqual((len(same), same[0][1]), (1, 30))

    def test_an_hour_without_matches_uses_the_average_of_the_day(self):
        result = self.update(self.waits(2, 9, 200) + self.waits(2, 21, 40), at(3, 1))[(5, False)]
        self.assertEqual((result[9], result[21], result[4]), (200_000, 40_000, 120_000))

    def test_old_waits_are_deleted(self):
        self.update(self.waits(1, 21, 40), at(1, 22))
        self.update([], at(1, 22) + 40 * match_waits.DAY_MS)
        with storage.connection(self.path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM match_wait_samples_v1').fetchone()[0], 0)

    def test_hub_hands_over_waits_and_shows_the_estimate_of_this_hour(self):
        hub = RoomHub(clock=lambda: 0, wall_clock=lambda: at(3, 21) / 1000)
        hub.finished_waits.extend(self.waits(2, 21, 40))
        party = dict(team_size=5, ranked=False, event=None)
        self.assertIsNone(hub._expected_wait(party))
        clock = match_waits.WaitClock(hub, self.path)
        clock.tick(at(3, 21))
        self.assertEqual((hub._expected_wait(party), hub.take_waits()), (40_000, []))

    def test_a_failed_write_keeps_the_waits(self):
        hub = RoomHub()
        waits = self.waits(2, 21, 40, 50)
        hub.finished_waits.extend(waits)
        with unittest.mock.patch.object(match_waits, 'update', side_effect=OSError), self.assertRaises(OSError):
            match_waits.WaitClock(hub, self.path).tick(at(3, 21))
        self.assertEqual(hub.take_waits(), waits)


if __name__ == '__main__':
    unittest.main()
