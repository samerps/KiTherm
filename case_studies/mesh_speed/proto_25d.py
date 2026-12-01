"""Prototype (a)/(b): build the layered stack-up conformally as a 2.5D
arrangement (one 2D overlay + extrusion, layer by layer) instead of one 3D
OCC fragment of all solids.

How it works (no change to kitherm/model.py):
  1. model.build runs as usual up to its fragment call. The fragment is
     intercepted: the solids, their group names (`groups`, `order`), `kinds`,
     `sources_meta`, `via_meta` and the geometry key are read from build()'s
     frame.
  2. Every solid must be a z-prism (true for slabs, KiCad copper, via prisms,
     attach layers and box sources; STEP part models are not supported here).
     Its bottom face(s) are copied to z = 0 and the solids are removed.
  3. One 2D occ.fragment of all copied faces gives the overlay: planar cells,
     each knowing which input faces cover it.
  4. The z-planes of all solids split the height into intervals. In each
     interval a cell gets the material of the covering solid with the highest
     priority (the later group in `order`, as production ownership does), or
     nothing (air: not modelled).
  5. The cells are extruded interval by interval, all cells of an interval in
     one occ.extrude call, each from the top face of the cell below, so every
     shared face is shared topologically (conformal) without a 3D boolean.
     --layers N gives the extrusion N structured element layers per interval
     (option (b): prisms, split to tets by mesh_io); default: none (tets).
  6. The hook returns a fragment-shaped (dimTags, mapping) so model.build
     carries on unchanged: owners, surface groups, size fields, meshing,
     degenerate check and write. Run with _use_cache=False (profile_build.py
     --no-cache) so the in-memory model is meshed, structured layers included.
     model.build still writes geometry.brep / geometry.json as usual.

    python case_studies/mesh_speed/profile_build.py <project> --label proto_25d \\
        --out-dir <dir> --fresh --no-cache --hook proto_25d:install --hook-args layers=0
        -> results/proto_25d.json (stages, as any build), results/proto_<label>.json (2.5D details)
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
RESULTS = HERE / "results"


def install(gmsh, layers: int = 0, label: str = "25d", min_solids: int = 50, mode: str = "full"):
    """Replace occ.fragment (the big one) by the 2.5D construction. Returns
    (dimTags, mapping) shaped like occ.fragment's, so model.build carries on
    and meshes the result with its own size fields (run it with
    _use_cache=False so the in-memory model, structured layers included, is
    meshed rather than a BREP read back)."""
    occ = gmsh.model.occ
    real_fragment = occ.fragment
    stats: dict = dict(label=label, layers=layers, mode=mode)
    T0 = time.time()

    def save():          # written after every phase, so a failure still leaves its timings
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / f"proto25d_{label}.json").write_text(json.dumps(stats, indent=1))

    def hook(obj, tool, *a, **k):
        if len(obj) < min_solids:              # small fragments inside the copper reader
            return real_fragment(obj, tool, *a, **k)
        f_ = sys._getframe(1)                  # build()'s frame (the profiler's wrapper may sit between)
        while f_ is not None and "groups" not in f_.f_locals:
            f_ = f_.f_back
        L = f_.f_locals
        groups, order = L["groups"], L["order"]
        stats["construct_s"] = round(time.time() - T0, 2)
        stats["solids_in"] = len(obj)
        t = time.time()
        occ.synchronize()                      # the solids are not in the model topology yet
        # ---- 2: bottom faces of every solid, copied to z = 0 ------------------
        prio = {kk: i for i, kk in enumerate(order)}
        items = []          # (face copy tag, group, z0, z1, priority)
        pending = []        # (bottom faces, group, z0, z1, priority)
        bad = 0
        for kk in order:
            for d, v in groups[kk]:
                # horizontal faces by their bbox centre (OCC bboxes are padded by the tolerance)
                hz = []
                for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
                    fb = gmsh.model.getBoundingBox(2, f)
                    if abs(fb[5] - fb[2]) < 1e-5:
                        hz.append((round((fb[2] + fb[5]) / 2, 6), f))
                z0, z1 = min(z for z, _ in hz), max(z for z, _ in hz)
                faces = [f for z, f in hz if abs(z - z0) < 1e-6]
                area = sum(occ.getMass(2, f) for f in faces)
                vol = occ.getMass(3, v)
                if abs(area * (z1 - z0) - vol) > 1e-3 * max(vol, 1e-9):
                    bad += 1
                pending.append((faces, kk, z0, z1, prio[kk]))
        if bad:
            raise RuntimeError(f"{bad} solids are not z-prisms (STEP parts?): not supported by this prototype")
        # one copy and one translate per z level (per-call OCC cost grows with the model)
        by_z: dict[float, list] = {}
        for faces, kk, z0, z1, p_ in pending:
            for f in faces:
                by_z.setdefault(z0, []).append((f, kk, z0, z1, p_))
        for z0, rows in by_z.items():
            cp = occ.copy([(2, r[0]) for r in rows])
            occ.translate(cp, 0, 0, -z0)
            for (f, kk, z0_, z1, p_), c in zip(rows, cp):
                items.append((c[1], kk, z0_, z1, p_))
        occ.remove(obj, recursive=True)
        occ.synchronize()
        stats["copy_faces_s"] = round(time.time() - t, 2)
        stats["faces_in"] = len(items)
        save()
        if mode == "layer2d_scratch":
            # the same per-layer arrangements, each in a fresh model holding only
            # the 403 copied faces (OCC booleans cost what the model holds)
            import collections
            sig = {}
            for it in items:
                bbf = gmsh.model.getBoundingBox(2, it[0])
                sig[it[0]] = (tuple(round(x, 4) for x in bbf), round(occ.getMass(2, it[0]), 6))
            brep = str(RESULTS.parent / "_layers_tmp.brep")
            gmsh.write(brep)
            main_model = gmsh.model.getCurrent()
            cu_iv = sorted({(round(it[2], 7), round(it[3], 7)) for it in items if it[1].startswith("cu_")})
            per = []
            for za, zb in cu_iv:
                want = collections.Counter(sig[it[0]] for it in items
                                           if (it[1].startswith("cu_") and abs(it[2] - za) < 1e-7)
                                           or (it[1].startswith(("via_", "diel_")) and it[2] <= zb + 1e-7
                                               and it[3] >= za - 1e-7))
                gmsh.model.add(f"layer_{za}")
                t1 = time.time()
                occ.importShapes(brep)
                occ.synchronize()
                t2 = time.time()
                keep, drop = [], []
                for _, f in gmsh.model.getEntities(2):
                    k_ = (tuple(round(x, 4) for x in gmsh.model.getBoundingBox(2, f)), round(occ.getMass(2, f), 6))
                    if want.get(k_, 0) > 0:
                        want[k_] -= 1
                        keep.append((2, f))
                    else:
                        drop.append((2, f))
                occ.remove(drop, recursive=True)
                occ.synchronize()
                t3 = time.time()
                r_, _ = real_fragment(keep, [])
                occ.synchronize()
                t4 = time.time()
                per.append(dict(z=[za, zb], faces=len(keep), unmatched=sum(want.values()),
                                cells=len([e for e in r_ if e[0] == 2]), import_s=round(t2 - t1, 2),
                                select_s=round(t3 - t2, 2), fragment_s=round(t4 - t3, 2)))
                stats["layer2d_scratch"] = per
                save()
                gmsh.model.remove()
                gmsh.model.setCurrent(main_model)
            stats["layer2d_scratch_fragment_total_s"] = round(sum(x["fragment_s"] for x in per), 2)
            Path(brep).unlink(missing_ok=True)
            save()
            raise SystemExit("layer2d_scratch diagnostic done")
        if mode == "layer2d":
            # diagnostic: one 2D fragment per copper interval (that layer's copper +
            # the via octagons crossing it + the board outline), the arrangement a
            # per-layer 2.5D build needs; no layer is intersected with another
            kinds_ = L["kinds"]
            cu_iv = sorted({(round(it[2], 7), round(it[3], 7)) for it in items if it[1].startswith("cu_")})
            per = []
            for za, zb in cu_iv:
                faces = [it[0] for it in items if (it[1].startswith("cu_") and abs(it[2] - za) < 1e-7)
                         or (it[1].startswith(("via_", "diel_")) and it[2] <= zb + 1e-7 and it[3] >= za - 1e-7)]
                cp = occ.copy([(2, f) for f in faces])
                t1 = time.time()
                r_, _ = real_fragment(cp, [])
                occ.synchronize()
                per.append(dict(z=[za, zb], faces=len(faces), cells=len([e for e in r_ if e[0] == 2]),
                                s=round(time.time() - t1, 2)))
                stats["layer2d"] = per
                save()
            stats["layer2d_total_s"] = round(sum(x["s"] for x in per), 2)
            save()
            raise SystemExit("layer2d diagnostic done")
        # global overlay (mode "full")
        # ---- 3: one 2D fragment -------------------------------------------------
        t = time.time()
        res, mapping = real_fragment([(2, it[0]) for it in items], [])
        occ.synchronize()
        stats["fragment_2d_s"] = round(time.time() - t, 2)
        save()
        cells = sorted({e[1] for e in res if e[0] == 2})
        stats["cells"] = len(cells)
        cover: dict[int, list] = {c: [] for c in cells}
        for it, m in zip(items, mapping):
            for e in m:
                if e[0] == 2:
                    cover[e[1]].append(it)
        # ---- 4: intervals and materials -----------------------------------------
        t = time.time()
        zs = sorted({round(z, 7) for it in items for z in (it[2], it[3])})
        ivals = list(zip(zs[:-1], zs[1:]))
        mat = {}            # (cell, interval index) -> group
        for c, its in cover.items():
            for i, (za, zb) in enumerate(ivals):
                zm = (za + zb) / 2
                best = None
                for _, kk, z0, z1, p in its:
                    if z0 - 1e-9 <= zm <= z1 + 1e-9 and (best is None or p > best[1]):
                        best = (kk, p)
                if best:
                    mat[(c, i)] = best[0]
        stats["intervals"] = len(ivals)
        stats["classify_s"] = round(time.time() - t, 2)
        save()
        # ---- 5: extrude interval by interval ---------------------------------------
        t = time.time()
        # each cell is extruded from its first to its last material interval;
        # intervals in between without material are air, extruded too so that
        # every interface stays shared, and removed afterwards
        span = {}
        for (c, i) in mat:
            lo, hi = span.get(c, (i, i))
            span[c] = (min(lo, i), max(hi, i))
        z_start = ivals[0][0]
        if abs(z_start) > 1e-12:
            occ.translate([(2, c) for c in cells], 0, 0, z_start)
        top = {c: (2, c) for c in cells}
        owner, air = {}, []
        for i, (za, zb) in enumerate(ivals):
            todo = [c for c in cells if c in span and span[c][0] <= i <= span[c][1]]
            if not todo:
                continue
            if any(span[c][0] == i and i > 0 for c in todo):
                # cells starting above the first interval: lift them to za first
                lift = [(2, c) for c in todo if span[c][0] == i and i > 0]
                occ.translate(lift, 0, 0, za - z_start)
            kw = dict(numElements=[layers], recombine=True) if layers else {}
            ex = occ.extrude([top[c] for c in todo], 0, 0, zb - za, **kw)
            heads = [k_ for k_, e in enumerate(ex) if e[0] == 3]   # [top face, volume, sides...] per input
            for c, hv in zip(todo, heads):
                top[c] = ex[hv - 1]
                if (c, i) in mat:
                    owner[ex[hv][1]] = mat[(c, i)]
                else:
                    air.append(ex[hv])
        stats["air_volumes"] = len(air)
        if air:
            occ.remove(air)
        occ.synchronize()
        stats["extrude_s"] = round(time.time() - t, 2)
        save()
        free = [(2, f) for _, f in gmsh.model.getEntities(2) if not len(gmsh.model.getAdjacencies(2, f)[0])]
        if free:      # the z = 0 cells no solid starts from
            occ.remove(free, recursive=True)
            occ.synchronize()
        stats["volumes"] = len(gmsh.model.getEntities(3))
        stats["faces"] = len(gmsh.model.getEntities(2))
        t = time.time()
        seen, dup, multi = {}, 0, 0
        for _, f in gmsh.model.getEntities(2):
            up, _ = gmsh.model.getAdjacencies(2, f)
            if len(up) > 2:
                multi += 1
            if len(up) == 1:
                key = tuple(round(x, 5) for x in gmsh.model.getBoundingBox(2, f))
                dup += key in seen
                seen[key] = f
        stats["faces_multi"] = multi
        stats["coincident_exposed_pairs"] = dup
        stats["check_s"] = round(time.time() - t, 2)
        stats["total_25d_s"] = round(stats["copy_faces_s"] + stats["fragment_2d_s"] + stats["classify_s"]
                                     + stats["extrude_s"], 2)
        by = {}
        for kk in owner.values():
            g = kk.split("_")[0]
            by[g] = by.get(g, 0) + 1
        stats["volumes_by_group"] = by
        RESULTS.mkdir(exist_ok=True)
        save()
        # fragment-shaped answer: the first solid of each group 'became' all its volumes
        vols_of: dict[str, list] = {}
        for v, kk in owner.items():
            vols_of.setdefault(kk, []).append((3, v))
        out_map = []
        for kk in order:
            for j, _ in enumerate(groups[kk]):
                out_map.append(vols_of.pop(kk, []) if j == 0 else [])
        return [(3, v) for v in owner], out_map

    occ.fragment = hook


if __name__ == "__main__":
    print("use: profile_build.py <project> --hook proto_25d:install [--hook-args layers=0] --no-cache ...")
