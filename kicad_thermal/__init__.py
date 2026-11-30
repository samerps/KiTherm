"""The old name of KiTherm (the package is now `kitherm`).

Kept so that `python -m kicad_thermal ...` and `from kicad_thermal import X`
still work for a while; new code imports `kitherm`. The settings and cache
folders keep their old names (~/.config/kicad_thermal, ~/.cache/kicad_thermal).
"""
import importlib

from kitherm.version import __version__  # noqa: F401


def __getattr__(name):
    """`from kicad_thermal import airbox` -> kitherm.airbox (the same module)."""
    try:
        return importlib.import_module("kitherm." + name)
    except ModuleNotFoundError:
        raise AttributeError(f"module 'kicad_thermal' has no attribute {name!r} (the package is now 'kitherm')") from None
