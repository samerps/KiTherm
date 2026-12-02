"""Amdahl bounds for the whole pipeline (build + solve), per stage group.

    python case_studies/mesh_speed/stages.py     # results/stages.json
    python case_studies/mesh_speed/amdahl.py     # -> results/amdahl.json, printed table

For each scenario and stage group: its seconds, its share of the pipeline, the
pipeline time if that group cost nothing, and the speed-up bound
T / (T - t_group). Scenarios:
  first      fresh build + one solve (the reference SPARTA solve)
  rebuild    cached rebuild (any size change) + one solve
  pass       one adaptive refinement pass (build from the cache with the
             PostView sizes + its solve), the largest profiled pass
  adaptive   a whole adaptive run: every pass's build + solve
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
GROUPS = {
    "geometry": ["parse", "copper", "parts", "construct"],
    "fragment": ["fragment"],
    "post-fragment": ["ownership", "drop_floating", "check_box", "save_geometry", "load_geometry", "classify"],
    "size field set-up": ["field_setup"],
    "1D + 2D mesh": ["mesh_1d", "mesh_2d"],
    "3D Delaunay core": ["tetrahedrize"],
    "3D recovery + refine": ["recover", "refine_3d"],
    "optimise": ["optimize_in_3d", "optimize"],
    "repair + write": ["repair", "volumes", "write", "finalize"],
}


def grouped(S):
    return {g: sum(S.get(k, 0.0) for k in ks) for g, ks in GROUPS.items()}


def bounds(G: dict) -> dict:
    T = sum(G.values())
    return dict(total_s=round(T, 1), groups={g: dict(seconds=round(v, 1), share=round(v / T, 3),
                                                     total_without=round(T - v, 1),
                                                     max_speedup=round(T / max(T - v, 1e-9), 2))
                                             for g, v in G.items()})


def main(prefix="buck", adapt_label="buck_adapt", replace={"buck_adapt_pass2": "buck_pass2_plain"}):
    ST = json.loads((RES / "stages.json").read_text())
    solve = json.loads((RES / f"tmax_{prefix}_uniform.json").read_text())["solve_s"]
    out = {}
    for name, key in (("first", f"{prefix}_fresh"), ("rebuild", f"{prefix}_cached")):
        if key in ST and "stages" in ST[key]:
            G = grouped(ST[key]["stages"])
            G["solve"] = solve
            out[name] = dict(bounds(G), build=key, solve_from=f"tmax_{prefix}_uniform.json",
                             elements=ST[key]["elements"])
    hist_f = RES / f"{adapt_label}.json"
    if hist_f.exists():
        hist = json.loads(hist_f.read_text())["history"]
        tot = {g: 0.0 for g in GROUPS}
        tot["solve"] = 0.0
        best = None
        for row in hist:
            # the clean re-profile of a pass replaces a contaminated one when present
            key = f"{adapt_label}_pass{row['pass_']}"
            if key in replace and replace[key] in ST:     # a contaminated pass, re-profiled alone
                key = replace[key]
            if key not in ST or "stages" not in ST[key]:
                continue
            G = grouped(ST[key]["stages"])
            G["solve"] = row["solve_s"]   # solves ran alone in every pass
            for g, v in G.items():
                tot[g] += v
            if row["pass_"] >= 1 and (best is None or row["elements"] > best[1]):
                best = (G, row["elements"], key)
        out["adaptive"] = dict(bounds(tot), passes=len(hist))
        if best:
            out["pass"] = dict(bounds(best[0]), build=best[2], elements=best[1])
    (RES / "amdahl.json").write_text(json.dumps(out, indent=1))
    for sc, d in out.items():
        print(f"\n{sc}: {d['total_s']} s" + (f" ({d.get('build')})" if d.get("build") else ""))
        for g, v in d["groups"].items():
            print(f"  {g:22s} {v['seconds']:7.1f} s {100 * v['share']:5.1f} %  -> {v['total_without']:7.1f} s  x{v['max_speedup']}")


if __name__ == "__main__":
    main()
