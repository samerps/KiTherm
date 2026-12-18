"""What a test needs that may be missing here, as skip markers:

    from _need import needs_gmsh, needs_zstd, gmsh_or_none

    @needs_gmsh
    def test_builds(): ...
"""
import functools

import pytest


@functools.lru_cache(maxsize=None)
def gmsh_or_none():
    """KiTherm's Gmsh module, or None where it can't be loaded."""
    try:
        from kitherm.gmsh_loader import import_gmsh
        return import_gmsh()
    except Exception:      # noqa: BLE001
        return None


def zstd_ok() -> bool:
    """zstandard (or Python 3.14's compression.zstd): 3D models embedded in KiCad 10 boards."""
    try:
        import zstandard  # noqa: F401
        return True
    except ImportError:
        try:
            from compression import zstd  # noqa: F401
            return True
        except ImportError:
            return False


def kicad_cli_ok() -> bool:
    from kitherm import kicad_step
    return bool(kicad_step.find_cli()["cmd"])


needs_gmsh = pytest.mark.skipif(gmsh_or_none() is None, reason="Gmsh not available")
needs_zstd = pytest.mark.skipif(not zstd_ok(), reason="zstandard not available (embedded 3D model)")
