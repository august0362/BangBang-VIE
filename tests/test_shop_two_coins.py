"""Skins sold by rank: two currencies together, or Xu khóa alone."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "server/bangbang/gameplay/data/normal_shop_catalog.json"
sys.path.insert(0, str(ROOT / "server"))

from bangbang.persistence import storage  # noqa: E402
from bangbang.services import inventory_service, normal_shop_service as shop, resource_sources  # noqa: E402
from bangbang.services.admin_perks import admin_username  # noqa: E402

# Skin offers of the real catalog, priced by rank for these tests only.
PANDA, RAICHU, NINJA, OLD = 2900303, 2904701, 2904401, 2903901
RANKS = {PANDA: "SSS", RAICHU: "SS", NINJA: "S"}


class PricedCatalog(unittest.TestCase):
    """The shop with the offers in RANKS sold at the price of their rank."""

    def price(self, change=lambda payments: None):
        value = json.loads(CATALOG.read_text(encoding="utf-8"))
        for offer in value["offers"]:
            if offer["itemId"] in RANKS:
                offer["payments"] = shop.skin_payments(RANKS[offer["itemId"]])
            if offer["itemId"] == PANDA:
                change(offer["payments"])
            if offer["itemId"] == OLD:
                offer["payments"] = [dict(key="primary", coinType=1, price=1800, quantity=1)]
        value["revision"] = shop.digest({k: v for k, v in value.items() if k != "revision"})
        path = patch.object(shop, "CATALOG_PATH")
        path.start().read_text.return_value = json.dumps(value)
        self.addCleanup(shop.catalog.cache_clear)
        self.addCleanup(path.stop)
        shop.catalog.cache_clear()
        return shop.catalog()


class CatalogTest(PricedCatalog):
    def test_price_by_rank(self):
        self.assertEqual(shop.skin_payments("SSS"), [
            dict(key="primary", coinType=1, price=5000, quantity=1, extra=dict(coinType=3, price=10000)),
            dict(key="alternate", coinType=3, price=100000, quantity=1)])
        self.assertEqual(shop.skin_payments("SS"), [
            dict(key="primary", coinType=1, price=1250, quantity=1, extra=dict(coinType=3, price=2500)),
            dict(key="alternate", coinType=3, price=25000, quantity=1)])
        for rank in "SA":
            self.assertEqual(shop.skin_payments(rank), [
                dict(key="primary", coinType=1, price=250, quantity=1),
                dict(key="alternate", coinType=3, price=5000, quantity=1)])

    def test_a_wrong_second_currency_is_refused(self):
        self.price()
        for extra in (None, {}, dict(coinType=1, price=10), dict(coinType=4, price=10), dict(coinType=3, price=0),
                      dict(coinType=3, price=True), dict(coinType=3, price=10, quantity=2)):
            with self.assertRaises(shop.RewardError, msg=extra) as caught:
                self.price(lambda payments: payments[0].update(extra=extra))
            self.assertEqual(caught.exception.code, "catalog_invalid")

    def test_the_source_hint_names_both_prices(self):
        for rank, text in (("SSS", "5,000 Xu + 10,000 Xu Khóa hoặc 100,000 Xu Khóa"), ("A", "250 Xu hoặc 5,000 Xu Khóa")):
            self.assertEqual(" hoặc ".join(map(resource_sources._price_text, shop.skin_payments(rank))), text)


class PurchaseTest(PricedCatalog):
    def setUp(self):
        self.price()
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        with storage.connection() as live:
            live.backup(self.db)
        # The admin's wallet never goes down, so buy with an ordinary character.
        player = self.db.execute("select min(profile_id) from characters where username is not ?",
                                 (admin_username(self.db),)).fetchone()[0]
        if player is None:
            self.skipTest("no ordinary character in this database")
        self.enterContext(storage.for_profile(player))
        self.state = dict(char_id=player, tank_id=10000003)
        containers = inventory_service.load(self.db)
        containers["6"] = []
        inventory_service.save(containers, self.db)
        self.db.commit()
        self.ctx = shop.session()

    def money(self, cash, locked, silver=77):
        wallet = shop.cosmetic_shop.snapshot(self.db)
        wallet["currency"][:3] = [cash, silver, locked]
        shop.cosmetic_shop._set(self.db, shop.cosmetic_shop.PROFILE, wallet)
        self.db.commit()

    def state_now(self):
        now = shop._snapshot(self.db)
        return now["wallet"]["currency"][:3], [i["template_id"] for i in now["containers"]["6"]]

    def send(self, action, payment="primary", skin=PANDA, operation="op-1", quantity=1, **more):
        request = dict(request_id="r", operation_id=operation, action=action, **more)
        if action != "status":
            request["intent"] = dict(kind="buy", goods_id=900000000 + skin, payment=payment, quantity=quantity)
        packets, _ = shop.apply(self.state, shop.packet(request)[1], self.db, self.ctx)
        return json.loads(next(b for m, b in packets if m == shop.REPLY)[2:])

    def buy(self, *args, **kwargs):
        preview = self.send("preview", *args, **kwargs)
        self.assertTrue(preview["ok"], preview)
        return preview, self.send("apply", *args, proof=preview["proof"], **kwargs)

    def test_both_currencies_are_taken_together(self):
        self.money(5000, 10000)
        preview, reply = self.buy()
        quote = preview["quote"]
        self.assertEqual((quote["coin_type"], quote["unit_price"], quote["total_price"]), (1, 5000, 5000))
        self.assertEqual(quote["extra"], dict(coin_type=3, unit_price=10000, total_price=10000))
        self.assertEqual(reply["status"], "committed")
        self.assertEqual(reply["receipt"]["quote"], quote)
        self.assertEqual(self.state_now(), ([0, 77, 0], [PANDA]))

    def test_locked_coins_alone(self):
        self.money(4, 100005)
        preview, reply = self.buy("alternate")
        self.assertNotIn("extra", preview["quote"])
        self.assertEqual(reply["status"], "committed")
        self.assertEqual(self.state_now(), ([4, 77, 5], [PANDA]))

    def test_a_short_currency_is_named_and_nothing_is_taken(self):
        for cash, locked, payment, name in (
                (4999, 99999, "primary", "Không đủ Xu vàng; chưa mua."),
                (9000, 9999, "primary", "Không đủ Xu khóa; chưa mua."),
                (0, 0, "primary", "Không đủ Xu vàng và Xu khóa; chưa mua."),
                (9000, 99999, "alternate", "Không đủ Xu khóa; chưa mua.")):
            self.money(cash, locked)
            reply = self.send("preview", payment)
            self.assertEqual((reply["ok"], reply["error"]["code"], reply["error"]["message"]), (False, "insufficient_funds", name))
            self.assertEqual(self.state_now(), ([cash, 77, locked], []))

    def test_money_spent_between_preview_and_confirm(self):
        self.money(5000, 10000)
        preview = self.send("preview")
        self.money(5000, 9999)
        self.assertFalse(self.send("apply", proof=preview["proof"])["ok"])
        self.assertEqual(self.state_now(), ([5000, 77, 9999], []))

    def test_an_owned_skin_costs_nothing(self):
        self.money(50000, 500000)
        self.buy()
        before = self.state_now()
        for payment in ("primary", "alternate"):
            reply = self.send("preview", payment, operation="op-2")
            self.assertEqual(reply["error"]["code"], "already_owned")
        self.assertEqual(self.state_now(), before)

    def test_the_same_operation_pays_once(self):
        self.money(50000, 500000)
        preview, _ = self.buy()
        before = self.state_now()
        again = self.send("apply", proof=preview["proof"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.send("status")["receipt"], again["receipt"])
        other = self.send("apply", "alternate", proof=preview["proof"])
        self.assertEqual(other["error"]["code"], "operation_conflict")
        self.assertEqual(self.state_now(), before)

    def test_a_forged_payment_is_refused(self):
        self.money(50000, 500000)
        preview = self.send("preview")
        self.assertEqual(self.send("apply", "alternate", proof=preview["proof"])["error"]["code"], "preview_stale")
        self.assertEqual(self.send("apply", skin=NINJA, proof=preview["proof"])["error"]["code"], "preview_stale")
        self.assertFalse(self.send("preview", "extra")["ok"])
        self.assertEqual(self.send("preview", quantity=2)["error"]["code"], "payment_invalid")
        intent = dict(kind="buy", goods_id=900000000 + PANDA, payment="primary", quantity=1, extra=dict(coinType=3, price=1))
        with self.assertRaises(shop.RewardError):
            shop.canonical(intent)
        self.assertEqual(self.state_now(), ([50000, 77, 500000], []))

    def test_an_older_offer_keeps_its_quote(self):
        self.money(1800, 0)
        preview, reply = self.buy(skin=OLD)
        self.assertEqual(set(preview["quote"]), {"kind", "profile_id", "policy", "goods_id", "item_id", "name", "quantity",
                                                 "payment", "coin_type", "unit_price", "total_price", "rewards"})
        self.assertEqual(reply["status"], "committed")
        self.assertEqual(self.state_now()[0], [0, 77, 0])

    def test_while_choosing_a_tank_only_its_own_skin(self):
        self.money(50000, 500000)
        self.state.update(tank_selection={"remaining": 5}, room={"room_id": 42})
        self.assertEqual(self.send("preview", skin=NINJA)["error"]["code"], "shop_phase")
        _, reply = self.buy("alternate")
        self.assertEqual(reply["status"], "committed")
        self.assertEqual(self.state_now(), ([50000, 77, 400000], [PANDA]))

    def test_ss_and_s_prices(self):
        for skin, payment, left in ((RAICHU, "primary", [8750, 77, 97500]), (RAICHU, "alternate", [10000, 77, 75000]),
                                    (NINJA, "primary", [9750, 77, 100000]), (NINJA, "alternate", [10000, 77, 95000])):
            inventory = inventory_service.load(self.db)
            inventory["6"] = []
            inventory_service.save(inventory, self.db)
            self.money(10000, 100000)
            _, reply = self.buy(payment, skin=skin, operation=f"{skin}-{payment}")
            self.assertEqual(reply["status"], "committed", reply)
            self.assertEqual(self.state_now(), (left, [skin]))


if __name__ == "__main__":
    unittest.main()
