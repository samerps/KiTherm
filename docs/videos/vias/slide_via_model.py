"""The vias video's summary slide: how a via is modelled (one solid prism per via, and the two ways to find its k).

    python docs/videos/vias/slide_via_model.py [out.png]

Writes docs/videos/vias/slide_via_model.png (1920x1080), which story.py's SLIDES shows full screen while the
recording holds still. The two 3D cells are drawn as in case_studies/via_validation/axisym_plots.py (fig_prism3d).
The k values are the buck DC-DC board's 0.3 mm vias (take 5: area formula 121.6, 2D cell 125.6 W/mK).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                     # noqa: E402
import numpy as np                                  # noqa: E402
from matplotlib import font_manager                 # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

HERE = Path(__file__).resolve().parent
FONTS = Path("/usr/share/fonts/opentype/inter")
for f in ("InterDisplay-Bold.otf", "InterDisplay-Medium.otf", "InterDisplay-SemiBold.otf", "InterDisplay-ExtraBold.otf"):
    if (FONTS / f).exists():
        font_manager.fontManager.addfont(str(FONTS / f))
plt.rcParams.update({"font.family": "Inter Display", "mathtext.fontset": "custom", "mathtext.rm": "Inter Display",
                     "mathtext.it": "Inter Display:italic", "mathtext.bf": "Inter Display:bold"})

# the house colours (docs/videos/tools/brand.py)
NAVY, PANEL, ORANGE, AMBER, SLATE, WHITE = "#0b1220", "#141d30", "#f97316", "#fbbf24", "#94a3b8", "#f8fafc"
CU, BARREL, FR4, VIA = "#c97b2b", "#8a4b14", "#4ca34c", "#e8a24a"

# the board's via: 0.3 mm drill, 25 um plating, 1.6 mm board; a p x p cell of a via field
P, H, T, DRILL, PLATING = 1.0, 1.6, 0.035, 0.3, 0.025
K_AREA, K_2D = 121.6, 125.6


def cell(ax, model):
    ro, ri = DRILL / 2, DRILL / 2 - PLATING
    r8 = ro * math.sqrt(math.pi / (2 * math.sqrt(2)))      # the octagon with the drill's area (model.py)
    ang = np.radians(22.5 + 45 * np.arange(8))
    oc = np.c_[P / 2 + r8 * np.cos(ang), P / 2 + r8 * np.sin(ang)]

    def box(z0, z1, col, alpha, ec="none"):
        q = np.array([[0, 0], [P, 0], [P, P], [0, P]])
        faces = [[(*q[i], z0), (*q[(i + 1) % 4], z0), (*q[(i + 1) % 4], z1), (*q[i], z1)] for i in range(4)]
        faces += [[(*x, z0) for x in q], [(*x, z1) for x in q]]
        ax.add_collection3d(Poly3DCollection(faces, fc=col, alpha=alpha, ec=ec, lw=0.4))

    ax.computed_zorder = False                              # the via drawn over the translucent layers
    box(0, T, CU, 0.55)
    box(H - T, H, CU, 0.55)
    box(T, H - T, FR4, 0.10, ec="#4ca34c")
    if model == "prism":
        faces = [[(*oc[i], 0), (*oc[(i + 1) % 8], 0), (*oc[(i + 1) % 8], H), (*oc[i], H)] for i in range(8)]
        faces += [[(*x, H) for x in oc]]
        ax.add_collection3d(Poly3DCollection(faces, fc=VIA, ec="#7a4a12", lw=0.8, alpha=1))
    else:                                                   # the barrel, cut open so the empty core shows
        th = np.linspace(np.radians(-13), np.radians(257), 60)
        for r in (ro, ri):
            tt, zz = np.meshgrid(th, [0, H])
            ax.plot_surface(P / 2 + r * np.cos(tt), P / 2 + r * np.sin(tt), zz, color=BARREL, lw=0, shade=True)
        tt, rr = np.meshgrid(th, [ri, ro])
        ax.plot_surface(P / 2 + rr * np.cos(tt), P / 2 + rr * np.sin(tt), np.full_like(tt, H), color=BARREL, lw=0)
        for a in (np.radians(-13), np.radians(257)):
            rr, zz = np.meshgrid([ri, ro], [0, H])
            ax.plot_surface(P / 2 + rr * np.cos(a), P / 2 + rr * np.sin(a), zz, color=CU, lw=0, shade=False)
    ax.set_xlim(0, P); ax.set_ylim(0, P); ax.set_zlim(0, H)
    ax.set_box_aspect((P, P, H))
    ax.view_init(elev=18, azim=-58)
    ax.set_axis_off()
    ax.patch.set_alpha(0)


def card(fig, x, y, w, h, edge):
    fig.patches.append(matplotlib.patches.FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012", transform=fig.transFigure,
        fc=PANEL, ec=edge, lw=2.2, zorder=-5))


def main(out: Path):
    fig = plt.figure(figsize=(19.2, 10.8), dpi=100, facecolor=NAVY)
    tx = lambda x, y, s, **k: fig.text(x, y, s, **k)        # noqa: E731
    tx(0.045, 0.905, "HOW A VIA IS MODELLED", color=ORANGE, fontsize=22, weight="bold")
    tx(0.045, 0.835, "One solid prism per via. Only its conductivity changes.", color=WHITE, fontsize=40,
       weight="bold")

    # left: the real via and KiTherm's via
    card(fig, 0.045, 0.12, 0.455, 0.66, "#26324a")
    for k, (model, head, sub) in enumerate((("ref", "The real via", "a copper barrel, 25 µm thick\naround an empty hole"),
                                            ("prism", "In KiTherm", "a solid 8-sided prism\nwith the drill's area"))):
        x0 = 0.06 + k * 0.225
        ax = fig.add_axes([x0, 0.25, 0.2, 0.44], projection="3d", zorder=2)
        cell(ax, model)
        tx(x0 + 0.1, 0.715, head, color=WHITE if k == 0 else AMBER, fontsize=27, weight="bold", ha="center")
        tx(x0 + 0.1, 0.195, sub, color=SLATE, fontsize=19, ha="center", va="top", linespacing=1.35)
    tx(0.2725, 0.47, "→", color=ORANGE, fontsize=54, weight="bold", ha="center", va="center")

    # right: the two ways to find the prism's k, and Auto
    X, Wd = 0.53, 0.425
    tx(X, 0.735, "Two ways to find the prism's k", color=WHITE, fontsize=29, weight="bold")
    card(fig, X, 0.47, Wd, 0.235, "#eb6834")
    tx(X + 0.02, 0.665, "1  Area formula", color="#ff9a5c", fontsize=25, weight="bold")
    tx(X + 0.02, 0.6, r"$k = (k_{Cu}\,A_{barrel} + k_{fill}\,A_{core})\;/\;A_{drill}$", color=WHITE, fontsize=27)
    tx(X + 0.02, 0.535, "The barrel's copper spread over the drill. Instant.", color=SLATE, fontsize=19)
    tx(X + Wd - 0.02, 0.665, f"{K_AREA:.1f} W/mK", color=WHITE, fontsize=24, weight="bold", ha="right")
    tx(X + 0.02, 0.495, "here: 0.3 mm via, 25 µm plating", color=SLATE, fontsize=16)

    card(fig, X, 0.235, Wd, 0.215, "#8b7cf0")
    tx(X + 0.02, 0.41, "2  2D cell", color="#b3a8ff", fontsize=25, weight="bold")
    tx(X + Wd - 0.02, 0.41, f"{K_2D:.1f} W/mK", color=WHITE, fontsize=24, weight="bold", ha="right")
    tx(X + 0.02, 0.37, "The real barrel, planes, pad and fill as an r–z cell,\nsolved in Elmer. The prism's k is then set\n"
       "to carry the same heat.", color=SLATE, fontsize=19, va="top", linespacing=1.4)

    tx(X, 0.175, "Auto", color=AMBER, fontsize=23, weight="bold", va="top")
    tx(X + 0.06, 0.172, "picks per via type: the 2D cell for blind, buried and micro vias,\n"
       "or vias with options set; the area formula for plain through vias,\nwhere the two agree.",
       color=WHITE, fontsize=18, va="top", linespacing=1.4)
    tx(0.045, 0.05, "More in Case Studies & Educational: “Via model validation” and “2D axisymmetric via cells”",
       color=SLATE, fontsize=16)
    fig.savefig(out, dpi=100, facecolor=NAVY)
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "slide_via_model.png")
