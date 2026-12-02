"""Prototype (a), cost check: the per-layer 2D arrangement of a 2.5D build
done in a near-empty Gmsh model (one layer at a time), instead of inside the
build's model (proto_25d mode=layer2d: 74 s for the four layers, rising from
10.7 to 25.7 s as the model grew).

For each copper layer of KiCad's fused copper export (copper_kicad.step):
a fresh model, import the STEP, keep copies of that layer's bottom faces
(+ a board-outline rectangle for inner layers), drop the solids, then one 2D
occ.fragment. Via octagons are not added (their positions in the STEP's frame
are not needed for a timing estimate; they add ~100-300 small pierced holes
per layer). Times: import, select + copy + remove, fragment.

    python case_studies/mesh_speed/proto_layer2d_scratch.py <copper_kicad.step>
        -> results/proto_layer2d_scratch.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def main(step: str):
    from kitherm.gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    occ = gmsh.model.occ
    # the copper levels: z of the solids' bottom faces
    gmsh.model.add("probe")
    t = time.time()
    occ.importShapes(step)
    occ.synchronize()
    t_import = time.time() - t
    zs = sorted({round(gmsh.model.getBoundingBox(3, v)[2], 4) for _, v in gmsh.model.getEntities(3)})
    bb = gmsh.model.getBoundingBox(-1, -1)
    gmsh.model.remove()
    out = dict(step=Path(step).name, import_s=round(t_import, 2), levels=zs, layers=[])
    for i, z in enumerate(zs):
        gmsh.model.add(f"L{i}")
        t0 = time.time()
        occ.importShapes(step)
        occ.synchronize()
        t1 = time.time()
        sols = [v for _, v in gmsh.model.getEntities(3) if abs(gmsh.model.getBoundingBox(3, v)[2] - z) < 1e-3]
        faces = []
        for v in sols:
            for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
                fb = gmsh.model.getBoundingBox(2, f)
                if abs(fb[5] - fb[2]) < 1e-4 and abs(fb[2] - z) < 1e-3:
                    faces.append(f)
        cp = occ.copy([(2, f) for f in faces])
        occ.remove(gmsh.model.getEntities(3), recursive=True)
        if 0 < i < len(zs) - 1:      # inner layer: the board outline (rectangle) as the dielectric face
            cp.append((2, occ.addRectangle(bb[0], bb[1], z, bb[3] - bb[0], bb[4] - bb[1])))
        occ.synchronize()
        t2 = time.time()
        res, _ = occ.fragment(cp, [])
        occ.synchronize()
        t3 = time.time()
        out["layers"].append(dict(z=z, solids=len(sols), faces=len(faces), cells=sum(1 for e in res if e[0] == 2),
                                  import_s=round(t1 - t0, 2), select_s=round(t2 - t1, 2),
                                  fragment_s=round(t3 - t2, 2)))
        print(out["layers"][-1], flush=True)
        gmsh.model.remove()
    out["fragment_total_s"] = round(sum(x["fragment_s"] for x in out["layers"]), 2)
    gmsh.finalize()
    (HERE / "results" / "proto_layer2d_scratch.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("import_s", "fragment_total_s")}))


if __name__ == "__main__":
    main(sys.argv[1])
