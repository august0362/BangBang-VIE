"""Standalone Admin Control Server entrypoint."""
from pathlib import Path
import sys

_SERVER_DIR = str(Path(__file__).resolve().parent)
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

from bangbang.network.admin_control_server import run_cli

if __name__ == '__main__':
    run_cli()
