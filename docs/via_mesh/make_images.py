"""How via prisms are meshed: counts and pictures from a built mesh.

    python -m kitherm build examples/buck_dcdc/buck_dcdc.thermal.json
    python docs/via_mesh/make_images.py examples/buck_dcdc/thermal_sim

Reads <build>/model.msh and model.json and writes, next to this script:
stats.json (tets per volume group, tets per via, via edge lengths) and three
cuts through the tetrahedra around Q2 (plan_q2.png, via_zoom.png,
section_q2.png), each tet cut by the plane and coloured by its volume group.
Needs gmsh, numpy, scipy and matplotlib.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import gmsh
import matplotlib
import numpy as np
from scipy.spatial import cKDTree

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402

HERE = Path(__file__).resolve().parent
BUILD = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent.parent / "examples/buck_dcdc/thermal_sim")
COL = {"via": "#d62728", "diel": "#c9c26a", "cu": "#ff9f1c", "att": "#8a8a8a", "src": "#4c72b0"}

meta = json.loads((BUILD / "model.json").read_text())
cx, cy = meta["frame"]["cx"], meta["frame"]["cy"]
gmsh.initialize()
gmsh.option.setNumber("General.Verbosity", 1)
gmsh.open(str(BUILD / "model.msh"))
tags, coord, _ = gmsh.model.mesh.getNodes()
X = np.zeros((int(tags.max()) + 1, 3))
X[tags.astype(int)] = coord.reshape(-1, 3)
T = {}
for dim, pt in gmsh.model.getPhysicalGroups(3):
    parts = []
    for e in gmsh.model.getEntitiesForPhysicalGroup(dim, pt):
        for ty, nodes in zip(*gmsh.model.mesh.getElements(3, e)[::2]):
            if ty == 4:
                parts.append(nodes.reshape(-1, 4).astype(int))
    T[gmsh.model.getPhysicalName(dim, pt)] = np.vstack(parts) if parts else np.zeros((0, 4), int)
gmsh.finalize()

total = sum(len(t) for t in T.values())
vias = np.array([[v[0] - cx, -(v[1] - cy), v[2]] for v in meta["vias"]])   # model frame
q2 = np.array(next(s for s in meta["sources"] if s["ref"] == "Q2")["outline"])
(qx0, qy0), (qx1, qy1) = q2.min(0), q2.max(0)

# tets per 0.3 mm via (via_1): each tet goes to the nearest via centre
tv = T["via_1"]
idx = cKDTree(vias[:, :2]).query(X[tv].mean(1)[:, :2])[1]
cnt = np.bincount(idx, minlength=len(vias))
small = vias[:, 2] < 0.31
under_q2 = (vias[:, 0] > qx0) & (vias[:, 0] < qx1) & (vias[:, 1] > qy0) & (vias[:, 1] < qy1) & small
edges = np.concatenate([np.linalg.norm(X[tv[:, i]] - X[tv[:, j]], axis=1) for i in range(4) for j in range(i + 1, 4)])
via_groups = {k: v for k, v in meta["volumes"].items() if k.startswith("via_")}
stats = dict(
    nodes=int(len(tags)), tets=int(total),
    tets_per_group={k: int(len(v)) for k, v in sorted(T.items(), key=lambda kv: -len(kv[1]))},
    via_groups={k: dict(drill=v["drill"], count=v["count"], tets=int(len(T[k])),
                        volume_mm3=round(v["volume_mm3"], 4), cad_volume_mm3=round(v["cad_volume_mm3"], 4))
                for k, v in sorted(via_groups.items())},
    via_share_pct=round(100 * sum(len(T[k]) for k in via_groups) / total, 2),
    tets_per_small_via=dict(min=int(cnt[small].min()), median=float(np.median(cnt[small])), max=int(cnt[small].max()),
                            under_q2_median=float(np.median(cnt[under_q2])), under_q2_count=int(under_q2.sum())),
    via_1_edge_mm={p: round(float(np.percentile(edges, q)), 4) for p, q in (("p5", 5), ("median", 50), ("p95", 95))},
    mesh=meta["mesh"],
)
(HERE / "stats.json").write_text(json.dumps(stats, indent=1) + "\n")
print(json.dumps(stats, indent=1))


def cut(ax, n, c, win, ax2):
    """Draw every tet crossed by the plane x_n = c inside win, coloured by group."""
    polys, cols = [], []
    for k, t in T.items():
        P = X[t]
        s = P[:, :, n] - c
        m = (s.min(1) < 0) & (s.max(1) > 0)
        P, s = P[m], s[m]
        ctr = P.mean(1)
        w = (ctr[:, ax2[0]] > win[0] - 0.5) & (ctr[:, ax2[0]] < win[1] + 0.5) & \
            (ctr[:, ax2[1]] > win[2] - 0.5) & (ctr[:, ax2[1]] < win[3] + 0.5)
        for p, ss in zip(P[w], s[w]):
            pts = np.array([p[i] + ss[i] / (ss[i] - ss[j]) * (p[j] - p[i])
                            for i in range(4) for j in range(i + 1, 4) if ss[i] * ss[j] < 0])[:, ax2]
            cc = pts.mean(0)
            polys.append(pts[np.argsort(np.arctan2(pts[:, 1] - cc[1], pts[:, 0] - cc[0]))])
            cols.append(COL[k.split("_")[0]])
    ax.add_collection(PolyCollection(polys, facecolors=cols, edgecolors="k", linewidths=0.15))
    ax.set_xlim(win[0], win[1])
    ax.set_ylim(win[2], win[3])
    ax.set_aspect("equal")


lv = {lvl["name"]: lvl for lvl in meta["levels"]}
zmid = 0.5 * (lv["dielectric 2"]["z0"] + lv["dielectric 2"]["z1"])
row = vias[under_q2]
yrow = row[np.argmax(row[:, 1]), 1]                       # the upper row of vias under Q2
vz = row[np.argmin(np.hypot(row[:, 0] - row[:, 0].mean(), row[:, 1] - yrow))]

fig, ax = plt.subplots(figsize=(7.5, 6.6))
cut(ax, 2, zmid, (qx0 - 1.5, qx1 + 1.5, qy0 - 1.5, qy1 + 1.5), [0, 1])
ax.add_patch(plt.Rectangle((qx0, qy0), qx1 - qx0, qy1 - qy0, fill=False, ec="#1d4ed8", lw=1.2, ls="--"))
ax.set_xlabel("x (mm)")
ax.set_ylabel("y (mm)")
ax.set_title(f"Cut at z = {zmid:.2f} mm (mid-board) around Q2 (dashed)\nred: via prisms, olive: FR4", fontsize=11)
fig.tight_layout()
fig.savefig(HERE / "plan_q2.png", dpi=110)

fig, ax = plt.subplots(figsize=(5, 5))
cut(ax, 2, zmid, (vz[0] - 0.6, vz[0] + 0.6, vz[1] - 0.6, vz[1] + 0.6), [0, 1])
ax.set_xlabel("x (mm)")
ax.set_ylabel("y (mm)")
ax.set_title("One 0.3 mm via under Q2, same cut:\nan 8-sided prism of the drill's area", fontsize=11)
fig.tight_layout()
fig.savefig(HERE / "via_zoom.png", dpi=110)

fig, ax = plt.subplots(figsize=(11, 4.6))
xs = row[np.abs(row[:, 1] - yrow) < 1e-3, 0]
cut(ax, 1, yrow, (xs.min() - 0.6, xs.max() + 0.6, -0.05, 2.0), [0, 2])
ax.set_xlabel("x (mm)")
ax.set_ylabel("z (mm)")
ax.set_title("Vertical cut through a row of vias under Q2\nred: via prisms, orange: copper, olive: FR4, "
             "grey: solder attach, blue: Q2 body", fontsize=11)
fig.tight_layout()
fig.savefig(HERE / "section_q2.png", dpi=110)
print("images:", HERE)
