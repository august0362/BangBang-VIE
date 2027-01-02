"""Mission texts are Vietnamese, every one has English, and the client has the current dictionary."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'server'), str(ROOT / 'tools')]

import english
from bangbang.persistence import storage
from bangbang.services import quest_service, quest_templates

CHINESE = re.compile('[\u4e00-\u9fff]')


class EnglishTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.problems = english.build()
        cls.tmp = Path(tempfile.mkdtemp(prefix='bb-english-test-'))
        shutil.copy2(ROOT / 'data' / 'bangbang.sqlite3', cls.tmp / 'bangbang.sqlite3')
        cls.env = patch.dict(os.environ, {'BB_DATABASE': str(cls.tmp / 'bangbang.sqlite3')})
        cls.env.start()
        storage._resolved_database.cache_clear()
        with storage.connection() as db:
            cls.catalog = quest_templates.load_catalog(db, force_reload=True)

    @classmethod
    def tearDownClass(cls):
        storage.close_cached_connections()
        cls.env.stop()
        storage._resolved_database.cache_clear()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def snapshot(self, category):
        with storage.connection(write=True) as db:
            return quest_service.get_snapshot(db, 777002, state={}, category=category, sync=False)

    def reply(self, category):
        packet = quest_service._compact_list_reply('x' * 36, self.snapshot(category))[1]
        self.assertLessEqual(len(packet) - 2, quest_service.MAX_REPLY_BYTES)
        return json.loads(packet[2:])

    def test_numbers_keep_their_place(self):
        # 1.5 seconds and 15% are different numbers; "+5 HP" and "5 seconds" are the same number twice
        for vi, en, other, shown in (
                ('Mỗi 1.5s chịu ST bằng 15% HP', 'Takes 15% of HP as damage every 1.5 seconds.',
                 'Mỗi 2.5s chịu ST bằng 20% HP', 'Takes 20% of HP as damage every 2.5 seconds.'),
                ('Mỗi 5s HP+5', 'HP +5 every 5 seconds.', 'Mỗi 5s HP+8', 'HP +8 every 5 seconds.')):
            key, out = english.template(vi, en)
            numbers = english.NUMBER.findall(other)
            self.assertEqual(key, english.NUMBER.sub('¤', other))
            self.assertEqual(re.sub(r'¤(\d+)¤', lambda m: numbers[int(m[1])], out), shown)

    def test_dictionary_has_no_problem_and_is_up_to_date(self):
        self.assertEqual(self.problems, [])
        self.assertEqual(json.loads(english.TARGET.read_text(encoding='utf-8')), json.loads(json.dumps(self.data)),
                         'run tools/english.py')

    def test_missions_achievements_and_titles_are_vietnamese_with_english(self):
        shown = self.snapshot('all')
        rows = shown['quests'] + shown['achievements']
        self.assertGreater(len(rows), 400)
        texts = {text for row in rows for text in (row['name'], row['desc'])}
        texts |= {a.honor_name for a in self.catalog.achievements.values() if a.honor_name}
        for text in sorted(texts):
            with self.subTest(text=text):
                self.assertTrue(text.strip())
                self.assertIsNone(CHINESE.search(text))
                vi = english.plain(text)
                self.assertTrue(vi in self.data['texts'] or english.NUMBER.sub('¤', vi) in self.data['texts'], 'no English')

    def test_the_goal_names_the_amount_the_server_counts(self):
        shown = self.snapshot('all')
        for row in shown['quests'] + shown['achievements']:
            if row['t'] < 2 or row['desc'].startswith('Đạt hạng '):  # a rank is counted in points
                continue
            with self.subTest(id=row['id'], text=row['desc']):
                self.assertIn(str(row['t']), {english.digits(n) for n in english.NUMBER.findall(row['desc'])})

    def test_every_tab_arrives_whole(self):
        for category in ('main', 'daily', 'event', 'achievements'):
            with self.subTest(category=category):
                full, sent = self.snapshot(category), self.reply(category)
                self.assertFalse(sent['truncated'])
                for quest in sent['quests']:
                    for reward in (*quest['rw'], *quest.get('ch', ())):
                        reward.setdefault('name', sent.get('names', {}).get(f"{reward['kind']}:{reward['id']}"))
                self.assertEqual(sent['quests'], json.loads(json.dumps(full['quests'])))
                self.assertEqual(sent['achievements'], json.loads(json.dumps(full['achievements'])))


if __name__ == '__main__':
    unittest.main()
