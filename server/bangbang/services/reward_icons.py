"""Read-only icon URL resolution for the admin rewards catalog and win-rate analytics."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from bangbang.application.paths import HTML5_ASSETS_DIR

_ALLOWED_PREFIXES = ('/rez/', '/html5/', '/organized-assets/', '/custom-tanks/')
_IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg')
_CURRENCY_KEYS = {
    'cash': 'currency.money',
    'gift': 'currency.coupon',
    'golden': 'currency.diamond',
}

_lock = threading.Lock()
_index: dict | None = None


def _safe_url(value) -> str | None:
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or not url.startswith(_ALLOWED_PREFIXES):
        return None
    lower = url.split('?', 1)[0].lower()
    if not lower.endswith(_IMAGE_EXTS):
        return None
    return url


def _load_json(filename: str) -> dict:
    path = Path(HTML5_ASSETS_DIR) / filename
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _register_assets(assets_map: dict[str, str], mapping: dict) -> None:
    if not isinstance(mapping, dict):
        return
    for key, rec in mapping.items():
        if not isinstance(rec, dict):
            continue
        url = _safe_url(rec.get('url'))
        if not url:
            continue
        for candidate in (
            key,
            rec.get('logical'),
            rec.get('logicalPath'),
            rec.get('source', {}).get('logical') if isinstance(rec.get('source'), dict) else None,
        ):
            if isinstance(candidate, str) and candidate and candidate not in assets_map:
                assets_map[candidate] = url


def _build_index() -> dict:
    ui = _load_json('m8_ui_catalog.json')
    garage = _load_json('m8_garage_catalog.json')
    account = _load_json('m8_account_catalog.json')
    crystal = _load_json('m8_crystal_catalog.json')
    halo = _load_json('m812_halo_catalog.json')
    pve_assets = _load_json('m81314_assets_catalog.json')
    pve_pres = _load_json('m81314_presentation_catalog.json')
    icons_335 = _load_json('m81335_icons_catalog.json')
    tanks_319 = _load_json('m81319_tanks_catalog.json')
    panels = _load_json('m81_panel_catalog.json')
    movies = _load_json('m82_animation_catalog.json')

    assets_map: dict[str, str] = {}
    for cat in (garage, account, icons_335, pve_assets, ui, halo, tanks_319, panels, movies):
        _register_assets(assets_map, cat.get('assets'))

    currencies: dict[str, str] = {}
    for cid, asset_key in _CURRENCY_KEYS.items():
        url = _safe_url((ui.get('assets') or {}).get(asset_key, {}).get('url'))
        if url:
            currencies[cid] = url

    tank_icons: dict[int, str] = {}
    for source in (garage.get('tanks') or {}, tanks_319.get('tanks') or {}):
        for tid_str, rec in source.items():
            if not str(tid_str).isdigit() or not isinstance(rec, dict):
                continue
            tid = int(tid_str)
            if tid in tank_icons:
                continue
            micro = rec.get('microIcon') or (rec.get('hudIcon') or {}).get('logical')
            url = assets_map.get(micro) if isinstance(micro, str) else None
            if url:
                tank_icons[tid] = url

    item_icons: dict[int, str] = {}
    for source in (
        icons_335.get('items') or {},
        garage.get('items') or {},
        pve_pres.get('items') or {},
    ):
        for iid_str, rec in source.items():
            if not str(iid_str).isdigit() or not isinstance(rec, dict):
                continue
            iid = int(iid_str)
            if iid in item_icons:
                continue
            icon = rec.get('icon')
            if isinstance(icon, dict):
                url = _safe_url(icon.get('url')) or assets_map.get(str(icon.get('logical') or ''))
            elif isinstance(icon, str):
                url = assets_map.get(icon) or _safe_url(icon)
            else:
                url = None
            if url:
                item_icons[iid] = url

    for iid_str, rec in (crystal.get('items') or {}).items():
        if str(iid_str).isdigit() and isinstance(rec, dict) and int(iid_str) not in item_icons:
            icon = rec.get('icon')
            if isinstance(icon, dict):
                url = _safe_url(icon.get('url')) or assets_map.get(str(icon.get('logical') or ''))
                if url:
                    item_icons[int(iid_str)] = url

    for rec in account.get('cosmetics') or ():
        if isinstance(rec, dict) and str(rec.get('itemId') or '').isdigit():
            iid = int(rec['itemId'])
            if iid not in item_icons and isinstance(rec.get('icon'), dict):
                url = _safe_url(rec['icon'].get('url'))
                if url:
                    item_icons[iid] = url

    ext_portraits: dict[int, str] = {}
    for source in (panels.get('selectionHeads') or {}, movies.get('selectionHeads') or {}):
        for ext_str, rec in source.items():
            if str(ext_str).isdigit() and isinstance(rec, dict):
                ext_id = int(ext_str)
                if ext_id not in ext_portraits:
                    url = _safe_url(rec.get('stillUrl')) or _safe_url(rec.get('url')) or assets_map.get(str(rec.get('asset') or ''))
                    if url:
                        ext_portraits[ext_id] = url

    halo_default = _safe_url((halo.get('assets') or {}).get('halo.booth', {}).get('url')) or _safe_url(
        (halo.get('assets') or {}).get('halo.title', {}).get('url')
    )

    return {
        'assets_map': assets_map,
        'currencies': currencies,
        'tank_icons': tank_icons,
        'item_icons': item_icons,
        'ext_portraits': ext_portraits,
        'halo_default': halo_default,
    }


def _get_index() -> dict:
    global _index
    with _lock:
        if _index is None:
            _index = _build_index()
        return _index


def clear_cache() -> None:
    global _index
    with _lock:
        _index = None


def resolve_tank_icon(tank_id: int) -> str | None:
    idx = _get_index()
    try:
        tid = int(tank_id)
    except (TypeError, ValueError):
        return None
    url = idx['tank_icons'].get(tid)
    if url:
        return url
    try:
        from bangbang.gameplay.tanks.custom_assets import build_custom_catalogs
        from bangbang.gameplay.tanks.registry import REGISTRY
        pkg_dirs = [d.package_dir for d in REGISTRY.custom_definitions() if d.package_dir]
        if pkg_dirs:
            _, ui_cat = build_custom_catalogs(pkg_dirs)
            rec = (ui_cat.get('tanks') or {}).get(str(tid)) or {}
            icon_key = rec.get('microIcon') or (rec.get('hudIcon') or {}).get('logical')
            asset = (ui_cat.get('assets') or {}).get(icon_key or '') if isinstance(icon_key, str) else None
            custom_url = _safe_url((asset or {}).get('url'))
            if custom_url:
                return custom_url
    except Exception:
        pass
    return None


def resolve_icon(
    entry: dict,
    *,
    sz_icon_path: str | None = None,
    skin_tank_id: int | None = None,
    skin_external_id: int | None = None,
) -> str | None:
    idx = _get_index()
    kind = entry.get('kind')
    ident = entry.get('id')
    if kind == 'currency':
        return idx['currencies'].get(str(ident))
    if kind == 'tank':
        return resolve_tank_icon(ident)
    if isinstance(ident, int) and ident in idx['item_icons']:
        return idx['item_icons'][ident]
    if isinstance(sz_icon_path, str) and sz_icon_path.strip():
        clean = sz_icon_path.strip().replace('\\', '/')
        for cand in (clean, 'zh_CN/icon/item/' + clean, 'zh_CN/char/' + clean):
            if cand in idx['assets_map']:
                return idx['assets_map'][cand]
    if entry.get('category') == 'skin':
        if skin_external_id is not None:
            portrait = idx['ext_portraits'].get(int(skin_external_id))
            if portrait:
                return portrait
        if skin_tank_id is not None:
            tank_icon = resolve_tank_icon(skin_tank_id)
            if tank_icon:
                return tank_icon
    if entry.get('category') == 'halo':
        return idx['halo_default']
    return None
