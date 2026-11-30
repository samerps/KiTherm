"""Images for the AN50019 study (after study.py):

  layouts.png                    the three packages on the 1" copper square (2-layer board, vias)
  heat_LFPAK56_<sub>.png         LFPAK56 temperature maps on each substrate, cold plate
  heat_LFPAK56_fr4_2l_stillair.png  the same board in still air

    python case_studies/nexperia_an50019/tools/render_results.py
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
from matplotlib.patches import Circle, Polygon  # noqa: E402
from matplotlib.tri import Triangulation  # noqa: E402

from kitherm import kicad, results  # noqa: E402

CMAP = "inferno"
OX, OY = 135.0, 100.0
NAMES = {"fr4_1l": "FR4 1-layer", "fr4_2l": "FR4 2-layer", "fr4_4l": "FR4 4-layer", "ims": "IMS"}


def board(pkg, sub):
    return kicad.load_board(HERE / f"an50019_{pkg}_{sub}.kicad_pcb")


def layouts_png():
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.6), dpi=150)
    for ax, pkg in zip(axs, ("LFPAK33", "LFPAK56", "LFPAK88")):
        B = board(pkg, "fr4_2l")
        for z in B.zones:
            if z.layer == "F.Cu":
                ax.add_patch(Polygon(z.pts, closed=True, fc="#c87a2c", ec="none"))
        for fp in B.footprints:
            for p in fp.pads:
                if "F.Cu" in p.layers:
                    for poly in kicad.pad_polygons(p):
                        ax.add_patch(Polygon(poly, closed=True, fc="#e8bd3d" if p.number != "5" else "#d9a03a",
                                             ec="#333", lw=0.4))
        for v in B.vias:
            ax.add_patch(Circle((v.x, v.y), v.drill / 2, fc="white", ec="#333", lw=0.25))
        ax.set_xlim(OX - 14, OX + 14)
        ax.set_ylim(OY + 14, OY - 14)
        ax.set_aspect("equal")
        ax.set_title(f"{pkg}: {len(B.vias)} vias", fontsize=10)
        ax.set_xticks([]), ax.set_yticks([])
    fig.suptitle("AN50019 test boards (2-layer shown): 1\" square of 2 oz copper on every layer, vias 0.3 mm on a "
                 "1.2 mm array; board 70 x 50 mm", fontsize=10)
    fig.tight_layout()
    fig.savefig(HERE / "layouts.png")
    plt.close(fig)


def heat(pkg, sub, case, fname):
    c = results.Case(HERE / "thermal_sim" / f"{pkg}_{sub}", case)
    vmin, vmax = float(c.temp.min()), float(c.temp.max())
    fig = plt.figure(figsize=(10, 6.2), dpi=150)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.7, 1])
    a1, a2, a3 = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, :])
    m = None
    for ax, side in ((a1, "top"), (a2, "bottom")):
        v = c.surface_view(side)
        xy = np.asarray(v["xy"]).reshape(-1, 2)
        tri = Triangulation(xy[:, 0], xy[:, 1], np.arange(len(xy)).reshape(-1, 3))
        m = ax.tripcolor(tri, np.asarray(v["T"]), shading="gouraud", cmap=CMAP, vmin=vmin, vmax=vmax,
                         rasterized=True)
        ax.set_xlim(OX - 35, OX + 35) if side == "top" else ax.set_xlim(OX + 35, OX - 35)
        ax.set_ylim(OY + 25, OY - 25)
        ax.set_aspect("equal")
        ax.set_title("top surface" if side == "top" else "bottom surface, seen from below", fontsize=9)
        ax.tick_params(labelsize=7)
    v = c.slice_view("x", OY)
    polys = [np.asarray(p).reshape(-1, 2) for p in v["polys"]]
    pc = PolyCollection(polys, array=np.asarray([float(np.mean(t)) for t in v["T"]]), cmap=CMAP,
                        edgecolors="face", linewidths=0.2)
    pc.set_clim(vmin, vmax)
    a3.add_collection(pc)
    a3.set_xlim(OX - 20, OX + 20)
    a3.set_ylim(-0.1, 2.9)
    a3.set_aspect(2.0)
    a3.set_title("section through the package (z × 2)", fontsize=9)
    a3.set_xlabel("x (mm)", fontsize=8)
    a3.tick_params(labelsize=7)
    cb = fig.colorbar(m, ax=[a1, a2, a3], shrink=0.8, pad=0.02)
    cb.set_label("temperature (°C)", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    where = "cold plate (25 °C)" if case.startswith("coldplate") else "still air (25 °C)"
    fig.suptitle(f"{pkg} on {NAMES[sub]}, 1 W, {where}: junction {vmax:.2f} °C", fontsize=10)
    fig.savefig(HERE / fname, bbox_inches="tight")
    plt.close(fig)


def main():
    layouts_png()
    for sub in NAMES:
        heat("LFPAK56", sub, "coldplate", f"heat_LFPAK56_{sub}.png")
    heat("LFPAK56", "fr4_2l", "stillair", "heat_LFPAK56_fr4_2l_stillair.png")
    print("done")


if __name__ == "__main__":
    main()
