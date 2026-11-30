"""Picture of the AN-1520 package model (package.png): KiCad's body cut open."""
import json
import sys
from pathlib import Path

import gmsh
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

HERE = Path(__file__).resolve().parent
COL = {"mould": "#37474f", "leadframe": "#c9c7bd", "die attach": "#fdd835", "die": "#e53935"}


def main():
    meta = json.loads((HERE / "package.json").read_text())
    gmsh.initialize(sys.argv[:1])
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.occ.importShapes(str(HERE / "LM2652_HTSSOP28_die.step"))
    gmsh.model.occ.synchronize()
    gmsh.option.setNumber("Mesh.MeshSizeMax", 0.25)
    gmsh.model.mesh.generate(2)
    fig = plt.figure(figsize=(12, 5.5), dpi=150)
    for k, (title, cut) in enumerate((("KiCad model with the die inside", False), ("mould hidden", True))):
        ax = fig.add_subplot(1, 2, k + 1, projection="3d", computed_zorder=False)
        ents = []
        for d, t in gmsh.model.getEntities(3):
            vol = gmsh.model.occ.getMass(3, t)
            ents.append((t, min(meta["solids"], key=lambda r: abs(r["volume_mm3"] - vol))["material"]))
        order = {"leadframe": 0, "die attach": 1, "die": 2, "mould": 3}
        for t, mat in sorted(ents, key=lambda e: order[e[1]]):
            tris = []
            for _, s in gmsh.model.getBoundary([(3, t)], oriented=False):
                _, _, nodes = gmsh.model.mesh.getElements(2, s)
                if not len(nodes):
                    continue
                tags, xyz, _ = gmsh.model.mesh.getNodes(2, s, includeBoundary=True)
                P = dict(zip(tags, xyz.reshape(-1, 3)))
                for tri in nodes[0].reshape(-1, 3):
                    q = [P[n] for n in tri]
                    if cut and mat == "mould":
                        continue
                    tris.append(q)
            if tris:
                ax.add_collection3d(Poly3DCollection(tris, facecolor=COL[mat], edgecolor="none",
                                                     alpha=0.25 if (mat == "mould" and not cut) else 1.0))
        ax.set_xlim(-4, 4), ax.set_ylim(-5, 5), ax.set_zlim(0, 2.5)
        ax.set_box_aspect((8, 10, 2.5))
        ax.view_init(30, -60)
        ax.set_title(title, fontsize=10)
        ax.set_axis_off()
    gmsh.finalize()
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in COL.values()]
    fig.legend(handles, [f"{m} (k {meta['k'][m]:g})" for m in COL], loc="lower center", ncol=4, fontsize=9)
    fig.suptitle("LM2652 28L e-TSSOP: KiCad's HTSSOP-28 STEP, exposed pad trimmed to 2.85 x 5.4 mm, "
                 "die 2.0 x 3.6 mm added", fontsize=10.5)
    fig.savefig(HERE.parent / "package.png", bbox_inches="tight")


if __name__ == "__main__":
    main()
