"""One item per skin: the two tables agree, bags are cleaned without losing a skin, and the shop follows."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

from bangbang.gameplay.modifiers import skin_rules  # noqa: E402

RULES = json.loads((ROOT / 'server/bangbang/gameplay/data/skin_rules.json').read_text(encoding='utf-8'))


def item(template_id, count=1, life_time=0, uuid='a'):
    return {'template_id': template_id, 'count': count, 'life_time': life_time, 'uuid': uuid}


class SkinRulesTest(unittest.TestCase):
    def test_client_table_is_the_server_table(self):
        text = (ROOT / 'client/dist/bundles/skin_rules.js').read_text(encoding='utf-8')
        table = json.JSONDecoder().raw_decode(text, text.index('{', text.index('SKIN_RULES')))[0]
        self.assertEqual(table, {key: RULES[key] for key in ('same_skin', 'ranks', 'names')})

    def test_kept_items_are_final(self):
        self.assertFalse(set(skin_rules.SAME_SKIN) & set(skin_rules.SAME_SKIN.values()))

    def test_bag_keeps_one_item_of_each_skin(self):
        old, keep = next(iter(skin_rules.SAME_SKIN.items()))
        both = {'6': [item(old), item(keep, uuid='b'), item(1, uuid='c')]}
        self.assertEqual([row['template_id'] for row in skin_rules.one_item_per_skin(both)['6']], [keep, 1])
        only = {'6': [item(old)]}
        self.assertEqual(skin_rules.one_item_per_skin(only)['6'], [item(keep)])
        # A skin for some days does not replace the permanent one.
        timed = {'6': [item(old), item(keep, life_time=99, uuid='b')]}
        self.assertIn((keep, 0), [(row['template_id'], row['life_time']) for row in skin_rules.one_item_per_skin(timed)['6']])

    def test_ranks_and_names(self):
        rows = skin_rules.item_rows([{'nItemId': '2901906', 'szName': 'x'}, {'nItemId': '2903001', 'iQuality': '5'}, {'nItemId': '1'}])
        self.assertEqual(rows[0]['szName'], 'Hỏa Tinh (Gundam)')
        self.assertEqual(rows[1]['iQuality'], '3')
        self.assertEqual(rows[2], {'nItemId': '1'})

    def test_shop_is_up_to_date(self):
        if not (ROOT / 'data/bangbang.sqlite3').is_file():
            self.skipTest('needs the local database')
        run = subprocess.run([sys.executable, '-B', '-X', 'utf8', 'tools/shop_skins.py', '--check'],
                             cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == '__main__':
    unittest.main()
