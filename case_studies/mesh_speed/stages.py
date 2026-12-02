"""Turn the event timelines written by profile_build.py into per-stage times
and Amdahl bounds.

    python case_studies/mesh_speed/stages.py            # all results/*.json -> results/stages.json

Stages (wall-clock seconds; the stage sum equals the child's total):
  parse        board read and project set-up (to the 'board:' log line)
  copper       KiCad export + KiCad copper read (kicad_export, kicad_copper)
  parts        STEP part models (step_source)
  construct    the rest of the geometry construction (slabs, vias, pads, attach, sources)
  fragment     the one OCC fragment of all solids
  ownership    owners of the fragment's pieces, STEP damage checks
  drop_floating, check_box, save_geometry, load_geometry (read back / cache)
  classify     surface groups and size fields (to the first surface mesh)
  field_setup  time in generate(1) outside Gmsh's own 1D timer (background size field set-up; split runs only)
  mesh_1d, mesh_2d       Gmsh's own split of generate(2)
  tetrahedrize, recover, refine_3d, optimize_in_3d   Gmsh's split of generate(3)
  optimize     the explicit mesh.optimize("")
  repair       the degenerate-tet check (+ re-mesh attempts, if any)
  volumes      meshed body volumes (numpy)
  write        model.msh
  finalize     gmsh.finalize, model.json
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"

ORDER = ["parse", "copper", "parts", "construct", "fragment", "ownership", "drop_floating", "check_box",
         "save_geometry", "load_geometry", "classify", "field_setup", "mesh_1d", "mesh_2d", "tetrahedrize", "recover",
         "refine_3d", "optimize_in_3d", "optimize", "repair", "volumes", "write", "finalize"]
GROUPS = {   # coarser groups for charts and Amdahl
    "geometry": ["parse", "copper", "parts", "construct"],
    "fragment": ["fragment"],
    "post-fragment": ["ownership", "drop_floating", "check_box", "save_geometry", "load_geometry", "classify"],
    "size field set-up": ["field_setup"],
    "1D + 2D mesh": ["mesh_1d", "mesh_2d"],
    "3D Delaunay core": ["tetrahedrize"],
    "3D recovery + refine": ["recover", "refine_3d"],
    "optimise": ["optimize_in_3d", "optimize"],
    "repair": ["repair"],
    "volumes + write": ["volumes", "write", "finalize"],
}


def stages(r: dict) -> dict:
    ev = r["events"]
    total = r["wall_s"]
    S = {k: 0.0 for k in ORDER}

    def dur(e):
        return e["t1"] - e["t0"]
    logs = r.get("logs", [])
    t_board = next((t for t, m in logs if "] board:" in m), 0.0)
    S["parse"] = t_board
    frags = [e for e in ev if e["name"] == "fragment"]
    main = max(frags, key=lambda e: e.get("n_obj", 0)) if frags and max(e.get("n_obj", 0) for e in frags) > 1 else None
    loads = [e for e in ev if e["name"] == "load_geometry"]
    # where meshing starts: the first generate(2) after the main fragment / the last cache load
    t_geo_done = max([main["t1"]] if main else [] + [l["t1"] for l in loads]) if (main or loads) else 0
    if loads:
        t_geo_done = max(t_geo_done, max(l["t1"] for l in loads))
    gens = [e for e in ev if e["name"] == "generate" and e["t0"] >= t_geo_done]
    g2 = next(e for e in gens if e["dim"] == 2)
    g1 = next((e for e in gens if e["dim"] == 1 and e["t1"] <= g2["t0"] + 1e-3), None)
    opt = next((e for e in ev if e["name"] == "optimize" and e["t0"] > g2["t1"]), None)
    g3 = [e for e in gens if e["dim"] == 3 and (opt is None or e["t1"] <= opt["t0"])]
    quals = [e for e in ev if e["name"] == "qualities" and e["t0"] > g2["t1"]]
    wr = next(e for e in ev if e["name"] == "write" and e.get("file") == "model.msh")
    if main:
        before = [e for e in ev if e["t1"] <= main["t0"]]
        S["copper"] = sum(dur(e) for e in before if e["name"] in ("kicad_export", "kicad_copper"))
        S["parts"] = sum(dur(e) for e in before if e["name"] == "step_source")
        S["construct"] = main["t0"] - t_board - S["copper"] - S["parts"]
        S["fragment"] = dur(main)
        nxt = [e["t0"] for e in ev if e["name"] in ("drop_floating", "check_box_sources") and e["t0"] >= main["t1"]]
        S["ownership"] = (min(nxt) if nxt else main["t1"]) - main["t1"]
    else:   # cached: everything before the cache load is set-up
        S["construct"] = (loads[0]["t0"] if loads else g2["t0"]) - t_board
    for nm, key in (("drop_floating", "drop_floating"), ("check_box_sources", "check_box"),
                    ("save_geometry", "save_geometry"), ("load_geometry", "load_geometry")):
        S[key] = sum(dur(e) for e in ev if e["name"] == nm)
    S["classify"] = g2["t0"] - t_geo_done
    # Gmsh's own timers: the 1D / 2D pair just before the first 3D, and the 3D split
    gt = r.get("gmsh_timers", [])
    i3 = next((i for i, g in enumerate(gt) if g["what"].startswith("meshing 3D")), None)
    if i3 is not None:
        m1 = next(g for g in reversed(gt[:i3]) if g["what"] == "meshing 1D")
        m2 = next(g for g in reversed(gt[:i3]) if g["what"] == "meshing 2D")
        if g1 is not None:        # split run: measured directly
            S["mesh_1d"], S["mesh_2d"] = dur(g1), dur(g2)
            S["field_setup"] = max(dur(g1) - m1["wall"], 0.0)   # inside generate(1), outside Gmsh's 1D timer
            S["mesh_1d"] -= S["field_setup"]
        else:                     # older runs: generate(2) split in the ratio of Gmsh's timers
            f1 = m1["wall"] / max(m1["wall"] + m2["wall"], 1e-9)
            S["mesh_1d"], S["mesh_2d"] = dur(g2) * f1, dur(g2) * (1 - f1)
        # in the 3D pass: tetrahedrizing / reconstructing between the 2D and the 3D 'Done'
        j2 = gt.index(m2)
        tet = sum(g["wall"] for g in gt[j2:i3] if g["what"].startswith("tetrahedrizing"))
        rec = sum(g["wall"] for g in gt[j2:i3] if g["what"].startswith("reconstructing"))
        m3 = gt[i3]["wall"]
        g3w = sum(dur(e) for e in g3)
        S["tetrahedrize"], S["recover"] = tet, rec
        S["refine_3d"] = max(m3 - tet - rec, 0.0)
        S["optimize_in_3d"] = max(g3w - m3, 0.0)
    else:
        S["mesh_2d"] = dur(g2)
        S["refine_3d"] = sum(dur(e) for e in g3)
    S["optimize"] = dur(opt) if opt else 0.0
    if quals:
        S["repair"] = quals[-1]["t1"] - quals[0]["t0"]
        t_rep = quals[-1]["t1"]
    else:
        t_rep = opt["t1"] if opt else g3[-1]["t1"]
    gap = (quals[0]["t0"] - opt["t1"]) if (quals and opt) else 0.0   # numpy set-up of the check
    S["repair"] += max(gap, 0.0)
    S["volumes"] = wr["t0"] - t_rep
    S["write"] = dur(wr)
    S["finalize"] = total - wr["t1"]
    # whatever is left (g2 -> g3 gaps etc.) goes to classify so the sum is exact
    rest = total - sum(S.values())
    S["classify"] += rest
    return {k: round(v, 2) for k, v in S.items()}


def grouped(S: dict) -> dict:
    return {g: round(sum(S[k] for k in ks), 2) for g, ks in GROUPS.items()}


def amdahl(S: dict) -> dict:
    """For each group: total if that group cost nothing, and the speed-up bound."""
    tot = sum(S.values())
    G = grouped(S)
    return {g: dict(seconds=v, share=round(v / tot, 3), total_without=round(tot - v, 1),
                    max_speedup=round(tot / max(tot - v, 1e-9), 2)) for g, v in G.items()}


def main():
    out = {}
    for p in sorted(RESULTS.glob("*.json")):
        if p.name in ("stages.json",) or p.name.startswith("proto_"):
            continue
        r = json.loads(p.read_text())
        if not isinstance(r, dict) or "returncode" not in r:      # not a profile_build.py result
            continue
        if r.get("error") or not r.get("events"):
            out[p.stem] = dict(error=r.get("error") or "no events")
            continue
        try:
            S = stages(r)
        except StopIteration:
            out[p.stem] = dict(error="incomplete timeline")
            continue
        thr = r.get("threads")
        out[p.stem] = dict(total_s=r["wall_s"], cpu_s=r.get("cpu_s"), elements=r.get("elements"),
                           nodes=r.get("nodes"), threads=thr, algo3d=r.get("options", {}).get("Mesh.Algorithm3D"),
                           peak_rss_mb=r.get("peak_rss_mb"), tets_by_kind=r.get("tets_by_kind"),
                           fresh=r.get("fresh"), stages=S, groups=grouped(S), amdahl=amdahl(S),
                           gmsh_version=r.get("gmsh_version"), env=r.get("env"))
        print(f"\n== {p.stem}: {r['wall_s']:.0f} s, {r.get('elements')} tets, threads {thr}")
        for g, a in out[p.stem]["amdahl"].items():
            print(f"  {g:22s} {a['seconds']:8.1f} s  {100 * a['share']:5.1f} %   bound x{a['max_speedup']}")
    (RESULTS / "stages.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
