"""Shop catalog integrity & client currency label checks."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from bangbang.gameplay.modifiers import skin_catalog_overrides  # noqa: E402
from bangbang.persistence import roster_policy  # noqa: E402
from bangbang.services import normal_shop_service as normal_shop  # noqa: E402

SHOP_PATH = ROOT / "server" / "bangbang" / "gameplay" / "data" / "normal_shop_catalog.json"
ACCOUNT_UI_PATH = ROOT / "client" / "dist" / "bundles" / "account_ui-xcd064ee38df.js"
DB_PATH = ROOT / "data" / "bangbang.sqlite3"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

REMOVED_RETIRED_IDS = {10000001, 10000032, 10000033, 2904013, 2907001}

# The prices the owner set: two coins together, or locked coins alone (S and A: one coin or the other).
PRICES = {
    "SSS": [[(1, 5000), (3, 10000)], [(3, 100000)]],
    "SS": [[(1, 1250), (3, 2500)], [(3, 25000)]],
    "S": [[(1, 250)], [(3, 5000)]],
    "A": [[(1, 250)], [(3, 5000)]],
}
RULES = json.loads((SHOP_PATH.parent / "skin_rules.json").read_text(encoding="utf-8"))


class ShopCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        normal_shop.catalog.cache_clear()
        cls.raw_catalog = json.loads(SHOP_PATH.read_text(encoding="utf-8"))
        cls.loaded_catalog = normal_shop.catalog()
        cls.public_catalog = normal_shop.public_catalog()

    def test_revision_matches_digest_and_service_loads(self):
        expected = normal_shop.digest(
            {k: v for k, v in self.raw_catalog.items() if k != "revision"}
        )
        self.assertEqual(self.raw_catalog["revision"], expected)
        self.assertEqual(self.loaded_catalog["revision"], expected)
        self.assertEqual(len(self.loaded_catalog["offers"]), 367)
        self.assertEqual(len(self.public_catalog["offers"]), 367)

    def test_no_retired_offers_or_retired_box_rewards(self):
        for offer in self.raw_catalog["offers"]:
            self.assertNotIn(offer["itemId"], REMOVED_RETIRED_IDS)
            if offer["grantKind"] == "tank":
                self.assertFalse(roster_policy.is_retired_tank(offer["itemId"]))

        if DB_PATH.is_file():
            db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
            db.row_factory = sqlite3.Row
            try:
                raw_items = {
                    int(row["nItemId"]): dict(row)
                    for row in db.execute(
                        'SELECT * FROM "client_ItemTemplate_table" ORDER BY _ordinal'
                    )
                }
                items = skin_catalog_overrides.effective_items(db, raw_items)
            finally:
                db.close()
            for offer in self.raw_catalog["offers"]:
                if offer["grantKind"] == "skin":
                    item = items.get(offer["itemId"], {})
                    tank_id = int(item.get("iReuseA") or 0)
                    self.assertFalse(
                        roster_policy.is_retired_tank(tank_id),
                        f"Retired tank skin left in shop: {offer['itemId']} -> {tank_id}",
                    )
            for box_id, box in self.raw_catalog["boxes"].items():
                for field in ("main_rewards", "material_rewards", "fixed_rewards"):
                    for reward in box.get(field, ()):
                        if reward["kind"] == "tank":
                            self.assertFalse(
                                roster_policy.is_retired_tank(reward["id"]),
                                f"Retired tank in box {box_id}: {reward}",
                            )
                        elif reward["kind"] == "item":
                            item = items.get(reward["id"], {})
                            if str(item.get("nType")) == "29":
                                self.assertFalse(
                                    roster_policy.is_retired_tank(int(item.get("iReuseA") or 0)),
                                    f"Retired skin in box {box_id}: {reward}",
                                )

    def test_no_cjk_in_offer_names_descriptions_boxes_or_rewards(self):
        for offer in self.raw_catalog["offers"]:
            self.assertIsNone(
                CJK_RE.search(offer.get("name", "")),
                f"CJK in offer name {offer['goodsId']}: {offer.get('name')!r}",
            )
            self.assertIsNone(
                CJK_RE.search(offer.get("description", "")),
                f"CJK in offer desc {offer['goodsId']}: {offer.get('description')!r}",
            )
        self.assertIsNone(CJK_RE.search(json.dumps(self.raw_catalog["boxes"], ensure_ascii=False)))
        self.assertIsNone(CJK_RE.search(json.dumps(self.raw_catalog["rewards"], ensure_ascii=False)))

    def test_every_skin_has_the_price_of_its_rank(self):
        skins = [o for o in self.raw_catalog["offers"] if o["grantKind"] == "skin"]
        self.assertEqual(len({o["itemId"] for o in skins}), len(skins))
        self.assertFalse({str(o["itemId"]) for o in skins} & set(RULES["same_skin"]))
        self.assertTrue(set(RULES["for_sale"]) <= {o["itemId"] for o in skins})
        for offer in skins:
            paid = [
                [(way["coinType"], way["price"])]
                + ([(way["extra"]["coinType"], way["extra"]["price"])] if way.get("extra") else [])
                for way in offer["payments"]
            ]
            self.assertIn(paid, PRICES.values(), offer["name"])
            if offer["itemId"] in RULES["for_sale"]:
                self.assertIn(paid, [PRICES["SSS"], PRICES["SS"]], offer["name"])
            else:
                self.assertEqual(paid, PRICES["S"], offer["name"])

    def test_account_ui_currency_labels_unified(self):
        text = ACCOUNT_UI_PATH.read_text(encoding="utf-8")
        self.assertNotIn('"Xu Bạc"', text)
        self.assertNotIn('"Phiếu quà"', text)
        self.assertEqual(text.count('"golden","Bạc","diamond"'), 1)
        self.assertEqual(
            text.count('["Xu","Bạc","Xu khóa","Huy chương","Pha lê","Điểm quà"]'),
            2,
        )


if __name__ == "__main__":
    unittest.main()
