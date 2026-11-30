"""Images for the AN-1520 study and its slide deck (after study.py).

    python case_studies/ti_an1520_htssop/tools/render_results.py

package_section.png    true-scale section of the package on the board, with dimensions
boards.png             top copper of the six Table 2 boards
board_detail.png       dog bone, hatch and inner planes, close up
stackup.png            the 4-layer stack-up and vias (schematic, not to scale)
boundaries.png         boundary conditions (schematic)
mesh.png               mesh: section through the package coloured by material, top view
heat_real2.png         Real#2 temperature: top, bottom, section (base case "surf")
heat_ideal_vs_jedec.png  Ideal against modified JEDEC, same colour scale
heat_package.png       close-up section through the package: die hotspot, heat paths
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE.parents[1]))
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch, PathPatch, Rectangle  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from matplotlib.tri import Triangulation  # noqa: E402

from kitherm import kicad, results  # noqa: E402

CMAP = "inferno"
W, H = 2.65 * 25.4, 3.4 * 25.4
CX, CY = 100 + W / 2, 100 + H / 2
CASE = "surf"
NAMES = {"ideal": "Ideal", "real1": "Real#1", "real2": "Real#2", "real3": "Real#3 (solder resist)",
         "jedec_mod": "Modified JEDEC", "old2l": "Old 2-layer"}
MEAS = {"ideal": 25.5, "real1": 27.7, "real2": 26.3, "real3": 25.0, "jedec_mod": 30.3, "old2l": 43.4}
CU, FR4, PLANE2 = "#c87a2c", "#2f5d3a", "#9a5f22"
MAT_COL = {"copper": "#c87a2c", "FR4": "#5f8f63", "via": "#e0a040", "solder": "#9e9e9e", "mould": "#37474f",
           "leadframe": "#cfcab8", "die attach": "#fdd835", "die": "#e53935"}


def board(name):
    return kicad.load_board(HERE / f"an1520_{name}.kicad_pcb")


def zone_patch(z, **kw):
    o, hs = kicad.unfracture(z.pts)
    verts, codes = [], []
    sgn = kicad.poly_area(o) > 0
    for i, ring in enumerate([o] + hs):
        if i and (kicad.poly_area(ring) > 0) == sgn:
            ring = ring[::-1]
        verts += list(ring) + [ring[0]]
        codes += [MPath.MOVETO] + [MPath.LINETO] * (len(ring) - 1) + [MPath.CLOSEPOLY]
    return PathPatch(MPath(verts, codes), **kw)


def draw_layer(ax, B, layer, pads=True):
    ax.add_patch(Rectangle((100, 100), W, H, fc=FR4, ec="#222", lw=0.6))
    for z in B.zones:
        if z.layer == layer:
            col = PLANE2 if z.net in ("HATCH", "VCC") else CU
            ax.add_patch(zone_patch(z, fc=col, ec="none"))
    if pads and layer == "F.Cu":
        for fp in B.footprints:
            for p in fp.pads:
                if "F.Cu" in p.layers:
                    for poly in kicad.pad_polygons(p):
                        ax.add_patch(plt.Polygon(poly, closed=True, fc="#e8bd3d", ec="#333", lw=0.25))
    for v in B.vias:
        ax.add_patch(Circle((v.x, v.y), v.drill / 2, fc="white", ec="none"))


def frame(ax, lim=None):
    ax.set_aspect("equal")
    ax.set_xticks([]), ax.set_yticks([])
    x0, x1, y0, y1 = lim or (99, 100 + W + 1, 100 + H + 1, 99)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)


def material_of(name, rows):
    if name.startswith("cu_"):
        return "copper"
    if name.startswith("diel_"):
        return "FR4"
    if name.startswith("via_"):
        return "via"
    if name.startswith("att_"):
        return "solder"
    if name.startswith("src_"):
        rid = name.split("_")[-1]
        m = rows.get(rid, "")
        for k in ("die attach", "die", "mould", "leadframe"):
            if k in m:
                return k
    return "FR4"


# ---------------------------------------------------------------- set-up pictures
def boards_png():
    fig, axs = plt.subplots(2, 3, figsize=(13, 10.5), dpi=150)
    for ax, b in zip(axs.flat, NAMES):
        B = board(b)
        draw_layer(ax, B, "F.Cu" if b != "old2l" else "B.Cu")
        frame(ax)
        side = "top copper" if b != "old2l" else "bottom copper (2 in square)"
        ax.set_title(f"{NAMES[b]}: {side}, {len(B.vias)} vias\nmeasured θJA {MEAS[b]} °C/W", fontsize=10)
    fig.suptitle("The six AN-1520 test boards (Table 1, Fig. 2), 2.65 × 3.4 in, LM2652 at the centre", fontsize=12)
    fig.tight_layout()
    fig.savefig(HERE / "boards.png")
    plt.close(fig)


def detail_png():
    lim = (CX - 13, CX + 13, CY + 17, CY - 17)
    fig, axs = plt.subplots(2, 3, figsize=(13, 10.5), dpi=150)
    for ax, (b, lay, t) in zip(axs.flat, [
            ("real1", "F.Cu", "Real#1: dog bone 0.066 in², 6 dog-bone vias"),
            ("real2", "F.Cu", "Real#2: dog bone 0.133 in², 12 dog-bone vias"),
            ("real2_float", "F.Cu", "check: hatch floating (dark), not connected"),
            ("jedec_mod", "F.Cu", "Modified JEDEC: only the pad landing"),
            ("real2", "In1.Cu", "Layer 2: GND plane, tied to all vias"),
            ("real2", "In2.Cu", "Layer 3: VCC plane, clearance at the vias")]):
        draw_layer(ax, board(b), lay)
        frame(ax, lim)
        ax.set_title(t, fontsize=10)
    fig.suptitle("Close up: 15 DAP vias of 0.2 mm under the 2.85 × 5.4 mm pad; dog-bone vias 0.46 mm; "
                 "50 % cross-hatch (4 mm grid)", fontsize=11.5)
    fig.tight_layout()
    fig.savefig(HERE / "board_detail.png")
    plt.close(fig)


def package_section_png():
    """True-scale x-z section through the package centre (y = 0)."""
    fig, ax = plt.subplots(figsize=(12, 4.6), dpi=150)
    z = 0.0
    lay = [("B.Cu 2 oz", 0.07, "copper"), ("FR4 0.2", 0.2, "FR4"), ("In2 VCC 1 oz", 0.035, "copper"),
           ("FR4 core 1.0", 1.6 - 6 * 0.035 - 0.4, "FR4"), ("In1 GND 1 oz", 0.035, "copper"), ("FR4 0.2", 0.2, "FR4"),
           ("F.Cu 2 oz", 0.07, "copper")]
    mids = []
    for name, t, m in lay:
        ax.add_patch(Rectangle((-7, z), 14, t, fc=MAT_COL[m], ec="none"))
        mids.append((name, z + t / 2))
        z += t
    for (name, zm), yl in zip(mids[::-1], np.linspace(1.85, -0.2, len(mids))):
        ax.annotate(name, (6.9, zm), (7.6, yl), fontsize=7.5, va="center",
                    arrowprops=dict(arrowstyle="-", lw=0.5, color="#555"))
    top = z
    for x in (-0.9, 0.0, 0.9):                    # DAP vias (a row of 3 across the pad)
        ax.add_patch(Rectangle((x - 0.1, 0), 0.2, top, fc=MAT_COL["via"], ec="#7a5a10", lw=0.4))
    ax.add_patch(Rectangle((-1.425, top), 2.85, 0.05, fc=MAT_COL["solder"], ec="none"))   # solder under the pad
    b = top + 0.05
    ax.add_patch(Rectangle((-2.2, b + 0.1), 4.4, 1.1, fc=MAT_COL["mould"], ec="#222", lw=0.5))
    ax.add_patch(Rectangle((-1.425, b), 2.85, 0.25, fc=MAT_COL["leadframe"], ec="#555", lw=0.4))
    ax.add_patch(Rectangle((-1.0, b + 0.25), 2.0, 0.025, fc=MAT_COL["die attach"], ec="none"))
    ax.add_patch(Rectangle((-1.0, b + 0.275), 2.0, 0.25, fc=MAT_COL["die"], ec="#7f0000", lw=0.4))
    for s in (-1, 1):                              # gull-wing leads, schematic
        xs = np.array([2.2, 2.55, 2.75, 3.2]) * s
        ax.plot(xs, [b + 0.65, b + 0.65, b + 0.05, b + 0.05], color="#9e9a88", lw=3, solid_capstyle="butt")
        ax.add_patch(Rectangle((min(2.6 * s, 3.3 * s), top), 0.7, 0.05, fc=MAT_COL["solder"], ec="none"))
        ax.add_patch(Rectangle((min(2.4 * s, 3.4 * s), top - 0.07), 1.0, 0.07, fc=MAT_COL["copper"], ec="none"))
    ax.text(0, b + 0.95, "mould k 0.92", ha="center", va="center", fontsize=8, color="w")
    a = dict(arrowstyle="-", lw=0.6)
    ax.annotate("die 2.0 × 3.6 × 0.25 mm, Si k 111: 2 W", (0.3, b + 0.45), (3.0, 2.95), fontsize=8, arrowprops=a)
    ax.annotate("die attach 25 µm, k 1.1", (0.8, b + 0.262), (3.6, 2.6), fontsize=8, arrowprops=a)
    ax.annotate("solder 50 µm, k 57.3", (1.3, top + 0.025), (3.9, 2.25), fontsize=8, arrowprops=a)
    ax.annotate("paddle / exposed pad 2.85 × 5.4 mm, k 370", (-1.2, b + 0.12), (-6.9, 2.95), fontsize=8,
                arrowprops=a)
    ax.annotate("gull-wing leads (KiCad model), k 370", (-2.65, b + 0.4), (-6.9, 2.6), fontsize=8, arrowprops=a)
    ax.annotate("thermal vias 0.2 mm, 25 µm plating", (0.9, 0.6), (-6.9, -0.4), fontsize=8, arrowprops=a)
    ax.set_xlim(-7, 9.6)
    ax.set_ylim(-0.6, 3.2)
    ax.set_aspect("equal")
    ax.set_xlabel("x (mm)", fontsize=8)
    ax.tick_params(labelsize=7)
    ax.set_title("LM2652 on the 4-layer board: section through the package centre, true scale", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "package_section.png")
    plt.close(fig)


def stackup_png():
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=150)
    rows = [("F.Cu", "top: dog bone + hatch, 2 oz (70 µm)", 0.6, "copper"),
            ("prepreg", "FR4 0.2 mm, k 0.35", 1.0, "FR4"),
            ("In1.Cu", "GND plane, 1 oz, all vias tied in", 0.45, "copper"),
            ("core", "FR4 1.0 mm", 2.0, "FR4"),
            ("In2.Cu", "VCC plane, 1 oz, clearance at vias", 0.45, "copper"),
            ("prepreg", "FR4 0.2 mm", 1.0, "FR4"),
            ("B.Cu", "bottom: dog bone + hatch, 2 oz", 0.6, "copper")]
    y = 0
    ys = {}
    for name, txt, t, m in rows[::-1]:
        ax.add_patch(Rectangle((0, y), 10, t, fc=MAT_COL[m], ec="#333", lw=0.4))
        ax.text(10.3, y + t / 2, f"{name}: {txt}", va="center", fontsize=9)
        ys[name] = (y, y + t)
        y += t
    top = y
    for x in (3.0, 4.0, 5.0, 6.0, 7.0):
        ax.add_patch(Rectangle((x - 0.12, 0), 0.24, top, fc=MAT_COL["via"], ec="#7a5a10", lw=0.4))
    ax.add_patch(Rectangle((8.7, 0), 0.45, top, fc=MAT_COL["via"], ec="#7a5a10", lw=0.4))
    lo, hi = ys["In2.Cu"]
    for x in (3.0, 4.0, 5.0, 6.0, 7.0, 8.925):
        ax.add_patch(Rectangle((x - 0.3, lo), 0.6, hi - lo, fc=MAT_COL["FR4"], ec="none"))
        ax.add_patch(Rectangle((x - 0.12, lo), 0.24, hi - lo, fc=MAT_COL["via"], ec="none"))
    ax.add_patch(Rectangle((2.4, top), 5.2, 0.25, fc=MAT_COL["solder"], ec="none"))
    ax.add_patch(Rectangle((1.5, top + 0.25), 7.0, 1.6, fc=MAT_COL["mould"], ec="#222"))
    ax.add_patch(Rectangle((2.4, top + 0.25), 5.2, 0.4, fc=MAT_COL["leadframe"], ec="#555", lw=0.4))
    ax.add_patch(Rectangle((3.2, top + 0.7), 3.6, 0.35, fc=MAT_COL["die"], ec="#7f0000", lw=0.4))
    ax.text(5, top + 1.35, "LM2652 28L e-TSSOP (KiCad model + die)", ha="center", color="w", fontsize=9)
    ax.text(5, -0.55, "15 DAP vias 0.2 mm under the pad", ha="center", fontsize=9)
    ax.text(8.925, -0.55, "dog-bone via 0.46 mm", ha="center", fontsize=9)
    ax.set_xlim(-0.5, 21)
    ax.set_ylim(-1.0, top + 2.3)
    ax.axis("off")
    ax.set_title("4-layer stack-up, 1.6 mm, 2 / 1 / 1 / 2 oz (schematic, not to scale)", fontsize=11)
    fig.tight_layout()
    fig.savefig(HERE / "stackup.png")
    plt.close(fig)


def boundaries_png():
    fig, ax = plt.subplots(figsize=(12, 5.6), dpi=150)
    ax.add_patch(Rectangle((0, 0), 12, 0.7, fc=MAT_COL["FR4"], ec="#222"))
    for x0, x1 in ((0.3, 4.6), (7.4, 11.7)):            # copper on top and bottom (patches)
        ax.add_patch(Rectangle((x0, 0.7), x1 - x0, 0.08, fc=CU, ec="none"))
        ax.add_patch(Rectangle((x0, -0.08), x1 - x0, 0.08, fc=CU, ec="none"))
    ax.add_patch(Rectangle((5.0, 0.78), 2.0, 0.55, fc=MAT_COL["mould"], ec="#222"))
    ax.add_patch(Rectangle((5.6, 0.84), 0.8, 0.12, fc=MAT_COL["die"], ec="none"))
    ax.text(6.0, 2.3, "2 W in the die", ha="center", fontsize=10, color="#b71c1c", weight="bold")
    arr = dict(arrowstyle="-|>", lw=1.6, mutation_scale=14)
    for x in (1.5, 3.5, 9.0, 11.0):
        ax.add_patch(FancyArrowPatch((x, 0.95), (x, 1.75), color="#1e88e5", **arr))
        ax.add_patch(FancyArrowPatch((x, -0.25), (x, -0.95), color="#1e88e5", **arr))
    ax.add_patch(FancyArrowPatch((6.0, 1.45), (6.0, 2.15), color="#1e88e5", **arr))
    for x in (-0.15, 12.15):
        ax.add_patch(FancyArrowPatch((x, 0.35), (x + (-0.8 if x < 1 else 0.8), 0.35), color="#1e88e5", **arr))
    for x in (2.5, 10.0):
        xs = np.linspace(0, 0.8, 40)
        ax.plot(x + 0.15 * np.sin(xs * 25), 0.9 + xs, color="#e65100", lw=1.2)
        ax.plot(x + 0.15 * np.sin(xs * 25), -0.2 - xs, color="#e65100", lw=1.2)
    ax.text(1.0, 2.0, "up-facing: h 7.2 W/m²K\n(natural convection at the solved ~15 K board rise)", fontsize=9,
            color="#1565c0")
    ax.text(1.0, -1.5, "down-facing: h 3.6 W/m²K", fontsize=9, color="#1565c0")
    ax.text(12.3, 0.9, "edges: h 7.2", fontsize=9, color="#1565c0")
    ax.text(7.6, 2.0, "radiation to 25 °C:\ncopper / HASL ε 0.15 · bare FR4 ε 0.9\nsolder resist (Real#3) ε 0.9 · "
            "package ε 0.7", fontsize=9, color="#bf360c")
    ax.text(6.0, -1.5, "ambient 25 °C, still air (JESD51-2)", ha="center", fontsize=9)
    ax.set_xlim(-1.5, 15.5)
    ax.set_ylim(-1.9, 2.8)
    ax.axis("off")
    ax.set_title("Boundary conditions, base case (schematic)", fontsize=11)
    fig.tight_layout()
    fig.savefig(HERE / "boundaries.png")
    plt.close(fig)


# ---------------------------------------------------------------- results pictures
def case(b):
    return results.Case(HERE / "thermal_sim" / f"an1520_{b}", CASE)


def surf(ax, c, side, vmin, vmax, lim=None):
    v = c.surface_view(side)
    xy = np.asarray(v["xy"]).reshape(-1, 2)
    tri = Triangulation(xy[:, 0], xy[:, 1], np.arange(len(xy)).reshape(-1, 3))
    m = ax.tripcolor(tri, np.asarray(v["T"]), shading="gouraud", cmap=CMAP, vmin=vmin, vmax=vmax, rasterized=True)
    x0, x1, y0, y1 = lim or (100, 100 + W, 100 + H, 100)
    ax.set_xlim(x0, x1) if side == "top" else ax.set_xlim(x1, x0)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.tick_params(labelsize=7)
    return m


def section(ax, c, axis, pos, vmin, vmax, xlim, zlim, edges=False):
    v = c.slice_view(axis, pos)
    polys = [np.asarray(p).reshape(-1, 2) for p in v["polys"]]
    pc = PolyCollection(polys, array=np.asarray([float(np.mean(t)) for t in v["T"]]), cmap=CMAP,
                        edgecolors="k" if edges else "face", linewidths=0.15 if edges else 0.2)
    pc.set_clim(vmin, vmax)
    ax.add_collection(pc)
    ax.set_xlim(*xlim)
    ax.set_ylim(*zlim)
    ax.tick_params(labelsize=7)
    return pc


def heat_real2_png():
    c = case("real2")
    vmin, vmax = float(c.temp.min()), float(c.temp.max())
    fig = plt.figure(figsize=(12, 7.4), dpi=150)
    gs = fig.add_gridspec(2, 2, height_ratios=[2.0, 1])
    a1, a2, a3 = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, :])
    m = surf(a1, c, "top", vmin, vmax)
    surf(a2, c, "bottom", vmin, vmax)
    a1.set_title("top surface", fontsize=9)
    a2.set_title("bottom surface, seen from below", fontsize=9)
    section(a3, c, "y", CX, vmin, vmax, (CY - 14, CY + 14), (-0.1, 2.9))
    a3.set_aspect(2.0)
    a3.set_title("section along the package and dog bone (z × 2)", fontsize=9)
    a3.set_xlabel("y (mm)", fontsize=8)
    cb = fig.colorbar(m, ax=[a1, a2, a3], shrink=0.8, pad=0.02)
    cb.set_label("temperature (°C)", fontsize=8)
    fig.suptitle(f"Real#2, 2 W, still air, base case: die {vmax:.1f} °C, θJA {(vmax - 25) / 2:.2f} °C/W "
                 f"(measured 26.3)", fontsize=11)
    fig.savefig(HERE / "heat_real2.png", bbox_inches="tight")
    plt.close(fig)


def heat_ideal_jedec_png():
    cs = {b: case(b) for b in ("ideal", "jedec_mod")}
    vmin = min(float(c.temp.min()) for c in cs.values())
    vmax = max(float(c.temp.max()) for c in cs.values())
    fig, axs = plt.subplots(1, 4, figsize=(18, 6.2), dpi=150)
    m = None
    for j, (b, c) in enumerate(cs.items()):
        m = surf(axs[2 * j], c, "top", vmin, vmax)
        surf(axs[2 * j + 1], c, "bottom", vmin, vmax)
        t = float(c.temp.max())
        axs[2 * j].set_title(f"{NAMES[b]}: top\ndie {t:.1f} °C, θJA {(t - 25) / 2:.1f} (measured {MEAS[b]})",
                             fontsize=10)
        axs[2 * j + 1].set_title(f"{NAMES[b]}: bottom\nseen from below", fontsize=10)
    cb = fig.colorbar(m, ax=axs, shrink=0.8, pad=0.01)
    cb.set_label("temperature (°C)", fontsize=8)
    fig.suptitle("What the outer copper does: full copper (left) spreads the heat over the board; "
                 "modified JEDEC (right) relies on the inner planes", fontsize=11)
    fig.savefig(HERE / "heat_ideal_vs_jedec.png", bbox_inches="tight")
    plt.close(fig)


def heat_package_png():
    c = case("real2")
    vmax = float(c.temp.max())
    vmin = vmax - 22
    fig, axs = plt.subplots(2, 1, figsize=(12, 7.6), dpi=150)
    pc = section(axs[0], c, "x", CY, vmin, vmax, (CX - 6, CX + 6), (-0.05, 2.9))
    axs[0].set_aspect("equal")
    axs[0].set_title("across the package (through the die, leads both sides)", fontsize=9.5)
    axs[0].set_xlabel("x (mm)", fontsize=8)
    section(axs[1], c, "y", CX, vmin, vmax, (CY - 9, CY + 9), (-0.05, 2.9))
    axs[1].set_aspect("equal")
    axs[1].set_title("along the package (die, paddle, DAP vias, dog-bone vias)", fontsize=9.5)
    axs[1].set_xlabel("y (mm)", fontsize=8)
    cb = fig.colorbar(pc, ax=axs, shrink=0.8, pad=0.02)
    cb.set_label(f"temperature (°C), clipped at {vmin:.0f}", fontsize=8)
    fig.suptitle(f"Inside the package, Real#2: die {vmax:.1f} °C; the heat crosses the die attach into the paddle "
                 "and goes down the vias", fontsize=11)
    fig.savefig(HERE / "heat_package.png", bbox_inches="tight")
    plt.close(fig)


def mesh_png():
    c = case("real2")
    proj = json.loads((HERE / "an1520_real2.thermal.json").read_text())
    rows = {s["id"]: s["material"] for s in proj["sources"][0]["body_model"]["solids"]}
    fig, axs = plt.subplots(2, 1, figsize=(12, 8.2), dpi=150, gridspec_kw=dict(height_ratios=[1, 1.25]))
    for ax, (axis, pos, xl, lab) in zip(axs, [("x", CY, (CX - 6, CX + 6), "x"), ("y", CX, (CY - 13, CY + 13), "y")]):
        v = c.slice_view(axis, pos)
        P = c.X[c.T]
        cidx = 1 if axis == "x" else 0
        val = (c.cy - pos if axis == "x" else pos - c.cx) + 1e-6
        d = P[:, :, cidx] - val
        cross = (d.min(axis=1) < 0) & (d.max(axis=1) > 0)
        bodies = c.body[cross]
        polys = [np.asarray(p).reshape(-1, 2) for p in v["polys"]]
        cols = [MAT_COL[material_of(str(b), rows)] for b in bodies[:len(polys)]]
        ax.add_collection(PolyCollection(polys, facecolors=cols, edgecolors="#111", linewidths=0.12))
        ax.set_xlim(*xl)
        ax.set_ylim(-0.05, 2.9)
        ax.set_aspect("equal" if axis == "x" else 2.0)
        ax.set_xlabel(f"{lab} (mm)", fontsize=8)
        ax.tick_params(labelsize=7)
    axs[0].set_title("across the package", fontsize=9.5)
    axs[1].set_title("along the package (z × 2)", fontsize=9.5)
    handles = [Rectangle((0, 0), 1, 1, color=v) for v in MAT_COL.values()]
    fig.legend(handles, list(MAT_COL), loc="lower center", ncol=8, fontsize=8.5)
    fig.suptitle(f"The mesh: {len(c.T) / 1e3:.0f} k tetrahedra; 0.12 mm in the package, coarser in the board "
                 "(sections coloured by material)", fontsize=11)
    fig.savefig(HERE / "mesh.png", bbox_inches="tight")
    plt.close(fig)


def main():
    which = set(sys.argv[1:])
    for name, fn in [("boards", boards_png), ("detail", detail_png), ("section", package_section_png),
                     ("stackup", stackup_png), ("bc", boundaries_png), ("mesh", mesh_png),
                     ("heat", heat_real2_png), ("ij", heat_ideal_jedec_png), ("pkg", heat_package_png)]:
        if not which or name in which:
            fn()
            print("done", name, flush=True)


if __name__ == "__main__":
    main()
