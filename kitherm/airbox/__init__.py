"""Forced air around a real board (airflow phase 2): the air box, its mesh,
the tiles and the flow, from a built model (thermal_sim/model.json).

The air sees a simplified board: the board outline extruded to its
thickness (holes cut through), each heat source as its placed box (the
footprint body, or a STEP part's measured box), in a box of air with the fan
on one face. The board model itself is untouched (it keeps copper, vias, STEP
parts); the two meet through tiles (airflow.py).

    python -m kitherm airflow <project> [--mesh-only] [--case <solved case>]

See docs/AIRFLOW_PLAN.md and case_studies/airflow_verification.

The package, by stage:

    config.py     settings, defaults, the flow solve's constants, validate
    obstacles.py  parts in the air's way
    box.py        the air box from model.json (domain, flow axis, inlet)
    quick.py      the quick method and the tall-part check
    airmesh.py    the air box's mesh
    tiles.py      the board's faces as tiles
    airsolve.py   the flow solve (Elmer or flow.py)
    oneway.py     the one-way check (run)
    casemesh.py   the case mesh cut into tiles, case summaries
    frozen.py     the frozen method (saved h)
    loop.py       the board <-> air loop (run_board_loop)

Every name of the old single module is imported here, so `airbox.run`,
`from kitherm.airbox import PR_T` and the like work as before. A test that
patches a constant patches it in the module that reads it (e.g.
`airbox.loop.BUOY_OWN_MAX_IT`).
"""
from .. import airflow as A, mesh_io  # noqa: F401  (the old module's own imports)
from .config import (  # noqa: F401
    air_bcs, AIRBOX_VERSION, default_flow_engine, DEFAULTS, FLOW_AVG_STEPS, FLOW_CFL_LVEL, FLOW_ENGINES,
    FLOW_MAX_IT_OWN, FLOW_TOL, FLOW_TOL_OWN, FlowNotSettled, gravity, METHODS, settings, SETTLE_ADVICE,
    settle_advice, SETTLE_ADVICE_LVEL, TURB_AUTO, TURB_ON, TURBULENCE, UNSTEADY_CFL, UNSTEADY_ON,
    UNSTEADY_PERIODS, validate, WAKE_C,
)
from .obstacles import _name_height, obstacle_boxes, _obstacle_heights, obstacle_list  # noqa: F401
from .box import _area, board_shape, CFM, domain, flow_axis, inlet_speed, part_boxes  # noqa: F401
from .quick import apply_quick, quick_for, richardson_est, tall_parts, textbook_h  # noqa: F401
from .airmesh import build_air, mesh_key, _poly_face  # noqa: F401
from .tiles import FAR_FACES, flow_kinds, is_tile, tiling  # noqa: F401
from .airsolve import (  # noqa: F401
    air_k, bl_thickness, buoyant_faces, _drop_flow_dir, PR_T, _settled_text, solve_flow, _solve_flow_own,
    unsteady_plan,
)
from .oneway import board_tile_temperatures, one_way, run  # noqa: F401
from .casemesh import (  # noqa: F401
    _atomic_write, case_summary, covered_tiles, finite, _read_case_mesh, tile_case_mesh, tile_group,
    TILE_GROUPS, tile_mask_r,
)
from .frozen import _frozen_air, frozen_sources, run_frozen, save_frozen  # noqa: F401
from .loop import (  # noqa: F401
    BUOY_LEVEL_TOL, BUOY_OWN_MAX_IT, BUOY_POLISH_LOOSE, BUOY_POLISH_TIGHT, BUOY_REUSE_FACTOR,
    BUOY_STEADY_MIN, BUOY_TIGHT_DT, _run_board_loop, run_board_loop,
)
