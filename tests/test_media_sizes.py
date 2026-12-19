"""Keep the repository small: every file a clone downloads stays under a size
limit (CLAUDE.md, "Keep the repository small"). A file over it: shrink it
with python manual/tools/shrink_media.py (PNG, PDF), or keep it out of the
repository (project files, a release asset, YouTube)."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PICTURE = (".png", ".jpg", ".jpeg", ".gif", ".webp")
PICTURE_MAX = 1_000_000          # bytes; aim for under 500 KB (manual/contributing/writing-docs.md)
OTHER_MAX = 3_000_000            # decks, boards, STEP models, anything else

# Files over the limit before it was set (18 Dec 2026), each held to the size
# it had then: it may shrink, not grow. Remove a line once its file fits.
OLDER = {
    "case_studies/via_validation/axisym_slides.pdf": 8_138_525,
    "docs/airflow/airflow_loop_slides.pdf": 6_603_375,
    "case_studies/ti_an1520_htssop/TI_AN1520_LM2652_slides.pdf": 3_197_238,
    "case_studies/infineon_thinpak8x8/ThinPAK8x8_Via_Study_slides.pdf": 3_174_906,
    "docs/images/kitherm_summary.png": 2_954_726,
    "docs/images/mhz_inverter_mesh_air.png": 2_106_588,
    "docs/images/bms_c1_coupling_board.png": 1_821_824,
    "case_studies/airflow_verification/figs/ui_air_mesh.png": 1_416_092,
    "case_studies/via_validation/axisym_figs/variants_mesh.png": 1_251_652,
    "docs/images/readme/mesh_air.png": 1_246_750,
    "case_studies/via_validation/axisym_figs/blocks_mesh.png": 1_232_057,
    "case_studies/via_validation/axisym_figs/mesh_baseline.png": 1_160_897,
    "case_studies/gmsh5_nightly/mesh_section.png": 1_034_033,
}


def _tracked() -> list[str]:
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [n for n in r.stdout.decode().split("\0") if n]


def test_files_under_size_limit():
    big = []
    for name in _tracked():
        f = ROOT / name
        if not f.is_file():          # deleted in the working tree, not yet committed
            continue
        limit = PICTURE_MAX if name.lower().endswith(PICTURE) else OTHER_MAX
        limit = max(limit, OLDER.get(name, 0))
        size = f.stat().st_size
        if size > limit:
            big.append(f"{name}: {size / 1e6:.2f} MB (limit {limit / 1e6:.2f} MB)")
    assert not big, ("too large; shrink with python manual/tools/shrink_media.py, or keep it out of "
                     "the repository:\n  " + "\n  ".join(big))


def test_older_list_current():
    """Every listed file still exists and is still over the limit (else drop its line)."""
    tracked = set(_tracked())
    stale = [n for n in OLDER if n not in tracked or (ROOT / n).stat().st_size <=
             (PICTURE_MAX if n.lower().endswith(PICTURE) else OTHER_MAX)]
    assert not stale, f"remove from OLDER in {Path(__file__).name}: {stale}"
