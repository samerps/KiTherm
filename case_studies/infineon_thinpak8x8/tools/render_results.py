"""Images for the ThinPAK 8x8 study (after study.py):

  layouts.png       the ten boards as kitherm reads them (copper, pads, vias)
  copper_L<n>.png   F.Cu and B.Cu cut through the mesh, vias marked (variants 1, 3, 6)
  heat_L<n>.png     top / bottom surface temperature and a section through the die

    python case_studies/infineon_thinpak8x8/tools/render_results.py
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

from kitherm import kicad, preview, results  # noqa: E402

DETAIL = [1, 3, 6]
CMAP = "inferno"
VIEW = (106, 88, 134, 108)       # board mm window around the device (x0, y0, x1, y1)


def board(n):
    return kicad.load_board(HERE / f"thinpak8x8_V{n}.kicad_pcb")


def draw_board(ax, B, title):
    for z in B.zones:
        if z.layer == "F.Cu":
            ax.add_patch(Polygon(z.pts, closed=True, fc="#c87a2c", ec="none"))
    for fp in B.footprints:
        for p in fp.pads:
            for poly in kicad.pad_polygons(p):
                ax.add_patch(Polygon(poly, closed=True, fc="#e8bd3d" if p.number != "D" else "#d9a03a",
                                     ec="#333", lw=0.4))
    for v in B.vias:
        ax.add_patch(Circle((v.x, v.y), v.drill / 2, fc="white", ec="#333", lw=0.3))
    ax.set_xlim(VIEW[0], VIEW[2])
    ax.set_ylim(VIEW[3], VIEW[1])
    ax.set_aspect("equal")
    ax.set_xticks([]), ax.set_yticks([])
    ax.set_title(title, fontsize=9)


def layouts_png():
    fig, axs = plt.subplots(2, 5, figsize=(14, 5.2), dpi=150)
    for n, ax in zip(range(1, 11), axs.ravel()):
        B = board(n)
        draw_board(ax, B, f"Variant {n}: {len(B.vias)} vias")
    fig.suptitle("ThinPAK 8x8 via variants as generated (Table 3): drain land and pins, 0.3 mm vias, "
                 "the same copper on all four layers", fontsize=10)
    fig.tight_layout()
    fig.savefig(HERE / "layouts.png")
    plt.close(fig)


def copper(n, out):
    mp = preview.MeshPreview(out)
    fig, axs = plt.subplots(1, 2, figsize=(9, 3.8), dpi=150)
    for ax, name in zip(axs, ("F.Cu", "In1.Cu")):
        f, meta = mp.layer(name, vias=True)
        img = plt.imread(f)
        if img.shape[-1] == 3:
            white = (img > 0.97).all(axis=-1)
            img = np.dstack([img, (~white).astype(img.dtype)])
        x0, y0, x1, y1 = meta["bounds"][:4]
        ax.imshow(img, extent=(x0, x1, y1, y0))
        ax.set_xlim(VIEW[0], VIEW[2])
        ax.set_ylim(VIEW[3], VIEW[1])
        ax.set_title(f"{name} as meshed (vias as magenta rings)", fontsize=9)
        ax.tick_params(labelsize=7)
        ax.set_xlabel("x (mm)", fontsize=8)
    axs[0].set_ylabel("y (mm)", fontsize=8)
    fig.suptitle(f"Variant {n}: copper cut through the middle of each copper layer", fontsize=10)
    fig.tight_layout()
    fig.savefig(HERE / f"copper_V{n}.png")
    plt.close(fig)


def surface(ax, case, side, vmin, vmax):
    v = case.surface_view(side)
    xy = np.asarray(v["xy"]).reshape(-1, 2)
    tri = Triangulation(xy[:, 0], xy[:, 1], np.arange(len(xy)).reshape(-1, 3))
    m = ax.tripcolor(tri, np.asarray(v["T"]), shading="gouraud", cmap=CMAP, vmin=vmin, vmax=vmax, rasterized=True)
    ax.set_xlim(VIEW[0], VIEW[2])
    ax.set_ylim(VIEW[3], VIEW[1])
    if side == "bottom":
        ax.set_xlim(VIEW[2], VIEW[0])
    ax.set_aspect("equal")
    ax.set_title("top surface (package and board)" if side == "top" else "bottom surface, seen from below (TIM side)",
                 fontsize=9)
    ax.tick_params(labelsize=7)
    return m


def heat(n, out):
    case = results.Case(out, "baseline")
    vmin, vmax = float(case.temp.min()), float(case.temp.max())
    q1 = board(n).footprint("U1")
    fig = plt.figure(figsize=(9.5, 6.4), dpi=150)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.6, 1])
    a1, a2, a3 = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, :])
    m = surface(a1, case, "top", vmin, vmax)
    surface(a2, case, "bottom", vmin, vmax)
    v = case.slice_view("x", q1.y)
    polys = [np.asarray(p).reshape(-1, 2) for p in v["polys"]]
    pc = PolyCollection(polys, array=np.asarray([float(np.mean(t)) for t in v["T"]]), cmap=CMAP,
                        edgecolors="face", linewidths=0.2)
    pc.set_clim(vmin, vmax)
    a3.add_collection(pc)
    a3.set_xlim(VIEW[0], VIEW[2])
    a3.set_ylim(-0.1, 2.8)
    a3.set_aspect(2.0)
    a3.set_title(f"section through the package and the via rows at y = {q1.y:.1f} mm (z × 2)", fontsize=9)
    a3.set_xlabel("x (mm)", fontsize=8)
    a3.set_ylabel("z (mm)", fontsize=8)
    a3.tick_params(labelsize=7)
    cb = fig.colorbar(m, ax=[a1, a2, a3], shrink=0.8, pad=0.02)
    cb.set_label("temperature (°C)", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    fig.suptitle(f"Variant {n}: 1 W, Sil-Pad K-10 onto a 25 °C heatsink, package Tmax {vmax:.2f} °C", fontsize=10)
    fig.savefig(HERE / f"heat_V{n}.png", bbox_inches="tight")
    plt.close(fig)


def main():
    layouts_png()
    for n in DETAIL:
        out = HERE / "thermal_sim" / f"V{n}"
        copper(n, out)
        heat(n, out)
        print(f"V{n}: copper_V{n}.png heat_V{n}.png")
    print("layouts.png")


if __name__ == "__main__":
    main()
