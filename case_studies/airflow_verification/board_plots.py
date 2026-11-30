"""Pictures of the air around a real board (airflow phase 2): a section of the
air speed and temperature, and the h map of the one-way check.

    python case_studies/airflow_verification/board_plots.py --air <thermal_sim/air or a scratch copy> \
        --one-way <one_way_<case>.json> --name board4l

The section is a plane parallel to the flow through the hottest part's
middle (nodes within half an element of it, triangulated in the plane).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.tri as mtri  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import PatchCollection  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
FIG = HERE / "figs"


def plane_slice(X, tet, axis, val, fields):
    """The cut of a tet mesh by X[axis] = val (kitherm.airview.plane_slice)."""
    from kitherm.airview import plane_slice as _ps
    P, T, vals, _ = _ps(X, tet, axis, val, fields)
    return P, T, vals


def section(air: Path, name: str, T_field=None):
    from kitherm import airflow as A, mesh_io
    key = json.loads((air / "summary.json").read_text())["mesh"]["key"] if (air / "summary.json").exists() else \
        sorted(p.name for p in air.iterdir() if (p / "meta.json").exists())[0]
    meta = json.loads((air / key / "meta.json").read_text())
    fd = sorted((air / key).glob("flow_U*"))[0]
    m = mesh_io.load_npz(air / key / "mesh.npz")
    v = A.read_vtu(fd / "mesh" / "flow_t0001.vtu")
    X = v["X"]
    sp = np.linalg.norm(v["fields"]["velocity"], axis=1)
    ax, sg = meta["axis"], meta["sign"]
    o = 1 - ax
    hot = max(meta["parts"], key=lambda b: b["box"][5])          # the tallest part
    cut = 0.5 * (hot["box"][o] + hot["box"][o + 3])
    P, tris, vals = plane_slice(X, v["tet"], o, cut, [sp] + ([T_field] if T_field is not None else []))
    P = P[:, [ax, 2]]
    tr = mtri.Triangulation(P[:, 0], P[:, 1], tris)
    nrow = 2 if T_field is not None else 1
    fig, axs = plt.subplots(nrow, 1, figsize=(10, 2.3 * nrow + 0.6), sharex=True, squeeze=False)
    axs = axs[:, 0]
    c0 = axs[0].tripcolor(tr, vals[0], shading="gouraud", cmap="viridis", vmin=0, vmax=np.percentile(sp, 99.5))
    fig.colorbar(c0, ax=axs[0], label="air speed (m/s)", fraction=0.03)
    if T_field is not None:
        c1 = axs[1].tripcolor(tr, vals[1], shading="gouraud", cmap="inferno")
        fig.colorbar(c1, ax=axs[1], label="air temperature (°C)", fraction=0.03)
    bb = meta["board_bbox"]
    for a_ in axs:
        a_.add_patch(Rectangle((bb[ax], 0), bb[ax + 2] - bb[ax], meta["thickness"], fc="#86efac", ec="white", lw=0.8))
        for b in meta["parts"]:
            if b["box"][o] <= cut <= b["box"][o + 3]:
                a_.add_patch(Rectangle((b["box"][ax], b["box"][2]), b["box"][ax + 3] - b["box"][ax],
                                       b["box"][5] - b["box"][2], fc="#475467", ec="white", lw=0.8))
                a_.text(0.5 * (b["box"][ax] + b["box"][ax + 3]), b["box"][5] + 0.6, b["ref"], ha="center",
                        fontsize=8, color="white")
        a_.set_xlim(max(bb[ax] - 15, meta["box"][ax]), min(bb[ax + 2] + 40, meta["box"][ax + 3]))
        a_.set_ylim(-6, max(b["box"][5] for b in meta["parts"]) + 8)
        a_.set_aspect("equal")
        a_.set_ylabel("z (mm)")
    axs[0].set_title(f"{name}: section through {hot['ref']} along the flow, air at {fd.name.split('_U')[1].replace('p', '.')} m/s "
                     f"from {'left' if sg > 0 else 'right'}", fontsize=10)
    axs[-1].set_xlabel("xy"[ax] + " (mm)")
    FIG.mkdir(exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIG / f"{name}_section.png", dpi=200)
    plt.close(fig)
    print("wrote", FIG / f"{name}_section.png")


def hmap(air: Path, one_way: Path, name: str):
    """Board top / bottom from above, tiles coloured by h from the one-way check; parts drawn."""
    key = (one_way.parent.name if (one_way.parent / "meta.json").exists() else
           sorted(p.name for p in air.iterdir() if (p / "meta.json").exists())[0])
    meta = json.loads((air / key / "meta.json").read_text())
    ow = json.loads(one_way.read_text())
    loop = "h_tiles" in ow                     # a board <-> air loop (loop_<case>.json) or a one-way check
    h = ow["h_tiles"] if loop else ow["h"]
    tile = json.loads((air / "summary.json").read_text())["settings"]["tile_mm"] if (air / "summary.json").exists() else 3.0
    ox, oy = meta["board_bbox"][0], meta["board_bbox"][1]
    vals = [x for k, x in h.items() if k[:2] in ("bt", "bb") and x is not None]
    hi = float(np.percentile(vals, 90))          # the leading-edge column would flatten the rest
    fig, axs = plt.subplots(1, 2, figsize=(11.5, 4.8))
    for a_, pre, title in ((axs[0], "bt", "top"), (axs[1], "bb", "bottom")):
        patches, cv = [], []
        for k, x in h.items():
            if not k.startswith(pre + "_") or x is None:
                continue
            i, j = int(k.split("_")[1]), int(k.split("_")[2])
            patches.append(Rectangle((ox + i * tile, oy + j * tile), tile, tile))
            cv.append(x)
        pc = PatchCollection(patches, cmap="viridis", edgecolor="white", linewidth=0.3)
        pc.set_array(np.array(cv))
        pc.set_clim(0, hi)
        a_.add_collection(pc)
        if pre == "bt":
            for b in meta["parts"]:
                x0, y0, _, x1, y1, _ = b["box"]
                a_.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc="#344054", ec="white", lw=0.8))
                a_.text((x0 + x1) / 2, (y0 + y1) / 2, b["ref"], color="white", ha="center", va="center", fontsize=8)
        bb = meta["board_bbox"]
        a_.set_xlim(bb[0] - 2, bb[2] + 2)
        a_.set_ylim(bb[1] - 2, bb[3] + 2)
        a_.set_aspect("equal")
        a_.set_title(f"board {title}: h per {tile:g} mm tile", fontsize=10)
        fig.colorbar(pc, ax=a_, label="h (W/m²K)", fraction=0.04)
    sg, ax = meta["sign"], meta["axis"]
    what = (f"the board <-> air loop, converged ({ow['rounds']} rounds)" if loop else
            f"one-way check at the still-air board temperatures (case {ow['case']})")
    fig.suptitle(f"{name}: {what}, air from {'-' if sg > 0 else '+'}{'xy'[ax]}", fontsize=10)
    fig.tight_layout()
    fn = FIG / f"{name}_{'loop_' if loop else ''}hmap.png"
    fig.savefig(fn, dpi=200)
    plt.close(fig)
    print("wrote", fn)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--air", required=True)
    ap.add_argument("--one-way")
    ap.add_argument("--name", default="board")
    a = ap.parse_args()
    section(Path(a.air), a.name)
    if a.one_way:
        hmap(Path(a.air), Path(a.one_way), a.name)
