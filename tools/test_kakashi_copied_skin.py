"""The E Kakashi copied is shown in the opponent's skin; combat keeps base IDs.

Run from the project root:  python -m unittest tools.test_kakashi_copied_skin -v
"""
import struct
import unittest

from tools.test_kakashi_borrowed_e import BorrowedBase
from bangbang.gameplay.modifiers import skin_effects
from bangbang.network.combat_codecs import scene
from bangbang.persistence import storage
from bangbang.persistence.battle_persistence import dump_arena, restore_arena, resume_packets

ICHIGO, E = 10000064, 339201
SKIN, OTHER = 10608, 10646


class CopiedSkin(BorrowedBase):
    donor = ICHIGO

    @classmethod
    def setUpClass(cls):
        with storage.connection() as db:
            skin_effects.preload(db)

    def wear(self, donor, own=0):
        self.target.info['tank_ext'] = self.arena.state['bots'][0]['tank_ext'] = donor
        self.player.info['tank_ext'] = self.arena.state['tank_ext'] = own

    def shown(self, packets):
        return skin_effects.translate_packets(packets, self.arena.state, self.arena, self.player)

    def button(self):
        return struct.unpack_from('<I', self.shown([self.player._cooldown(1)])[0][1])[0]

    def skill(self, skill, caster=1):
        actor = self.arena.actors[caster]
        body = self.shown([scene(skills=(actor._skill_event(skill, (0, 0), (0, 0), 0),))])[0][1]
        return struct.unpack_from('<I', body, 14)[0]  # Three vector counts, then caster and target.

    def recopy(self):
        self.player.borrowed = None
        self.tick(400)
        self.copy()

    def test_button_and_cast_use_the_opponents_skin(self):
        self.wear(SKIN)
        self.copy()
        self.assertEqual(self.slot(), E)
        self.assertEqual(self.button(), 439201)
        self.assertEqual(self.skill(E), 439201)

    def test_kakashis_own_skin_is_translated_once(self):
        self.wear(SKIN, own=10644)
        self.assertEqual(self.button(), 470201)
        self.copy()
        self.assertEqual(self.button(), 439201)
        self.assertEqual(self.skill(330201), 470201)
        self.assertEqual(self.skill(330141), 470141)

    def test_the_latest_copy_decides_the_skin(self):
        self.wear(SKIN)
        self.copy()
        self.wear(OTHER)
        self.recopy()
        self.assertEqual(self.button(), 472201)
        self.wear(463)
        self.recopy()
        self.assertEqual(self.button(), E)

    def test_without_a_copy_nothing_is_lent(self):
        self.wear(SKIN)
        self.assertEqual(self.skill(E), E)
        self.assertEqual(self.skill(E, caster=2), 439201)

    def test_skin_and_copy_survive_a_restart(self):
        self.wear(SKIN, own=10644)
        self.copy()
        del self.player.damage  # The spy of the base class cannot be saved.
        text = dump_arena(self.arena)
        self.arena = restore_arena(self.arena.state, text, self.clock)
        self.player, self.target = self.arena.player, self.arena.bot
        self.assertEqual(self.button(), 439201)
        copies = [body for mid, body in resume_packets(self.arena) if mid == 1564
                  and struct.pack('<I', 330201) in body]
        self.assertEqual(len(copies), 1)
        self.assertIn(struct.pack('<I', self.target.id), copies[0])


if __name__ == '__main__':
    unittest.main()
