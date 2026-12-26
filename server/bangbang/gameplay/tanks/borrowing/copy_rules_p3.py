"""Rules for Kakashi's borrowed ultimates and R, part 3."""
import struct

from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.borrowing.borrowed_e import BorrowedE


TANKS = (54, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 69, 70)


def execute_reward(self, start, now):
    # The common kill-reset rule also covers executes without a damage call.
    # The heal, R refill and 331101 animation belong to Quan Vu's passive.
    self._session['kill'] = True
    return []


def ritual_damage(self, raw, now, **kwargs):
    # Dracula's swap passes its HP-based passive vamp directly into damage().
    kwargs.pop('lifesteal', None)
    return BorrowedE.damage(self, raw, now, **kwargs)


def ritual_unlock(self, cast, now):
    # The donor looks up both actors by id. The caster's ritual is stored on
    # the view, so the host's cast-identity check cannot remove its marker.
    packets = self._donor._unlock(self, cast, now)
    if self._session['state'].get('dracula_ritual') is cast:
        self.dracula_ritual = None
        packets += self.remove_buff(332311, now)
    return packets


def channel_aim(self, message, payload):
    # input_open checks actor identity after tick. Only the host is in actors.
    now = self.clock()
    packets = self.arena.tick(now)
    if not self.arena.input_open(now, self._host) or not self.alive or not self.channel:
        return packets
    if message == 514 and len(payload) == 8:
        scene, x, y = struct.unpack('<Ihh', payload)
        if scene == self.scene_id and (self._session['slot'] == 10 or (x, y) != self.position_at(now)):
            self.channel['dest'] = x, y
    elif message == 510 and len(payload) >= 12 and self.channel.get('aim_pending'):
        scene, _, _, x, y = struct.unpack_from('<Ihhhh', payload)
        if scene == self.scene_id:
            self.channel.update(dest=(x, y), aim_pending=False)
    return packets


def angel_damage(self, raw, now, **kwargs):
    # Keep the captured form's physical ultimate, excluding Fallen's +25% passive.
    return BorrowedE.damage(self, raw / D('1.25') if self.fallen else raw, now, **kwargs)


def piercing_arrow(self, template, start, dest, now, raw, **kwargs):
    # 338311 pierces during Space. The 50% damage and velocity bonuses are
    # unconditional on Thach Sanh's ordinary arrows too (R passive).
    if template == 338311:
        raw /= D('1.5')
        kwargs.pop('speed_multiplier', None)
    return self._donor.shoot(self, template, start, dest, now, raw, **kwargs)


def arrow_reward(self, now, generation):
    # Space itself grants these two five-second buffs on kill. The extension,
    # critical chance stacks and R reset come from separate passives.
    if self.alive and self.generation == generation and self.has_buff(338305, now):
        return self._buff(338405, now) + self._buff(338406, now)
    return []


ULT_RULES = {
    56: dict(_execute_reward=execute_reward),
    57: dict(damage=ritual_damage, _unlock=ritual_unlock),
    58: dict(handle=channel_aim),
    61: dict(damage=angel_damage),
    63: dict(shoot=piercing_arrow, _reward=arrow_reward),
}
R_RULES = {
    64: dict(R_COST=0),  # The tap already spent 10 Chakra.
    67: dict(handle=channel_aim),
}
BLOCK_ULT = ()
BLOCK_R = ()
ALLOW_R = ()
