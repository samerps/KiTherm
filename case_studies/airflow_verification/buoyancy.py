"""Phase 6, check L: the buoyant loop on the study's block.

    python case_studies/airflow_verification/buoyancy.py --work <scratch> [--only fan,still]

Each round of the buoyant loop solves the air's flow and temperature
together with buoyancy (Elmer FlowSolve + HeatSolver, Boussinesq; the tiles
held at the board's temperatures; a restart from the previous round), then
the energy-conserving air solve on that velocity for the tile heats (as the
forced loop), then the board. Against one coupled buoyant run of air and
board together:

fan    0.5 and 0.1 m/s, check E's box (the top slip). The coupled runs are
       check E's (results.json "E", same mesh), or run again with --rerun.
still  0 m/s in a box with room for the plume, every far face open
       (traction-free), the faces the air comes in through at 25 C, the top
       free (the outflow). A new coupled run as the reference; the loop's h
       per face against the natural-convection correlations (natural.py).

Results: results.json "L".
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import cases as C  # noqa: E402
import run as R  # noqa: E402
from kitherm import airflow as A, fem, mesh_io, natural as N  # noqa: E402

T_IN = R.T_IN
STILL_DUCT = dict(up=50.0, down=50.0, side=40.0, above=60.0, below=30.0)
FLOW_STILL = dict(inlet="open", outlet="open", top="open", bottom="open", side="open", sym_air="slip-y")
AMB_STILL = ["inlet", "outlet", "side", "bottom"]


def mesh(work: Path, duct=None):
    if not duct:
        return R.block_mesh(work)
    tag = "still_" + "_".join(f"{k[0]}{int(v)}" for k, v in sorted(duct.items()))
    d = work / "block_mesh" / tag
    f = d / "mesh.npz"
    if not f.exists():
        d.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        m = C.block(d / "block.msh", near=0.5, far=4.0, near_block=0.4, duct=duct)
        mesh_io.save_npz(m, f)
        print(f"block mesh {tag}: {len(m['X'])} nodes, {len(m['bulk'])} tets ({time.time() - t0:.0f} s)", flush=True)
    return mesh_io.load_npz(f), tag


class BuoyBlock(R.Block):
    def __init__(self, work, m, tile, U, kinds, ambient, flow="elmer"):
        super().__init__(work, m, tile, U, engine="own", air_engine="own")
        self.kinds, self.ambient = kinds, ambient
        self.flow_engine = flow
        self.vel = None
        self.p = None
        self.k = 0
        self.rounds = []

    def flow(self):
        self.vflow = None

    def h0(self, scale=1.0):
        return {t: max(v, 6.0) for t, v in super().h0(scale).items()}     # still air: about natural convection

    def air_solve(self, Ts):
        t0 = time.time()
        b = self.air["boundaries"]
        d = self.d / "air"
        kinds = dict(self.kinds, **{t: "wall" for t in self.tiles})
        self.k += 1
        if self.flow_engine == "own":
            return self.air_solve_own(Ts, kinds, t0)
        name = f"buoy{self.k}"
        restart = f"buoy{self.k - 1}.result" if self.k > 1 else None
        A.write_buoyant_air_sif(d, name, b, kinds, self.U, T_IN, Ts, self.ambient, restart=restart,
                                **(A.still_air_options(self.k) if self.U <= 0 else {}))
        secs = A.run_sif(d, f"{name}.sif")
        v = A.read_vtu(d / "mesh" / f"{name}_t0001.vtu", self.air["bnd_id"])
        fixed = {b[g]: T_IN + A.K0 for g in self.ambient if g in b}
        fixed.update({b[t]: Ts[t] + A.K0 for t in self.tiles})
        T, loads, info = fem.solve_advection(self.air["X"] * 1e-3, self.air["bulk"], self.air["bnd"], self.air["bnd_id"],
                                             v["fields"]["velocity"], A.AIR["k"], A.AIR["rho"] * A.AIR["cp"], fixed,
                                             log=lambda *_: None, cache={}, conservative=True, T_ref=T_IN + A.K0)
        self.vair = dict(v, fields=dict(v["fields"], temperature=T, **{"temperature loads": loads}))
        self.air_solver = "sparta (" + info["backend"] + ")" if info.get("backend") else "scipy"
        q = A.tile_loads(self.vair, b, self.tiles + [g for g in self.ambient if g in b])
        self.q_inlet = sum(q.pop(g) for g in list(q) if g not in self.tiles)
        sp = np.linalg.norm(v["fields"]["velocity"], axis=1)
        Te = v["fields"]["temperature"] - A.K0
        self.rounds.append(dict(round=self.k, flow_s=round(secs, 1), total_s=round(time.time() - t0, 1),
                                max_speed=float(sp.max()), elmer_air_Tmax=float(Te.max()),
                                heat_in_W=info.get("heat_in_W"), heat_out_W=info.get("heat_out_W"),
                                **A.steady_passes(d / f"{name}.log")))
        print(f"   air round {self.k}: Elmer {secs:.0f} s, {self.rounds[-1].get('passes')} passes, "
              f"max speed {sp.max():.3f} m/s", flush=True)
        self.times["air"].append(round(time.time() - t0, 1))
        return q


    def air_solve_own(self, Ts, kinds, t0):
        """The round with kitherm/flow.py instead of Elmer (as
        airbox.run_board_loop with flow_engine "sparta")."""
        from kitherm import flow as FL
        from kitherm.airbox import BUOY_OWN_MAX_IT, BUOY_STEADY_MIN, FLOW_TOL_OWN
        b = self.air["boundaries"]
        fixed = {b[g]: T_IN + A.K0 for g in self.ambient if g in b}
        fixed.update({b[t]: Ts[t] + A.K0 for t in self.tiles})
        X = self.air["X"] * 1e-3
        gvec = A.G * np.array([0.0, 0.0, -1.0])

        def heat(u):
            return fem.solve_advection(X, self.air["bulk"], self.air["bnd"], self.air["bnd_id"], u, A.AIR["k"],
                                       A.AIR["rho"] * A.AIR["cp"], fixed, log=lambda *_: None, cache={},
                                       conservative=True, T_ref=T_IN + A.K0)

        def force(u):
            T = heat(u)[0]
            return -A.AIR["rho"] * A.AIR["beta"] * (T - (T_IN + A.K0))[:, None] * gvec[None, :]
        still = self.U < BUOY_STEADY_MIN
        vel, pres, inf = FL.solve(self.air, kinds, self.U, rho=A.AIR["rho"], mu=A.AIR["mu"], tol=FLOW_TOL_OWN,
                                  max_it=BUOY_OWN_MAX_IT[0 if self.k == 1 else 1], u0=self.vel, p0=self.p, force=force,
                                  dt=A.STILL_DT if still else None, log=lambda *_: None)
        self.vel, self.p = vel, pres
        T, loads, info = heat(vel)
        v = dict(X=self.air["X"], tet=self.air["bulk"], tri=self.air["bnd"], tri_id=np.asarray(self.air["bnd_id"]),
                 fields=dict(velocity=vel, temperature=T, **{"temperature loads": loads}))
        self.vair = v
        self.air_solver = "sparta (" + info["backend"] + ")" if info.get("backend") else "scipy"
        q = A.tile_loads(v, b, self.tiles + [g for g in self.ambient if g in b])
        self.q_inlet = sum(q.pop(g) for g in list(q) if g not in self.tiles)
        sp = np.linalg.norm(vel, axis=1)
        secs = time.time() - t0
        self.rounds.append(dict(round=self.k, flow_s=round(secs, 1), total_s=round(secs, 1), max_speed=float(sp.max()),
                                iterations=inf["iterations"], last_change=inf["last_change"],
                                peak_mb=inf["peak_rss_mb"], heat_in_W=info.get("heat_in_W"),
                                heat_out_W=info.get("heat_out_W")))
        print(f"   air round {self.k}: own flow {secs:.0f} s, {inf['iterations']} its (first change "
              f"{inf['changes'][0]:.1e}, last {inf['last_change']:.1e}), "
              f"max speed {sp.max():.3f} m/s", flush=True)
        self.times["air"].append(round(secs, 1))
        return q


def coupled(work: Path, m, U, kinds, ambient, relax=0.5, ramp=(1.0,), steps=None):
    """One coupled buoyant run (air + board + block) with the given faces.
    ramp: the power in stages, each restarting from the last (still air: the
    first pass has the air at rest, the board gets far too hot by conduction
    alone, and the next flow solve diverges)."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    t0 = time.time()
    mt = A.retag(m, R.tiling(3.0))
    A.write_mesh(mt, work / "mesh")
    solids = {"board": dict(C.SOLIDS["board"]), "block": dict(C.SOLIDS["block"])}
    solids["block"]["q"] = C.POWER_W / (C.BLOCK["l"] * C.BLOCK["w"] / 2 * C.BLOCK["h"] * 1e-9)
    iface = sorted(n for n in mt["boundaries"] if R.is_tile(n))
    stages = []
    for i, f in enumerate(ramp):
        last = i == len(ramp) - 1
        name = "coupled" if last else f"ramp{i}"
        A.write_coupled_sif(work, name, mt["bodies"], mt["boundaries"], kinds, U, T_IN, "inlet", solids,
                            iface, buoyancy=True, relax=relax, ambient=ambient, power_scale=f,
                            restart=f"ramp{i - 1}.result" if i else None, out=None if last else f"ramp{i}.result",
                            transient=(A.STILL_DT, steps[i]) if steps else None)
        s0 = time.time()
        A.run_sif(work, f"{name}.sif")
        stages.append(dict(power=f, seconds=round(time.time() - s0, 1), **A.steady_passes(work / f"{name}.log")))
        print(f"   coupled stage {i + 1}/{len(ramp)} (power x{f:g}): {stages[-1]['seconds']:.0f} s, "
              f"{stages[-1].get('passes')} passes", flush=True)
    v = A.read_vtu(work / "mesh" / "coupled_t0001.vtu", mt["bnd_id"])
    T = v["fields"]["temperature"] - A.K0
    blk = np.unique(mt["bulk"][mt["body"] == mt["bodies"]["block"]])
    Ts = A.tile_means(v, mt["boundaries"])
    bt = [t for t in iface if t.startswith("bt_")]
    ar = mt["_area"]
    return dict(U=U, seconds=round(time.time() - t0, 1), tets=len(mt["bulk"]), stages=stages,
                metrics=dict(Tmax=float(T[blk].max()),
                             T_board_top=float(sum(Ts[t] * ar[t] for t in bt) / sum(ar[t] for t in bt)),
                             T_block_top=Ts["blk_top"]),
                **A.steady_passes(work / "coupled.log"))


def face_h(res, area):
    """Effective h per face (W/m2K) from the loop's tile heats and temperatures."""
    out = {}
    groups = dict(board_top=lambda t: t.startswith("bt_"), board_bottom=lambda t: t.startswith("bb_"),
                  board_edge=lambda t: t.startswith("be_"), block_top=lambda t: t == "blk_top",
                  block_sides=lambda t: t.startswith("blk_") and t != "blk_top")
    for g, f in groups.items():
        ts = [t for t in res["q_tiles"] if f(t)]
        q = sum(res["q_tiles"][t] for t in ts)
        adt = sum(area[t] * 1e-6 * (res["T_tiles"][t] - T_IN) for t in ts)
        At = sum(area[t] for t in ts)
        Tm = sum(area[t] * res["T_tiles"][t] for t in ts) / At if At else T_IN
        out[g] = dict(q_W=q, h=q / adt if adt > 0 else None, T_mean=Tm)
    return out


def loop(work: Path, m, U, kinds, ambient, max_rounds=12, flow="elmer"):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    t0 = time.time()
    B = BuoyBlock(work, m, 3.0, U, kinds, ambient, flow=flow)
    B.flow()
    res = A.run_loop(B.solid_solve, B.air_solve, B.area, T_IN, B.h0(), max_rounds=max_rounds,
                     log=lambda s: print("   " + s, flush=True))
    return dict(U=U, converged=res["converged"], rounds=res["rounds"], history=res["history"], metrics=res["metrics"],
                air_rounds=B.rounds, faces=face_h(res, B.area), total_s=round(time.time() - t0, 1),
                air_tets=len(B.air["bulk"]), q_ambient_W=B.q_inlet, power_W=B.power)


def natural_compare(faces, L_board=None):
    """The loop's h per face against natural.h_value (whole board 50 x 50: L = A / P = 12.5 mm;
    block top 10 x 10: 2.5 mm; block sides 3 mm tall; board edge 1.6 mm)."""
    Lb = C.BOARD["L"] * C.BOARD["W"] / (2 * (C.BOARD["L"] + C.BOARD["W"]))
    spec = dict(board_top=("up", Lb), board_bottom=("down", Lb), block_top=("up", C.BLOCK["l"] * C.BLOCK["w"] /
                (2 * (C.BLOCK["l"] + C.BLOCK["w"]))), block_sides=("vertical", C.BLOCK["h"]),
                board_edge=("vertical", C.BOARD["t"]))
    out = {}
    for g, (kind, L) in spec.items():
        f = faces.get(g) or {}
        if f.get("h") is None:
            continue
        hn = N.h_value(kind, L, f["T_mean"] - T_IN, T_IN)
        out[g] = dict(loop_h=round(f["h"], 2), natural_h=round(hn, 2), ratio=round(f["h"] / hn, 3),
                      kind=kind, L_mm=round(L, 2), dT=round(f["T_mean"] - T_IN, 2))
    return out


def own_cases(work: Path, a, out):
    """The loop with flow.py against the Elmer loop and the coupled run
    already in results.json (same meshes)."""
    for key in a.only.split(","):
        if key == "fan":
            m, tag = mesh(work)
            cases = [(f"fan_{float(U)}", float(U), C.BLOCK_FLOW, ["inlet"]) for U in a.speeds.split(",")]
        elif key == "still":
            m, tag = mesh(work, STILL_DUCT)
            cases = [("still", 0.0, FLOW_STILL, AMB_STILL)]
        else:
            continue
        for name, U, kinds, amb in cases:
            ref = out.get(name) or {}
            print(f"=== {name}, own flow ({tag}, {len(m['bulk'])} tets)", flush=True)
            lp = loop(work / f"L_own_{name}".replace(".", "p"), m, U, kinds, amb, flow="own")
            rec = dict(U=U, mesh=tag, loop=lp)
            el = (ref.get("loop") or {}).get("metrics", {}).get("Tmax")
            cp = (ref.get("coupled") or {}).get("metrics", {}).get("Tmax")
            for k_, v_ in (("elmer_loop_Tmax", el), ("coupled_Tmax", cp)):
                if v_ is not None:
                    rec[k_] = v_
                    rec[k_.replace("_Tmax", "_err_pct_of_rise")] = 100 * (lp["metrics"]["Tmax"] - v_) / (v_ - T_IN)
            print(f"{name}: own-flow loop {lp['metrics']['Tmax']:.3f}, Elmer loop {el}, coupled {cp}; "
                  f"{lp['rounds']} rounds, {lp['total_s']:.0f} s", flush=True)
            out[f"{name}_own"] = rec
            R.save("L", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="fan,still")
    ap.add_argument("--speeds", default="0.5,0.1")
    ap.add_argument("--rerun", action="store_true", help="run the fan cases' coupled references again")
    ap.add_argument("--keep-coupled", action="store_true", help="still air: keep the coupled reference already in results.json")
    ap.add_argument("--flow", default="elmer", choices=("elmer", "own"),
                    help="own: the loop's air with kitherm/flow.py (no Elmer), against the Elmer runs already "
                         "in results.json (\"L\" ..._own)")
    ap.add_argument("--big-duct", default="100,100,80,150,75",
                    help="--only box: the larger still-air box, up,down,side,above,below mm")
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    out = R.load().get("L", {})
    if a.flow == "own":
        own_cases(work, a, out)
        return
    if "fan" in a.only:
        m, tag = mesh(work)
        E = {e["U"]: e for e in R.load().get("E", [])}
        for U in [float(s) for s in a.speeds.split(",")]:
            print(f"=== fan {U} m/s ({tag}, {len(m['bulk'])} tets)", flush=True)
            ref = None
            if not a.rerun and U in E and E[U].get("mesh") == tag and E[U]["buoyant"].get("ok") \
                    and E[U]["buoyant"].get("tets") == len(m["bulk"]):
                ref = dict(E[U]["buoyant"], source="check E")
            if ref is None:
                ref = dict(coupled(work / f"L_cpl_U{U}".replace(".", "p"), m, U, C.BLOCK_FLOW, ["inlet"]), source="run")
            lp = loop(work / f"L_loop_U{U}".replace(".", "p"), m, U, C.BLOCK_FLOW, ["inlet"])
            rise = ref["metrics"]["Tmax"] - T_IN
            rec = dict(U=U, mesh=tag, coupled=ref, loop=lp,
                       err_pct_of_rise=100 * (lp["metrics"]["Tmax"] - ref["metrics"]["Tmax"]) / rise)
            print(f"fan {U}: coupled {ref['metrics']['Tmax']:.3f}, loop {lp['metrics']['Tmax']:.3f} "
                  f"({rec['err_pct_of_rise']:+.2f} % of the rise), {lp['rounds']} rounds, {lp['total_s']:.0f} s", flush=True)
            out[f"fan_{U}"] = rec
            R.save("L", out)
    if "box" in a.only:                 # still air: does the box size matter?
        up, down, side, above, below = [float(x) for x in a.big_duct.split(",")]
        duct = dict(up=up, down=down, side=side, above=above, below=below)
        m, tag = mesh(work, duct)
        print(f"=== still air, larger box ({tag}, {len(m['bulk'])} tets)", flush=True)
        lp = loop(work / "L_loop_still_big", m, 0.0, FLOW_STILL, AMB_STILL)
        small = (out.get("still") or {}).get("loop") or {}
        rec = dict(U=0.0, mesh=tag, duct=duct, loop=lp, natural=natural_compare(lp["faces"]),
                   small_box_Tmax=(small.get("metrics") or {}).get("Tmax"))
        print(f"still, larger box: loop {lp['metrics']['Tmax']:.3f} (small box {rec['small_box_Tmax']}), "
              f"{lp['rounds']} rounds, {lp['total_s']:.0f} s", flush=True)
        print("   h against natural convection:", json.dumps(rec["natural"]), flush=True)
        out["still_big_box"] = rec
        R.save("L", out)
    if "still" in a.only:
        m, tag = mesh(work, STILL_DUCT)
        print(f"=== still air ({tag}, {len(m['bulk'])} tets)", flush=True)
        lp = loop(work / "L_loop_still", m, 0.0, FLOW_STILL, AMB_STILL)
        print(f"still: loop {lp['metrics']['Tmax']:.3f}, {lp['rounds']} rounds, {lp['total_s']:.0f} s", flush=True)
        rec = dict(U=0.0, mesh=tag, duct=STILL_DUCT, loop=lp, natural=natural_compare(lp["faces"]))
        out["still"] = rec
        R.save("L", out)
        print("   h against natural convection:", json.dumps(rec["natural"]), flush=True)
        old = (R.load().get("L") or {}).get("still_coupled_kept") or ((R.load().get("L") or {}).get("still") or {}).get("coupled")
        try:
            if a.keep_coupled and old:
                ref = old
            else:
                ref = coupled(work / "L_cpl_still", m, 0.0, FLOW_STILL, AMB_STILL, relax=1.0, ramp=(0.1, 0.3, 1.0),
                              steps=(12, 12, 32))
            out["still_coupled_kept"] = ref
            rise = ref["metrics"]["Tmax"] - T_IN
            rec.update(coupled=ref, err_pct_of_rise=100 * (lp["metrics"]["Tmax"] - ref["metrics"]["Tmax"]) / rise)
            print(f"still: coupled {ref['metrics']['Tmax']:.3f}, loop {lp['metrics']['Tmax']:.3f} "
                  f"({rec['err_pct_of_rise']:+.2f} % of the rise)", flush=True)
        except RuntimeError as e:
            rec["coupled_error"] = str(e)
            print(f"still: the coupled reference failed: {e}", flush=True)
        out["still"] = rec
        R.save("L", out)


if __name__ == "__main__":
    main()
