"""Compatibility entrypoint shim forwarding to `bangbang.application.portable_launcher`."""
from importlib import import_module
from pathlib import Path
import sys

_SERVER_DIR = str(Path(__file__).resolve().parent)
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

_impl = import_module("bangbang.application.portable_launcher")

if __name__ == "__main__":
    if hasattr(_impl, "run_cli"):
        _impl.run_cli()
    elif hasattr(_impl, "main"):
        raise SystemExit(_impl.main())
else:
    sys.modules[__name__] = _impl
