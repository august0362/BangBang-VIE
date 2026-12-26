"""Kakashi's copied ultimate / R rules, part 4. Only for the tanks in TANKS."""
import math
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks._melee_common import aimed, enemies, prepare_displacement
from bangbang.network.combat_codecs import scene

TANKS=(71,72,73,74,75,76,77,78,79,80,81,82,83,84,85)


def diaochan_damage(self, raw, now, **kwargs):
    # Diao Chan's 25% spell vamp belongs to her passive (348101), not Ulti/R.
    from bangbang.gameplay.tanks.borrowing.borrowed_e import BorrowedE
    kwargs['lifesteal'] = 0
    return BorrowedE.damage(self, raw, now, **kwargs)


def swordgod_r_cast(self, slot, start, dest, target_id, now):
    # R's active text deals 100% physical damage; the +25% energy scaling is
    # Sword God's passive (355101) and must not be powered by Kakashi's Chakra.
    if slot != 10:
        return self._donor.cast(self, slot, start, dest, target_id, now)
    if not self.alive or self.cooldowns[10] > now:
        return []
    power = self.combat_stat('iAttack', now)
    self.cooldowns[10] = now + self.skill_cooldown(10000, 10)
    packets = [self._cooldown(10)]
    packets.extend(self.cleanse(now) + self._resource(50, now) + self._buff(355403, now))
    packets.append(scene(skills=(self._skill_event(355401, start, start),)))
    for target in enemies(self, area=True):
        origin = target.position_at(now)
        if math.dist(start, origin) > 196:
            continue
        packets.extend(self.damage(power, now, target=target)[0])
        if self.arena.pk and self.arena.pk['finished']:
            return packets
        packets.extend(self._buff(355406, now, target.id))
        if target.alive and not target.cc_immune(now):
            origin, stopped = prepare_displacement(target, now)
            packets.extend(stopped)
            push = aimed(start, origin if origin != start else (start[0] + 1, start[1]), math.dist(start, origin) + 240, fixed=True)
            duration = target._set_motion(origin, push, 720, now, kind=1)
            target.forced_until = now + duration
            packets.append(scene(moves=(target._move_event(target.motion[1], 720, 1),)))
    return packets


# Short tank number -> replaced methods, merged over borrowed_e_rules' own tables.
ULT_RULES={74: dict(damage=diaochan_damage)}
R_RULES={74: dict(damage=diaochan_damage), 75: dict(R_COST=0), 81: dict(cast=swordgod_r_cast)}
# Short tank numbers: refuse the copy, or lift an entry of borrowed_e_rules.NO_R.
BLOCK_ULT=()
BLOCK_R=()
ALLOW_R=()
