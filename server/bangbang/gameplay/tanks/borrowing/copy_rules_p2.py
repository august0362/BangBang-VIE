"""Kakashi's copied ultimate / R rules, part 2. Only for the tanks in TANKS."""
from bangbang.engine.battle_runtime import TankActions
from bangbang.engine.combat_math import D
from bangbang.gameplay.tanks.borrowing import borrowed_e


def giong_slot(self, slot):
    # The native button ID never changes, even during the three boosted shots.
    wire = borrowed_e.BorrowedE.native_slot(self, slot)
    if (slot == 0 and self.enhanced_count and self.has_buff(317402, self.clock())
            and self._host.borrow_buff_owners.get(317402) == self._session['serial']):
        return (330100, *wire[1:])
    return wire


def giong_shoot(self, template, start, dest, now, raw, **kwargs):
    if template not in (317100, 317102):
        return TankActions.shoot(self, template, start, dest, now, raw, **kwargs)
    # Native cast counts the three shots and expires both buffs. Neither the
    # third-shot explosion nor the passive +50% speed/power belongs to R.
    return self._host.shoot(330100, start, dest, now, self.combat_stat('iEgAtk', now),
                            school='energy', basic=True, range_multiplier=kwargs['range_multiplier'])


def naruto_skill(self, target, raw, now, *, generation=None, **kwargs):
    # Only the E clone hits suppress Kakashi's own skill reward.
    return self.damage(raw, now, target=target,
                       source_generation=self.generation if generation is None else generation, **kwargs)[0]


class GatlingEnergy:
    """Spend the channel's own energy without sending it as Kakashi's MP."""
    @staticmethod
    def init_actor(actor):
        actor._donor.ENERGY.init_actor(actor)

    @staticmethod
    def modify(actor, delta):
        actor._donor.ENERGY.modify(actor, delta)
        return []


def assassin_hit(self, raw, target, now, generation, *, basic=False, school='physical',
                  multiplier=None, critical_handled=False):
    # No isolation multiplier, kill haste or native E/R refund. The common
    # ultimate kill-reset rule still applies to Kakashi's button.
    return self.damage(raw, now, target=target, basic=basic, school=school,
                       source_generation=generation, critical_handled=critical_handled)[0]


def assassin_roll_visibility(self, now):
    self.info['untargetable'] = self.has_buff(322303, now) and 32 not in self.buff_types(now)


def stone_shoot(self, template, *args, **kwargs):
    # The 25% lifesteal and 50% projectile speed are Son Tinh's R passive.
    if template == 326331:
        kwargs.update(lifesteal=0, speed_multiplier=1)
    return TankActions.shoot(self, template, *args, **kwargs)


def pumpkin_stats(self, now):
    # Portal ghosts deal their own damage, outside BorrowedE.damage.
    stats = self._donor._summon_stats(self, now)
    stats['iEgAtk'] = str(D(stats['iEgAtk']) * borrowed_e.ULT_POWER)
    return stats


TANKS=(39,40,41,42,43,44,45,46,47,48,49,50,51,52,53)
# Short tank number -> replaced methods, merged over borrowed_e_rules' own tables.
ULT_RULES = {
    44: dict(_deal=naruto_skill),
    46: dict(ENERGY=GatlingEnergy),
    48: dict(_deal=assassin_hit, _visibility=assassin_roll_visibility),
    51: dict(shoot=stone_shoot),
    52: dict(_summon_stats=pumpkin_stats),
}
R_RULES = {
    43: dict(native_slot=giong_slot, shoot=giong_shoot),
    44: dict(R_COST=0, _deal=naruto_skill),
    48: dict(_deal=assassin_hit),
}
# Short tank numbers: refuse the copy, or lift an entry of borrowed_e_rules.NO_R.
BLOCK_ULT=()
BLOCK_R=()
ALLOW_R=()
