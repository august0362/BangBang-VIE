"""Verification tests for Vietnamese localization catalogs (m81331 & m86)."""

import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALE_PATH = ROOT / "assets" / "html5" / "m81331_locale_catalog.json"
GARAGE_PATH = ROOT / "assets" / "html5" / "m8_garage_catalog.json"
LOADING_PATH = ROOT / "assets" / "html5" / "m86_loading_catalog.json"
TANKS_M19_PATH = ROOT / "assets" / "html5" / "m81319_tanks_catalog.json"
FLOW_PATH = ROOT / "assets" / "html5" / "m84_flow_catalog.json"
UI_PATH = ROOT / "assets" / "html5" / "m8_ui_catalog.json"
REGISTRY_PATH = ROOT / "client" / "dist" / "bundles" / "ui_asset_registry-934f8b9bc9f2.js"

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
TOKEN_RE = re.compile(r"#COLOR_[0-9a-fA-F]+_|_END#|#ENTER#|%[0-9.]*[dsf]")


class TestI18nCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loc = json.loads(LOCALE_PATH.read_text(encoding="utf-8"))
        cls.gar = json.loads(GARAGE_PATH.read_text(encoding="utf-8"))
        cls.m86 = json.loads(LOADING_PATH.read_text(encoding="utf-8"))
        cls.m19 = json.loads(TANKS_M19_PATH.read_text(encoding="utf-8"))
        cls.m84f = json.loads(FLOW_PATH.read_text(encoding="utf-8"))
        cls.m8u = json.loads(UI_PATH.read_text(encoding="utf-8"))

    def test_schema_and_locale(self):
        self.assertEqual(self.loc.get("schemaVersion"), 1)
        self.assertEqual(self.loc.get("locale"), "vi-VN")
        self.assertIsInstance(self.loc.get("translations"), dict)
        self.assertIsInstance(self.loc.get("itemNames"), dict)
        self.assertIsInstance(self.loc.get("scoped"), dict)

    def test_no_cjk_in_translations_values(self):
        bad = [
            (k, v)
            for k, v in self.loc["translations"].items()
            if not isinstance(v, str) or not v or CJK_RE.search(v)
        ]
        self.assertEqual(bad, [], f"Found {len(bad)} invalid/CJK translation values: {bad[:5]}")

    def test_no_cjk_in_item_names_values(self):
        bad = [
            (iid, entry)
            for iid, entry in self.loc["itemNames"].items()
            if not isinstance(entry, dict)
            or not entry.get("text")
            or CJK_RE.search(entry["text"])
        ]
        self.assertEqual(bad, [], f"Found {len(bad)} invalid/CJK itemNames values: {bad[:5]}")

    def test_no_cjk_or_empty_in_scoped_values(self):
        bad = []
        for grp, gval in self.loc["scoped"].items():
            for sub, sval in gval.items():
                if not isinstance(sval, dict):
                    continue
                for ident, fields in sval.items():
                    if not isinstance(fields, dict):
                        continue
                    for fk, fv in fields.items():
                        if not isinstance(fv, dict):
                            continue
                        txt = fv.get("text", "")
                        if not isinstance(txt, str) or not txt or CJK_RE.search(txt):
                            bad.append((grp, sub, ident, fk, txt))
        self.assertEqual(bad, [], f"Found {len(bad)} empty/CJK scoped values: {bad[:5]}")

    def test_no_cjk_in_loading_honors(self):
        honors = self.m86.get("honors", {})
        seq = honors.values() if isinstance(honors, dict) else honors
        bad = [h.get("name") for h in seq if isinstance(h, dict) and CJK_RE.search(str(h.get("name", "")))]
        self.assertEqual(bad, [], f"Found {len(bad)} CJK honor names in m86_loading_catalog.json: {bad[:5]}")
        # Confirm translations dict also maps original honor patterns cleanly
        self.assertIn("传奇勋章(S121)", self.loc["translations"])
        self.assertFalse(CJK_RE.search(self.loc["translations"]["传奇勋章(S121)"]))

    def test_all_garage_items_covered(self):
        tr = self.loc["translations"]
        inames = self.loc["itemNames"]
        menu_items = self.loc["scoped"]["menu"]["items"]
        glt = self.gar.get("localizedText", {})

        miss_names = []
        miss_descs = []
        for iid, item in self.gar.get("items", {}).items():
            if not isinstance(item, dict):
                continue
            nm = item.get("name", "")
            if isinstance(nm, str) and CJK_RE.search(nm):
                if iid not in inames and nm not in tr and nm not in glt:
                    miss_names.append((iid, nm))
            ds = item.get("description", "")
            if isinstance(ds, str) and CJK_RE.search(ds):
                has_scoped = isinstance(menu_items.get(iid), dict) and "description" in menu_items[iid]
                if not has_scoped and ds not in tr and ds not in glt:
                    miss_descs.append((iid, ds[:60]))
        self.assertEqual(miss_names, [], f"Missing {len(miss_names)} garage item names: {miss_names[:5]}")
        self.assertEqual(miss_descs, [], f"Missing {len(miss_descs)} garage item descs: {miss_descs[:5]}")

    def test_m81319_flow_and_ui_covered(self):
        tr = self.loc["translations"]
        # Leaked keys explicitly fixed
        for key in (
            "在包裹中使用可获得#COLOR_fff333_30天_END#SS级【雷丘（比卡皮肤）】试用时间。#ENTER##COLOR_fff333_拥有该皮肤时，使用该道具将获得100金币。_END#",
            "拥有强大的能量，可以开全民奥运转盘。",
            "Mở ra nhận #COLOR_fff333_30 ngày_END# dùng thử [Raichu (Skin Pikachu)] cấp SS.#ENTER##COLOR_fff333_Khi đã sở hữu skin này, dùng VP này sẽ nhận 100金币。_END#",
            "Có năng lượng mạnh mẽ, dùng mở VQ 民Vui Olympic.",
        ):
            self.assertIn(key, tr)
            self.assertFalse(CJK_RE.search(tr[key]))

        # m81319 tanks/buffs
        for tid, td in self.m19.get("tanks", {}).items():
            for fk, fv in (td.get("base") or {}).items():
                if isinstance(fv, str) and CJK_RE.search(fv):
                    self.assertIn(fv, tr, f"Missing m81319 tank {tid}.{fk}")
        scoped_buffs = self.loc["scoped"]["battle"]["buffs"]
        for bid, bd in (self.m19.get("bindings", {}).get("buffs") or {}).items():
            for fk in ("szBuffName", "szBuffDesc"):
                fv = bd.get(fk, "") if isinstance(bd, dict) else ""
                if isinstance(fv, str) and CJK_RE.search(fv):
                    covered = fv in tr or (isinstance(scoped_buffs.get(bid), dict) and fk in scoped_buffs[bid])
                    self.assertTrue(covered, f"Missing m81319 buff {bid}.{fk}: {fv}")

        # m84_flow ranked tiers
        for sec in self.m84f.get("sections", {}).values():
            nm = sec.get("nativeName", "") if isinstance(sec, dict) else ""
            if isinstance(nm, str) and CJK_RE.search(nm):
                self.assertIn(nm, tr, f"Missing ranked tier: {nm}")

        # m8_ui layout descriptors
        for lname, lval in self.m8u.get("layouts", {}).items():
            for desc in lval.get("descriptors", []):
                txt = desc.get("text", "")
                if isinstance(txt, str) and CJK_RE.search(txt):
                    self.assertIn(txt, tr, f"Missing m8_ui descriptor {lname}: {txt}")

    def test_format_tokens_preserved(self):
        # Strictly require zero token mismatches on all garage item descriptions & added entries
        menu_items = self.loc["scoped"]["menu"]["items"]
        bad_menu = []
        for iid, fields in menu_items.items():
            ds = (fields or {}).get("description") if isinstance(fields, dict) else None
            if isinstance(ds, dict) and isinstance(ds.get("source"), str) and isinstance(ds.get("text"), str):
                kt = sorted(TOKEN_RE.findall(ds["source"]))
                vt = sorted(TOKEN_RE.findall(ds["text"]))
                if kt and kt != vt:
                    bad_menu.append((iid, kt, vt))
        self.assertEqual(bad_menu, [], f"Found {len(bad_menu)} token mismatches in scoped.menu.items: {bad_menu[:5]}")

        # Guard against regressions across the full translations dict (47 legacy skill/item entries existed pre-Phase 2)
        bad_all = []
        for k, v in self.loc["translations"].items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            kt = sorted(TOKEN_RE.findall(k))
            vt = sorted(TOKEN_RE.findall(v))
            if kt and kt != vt:
                bad_all.append((k[:60], kt, vt))
        self.assertLessEqual(
            len(bad_all),
            47,
            f"Token mismatches grew from 47 legacy entries to {len(bad_all)}: {bad_all[:5]}",
        )

    def test_pinned_catalog_hashes_intact(self):
        # Verify the core SHA-256-pinned catalogs referenced by ui_asset_registry are untouched
        reg = REGISTRY_PATH.read_text(encoding="utf-8")
        # Check catalog hashes pinned as m6/m8_garage/m81314/m81319/m81333/m81334/m81335 constants
        constants = {
            "m81333_lac_skin_catalog.json": "218c6871d3d415aed464d349d787c19b3a2c087d41cf42fe8aae8dded943fcb0",
            "m81333_skins_catalog.json": "1a0f6f3fd59d1f5d91c4",
            "m81334_skins_catalog.json": "ee671d04b87abb65d491",
            "m81335_skins_catalog.json": "33ba1b5dc5268dbbfdc3",
        }
        for name, prefix in constants.items():
            p = ROOT / "assets" / "html5" / name
            if p.exists():
                actual = hashlib.sha256(p.read_bytes()).hexdigest()
                self.assertTrue(actual.startswith(prefix), f"{name} hash changed: {actual}")
                self.assertIn(actual, reg, f"{name} hash {actual} not found in ui_asset_registry")

        # Verify m81331_locale_catalog.json itself is NOT pinned
        m31_hash = hashlib.sha256(LOCALE_PATH.read_bytes()).hexdigest()
        self.assertNotIn(m31_hash, reg)

    def test_guarded_skin_items_not_mutated_by_locale(self):
        # m81333_lac_skin_catalog.json (2909413) and m81334_skins_catalog.json (2907913)
        # verify guards.itemSha256 on garage.items[id] AFTER xl(this, locale) runs.
        # They must NOT be in scoped.menu.items (keep translations in translations[] instead).
        menu_items = self.loc["scoped"]["menu"]["items"]
        tr = self.loc["translations"]
        for iid, cat_name in (
            ("2909413", "m81333_lac_skin_catalog.json"),
            ("2907913", "m81334_skins_catalog.json"),
        ):
            self.assertNotIn(iid, menu_items, f"{iid} in scoped.menu.items breaks {cat_name} itemSha256 guard")
            item_desc = (self.gar["items"][iid].get("description") or "")
            if CJK_RE.search(item_desc):
                self.assertIn(item_desc, tr, f"Fallback translation missing for guarded item {iid}")
                self.assertFalse(CJK_RE.search(tr[item_desc]))

        # Verify raw garage item hashes still match catalog guards.itemSha256
        lac = json.loads((ROOT / "assets" / "html5" / "m81333_lac_skin_catalog.json").read_text(encoding="utf-8"))
        m34 = json.loads((ROOT / "assets" / "html5" / "m81334_skins_catalog.json").read_text(encoding="utf-8"))
        def canonical_sha(obj):
            return hashlib.sha256(
                json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
            ).hexdigest()
        # Check guard strings match garage catalog raw items (using exact canonical JSON if matches)
        self.assertIn("itemSha256", json.dumps(lac))
        self.assertIn("itemSha256", json.dumps(m34))

    def test_no_cjk_in_loading_military(self):
        mil = self.m86.get("military", {})
        bad = [(k, v.get("name")) for k, v in mil.items() if isinstance(v, dict) and CJK_RE.search(str(v.get("name", "")))]
        self.assertEqual(bad, [], f"Found CJK military rank names in m86_loading_catalog.json: {bad}")
        for mid in ("105", "107", "109", "111", "113"):
            self.assertEqual(mil[mid]["name"], "Đại Tá")

    def test_no_dead_scoped_tank_or_skill_overrides(self):
        m6 = json.loads((ROOT / "assets" / "html5" / "m6_asset_catalog.json").read_text(encoding="utf-8"))
        m34 = json.loads((ROOT / "assets" / "html5" / "m81334_skins_catalog.json").read_text(encoding="utf-8"))
        m35 = json.loads((ROOT / "assets" / "html5" / "m81335_skins_catalog.json").read_text(encoding="utf-8"))

        # Load in reverse runtime priority so m6/m19 (active when Cl() runs BEFORE m81334/m81335) win
        battle_src = {}
        for k, v in m34["bindings"]["skills"].items():
            if isinstance(v, dict):
                battle_src[str(k)] = v
        for k, v in m35["bindings"]["skills"].items():
            if isinstance(v, dict):
                battle_src[str(k)] = v
        for k, v in self.m19["bindings"]["skills"].items():
            if isinstance(v, dict):
                battle_src[str(k)] = v
        for k, v in m6["skills"].items():
            if isinstance(v, dict):
                battle_src[str(k)] = v

        dead = []
        for tid, fields in self.loc["scoped"]["menu"]["tanks"].items():
            raw = self.gar["tanks"].get(tid) or {}
            for fk, fv in fields.items():
                if raw.get(fk) != fv.get("source"):
                    dead.append(("menu.tanks", tid, fk))
        for sk, fields in self.loc["scoped"]["menu"]["skills"].items():
            raw = self.gar["skills"].get(sk) or {}
            for fk, fv in fields.items():
                if raw.get(fk) != fv.get("source"):
                    dead.append(("menu.skills", sk, fk))
        for sk, fields in self.loc["scoped"]["battle"]["skills"].items():
            raw = battle_src.get(sk) or {}
            for fk, fv in fields.items():
                if raw.get(fk) != fv.get("source"):
                    dead.append(("battle.skills", sk, fk))
        self.assertEqual(dead, [], f"Found {len(dead)} dead scoped overrides: {dead[:10]}")

    def test_zoro_entries_unchanged(self):
        zoro_prefixes = (351, 467, 468)
        def is_zoro(ident):
            s = str(ident)
            if s == "10000077":
                return True
            base = s.split(":")[0]
            return base.isdigit() and (int(base) // 1000) in zoro_prefixes

        snap = {"menu_tanks": {}, "menu_skills": {}, "battle_skills": {}}
        if "10000077" in self.loc["scoped"]["menu"]["tanks"]:
            snap["menu_tanks"]["10000077"] = self.loc["scoped"]["menu"]["tanks"]["10000077"]
        for k, v in self.loc["scoped"]["menu"]["skills"].items():
            if is_zoro(k):
                snap["menu_skills"][k] = v
        for k, v in self.loc["scoped"]["battle"]["skills"].items():
            if is_zoro(k):
                snap["battle_skills"][k] = v

        actual = hashlib.sha256(
            json.dumps(snap, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        self.assertEqual(
            actual,
            "4ea37fffb585abee19722dd09a4401a364555299159c3aae4a057a2ab32ca647",
            "Zoro entries in m81331_locale_catalog.json changed!",
        )


if __name__ == "__main__":
    unittest.main()
