import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))

from bangbang.network.battle_motion import MotionOrder


def move(scene=17, direction=2):
    return struct.pack('<HHIHHBI', 17, 501, 0, 40, 80, direction, scene)


def datagram(epoch, sequence, frame=None):
    return struct.pack('<II', epoch, sequence) + (move() if frame is None else frame)


class MotionOrderTest(unittest.TestCase):
    def test_latest_motion_wins_and_reliable_action_fences_old_input(self):
        order = MotionOrder()
        order.reliable([move()])
        order.activate()
        self.assertEqual(order.take(datagram(0, 2)), move())
        self.assertIsNone(order.take(datagram(0, 1)))
        self.assertIsNone(order.take(datagram(0, 2)))
        self.assertIsNone(order.take(datagram(1, 3)))
        order.reliable([struct.pack('<HHI', 8, 503, 0)])
        self.assertIsNone(order.take(datagram(0, 3)))
        self.assertIsNone(order.take(datagram(1, 4)))
        order.reliable([move()])
        self.assertEqual(order.take(datagram(2, 5)), move())

    def test_only_steps_in_latest_reliable_scene_can_arrive_by_udp(self):
        order = MotionOrder()
        order.activate()
        self.assertIsNone(order.take(datagram(0, 1)))
        order.reliable([move()])
        for frame in (move(direction=8), move(direction=9), move(scene=18), move() + b'!', b''):
            self.assertIsNone(order.take(datagram(1, 9, frame)))
        self.assertEqual(order.take(datagram(1, 2)), move())
        order.reliable([move(direction=8)])
        self.assertIsNone(order.take(datagram(1, 3)))
        self.assertIsNone(order.take(datagram(2, 3)))
        order.reliable([move(scene=18)])
        self.assertIsNone(order.take(datagram(3, 12)))
        self.assertEqual(order.take(datagram(3, 13, move(scene=18))), move(scene=18))


if __name__ == '__main__':
    unittest.main()
