"""Sequencing and backpressure for the HTML5 battle movement side channel."""
from __future__ import annotations

import struct
import threading
import time


MOVE_FRAME = struct.Struct('<HHIHHBI')
DATAGRAM_HEADER = struct.Struct('<II')
DATAGRAM_SIZE = DATAGRAM_HEADER.size + MOVE_FRAME.size


def movement(frame):
    if len(frame) != MOVE_FRAME.size:
        return None
    length, message, flags, _, _, direction, scene = MOVE_FRAME.unpack(frame)
    if length == MOVE_FRAME.size and message == 501 and flags == 0 and direction <= 8 and scene:
        return direction, scene
    return None


class MotionOrder:
    def __init__(self):
        self.epoch = None
        self.sequence = 0
        self.scene = None

    def activate(self):
        self.epoch = 0
        self.sequence = 0

    def deactivate(self):
        self.epoch = None

    def reliable(self, frames):
        # Both transports order their writes through this fence. A datagram
        # from either side of a reliable action may arrive too early or late.
        if self.epoch is not None:
            self.epoch += 1
        for frame in frames:
            step = movement(frame)
            if step:
                direction, scene = step
                self.scene = scene if direction < 8 else None
            else:
                # UDP resumes only after a fresh TCP step after an action.
                self.scene = None

    def take(self, data):
        if len(data) != DATAGRAM_SIZE or not self.scene or self.epoch is None:
            return None
        epoch, sequence = DATAGRAM_HEADER.unpack_from(data)
        if epoch != self.epoch or sequence <= self.sequence:
            return None
        frame = data[DATAGRAM_HEADER.size:]
        step = movement(frame)
        if not step or step[0] == 8 or step[1] != self.scene:
            return None
        self.sequence = sequence
        return frame


class MotionRelay:
    """Bind replaceable steps to one existing GATE and its native socket."""
    def __init__(self, native, stop_browser):
        self.native = native
        self.stop_browser = stop_browser
        self.order = MotionOrder()
        self._send_lock = threading.Lock()
        self._mail = threading.Condition()
        self._ticket = None
        self._authenticated = False
        self._pending = None
        self._closed = False
        self._started = False

    def offer(self, ticket):
        with self._send_lock, self._mail:
            self.order.deactivate()
            self._pending = None
            self._ticket = ticket
            self._authenticated = False

    def authenticate(self, ticket):
        with self._mail:
            if self._closed or ticket != self._ticket:
                return False
            self._authenticated = True
            return True

    def activate(self):
        with self._send_lock, self._mail:
            if self._authenticated and self.order.epoch is None:
                self.order.activate()
                return True
            return False

    def accepts(self, ticket):
        with self._mail:
            return not self._closed and self._authenticated and ticket == self._ticket

    def send_reliable(self, frames):
        with self._send_lock:
            self.order.reliable(frames)
            self.native.sendall(b''.join(frames))

    def submit(self, ticket, data):
        if len(data) != DATAGRAM_SIZE:
            return
        with self._mail:
            if self._closed or ticket != self._ticket:
                return
            if self._pending and DATAGRAM_HEADER.unpack_from(data) <= DATAGRAM_HEADER.unpack_from(self._pending[1]):
                return
            self._pending = ticket, data, time.monotonic()
            if not self._started:
                self._started = True
                threading.Thread(target=self._run, name='bb-battle-movement', daemon=True).start()
            self._mail.notify()

    def _run(self):
        try:
            while True:
                with self._mail:
                    self._mail.wait_for(lambda: self._closed or self._pending is not None)
                    if self._closed:
                        return
                    ticket, data, received = self._pending
                    self._pending = None
                with self._send_lock:
                    if self._closed or ticket != self._ticket or time.monotonic() - received > 0.15:
                        continue
                    frame = self.order.take(data)
                    if frame:
                        self.native.sendall(frame)
        except OSError:
            self.stop_browser()

    def close(self):
        with self._mail:
            self._closed = True
            self._pending = None
            self._mail.notify()
