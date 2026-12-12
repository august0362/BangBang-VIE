"""Centralized filesystem path constants for BangBang backend."""
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]       # .../server/bangbang
SERVER_DIR = PACKAGE_ROOT.parent                         # .../server
ROOT = SERVER_DIR.parent                                 # .../Bang Bang
DATA_DIR = ROOT / "data"
ADMIN_KEY = DATA_DIR / "admin_buff.key"
ASSETS_DIR = ROOT / "assets"
HTML5_ASSETS_DIR = ASSETS_DIR / "html5"
REZ_DIR = ASSETS_DIR / "rez"
CLIENT_DIR = ROOT / "client"
CLIENT_DIST_DIR = CLIENT_DIR / "dist"
ADMIN_WEB_DIR = CLIENT_DIR / "admin"
WWW_DIR = CLIENT_DIST_DIR
NATIVE_DIR = SERVER_DIR / "native"
GAMEPLAY_DATA_DIR = PACKAGE_ROOT / "gameplay" / "data"
AI_DATA_DIR = PACKAGE_ROOT / "ai" / "data"
LOCALE_CATALOG_PATH = HTML5_ASSETS_DIR / "m81331_locale_catalog.json"

