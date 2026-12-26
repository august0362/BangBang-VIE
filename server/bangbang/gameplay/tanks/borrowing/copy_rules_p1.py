"""Kakashi's copied ultimate / R rules, part 1. Only for the tanks in TANKS."""
import struct

from bangbang.persistence.template_repo import tank_stats

from .borrowed_e import BorrowedE
from .borrowed_e_rules import nothing


def channel_aim(self, message, payload):
    # The executor isn't an actor in the arena. Validate the actual owner after
    # ticking, then apply the donor's aim packet to this channel only.
    packets = self.arena.tick(self.clock())
    if not self.arena.input_open(self.clock(), self._host) or not self.alive or not self.channel:
        return packets
    if message == 514 and len(payload) == 8:
        scene_id, x, y = struct.unpack('<Ihh', payload)
        if scene_id == self.scene_id and (x, y) != self.position_at(self.clock()):
            self.channel['dest'] = (x, y)
    elif message == 510 and len(payload) >= 12:
        scene_id, _, _, x, y = struct.unpack_from('<Ihhhh', payload)
        if scene_id == self.scene_id:
            self.channel['aim'] = (x, y)
    return packets


def gundam_recoil_hit(self, flight, target, now):
    # The slow belongs to R. Combo marks and extra missiles do not.
    return self._buff(302912, now, target.id) if flight['template'] == 302911 else []


def dark_hit(self, raw, target, now, pen, **kwargs):
    # Dark Knight's 5% lifesteal applies to every source, even passive poison.
    # BorrowedE already snapshots penetration and scales ultimate damage.
    return self.damage(raw, now, target=target, **kwargs)[0]


def gatling_cast(self, slot, start, dest, target_id, now):
    # The view is constructed with Kakashi's stats (150 Chakra). The gun has
    # Pea's own magazine, spent separately from the one-time ultimate fee.
    if slot == 2 and not self._session['used']:
        self.mp = int(tank_stats(self._session['tank'], self.info['tank_level'])['iMp'])
    return self._donor.cast(self, slot, start, dest, target_id, now)


def gatling_resource(self, amount, now):
    packets = BorrowedE._resource(self, amount)
    if self.gatling and self.mp == 0:
        packets.extend(self._end_gatling(now))
    return packets


def gatling_hit(self, flight, target, now):
    # Each Gatling hit refunds 5 to its private pool, without Pea's basic marks.
    if self.alive and self.generation == flight['source_generation']:
        return self._resource(5, now)
    return []


def bomb_damage(self, raw, now, **kwargs):
    # R's passive grants lifesteal and energy for every skill hit.
    kwargs['lifesteal'] = 0
    return BorrowedE.damage(self, raw, now, **kwargs)


TANKS=(1,2,3,8,19,29,30,31,32,33,34,35,36,37,38)
# Short tank number -> replaced methods, merged over borrowed_e_rules' own tables.
ULT_RULES = {
    1: dict(handle=channel_aim),
    30: dict(_deal=dark_hit),
    33: dict(cast=gatling_cast, _resource=gatling_resource, on_bullet_hit=gatling_hit),
    36: dict(_gain=nothing),  # Linh Hầu is a permanent resource for the donor's E.
}
R_RULES = {
    19: dict(on_bullet_hit=gundam_recoil_hit),
    30: dict(_deal=dark_hit, handle=channel_aim),
    33: dict(damage=bomb_damage, _resource=nothing),
    36: dict(_gain=nothing),
}
# Short tank numbers: refuse the copy, or lift an entry of borrowed_e_rules.NO_R.
BLOCK_ULT=()
BLOCK_R=()
ALLOW_R=()
