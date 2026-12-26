"""Kakashi's copied ultimate / R rules, part 6. Only for the tanks in TANKS."""
import struct
from bangbang.gameplay.tanks.borrowing.borrowed_e_rules import nothing, zero

TANKS=(101,102,103,104,105,106,107,108,109,110,111,112,113,114,115)


def chudu_handle(self, message, payload):
    if message == 514:
        now = self.clock()
        packets = self.arena.tick(now)
        # Borrowed views are not stored in arena.actors, so validate on the real host.
        if not self.arena.input_open(now, self._host):
            return packets
        if len(payload) == 8 and self.channel and self.alive:
            scene_id, x, y = struct.unpack('<Ihh', payload)
            if scene_id == self.scene_id and (x, y) != self.position_at(now):
                self.channel['dest'] = x, y
        return packets
    return self._donor.handle(self, message, payload)


# Short tank number -> replaced methods, merged over borrowed_e_rules' own tables.
ULT_RULES={
    115: dict(_cast_cost=nothing, missing_bonus=zero),
}
R_RULES={
    # Passive Serious Mode stacks must not leak on multi-target R hits.
    102: dict(_stack=nothing),
    112: dict(handle=chudu_handle),
    115: dict(_cast_cost=nothing, missing_bonus=zero),
}
# Short tank numbers: refuse the copy, or lift an entry of borrowed_e_rules.NO_R.
BLOCK_ULT=()
BLOCK_R=()
ALLOW_R=()
