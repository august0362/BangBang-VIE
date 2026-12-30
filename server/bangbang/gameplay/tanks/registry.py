"""Authoritative tank definition & registration source (M11).

Derives supported, active, retired, selectable, bot-compatible, summon, and
action-class views from registered metadata. Keeps all 91 legacy tanks (including
the 10 retired tanks for scripted PvE & historical parity) and supports validated
original/custom tanks via manifests and in-memory template overlays without
mutating ``data/bangbang.sqlite3``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Callable, Iterable, Mapping

from bangbang.persistence import roster_policy, template_repo

CUSTOM_TANKS_DIR = Path(__file__).resolve().parent / "custom"
CUSTOM_REGISTRY_FILE = CUSTOM_TANKS_DIR / "registry.json"

REQUIRED_CUSTOM_TABLES: tuple[str, ...] = (
    "TankBaseTemplate_table.xml",
    "TankUpTemplate_table.xml",
    "SkillTemplate_table.xml",
    "BulletExhibit_table.xml",
    "TankExternalTemplate_table.xml",
)

# (tank_id, display_name, module_slug, class_name, elite_role, school, default_external_id, basic_shot_speed_mult)
_LEGACY_SPECS: tuple[tuple[int, str, str, str, str, str, int, float | None], ...] = (
    (10000019, "Gundam", "gundam", "GundamActions", "artillery", "physical", 0, 2.0),
    (10000001, "Iron Man", "ironman", "IronManActions", "artillery", "physical", 0, 1.0),
    (10000056, "Quan Vũ", "quanvu", "QuanVuActions", "frontline", "physical", 0, None),
    (10000031, "Captain", "captain", "CaptainActions", "support", "physical", 0, 1.0),
    (10000065, "Tiên Cá", "mermaid", "MermaidActions", "support", "energy", 0, 1.0),
    (10000003, "Panda", "panda", "PandaActions", "frontline", "physical", 0, 1.0),
    (10000029, "Chopper", "chopper", "ChopperActions", "support", "energy", 0, 1.0),
    (10000032, "Teddy Bear", "teddy", "TeddyActions", "fighter", "energy", 0, 1.0),
    (10000041, "Legolas", "legolas", "LegolasActions", "artillery", "physical", 0, 1.5),
    (10000063, "Thạch Sanh", "thachsanh", "ThachSanhActions", "artillery", "physical", 453, None),
    (10000002, "Groot", "groot", "GrootActions", "support", "energy", 833, None),
    (10000037, "Hồ Lô", "hulu", "HuluActions", "support", "energy", 0, 1.0),
    (10000073, "Baymax", "baymax", "BaymaxActions", "support", "physical", 0, None),
    (10000085, "Athena", "athena", "AthenaActions", "support", "energy", 0, 1.0),
    (10000039, "Thor", "thor", "ThorActions", "frontline", "energy", 0, 1.0),
    (10000047, "Pikachu", "pikachu", "PikachuActions", "skirmisher", "energy", 0, None),
    (10000043, "Thánh Gióng", "giong", "GiongActions", "frontline", "physical", 0, None),
    (10000069, "Bò Cạp Độc", "scorpion", "ScorpionActions", "artillery", "energy", 0, None),
    (10000089, "Star Lord", "starlord", "StarLordActions", "artillery", "energy", 0, None),
    (10000034, "Hulk", "hulk", "HulkActions", "frontline", "physical", 0, None),
    (10000036, "Ngộ Không", "wukong", "WukongActions", "frontline", "physical", 0, None),
    (10000046, "Luffy", "luffy", "LuffyActions", "frontline", "physical", 0, None),
    (10000066, "Edwina Knight", "edwina", "EdwinaActions", "frontline", "energy", 0, None),
    (10000103, "Ngưu Ma Vương", "ox", "OxActions", "frontline", "physical", 825, None),
    (10000067, "Triệu Vân", "zhaoyun", "ZhaoYunActions", "frontline", "physical", 0, None),
    (10000075, "Lữ Bố", "lubu", "LuBuActions", "frontline", "physical", 0, None),
    (10000077, "Zoro", "zoro", "ZoroActions", "skirmisher", "physical", 0, 1.0),
    (10000081, "Kiếm Thần", "swordgod", "SwordGodActions", "skirmisher", "physical", 0, 1.0),
    (10000096, "Kirito", "kirito", "KiritoActions", "skirmisher", "physical", 782, None),
    (10000099, "Hoa Mộc Lan", "mulan", "MulanActions", "skirmisher", "physical", 0, 1.0),
    (10000045, "Bọt Biển", "sponge", "SpongeActions", "fighter", "energy", 0, None),
    (10000074, "Điêu Thuyền", "diaochan", "DiaoChanActions", "fighter", "energy", 0, None),
    (10000107, "Hikari", "hikari", "HikariActions", "support", "energy", 866, 1.0),
    (10000086, "Cửu Vĩ Hồ", "fox", "FoxActions", "fighter", "energy", 0, None),
    (10000106, "Elsa", "elsa", "ElsaActions", "artillery", "energy", 0, 1.0),
    (10000079, "Thủy Tinh", "thuytinh", "ThuyTinhActions", "fighter", "energy", 0, 1.0),
    (10000105, "Hỏa Thần", "firegod", "FireGodActions", "fighter", "energy", 872, None),
    (10000112, "Chu Du", "chudu", "ChuDuActions", "artillery", "energy", 0, None),
    (10000058, "Medusa", "medusa", "MedusaActions", "artillery", "energy", 0, None),
    (10000088, "Gilgamesh", "gilgamesh", "GilgameshActions", "artillery", "energy", 0, 1.0),
    (10000098, "Tư Mã Ý", "simayi", "SimayiActions", "fighter", "energy", 869, None),
    (10000008, "Spider Man", "spider", "SpiderActions", "skirmisher", "energy", 0, None),
    (10000100, "Black Panther", "panther", "PantherActions", "skirmisher", "physical", 0, None),
    (10000078, "Mikasa", "mikasa", "MikasaActions", "skirmisher", "physical", 0, None),
    (10000110, "Aquaman", "aquaman", "AquamanActions", "fighter", "physical", 0, None),
    (10000111, "Tsubasa", "tsubasa", "TsubasaActions", "fighter", "physical", 887, 1.5),
    (10000048, "Sát thủ", "assassin", "AssassinActions", "skirmisher", "physical", 0, None),
    (10000030, "Dark Knight", "darkknight", "DarkKnightActions", "skirmisher", "physical", 0, 1.5),
    (10000071, "Joker", "joker", "JokerActions", "fighter", "physical", 0, None),
    (10000114, "Night Wing", "nightwing", "NightWingActions", "skirmisher", "physical", 0, None),
    (10000108, "Shadowblade", "shadowblade", "ShadowbladeActions", "skirmisher", "energy", 0, None),
    (10000038, "Ghost Rider", "ghost", "GhostActions", "fighter", "energy", 0, None),
    (10000059, "Phượng Hoàng Lửa", "phoenix", "PhoenixActions", "fighter", "energy", 0, None),
    (10000070, "Deadpool", "deadpool", "DeadpoolActions", "skirmisher", "physical", 0, None),
    (10000076, "Kaneki - Ghoul", "kaneki", "KanekiActions", "skirmisher", "physical", 0, None),
    (10000051, "Sơn Tinh", "sontinh", "SonTinhActions", "frontline", "physical", 0, None),
    (10000042, "Songoku", "songoku", "SongokuActions", "fighter", "energy", 0, None),
    (10000064, "Ichigo", "ichigo", "IchigoActions", "fighter", "physical", 0, None),
    (10000062, "Optimus Prime", "optimus", "OptimusActions", "fighter", "physical", 0, None),
    (10000082, "Na Tra", "nezha", "NezhaActions", "frontline", "physical", 642, None),
    (10000061, "Thiên Thần", "angel", "AngelActions", "support", "physical", 0, None),
    (10000092, "Hades", "hades", "HadesActions", "fighter", "energy", 0, None),
    (10000044, "Naruto", "naruto", "NarutoActions", "skirmisher", "physical", 0, None),
    (10000093, "Sasuke", "sasuke", "SasukeActions", "skirmisher", "energy", 0, None),
    (10000049, "Transformer", "transformer", "TransformerActions", "fighter", "energy", 0, None),
    (10000053, "Superman", "superman", "SupermanActions", "fighter", "physical", 0, None),
    (10000090, "Natsu", "natsu", "NatsuActions", "fighter", "energy", 723, None),
    (10000104, "Falcon", "falcon", "FalconActions", "skirmisher", "energy", 0, None),
    (10000102, "Saitama", "saitama", "SaitamaActions", "fighter", "physical", 0, None),
    (10000033, "Pea Shooter", "pea", "PeaActions", "artillery", "energy", 0, None),
    (10000101, "Sniper", "sniper", "SniperActions", "artillery", "physical", 0, None),
    (10000052, "Bí Ngô Vương", "pumpkin", "PumpkinActions", "artillery", "energy", 0, None),
    (10000060, "Minion", "minion", "MinionActions", "artillery", "physical", 10507, None),
    (10000095, "Kurumi", "kurumi", "KurumiActions", "fighter", "physical", 0, None),
    (10000035, "Pegasus", "pegasus", "PegasusActions", "skirmisher", "energy", 0, None),
    (10000040, "Người Sói", "wolf", "WolfActions", "fighter", "physical", 0, None),
    (10000072, "Apocalypse", "apocalypse", "ApocalypseActions", "artillery", "physical", 0, None),
    (10000087, "Dương Tiễn", "erlang", "ErlangActions", "skirmisher", "physical", 0, None),
    (10000050, "Thợ Săn Thời Gian", "timehunter", "TimeHunterActions", "artillery", "energy", 0, None),
    (10000109, "Thạch Thần", "stonegod", "StoneGodActions", "frontline", "physical", 882, 1.0),
    (10000083, "Doctor Strange", "strange", "StrangeActions", "fighter", "energy", 0, None),
    (10000080, "Doraemon", "doraemon", "DoraemonActions", "support", "energy", 0, None),
    (10000054, "Ông già Noel", "noel", "NoelActions", "support", "energy", 0, 1.0),
    (10000057, "Dracula", "dracula", "DraculaActions", "fighter", "physical", 0, None),
    (10000091, "Tào Tháo", "caocao", "CaoCaoActions", "fighter", "physical", 0, 1.0),
    (10000115, "Daredevil", "daredevil", "DaredevilActions", "skirmisher", "physical", 0, None),
    (10000084, "Gia Cát Lượng", "zhuge", "ZhugeActions", "artillery", "energy", 662, None),
    (10000055, "Kakashi", "kakashi", "KakashiActions", "skirmisher", "physical", 0, None),
    (10000094, "Lạc Long Quân", "laclongquan", "LacLongQuanActions", "frontline", "physical", 0, None),
    (10000097, "Magneto", "magneto", "MagnetoActions", "frontline", "energy", 0, None),
    (10000113, "Nữ Thần Thời Gian", "timegoddess", "TimeGoddessActions", "support", "energy", 0, None),
)

_LEGACY_SUMMONS: dict[int, tuple[str, str]] = {
    20003: ("bangbang.gameplay.tanks.kakashi", "KakashiWood"),
    329303: ("bangbang.gameplay.tanks.noel", "NoelBox"),
    389401: ("bangbang.gameplay.tanks.timegoddess", "TimeGuardian"),
    20017: ("bangbang.gameplay.tanks.hulu", "HuluTurret"),
    451401: ("bangbang.gameplay.tanks.joker", "JokerClone"),
    20006: ("bangbang.gameplay.tanks.minion", "MinionTurret"),
    368402: ("bangbang.gameplay.tanks.sasuke", "SasukeShadow"),
    20001: ("bangbang.gameplay.tanks.pumpkin", "PumpkinGhost"),
    370402: ("bangbang.gameplay.tanks.kurumi", "KurumiClone"),
    357201: ("bangbang.gameplay.tanks.strange", "StrangeShadow"),
    373201: ("bangbang.gameplay.tanks.simayi", "SimaOrb"),
    310261: ("bangbang.gameplay.tanks.wukong", "WukongClone"),  # Server-only key; rendered as owner-derived shadow 451401.
}


@dataclass(frozen=True)
class TankDefinition:
    """Authoritative metadata for a playable, retired, custom, or fixture tank."""

    tank_id: int
    name: str
    module_path: str
    class_name: str
    status: str = "active"  # 'active' | 'retired' | 'custom' | 'dev_fixture'
    origin: str = "legacy"  # 'legacy' | 'original'
    selectable: bool = True
    bot_compatible: bool = True
    acquirable: bool = True
    default_external_id: int = 0
    cosmetic_externals: tuple[int, ...] = ()
    role: str = "fighter"
    school: str = "physical"
    basic_shot_speed_mult: float | None = None
    summon_classes: dict[int, tuple[str, str]] = field(default_factory=dict)
    slug: str = ""
    manifest_path: Path | None = None
    package_dir: Path | None = None
    dev_only: bool = False
    borrowable_e: bool = True
    loadout_role: str = "fighter"
    basic_skill_id: int = 0
    skill_selection_types: dict[int, int] = field(default_factory=dict)
    stun_skill_ids: tuple[int, ...] = ()


def _default_db_path() -> Path:
    from bangbang.application.paths import DATA_DIR
    return DATA_DIR / "bangbang.sqlite3"


def _db_existing_ids(db_path: Path) -> dict[str, set[int]]:
    """Read immutable template IDs safely without modifying SQLite."""
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro&immutable=1", uri=True)
    try:
        def _col_set(table: str, col: str) -> set[int]:
            return {
                int(r[0])
                for r in conn.execute(f'SELECT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL')
            }

        return {
            "tanks": _col_set("client_TankBaseTemplate_table", "nTankId")
            | _col_set("client_TankUpTemplate_table", "nTankId"),
            "externals": _col_set("client_TankExternalTemplate_table", "nId"),
            "skills": _col_set("client_SkillTemplate_table", "nId"),
            "buffs": _col_set("client_BuffTemplate_table", "nBuffId"),
            "effects": _col_set("client_EffectTemplate_table", "nId"),
            "bullets": _col_set("client_BulletExhibit_table", "nBulletId"),
            "items": _col_set("client_ItemTemplate_table", "nItemId"),
        }
    finally:
        conn.close()


def _import_symbol(module_path: str, symbol: str) -> Any:
    mod = importlib.import_module(module_path)
    return getattr(mod, symbol)


def validate_custom_manifest(
    manifest: Mapping[str, Any],
    *,
    package_dir: Path | None = None,
    db_path: Path | None = None,
    registered: Mapping[int, TankDefinition] | None = None,
    ignore_tank_id: int | None = None,
    verify_action_import: bool = True,
) -> list[str]:
    """Validate custom tank manifest schema, ID collisions, template completeness, and class contract."""
    errors: list[str] = []
    if manifest.get("schemaVersion") != 1:
        errors.append("manifest.schemaVersion must be 1")

    for req in ("tankId", "slug", "name", "modulePath", "className"):
        if not manifest.get(req):
            errors.append(f"missing required manifest field: {req}")
    if errors:
        return errors

    try:
        tank_id = int(manifest["tankId"])
    except (TypeError, ValueError):
        return ["tankId must be an integer"]

    slug = str(manifest["slug"]).strip()
    if not slug or not all(ch.isalnum() or ch == "_" for ch in slug):
        errors.append(f"invalid slug {slug!r}: use alphanumeric/underscore only")

    templates = manifest.get("templates")
    if not isinstance(templates, Mapping):
        errors.append("manifest.templates object is required")
        return errors

    for table in REQUIRED_CUSTOM_TABLES:
        rows = templates.get(table)
        if not isinstance(rows, list) or not rows:
            errors.append(f"templates.{table} must be a non-empty list")

    tank_base = templates.get("TankBaseTemplate_table.xml") or []
    if len(tank_base) != 1 or int(tank_base[0].get("nTankId", -1)) != tank_id:
        errors.append("TankBaseTemplate_table.xml must contain exactly 1 row matching tankId")

    tank_up = templates.get("TankUpTemplate_table.xml") or []
    levels = {int(r["nLevel"]) for r in tank_up if int(r.get("nTankId", -1)) == tank_id and "nLevel" in r}
    if levels != {1, 2, 3, 4, 5, 6}:
        errors.append(f"TankUpTemplate_table.xml must define levels 1..6 for {tank_id}, found {sorted(levels)}")

    ext_id = int(manifest.get("defaultExternalId") or 0)
    ext_rows = templates.get("TankExternalTemplate_table.xml") or []
    ext_ids_in_tpl = {int(r["nId"]) for r in ext_rows if "nId" in r}
    if ext_id <= 0 or ext_id not in ext_ids_in_tpl:
        errors.append(f"defaultExternalId {ext_id} missing from TankExternalTemplate_table.xml")

    skill_rows = templates.get("SkillTemplate_table.xml") or []
    skill_ids_in_tpl = {int(r["nId"]) for r in skill_rows if "nId" in r}
    if tank_base:
        row0 = tank_base[0]
        for col in ("nBullet", "nSkill1", "nSkill2", "nSkill3", "nSkill4"):
            val = int(row0.get(col) or 0)
            if val <= 0 or val not in skill_ids_in_tpl:
                errors.append(f"TankBaseTemplate.{col}={val} not defined in templates.SkillTemplate_table.xml")

    # Collision checks against immutable DB
    db_file = db_path or _default_db_path()
    if db_file.is_file():
        db_ids = _db_existing_ids(db_file)
        if tank_id in db_ids["tanks"]:
            errors.append(f"tankId {tank_id} collides with reference database")
        for eid in ext_ids_in_tpl:
            if eid in db_ids["externals"]:
                errors.append(f"externalId {eid} collides with reference database")
        for sid in skill_ids_in_tpl:
            if sid in db_ids["skills"]:
                errors.append(f"skillId {sid} collides with reference database")
        for b_row in templates.get("BuffTemplate_table.xml") or []:
            bid = int(b_row["nBuffId"])
            if bid in db_ids["buffs"]:
                errors.append(f"buffId {bid} collides with reference database")
        for e_row in templates.get("EffectTemplate_table.xml") or []:
            efid = int(e_row["nId"])
            if efid in db_ids["effects"]:
                errors.append(f"effectId {efid} collides with reference database")
        for bul_row in templates.get("BulletExhibit_table.xml") or []:
            bul_id = int(bul_row["nBulletId"])
            if bul_id in db_ids["bullets"]:
                errors.append(f"bulletId {bul_id} collides with reference database")
        for it_row in templates.get("ItemTemplate_table.xml") or []:
            it_id = int(it_row["nItemId"])
            if it_id in db_ids["items"]:
                errors.append(f"itemId {it_id} collides with reference database")

    if registered:
        for other_id, other_def in registered.items():
            if other_id == ignore_tank_id:
                continue
            if other_id == tank_id:
                errors.append(f"tankId {tank_id} already registered")
            if other_def.slug and other_def.slug == slug:
                errors.append(f"slug {slug!r} already registered by {other_id}")
            if ext_id and ext_id == other_def.default_external_id:
                errors.append(f"defaultExternalId {ext_id} already used by {other_id}")

        # Check ID collisions against already-loaded custom overlays
        other_overlays = {
            src: tables
            for src, tables in getattr(template_repo, "_CUSTOM_OVERLAYS", {}).items()
            if src != f"custom_tank:{ignore_tank_id}"
        }
        if other_overlays:
            other_skills = {
                int(r["nId"])
                for t in other_overlays.values()
                for r in t.get("SkillTemplate_table.xml", ())
                if "nId" in r
            }
            other_buffs = {
                int(r["nBuffId"])
                for t in other_overlays.values()
                for r in t.get("BuffTemplate_table.xml", ())
                if "nBuffId" in r
            }
            other_effects = {
                int(r["nId"])
                for t in other_overlays.values()
                for r in t.get("EffectTemplate_table.xml", ())
                if "nId" in r
            }
            other_bullets = {
                int(r["nBulletId"])
                for t in other_overlays.values()
                for r in t.get("BulletExhibit_table.xml", ())
                if "nBulletId" in r
            }
            for sid in skill_ids_in_tpl & other_skills:
                errors.append(f"skillId {sid} collides with another custom tank")
            for b_row in templates.get("BuffTemplate_table.xml") or []:
                bid = int(b_row["nBuffId"])
                if bid in other_buffs:
                    errors.append(f"buffId {bid} collides with another custom tank")
            for e_row in templates.get("EffectTemplate_table.xml") or []:
                efid = int(e_row["nId"])
                if efid in other_effects:
                    errors.append(f"effectId {efid} collides with another custom tank")
            for bul_row in templates.get("BulletExhibit_table.xml") or []:
                bul_id = int(bul_row["nBulletId"])
                if bul_id in other_bullets:
                    errors.append(f"bulletId {bul_id} collides with another custom tank")

    if verify_action_import:
        try:
            cls = _import_symbol(str(manifest["modulePath"]), str(manifest["className"]))
            from bangbang.engine.battle_runtime import TankActions
            if not (isinstance(cls, type) and issubclass(cls, TankActions)):
                errors.append(f"{manifest['modulePath']}.{manifest['className']} must inherit TankActions")
        except Exception as exc:
            errors.append(f"cannot import action class: {exc}")

    return errors


class TankRegistry:
    """Single authoritative tank registry for legacy, custom, and dev-fixture tanks."""

    def __init__(self) -> None:
        self._definitions: dict[int, TankDefinition] = {}
        self._action_cache: dict[int, type] = {}
        self._action_classes_cache: dict[int, type] | None = None
        self._summons: dict[int, tuple[str, str]] = dict(_LEGACY_SUMMONS)
        self._summon_cache: dict[int, type] = {}
        self._custom_sources: dict[int, str] = {}
        self._listeners: list[Callable[[], None]] = []
        self._discovered = False
        self._load_legacy()

    def _load_legacy(self) -> None:
        for tid, name, slug, cls_name, role, school, ext, speed_mult in _LEGACY_SPECS:
            retired = roster_policy.is_retired_tank(tid)
            self._definitions[tid] = TankDefinition(
                tank_id=tid,
                name=name,
                module_path=f"bangbang.gameplay.tanks.{slug}",
                class_name=cls_name,
                status="retired" if retired else "active",
                origin="legacy",
                selectable=not retired,
                bot_compatible=not retired,
                acquirable=not retired,
                default_external_id=ext,
                cosmetic_externals=(ext,) if ext else (),
                role=role,
                school=school,
                basic_shot_speed_mult=speed_mult,
                slug=slug,
            )

    def subscribe(self, callback: Callable[[], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    def ensure_discovered(self) -> None:
        if self._discovered:
            return
        self._discovered = True
        self.discover_custom_tanks()

    def reload_custom_tanks(self, *, registry_file: Path | None = None) -> list[int]:
        """Unregister previously loaded custom/fixture tanks and re-run discovery."""
        for tid in [tid for tid, d in list(self._definitions.items()) if d.origin != "legacy"]:
            self.unregister(tid)
        self._discovered = True
        return self.discover_custom_tanks(registry_file=registry_file)

    def custom_garage_records(self, owned_ids: Iterable[int] = ()) -> list[dict[str, Any]]:
        """Return synthetic read-only garage records for enabled custom/dev tanks not in DB."""
        self.ensure_discovered()
        existing = {int(x) for x in owned_ids}
        records: list[dict[str, Any]] = []
        for d in self.custom_definitions():
            if not d.selectable or d.tank_id in existing:
                continue
            records.append(
                {
                    "uuid": f"custom-tank-{d.tank_id}",
                    "tank_id": int(d.tank_id),
                    "level": 6 if d.dev_only else 1,
                    "n_exp": 0,
                    "ext_flag": 0,
                    "stth_level": 0,
                    "external_id": int(d.default_external_id),
                    "war_count": 0,
                    "week_war_count": 0,
                    "cont_type": 0,
                    "cash_hire": 0,
                    "coin_hire": 0,
                    "exist_time": 0,
                    "halo_id": 0,
                    "skin_frame_type": 0,
                    "own_time": 0,
                    "stth_count": 0,
                    "com_skill_id": 0,
                    "crystal_scheme_id": 0,
                    "tal_page_uuid": "",
                    "prof_val": 0,
                    "battle_gains": 0,
                    "selected": False,
                    "custom": True,
                    "dev_only": bool(d.dev_only),
                }
            )
        return records

    def discover_custom_tanks(self, *, registry_file: Path | None = None) -> list[int]:
        """Discover and register custom tanks enabled via config or environment."""
        reg_path = registry_file or CUSTOM_REGISTRY_FILE
        if not reg_path.is_file():
            return []
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        dev_enabled = os.environ.get("BB_ENABLE_DEV_FIXTURES", "").strip().lower() in ("1", "true", "yes")
        explicit_slugs = {
            s.strip()
            for s in os.environ.get("BB_ENABLE_CUSTOM_TANKS", "").split(",")
            if s.strip()
        }
        loaded: list[int] = []
        for entry in data.get("tanks", []):
            slug = str(entry.get("slug") or "").strip()
            if not slug:
                continue
            dev_only = bool(entry.get("devOnly", False))
            enabled = bool(entry.get("enabledByDefault", False))
            should_load = (dev_enabled and dev_only) or (slug in explicit_slugs) or (enabled and not dev_only)
            if not should_load:
                continue
            rel = entry.get("manifest") or f"{slug}/tank_manifest.json"
            manifest_path = Path(rel)
            if not manifest_path.is_absolute():
                manifest_path = (reg_path.parent / manifest_path).resolve()
            if manifest_path.is_file():
                defn = self.load_manifest(manifest_path)
                loaded.append(defn.tank_id)
        return loaded

    def load_manifest(self, manifest_path: Path, *, validate: bool = True) -> TankDefinition:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        pkg_dir = manifest_path.parent
        tank_id = int(manifest["tankId"])
        if validate:
            errs = validate_custom_manifest(
                manifest,
                package_dir=pkg_dir,
                registered=self._definitions,
                ignore_tank_id=tank_id,
                verify_action_import=False,
            )
            if errs:
                raise ValueError(f"Invalid custom tank manifest {manifest_path}: {errs}")

        dev_only = bool(manifest.get("devOnly", False))
        externs = tuple(int(x) for x in manifest.get("cosmeticExternals") or ([manifest["defaultExternalId"]] if manifest.get("defaultExternalId") else []))
        summons = {
            int(k): (str(v["modulePath"]), str(v["className"]))
            for k, v in (manifest.get("summonClasses") or {}).items()
        }
        sel_types = {int(k): int(v) for k, v in (manifest.get("skillSelectionTypes") or {}).items()}
        defn = TankDefinition(
            tank_id=tank_id,
            name=str(manifest["name"]),
            module_path=str(manifest["modulePath"]),
            class_name=str(manifest["className"]),
            status="dev_fixture" if dev_only else "custom",
            origin="original",
            selectable=bool(manifest.get("selectable", True)),
            bot_compatible=bool(manifest.get("botCompatible", True)),
            acquirable=bool(manifest.get("acquirable", not dev_only)),
            default_external_id=int(manifest.get("defaultExternalId") or 0),
            cosmetic_externals=externs,
            role=str(manifest.get("role") or "fighter"),
            school=str(manifest.get("school") or "physical"),
            basic_shot_speed_mult=manifest.get("basicShotSpeedMult"),
            summon_classes=summons,
            slug=str(manifest["slug"]),
            manifest_path=manifest_path,
            package_dir=pkg_dir,
            dev_only=dev_only,
            borrowable_e=bool(manifest.get("borrowableE", True)),
            loadout_role=str(manifest.get("loadoutRole") or manifest.get("role") or "fighter"),
            basic_skill_id=int(manifest.get("basicSkillId") or 0),
            skill_selection_types=sel_types,
            stun_skill_ids=tuple(int(x) for x in (manifest.get("stunSkillIds") or ())),
        )
        source_id = f"custom_tank:{tank_id}"
        self.register(defn, templates=manifest.get("templates"), source_id=source_id, validate=validate)
        return defn

    def register(
        self,
        defn: TankDefinition,
        *,
        templates: Mapping[str, list[dict[str, Any]]] | None = None,
        source_id: str | None = None,
        validate: bool = True,
    ) -> None:
        if validate:
            if not defn.name or not defn.module_path or not defn.class_name:
                raise ValueError("TankDefinition requires name, module_path, and class_name")
        if templates:
            src = source_id or f"custom_tank:{defn.tank_id}"
            template_repo.register_custom_overlays(src, templates)
            self._custom_sources[defn.tank_id] = src
        self._definitions[defn.tank_id] = defn
        self._action_cache.pop(defn.tank_id, None)
        self._action_classes_cache = None
        for npc_tpl, sym in defn.summon_classes.items():
            self._summons[int(npc_tpl)] = sym
            self._summon_cache.pop(int(npc_tpl), None)
        self._notify()

    def unregister(self, tank_id: int) -> bool:
        tid = int(tank_id)
        defn = self._definitions.pop(tid, None)
        if defn is None:
            return False
        self._action_cache.pop(tid, None)
        self._action_classes_cache = None
        for npc_tpl in defn.summon_classes:
            self._summons.pop(int(npc_tpl), None)
            self._summon_cache.pop(int(npc_tpl), None)
        src = self._custom_sources.pop(tid, None)
        if src:
            template_repo.unregister_custom_overlays(src)
        self._notify()
        return True

    def get(self, tank_id: int) -> TankDefinition | None:
        self.ensure_discovered()
        return self._definitions.get(int(tank_id))

    def all_definitions(self) -> list[TankDefinition]:
        self.ensure_discovered()
        return [self._definitions[k] for k in sorted(self._definitions)]

    def custom_definitions(self) -> list[TankDefinition]:
        self.ensure_discovered()
        return [d for d in self.all_definitions() if d.origin != "legacy"]

    def all_tank_ids(self) -> frozenset[int]:
        self.ensure_discovered()
        return frozenset(self._definitions)

    def retired_tank_ids(self) -> frozenset[int]:
        self.ensure_discovered()
        return frozenset(tid for tid, d in self._definitions.items() if d.status == "retired")

    def active_tank_ids(self) -> frozenset[int]:
        self.ensure_discovered()
        return frozenset(
            tid for tid, d in self._definitions.items()
            if d.status != "retired" and d.selectable
        )

    def selectable_tank_ids(self) -> frozenset[int]:
        return self.active_tank_ids()

    def is_supported(self, tank_id: int) -> bool:
        self.ensure_discovered()
        d = self._definitions.get(int(tank_id))
        return d is not None and d.status != "retired" and d.selectable

    def bot_tanks(self) -> dict[int, str]:
        self.ensure_discovered()
        return {
            tid: d.name
            for tid, d in self._definitions.items()
            if d.status != "retired" and d.bot_compatible
        }

    def all_bot_tanks(self) -> dict[int, str]:
        self.ensure_discovered()
        return {tid: d.name for tid, d in self._definitions.items()}

    def default_externals(self) -> dict[int, int]:
        self.ensure_discovered()
        return {tid: d.default_external_id for tid, d in self._definitions.items() if d.default_external_id}

    def cosmetic_externals(self, tank_id: int) -> tuple[int, ...]:
        self.ensure_discovered()
        d = self._definitions.get(int(tank_id))
        if d is None:
            return ()
        if d.cosmetic_externals:
            return d.cosmetic_externals
        return (d.default_external_id,) if d.default_external_id else ()

    def action_class(self, tank_id: int) -> type | None:
        self.ensure_discovered()
        tid = int(tank_id)
        if tid in self._action_cache:
            return self._action_cache[tid]
        d = self._definitions.get(tid)
        if d is None:
            return None
        cls = _import_symbol(d.module_path, d.class_name)
        self._action_cache[tid] = cls
        return cls

    def action_classes(self) -> dict[int, type]:
        self.ensure_discovered()
        if self._action_classes_cache is None:
            self._action_classes_cache = {tid: self.action_class(tid) for tid in self._definitions}
        return self._action_classes_cache

    def summon_class(self, npc_template: int) -> type | None:
        self.ensure_discovered()
        tpl = int(npc_template)
        if tpl in self._summon_cache:
            return self._summon_cache[tpl]
        sym = self._summons.get(tpl)
        if sym is None:
            return None
        cls = _import_symbol(sym[0], sym[1])
        self._summon_cache[tpl] = cls
        return cls


REGISTRY = TankRegistry()
