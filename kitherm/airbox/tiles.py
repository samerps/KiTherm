"""Tiles: the board's faces cut into squares that exchange heat with the air."""
from __future__ import annotations

import numpy as np

from .. import airflow as A


# ------------------------------------------------------------------ tiles
def tiling(meta: dict, tile: float) -> dict:
    """Tile functions: the board's faces on a grid (from the board's corner),
    each part's faces one tile per face direction."""
    ox, oy = meta["board_bbox"][0], meta["board_bbox"][1]

    def grid(pre):
        return lambda c, a: np.array([f"{pre}_{i:03d}_{j:03d}" for i, j in zip(*A.grid_tile(c, tile, (ox, oy)))],
                                     object)
    tf = {"board_top": grid("bt"), "board_bottom": grid("bb"), "board_edge": grid("be")}
    for b in meta["parts"]:
        tf[f"part_{b['ref']}"] = (lambda bx, ref: (lambda c, a: np.array(
            [f"p_{ref}_{x}" for x in A.box_face(c, bx)], object)))(b["box"], b["ref"])
    return tf


def is_tile(name: str) -> bool:
    return name.split("_")[0] in ("bt", "bb", "be", "p")


def flow_kinds(meta: dict, st: dict, names) -> dict:
    """Boundary kinds for airflow.flow_bcs."""
    kinds = {"inlet": "inlet", "outlet": "outlet"}
    for g, axis in (("x0", "x"), ("x1", "x"), ("y0", "y"), ("y1", "y"), ("bottom", "z"), ("top", "z")):
        kinds[g] = "wall" if st["walls"] == "wall" else f"slip-{axis}"
    kinds.update({n: "wall" for n in names if is_tile(n) or n.startswith("obst_")})
    return kinds


FAR_FACES = ("inlet", "outlet", "x0", "x1", "y0", "y1", "bottom", "top")
