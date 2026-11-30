"""Images of what was simulated, from the meshes and the baseline solutions:

  copper_L<n>.png   F.Cu and B.Cu as cut through the mesh (MeshPreview.layer)
  heat_L<n>.png     temperature on the top and bottom surfaces, plus a vertical
                    section through the part (same colour scale per layout)

    python case_studies/lm1117_to252/tools/render_results.py   (after study.py)
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE.parents[1]))
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.tri import Triangulation  # noqa: E402

from kitherm import kicad, preview, results  # noqa: E402

LAYOUTS = [1, 3, 6, 9]
CMAP = "inferno"


def copper(n, out):
    mp = preview.MeshPreview(out)
    B = kicad.load_board(HERE / f"lm1117_to252_L{n}.kicad_pcb")
    ol = np.asarray(B.outline[0] + [B.outline[0][0]])
    fig, axs = plt.subplots(1, 2, figsize=(8, 3.6), dpi=150)
    for ax in axs:
        ax.fill(ol[:, 0], ol[:, 1], color="#e4efe2", zorder=0)
        ax.plot(ol[:, 0], ol[:, 1], color="#333", lw=0.8, zorder=3)
        ax.set_xlim(ol[:, 0].min() - 1, ol[:, 0].max() + 1)
        ax.set_ylim(ol[:, 1].max() + 1, ol[:, 1].min() - 1)
        ax.set_aspect("equal")
        ax.tick_params(labelsize=7)
        ax.set_xlabel("x (mm)", fontsize=8)
    for ax, name in zip(axs, ("F.Cu", "B.Cu")):
        try:
            f, meta = mp.layer(name, vias=False)
        except ValueError:                    # no copper on this layer (layout 1: pads only)
            ax.text(0.5, 0.5, f"no copper on {name}", ha="center", va="center", transform=ax.transAxes)
            ax.set_title(name, fontsize=10)
            continue
        img = plt.imread(f)
        if img.shape[-1] == 3:                # make the background transparent over the board fill
            white = (img > 0.97).all(axis=-1)
            img = np.dstack([img, (~white).astype(img.dtype)])
        x0, y0, x1, y1 = meta["bounds"][:4]
        ax.imshow(img, extent=(x0, x1, y1, y0), zorder=1)
        ax.set_title(f"{name} {'(device side)' if name == 'F.Cu' else '(far side)'}", fontsize=10)
        ax.set_xlabel("x (mm)", fontsize=8)
        ax.tick_params(labelsize=7)
    axs[0].set_ylabel("y (mm)", fontsize=8)
    fig.suptitle(f"Layout {n}: copper as meshed (cut through the middle of each copper layer)", fontsize=10)
    fig.tight_layout()
    fig.savefig(HERE / f"copper_L{n}.png")
    plt.close(fig)


def surface(ax, case, side, vmin, vmax):
    v = case.surface_view(side)
    xy = np.asarray(v["xy"]).reshape(-1, 2)
    T = np.asarray(v["T"])
    tri = Triangulation(xy[:, 0], xy[:, 1], np.arange(len(xy)).reshape(-1, 3))
    m = ax.tripcolor(tri, T, shading="gouraud", cmap=CMAP, vmin=vmin, vmax=vmax, rasterized=True)
    ax.set_aspect("equal")
    ax.invert_yaxis()
    if side == "bottom":
        ax.invert_xaxis()                     # seen from below
    ax.set_title(f"{side} surface" + (" (seen from below)" if side == "bottom" else ""), fontsize=9)
    ax.tick_params(labelsize=7)
    return m


def section(ax, case, y, vmin, vmax):
    v = case.slice_view("x", y)
    polys = [np.asarray(p).reshape(-1, 2) for p in v["polys"]]
    temps = [float(np.mean(t)) for t in v["T"]]
    pc = PolyCollection(polys, array=np.asarray(temps), cmap=CMAP, edgecolors="face", linewidths=0.2)
    pc.set_clim(vmin, vmax)
    ax.add_collection(pc)
    ax.autoscale()
    ax.set_aspect(2.0)
    ax.set_title(f"section at y = {y:.1f} mm through the part (z × 2)", fontsize=9)
    ax.set_xlabel("x (mm)", fontsize=8)
    ax.set_ylabel("z (mm)", fontsize=8)
    ax.tick_params(labelsize=7)


def heat(n, out):
    case = results.Case(out, "baseline")
    vmin, vmax = float(case.temp.min()), float(case.temp.max())
    B = kicad.load_board(HERE / f"lm1117_to252_L{n}.kicad_pcb")
    u1 = B.footprint("U1")
    fig = plt.figure(figsize=(9, 6.2), dpi=150)
    gs = fig.add_gridspec(2, 2, height_ratios=[2.2, 1])
    a1, a2, a3 = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, :])
    m = surface(a1, case, "top", vmin, vmax)
    surface(a2, case, "bottom", vmin, vmax)
    section(a3, case, u1.y, vmin, vmax)
    cb = fig.colorbar(m, ax=[a1, a2, a3], shrink=0.8, pad=0.02)
    cb.set_label("temperature (°C)", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    fig.suptitle(f"Layout {n}: 1 W, still air at 25 °C — Tmax {vmax:.1f} °C, board min {vmin:.1f} °C", fontsize=10)
    fig.savefig(HERE / f"heat_L{n}.png", bbox_inches="tight")
    plt.close(fig)


def main():
    for n in LAYOUTS:
        out = HERE / "thermal_sim" / f"L{n}"
        copper(n, out)
        heat(n, out)
        print(f"L{n}: copper_L{n}.png heat_L{n}.png")


if __name__ == "__main__":
    main()
