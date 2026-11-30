"""Airflow verification study: run the checks (one at a time) into --work.

  python case_studies/airflow_verification/run.py --work <scratch> [--only A,B,...]

A  plate: local h against the laminar flat-plate correlations
B  block: the loop against one coupled run (no buoyancy), 3 speeds
C  block: the loop from 0.1x, 1x, 10x the flat-plate h
D  block: tile size 1.5 / 3 / 6 mm against the coupled run
E  block: coupled runs with and without buoyancy, 3 speeds (Ri)
F  block: mesh refinement at 2 m/s (coupled run, both loops, air energy)
H  block: surface cells (finer air at the faces) at the nominal sizes
I  block, full model: boundary-layer prisms in the air (the loop, own solver)
J  the air temperature in the convective form against the energy-conserving one

Results go to results.json next to this file (merged per check).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import cases as C  # noqa: E402
from kitherm import airflow as A  # noqa: E402
from kitherm import sysmem  # noqa: E402

T_IN = 25.0
RES = HERE / "results.json"


def load():
    return json.loads(RES.read_text()) if RES.exists() else {}


def save(key, val):
    r = load()
    r[key] = val
    A.save_json(RES, r)


def peak_mb():
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ A: plate
def check_a(work: Path, speeds=(1.0, 2.0, 5.0), nears=(0.5, 0.3, 0.2), q_flux=100.0, tile=3.0):
    out = []
    for near in nears:
        d = work / f"A_plate_n{str(near).replace('.', 'p')}"
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        m = C.plate(d / "plate.msh", near=near)
        # the plate split into tiles along x, for the isothermal (loads) check
        m = A.retag(m, {"plate": lambda c, a: np.array([f"p{int(i):03d}" for i in np.floor(c[:, 0] / tile)], object)})
        A.write_mesh(m, d / "mesh")
        bcs = m["boundaries"]
        tiles = sorted(k for k in bcs if re.fullmatch(r"p\d{3}", k))
        n_tets = len(m["bulk"])
        for U in speeds:
            rec = dict(near_mm=near, U=U, tets=n_tets, nodes=len(m["X"]))
            flow = dict(C.PLATE_FLOW)
            flow.pop("plate")
            flow.update({t: "wall" for t in tiles})
            t_flow = A.run_sif(d, _flow(d, bcs, flow, U))
            rec["t_flow_s"] = round(t_flow, 1)
            # (1) uniform flux on the plate: local h = q / (T_w - T_in)
            A.write_air_heat_sif(d, "flux", bcs, T_IN, {}, "inlet", flux={t: q_flux for t in tiles})
            rec["t_heat_s"] = round(A.run_sif(d, "flux.sif"), 1)
            v = A.read_vtu(d / "mesh" / "flux_t0001.vtu", m["bnd_id"])
            Tm = A.tile_means(v, bcs)
            xs, hs = [], []
            for t in tiles:
                x = (int(t[1:]) + 0.5) * tile
                xs.append(x)
                hs.append(q_flux / (Tm[t] - T_IN))
            xs, hs = np.array(xs), np.array(hs)
            ref = A.flat_plate_h(xs * 1e-3, U, uniform_flux=True)
            rec["flux"] = dict(x_mm=xs.tolist(), h=hs.tolist(), h_ref=ref.tolist())
            far = xs > 10
            rec["flux_err_pct"] = dict(mean=float(100 * np.mean(hs[far] / ref[far] - 1)),
                                       max_abs=float(100 * np.max(np.abs(hs[far] / ref[far] - 1))))
            # the own solver's air heat solve (SPARTA / SciPy) on the same velocity
            from kitherm import fem
            To, Lo, _ = fem.solve_advection(m["X"] * 1e-3, m["bulk"], m["bnd"], m["bnd_id"], v["fields"]["velocity"],
                                            A.AIR["k"], A.AIR["rho"] * A.AIR["cp"], {bcs["inlet"]: T_IN + A.K0},
                                            {bcs[t]: q_flux for t in tiles}, log=lambda *_: None)
            Tmo = A.tile_means(dict(v, fields=dict(v["fields"], temperature=To)), bcs)
            ho = np.array([q_flux / (Tmo[t] - T_IN) for t in tiles])
            rec["flux_own"] = dict(h=ho.tolist(), err_pct=dict(mean=float(100 * np.mean(ho[far] / ref[far] - 1)),
                                                               max_abs=float(100 * np.max(np.abs(ho[far] / ref[far] - 1)))))
            # energy: plate heat vs outlet enthalpy flow
            q_in = q_flux * sum(m["_area"][t] for t in tiles) * 1e-6
            q_out = A.outlet_enthalpy(v, bcs["outlet"], (1, 0, 0), T_IN)
            q_inlet = A.tile_loads(v, bcs, ["inlet"])["inlet"]
            rec["mass_out_in"] = A.volume_flow(v, bcs["outlet"], (1, 0, 0)) / A.volume_flow(v, bcs["inlet"], (1, 0, 0))
            rec["flux_energy"] = dict(q_plate_W=q_in, q_outlet_W=q_out, q_inlet_W=q_inlet,
                                      err_pct=100 * (q_out - q_in - q_inlet) / q_in)
            # (2) isothermal plate (tiles held at T_in + 20): heat per tile from the loads
            Tw = T_IN + 20.0
            A.write_air_heat_sif(d, "iso", bcs, T_IN, {t: Tw for t in tiles}, "inlet")
            A.run_sif(d, "iso.sif")
            v = A.read_vtu(d / "mesh" / "iso_t0001.vtu", m["bnd_id"])
            ql = A.tile_loads(v, bcs, tiles + ["inlet"])
            hi = np.array([ql[t] / (m["_area"][t] * 1e-6 * (Tw - T_IN)) for t in tiles])
            refi = A.flat_plate_h(xs * 1e-3, U)
            q_tot = sum(ql[t] for t in tiles)
            q_out = A.outlet_enthalpy(v, bcs["outlet"], (1, 0, 0), T_IN)
            # mean h over the plate against 0.664 Re_L^1/2 Pr^1/3 k / L
            L = C.PLATE["L"] * 1e-3
            hbar_ref = 2 * A.flat_plate_h(L, U)
            hbar = q_tot / (sum(m["_area"][t] for t in tiles) * 1e-6 * (Tw - T_IN))
            rec["iso"] = dict(x_mm=xs.tolist(), h=hi.tolist(), h_ref=refi.tolist(), hbar=hbar, hbar_ref=hbar_ref,
                              hbar_err_pct=100 * (hbar / hbar_ref - 1),
                              err_pct_far=dict(mean=float(100 * np.mean(hi[far] / refi[far] - 1)),
                                               max_abs=float(100 * np.max(np.abs(hi[far] / refi[far] - 1)))),
                              energy_err_pct=100 * (q_out - q_tot - ql["inlet"]) / q_tot)
            print(f"A near {near} U {U}: flux h err mean {rec['flux_err_pct']['mean']:+.1f} % "
                  f"(max {rec['flux_err_pct']['max_abs']:.1f}; own {rec['flux_own']['err_pct']['mean']:+.1f}), energy {rec['flux_energy']['err_pct']:+.2f} %; "
                  f"iso hbar {hbar:.2f} vs {hbar_ref:.2f} ({rec['iso']['hbar_err_pct']:+.1f} %), "
                  f"energy {rec['iso']['energy_err_pct']:+.2f} %; mass out/in {rec['mass_out_in']:.4f}; flow {t_flow:.0f} s, {n_tets} tets", flush=True)
            out.append(rec)
            save("A", out)
    return out


def _flow(d, bcs, flow, U, relax=0.7):
    A.write_flow_sif(d, bcs, flow, U, T_IN, relax=relax)
    return "flow.sif"

# ------------------------------------------------------------------ the block case
def block_mesh(work: Path, near=0.5, far=4.0, near_block=0.4, wall=None):
    """The conforming air + solid mesh (cached as npz). wall: surface cells
    (cases.block)."""
    from kitherm import mesh_io
    tag = f"n{near}_b{near_block}_f{far}".replace(".", "p")
    if wall:
        tag += f"_w{wall['where']}{wall['h']}d{wall['d']}".replace(".", "p")
    d = work / "block_mesh" / tag
    f = d / "mesh.npz"
    if not f.exists():
        d.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        m = C.block(d / "block.msh", near=near, far=far, near_block=near_block, wall=wall)
        mesh_io.save_npz(m, f)
        print(f"block mesh {tag}: {len(m['X'])} nodes, {len(m['bulk'])} tets ({time.time() - t0:.0f} s)", flush=True)
    return mesh_io.load_npz(f), tag


def tiling(tile: float, full=False):
    """Tile functions for the solid's faces to the air (same in every mesh).
    full: the model without the symmetry plane (check I)."""
    L, W2 = C.BOARD["L"], C.BOARD["W"] / 2
    y0 = -W2 if full else 0.0
    sbox = C.SOURCE_BOX_FULL if full else C.SOURCE_BOX
    grid = lambda pre: (lambda c, a: np.array([f"{pre}_{i:02d}_{j:02d}" for i, j in zip(*A.grid_tile(c, tile))], object))

    def edge(c, a):
        f = A.box_face(c, (0, y0, 0, L, W2, C.BOARD["t"]))
        return np.array([f"be_{x}" for x in f], object)

    def blk(c, a):
        return np.array([f"blk_{x}" for x in A.box_face(c, sbox)], object)
    return {"board_top": grid("bt"), "board_bottom": grid("bb"), "board_edge": edge, "block_faces": blk}


def is_tile(n):
    return n.split("_")[0] in ("bt", "bb", "be", "blk")


class Block:
    """One block case: the solid and the air meshes (split from the
    conforming mesh), tiled; solid and air solves for the loop, either engine."""

    def __init__(self, work: Path, m: dict, tile: float, U: float, engine="elmer", air_engine=None,
                 flow_cache: Path | None = None, air_mesh: dict | None = None, full=False, conservative=True):
        self.d, self.U, self.engine = work, U, engine
        self.flow_cache = flow_cache
        self.air_engine = air_engine or engine
        self.full = full
        self.conservative = conservative
        self.power = C.POWER_W * (2 if full else 1)
        tf = tiling(tile, full)
        self.solid = A.retag(A.submesh(m, ["board", "block"]), tf)
        # the air: from the same conforming mesh, or its own (check I: with a boundary layer)
        self.air = A.retag(air_mesh if air_mesh is not None else A.submesh(m, ["air"]), tf)
        self.tiles = sorted(n for n in self.solid["boundaries"] if is_tile(n))
        assert self.tiles == sorted(n for n in self.air["boundaries"] if is_tile(n)), "tiles differ"
        self.area = {t: self.solid["_area"][t] for t in self.tiles}
        (work / "solid").mkdir(parents=True, exist_ok=True)
        (work / "air").mkdir(parents=True, exist_ok=True)
        A.write_mesh(self.solid, work / "solid" / "mesh")
        if self.engine == "own":
            from kitherm import mesh_io
            mesh_io.save_npz(self.solid, work / "solid" / "mesh" / "mesh.npz")
        A.write_mesh(self.air, work / "air" / "mesh")
        self.block_nodes = np.unique(self.solid["bulk"][self.solid["body"] == self.solid["bodies"]["block"]])
        self.times = dict(flow=0.0, air=[], solid=[])
        self._cache = {}

    def flow(self):
        """The flow, once per mesh and speed: forced air does not depend on the
        temperatures, the tiling or the engine (the air mesh's nodes are the
        same for any tile size), so it is cached and copied into each case."""
        mesh = self.d / "air" / "mesh"
        fc = self.flow_cache
        if fc and (fc / "flow.result").exists():
            for f in ("flow.result", "flow.result.pos", "flow_t0001.vtu"):
                if (fc / f).exists():
                    shutil.copy(fc / f, mesh / f)
            self.times["flow"] = json.loads((fc / "time.json").read_text())["flow_s"]
            self.times["flow_cached"] = True
        if not (mesh / "flow_t0001.vtu").exists():
            flow = dict(C.BLOCK_FULL_FLOW if self.full else C.BLOCK_FLOW,
                        **{t: "wall" for t in self.tiles})     # the solid's faces: no-slip
            A.write_flow_sif(self.d / "air", self.air["boundaries"], flow, self.U, T_IN)
            self.times["flow"] = round(A.run_sif(self.d / "air", "flow.sif"), 1)
            if fc:
                fc.mkdir(parents=True, exist_ok=True)
                for f in ("flow.result", "flow.result.pos", "flow_t0001.vtu"):
                    if (mesh / f).exists():
                        shutil.copy(mesh / f, fc / f)
                (fc / "time.json").write_text(json.dumps(dict(flow_s=self.times["flow"])))
        self.vflow = A.read_vtu(self.d / "air" / "mesh" / "flow_t0001.vtu", self.air["bnd_id"])

    def solid_solve(self, robin):
        t0 = time.time()
        d = self.d / "solid"
        solids = {"board": dict(C.SOLIDS["board"]), "block": dict(C.SOLIDS["block"])}
        vol = C.BLOCK["l"] * C.BLOCK["w"] / (1 if self.full else 2) * C.BLOCK["h"] * 1e-9
        solids["block"]["q"] = self.power / vol
        A.write_solid_sif(d, "case", self.solid["bodies"], self.solid["boundaries"], solids, robin, T_IN)
        if self.engine == "own":
            from kitherm import fem
            fem.solve_case(d, log=lambda *_: None)
        else:
            A.run_sif(d, "case.sif")
        v = A.read_vtu(d / "mesh" / "case_t0001.vtu", self.solid["bnd_id"])
        self.vsolid = v
        Ts = A.tile_means(v, self.solid["boundaries"])
        T = v["fields"]["temperature"] - A.K0
        bt = [t for t in self.tiles if t.startswith("bt_")]
        met = dict(Tmax=float(T[self.block_nodes].max()),
                   T_board_top=float(sum(Ts[t] * self.area[t] for t in bt) / sum(self.area[t] for t in bt)),
                   T_block_top=Ts["blk_top"])
        self.times["solid"].append(round(time.time() - t0, 1))
        return {t: Ts[t] for t in self.tiles}, met

    def air_solve(self, Ts):
        t0 = time.time()
        b = self.air["boundaries"]
        if self.air_engine == "own":
            from kitherm import fem
            fixed = {b["inlet"]: T_IN + A.K0, **{b[t]: Ts[t] + A.K0 for t in self.tiles}}
            T, loads, info = fem.solve_advection(self.air["X"] * 1e-3, self.air["bulk"], self.air["bnd"],
                                              self.air["bnd_id"], self.vflow["fields"]["velocity"], A.AIR["k"],
                                              A.AIR["rho"] * A.AIR["cp"], fixed, log=lambda *_: None,
                                              cache=self._cache, conservative=self.conservative,
                                              T_ref=T_IN + A.K0)
            v = dict(self.vflow, fields=dict(self.vflow["fields"], temperature=T, **{"temperature loads": loads}))
            self.air_solver = "sparta (" + info["backend"] + ")" if info.get("backend") else "scipy"
        else:
            A.write_air_heat_sif(self.d / "air", "heat", b, T_IN, Ts, "inlet")
            A.run_sif(self.d / "air", "heat.sif")
            v = A.read_vtu(self.d / "air" / "mesh" / "heat_t0001.vtu", self.air["bnd_id"])
        self.vair = v
        q = A.tile_loads(v, b, self.tiles + ["inlet"])
        self.q_inlet = q.pop("inlet")
        self.times["air"].append(round(time.time() - t0, 1))
        return q

    def h0(self, scale=1.0):
        """Flat-plate h at each tile's distance from the board's leading edge."""
        c, a = A.tri_geometry(self.solid)
        names = self.solid["_tri_name"]
        out = {}
        for t in self.tiles:
            s = names == t
            x = float((c[s, 0] * a[s]).sum() / a[s].sum())
            out[t] = scale * float(A.flat_plate_h(max(x, 1.0) * 1e-3, self.U))
        return out

    def energy(self):
        b = self.air["boundaries"]
        q_out = A.outlet_enthalpy(self.vair, b["outlet"], (1, 0, 0), T_IN)
        return dict(q_tiles_W=sum(self.last_q.values()), q_inlet_W=self.q_inlet, q_outlet_W=q_out,
                    air_err_pct=100 * (q_out - sum(self.last_q.values()) - self.q_inlet) / self.power,
                    solid_err_pct=100 * (sum(self.last_q.values()) - self.power) / self.power)


def _solid_solver(work: Path, engine: str) -> str:
    if engine != "own":
        return "elmer"
    try:
        st = json.loads((work / "solid" / "fem_stats.json").read_text())
        return st["solver"] + (f" ({st['backend']})" if st.get("backend") else "")
    except (OSError, KeyError, ValueError):
        return "own"


def run_loop_case(work: Path, m, tile=3.0, U=2.0, h_scale=1.0, engine="elmer", air_engine=None, max_rounds=15,
                  relax=1.0, tag=None, conservative=True):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    t0 = time.time()
    fc = work.parent / "flow_cache" / f"{tag}_U{U}".replace(".", "p") if tag else None
    B = Block(work, m, tile, U, engine, air_engine, flow_cache=fc, conservative=conservative)
    B.flow()
    res = A.run_loop(B.solid_solve, B.air_solve, B.area, T_IN, B.h0(h_scale), max_rounds=max_rounds, relax=relax,
                     log=lambda s: print("   " + s, flush=True))
    B.last_q = res["q_tiles"]
    out = dict(tile_mm=tile, U=U, h_scale=h_scale, relax=relax, engine=engine, conservative=conservative, air_engine=B.air_engine, tiles=len(B.tiles),
               converged=res["converged"], rounds=res["rounds"], history=res["history"], metrics=res["metrics"],
               energy=B.energy(), times=dict(B.times, total=round(time.time() - t0, 1)),
               air_solver=getattr(B, "air_solver", "elmer"), solid_solver=_solid_solver(work, engine),
               air_tets=len(B.air["bulk"]), solid_tets=len(B.solid["bulk"]),
               h_tiles={t: v for t, v in res["h_tiles"].items()}, T_tiles=res["T_tiles"])
    return out


def run_coupled(work: Path, m, U=2.0, buoyancy=False, tile=3.0, relax=0.7):
    """One coupled Elmer run on the conforming mesh."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    t0 = time.time()
    mt = A.retag(m, tiling(tile))
    A.write_mesh(mt, work / "mesh")
    solids = {"board": dict(C.SOLIDS["board"]), "block": dict(C.SOLIDS["block"])}
    solids["block"]["q"] = C.POWER_W / (C.BLOCK["l"] * C.BLOCK["w"] / 2 * C.BLOCK["h"] * 1e-9)
    iface = sorted(n for n in mt["boundaries"] if is_tile(n))
    A.write_coupled_sif(work, "coupled", mt["bodies"], mt["boundaries"], C.BLOCK_FLOW, U, T_IN, "inlet", solids,
                        iface, buoyancy=buoyancy, relax=relax)
    ok, err = True, None
    try:
        A.run_sif(work, "coupled.sif")
    except RuntimeError as e:
        ok, err = False, str(e)
    out = dict(U=U, buoyancy=buoyancy, ok=ok, error=err, seconds=round(time.time() - t0, 1), tets=len(mt["bulk"]))
    if not ok:
        return out
    v = A.read_vtu(work / "mesh" / "coupled_t0001.vtu", mt["bnd_id"])
    T = v["fields"]["temperature"] - A.K0
    blk = np.unique(mt["bulk"][mt["body"] == mt["bodies"]["block"]])
    Ts = A.tile_means(v, mt["boundaries"])
    bt = [t for t in iface if t.startswith("bt_")]
    ar = mt["_area"]
    out.update(metrics=dict(Tmax=float(T[blk].max()),
                            T_board_top=float(sum(Ts[t] * ar[t] for t in bt) / sum(ar[t] for t in bt)),
                            T_block_top=Ts["blk_top"]),
               T_tiles={t: Ts[t] for t in iface},
               q_outlet_W=A.outlet_enthalpy(v, mt["boundaries"]["outlet"], (1, 0, 0), T_IN))
    # did the steady iterations converge? (buoyancy: flow and heat iterate)
    log = (work / "coupled.log").read_text()
    its = [int(x) for x in re.findall(r"SS \(ITER=(\d+)\).*heat equation", log)]
    out["steady_iterations"] = max(its) if its else None
    out["steady_converged"] = (not buoyancy) or (bool(its) and max(its) < 60)
    return out


SPEEDS = (2.0, 0.5, 0.1)


def check_b(work: Path, speeds=SPEEDS):
    m, tag = block_mesh(work)
    out = load().get("B", [])
    for U in speeds:
        c = run_coupled(work / f"B_coupled_U{U}".replace(".", "p"), m, U)
        print(f"B U {U}: coupled Tmax {c.get('metrics', {}).get('Tmax')}, {c['seconds']} s", flush=True)
        rec = dict(U=U, mesh=tag, coupled=c)
        for eng in ("elmer", "own"):
            lp = run_loop_case(work / f"B_loop_{eng}_U{U}".replace(".", "p"), m, 3.0, U, engine=eng, tag=tag)
            e = 100 * (lp["metrics"]["Tmax"] - c["metrics"]["Tmax"]) / (c["metrics"]["Tmax"] - T_IN)
            print(f"B U {U} {eng}: loop Tmax {lp['metrics']['Tmax']:.3f} in {lp['rounds']} rounds; "
                  f"err {e:+.2f} % of the rise", flush=True)
            rec[f"loop_{eng}"] = lp
            rec[f"err_{eng}_pct_of_rise"] = e
        out = [r for r in out if r["U"] != U] + [rec]
        save("B", out)


def check_c(work: Path, U=2.0, scales=(0.1, 1.0, 10.0)):
    m, tag = block_mesh(work)
    out = []
    for sc in scales:
        lp = run_loop_case(work / f"C_loop_h{sc}".replace(".", "p"), m, 3.0, U, h_scale=sc, tag=tag)
        print(f"C h0 x {sc}: Tmax {lp['metrics']['Tmax']:.4f} in {lp['rounds']} rounds", flush=True)
        out.append(dict(h_scale=sc, mesh=tag, loop=lp))
        save("C", out)


def check_d(work: Path, U=2.0, tiles=(1.5, 3.0, 6.0)):
    m, tag = block_mesh(work)
    c = next((r["coupled"] for r in load().get("B", []) if r["U"] == U), None) or \
        run_coupled(work / f"B_coupled_U{U}".replace(".", "p"), m, U)
    out = []
    for t in tiles:
        lp = run_loop_case(work / f"D_loop_t{t}".replace(".", "p"), m, t, U, tag=tag)
        e = 100 * (lp["metrics"]["Tmax"] - c["metrics"]["Tmax"]) / (c["metrics"]["Tmax"] - T_IN)
        eb = 100 * (lp["metrics"]["T_board_top"] - c["metrics"]["T_board_top"]) / (c["metrics"]["T_board_top"] - T_IN)
        print(f"D tile {t}: Tmax err {e:+.2f} %, board top err {eb:+.2f} % of the rise", flush=True)
        out.append(dict(tile_mm=t, mesh=tag, loop=lp, coupled_Tmax=c["metrics"]["Tmax"], err_pct_of_rise=e,
                        board_err_pct_of_rise=eb))
        save("D", out)


def check_f(work: Path, U=2.0, meshes=((1.0, 0.8), (0.5, 0.4), (0.35, 0.28))):
    """Mesh refinement at 2 m/s: coupled run and both loops per mesh; the air
    energy balance (outlet against the heat in) as the discretisation check."""
    out = []
    for near, nb in meshes:
        m, tag = block_mesh(work, near=near, near_block=nb)
        c = next((b["coupled"] for b in load().get("B", []) if b["U"] == U and b["mesh"] == tag), None) or \
            run_coupled(work / f"F_coupled_{tag}", m, U)
        rec = dict(near_mm=near, near_block_mm=nb, mesh=tag, tets=len(m["bulk"]), nodes=len(m["X"]), coupled=c,
                   coupled_air_err_pct=100 * (c["q_outlet_W"] - C.POWER_W) / C.POWER_W)
        for eng in ("elmer", "own"):
            lp = run_loop_case(work / f"F_loop_{eng}_{tag}", m, 3.0, U, engine=eng, tag=tag)
            rec[f"loop_{eng}"] = lp
            rec[f"err_{eng}_pct_of_rise"] = 100 * (lp["metrics"]["Tmax"] - c["metrics"]["Tmax"]) / (c["metrics"]["Tmax"] - T_IN)
        print(f"F {tag}: {len(m['bulk'])} tets; coupled Tmax {c['metrics']['Tmax']:.3f} ({c['seconds']} s), air energy "
              f"{rec['coupled_air_err_pct']:+.1f} %; loop elmer {rec['err_elmer_pct_of_rise']:+.2f} %, own "
              f"{rec['err_own_pct_of_rise']:+.2f} % of the rise", flush=True)
        out.append(rec)
        save("F", out)


H_VARIANTS = [dict(where="block", h=0.2, d=0.6), dict(where="block", h=0.12, d=0.6),
              dict(where="near", h=0.2, d=0.6), dict(where="near", h=0.12, d=0.6),
              dict(where="all", h=0.25, d=0.6)]


def check_h(work: Path, U=2.0, variants=None):
    """Surface cells (cases.block wall=...) at the nominal sizes: coupled run
    and the own (SPARTA) loop per variant; check F's meshes are the baseline."""
    out = load().get("H", [])
    done = {r["mesh"] for r in out if r.get("coupled", {}).get("ok")}
    for w in variants or H_VARIANTS:
        tag0 = f"n0p5_b0p4_f4p0_w{w['where']}{w['h']}d{w['d']}".replace(".", "p")
        if tag0 in done:
            print(f"H {tag0}: done, skipped", flush=True)
            continue
        t0 = time.time()
        m, tag = block_mesh(work, wall=w)
        t_mesh = time.time() - t0
        c = run_coupled(work / f"H_coupled_{tag}", m, U)
        lp = run_loop_case(work / f"H_loop_own_{tag}", m, 3.0, U, engine="own", tag=tag)
        rec = dict(wall=w, mesh=tag, tets=len(m["bulk"]), nodes=len(m["X"]),
                   air_tets=int((m["body"] == m["bodies"]["air"]).sum()), mesh_s=round(t_mesh, 1),
                   coupled=c, loop_own=lp,
                   err_own_pct_of_rise=100 * (lp["metrics"]["Tmax"] - c["metrics"]["Tmax"]) / (c["metrics"]["Tmax"] - T_IN),
                   coupled_air_err_pct=100 * (c["q_outlet_W"] - C.POWER_W) / C.POWER_W)
        print(f"H {tag}: {rec['tets']:,} tets; coupled Tmax {c['metrics']['Tmax']:.3f} ({c['seconds']} s), air energy "
              f"{rec['coupled_air_err_pct']:+.1f} %; loop own {rec['err_own_pct_of_rise']:+.2f} % of the rise; "
              f"flow {lp['times']['flow']} s", flush=True)
        out = [r for r in out if r["mesh"] != tag] + [rec]
        save("H", out)
        # the result files are large (ASCII VTU): keep the numbers, not the files
        for dd in (work / f"H_coupled_{tag}", work / f"H_loop_own_{tag}"):
            shutil.rmtree(dd, ignore_errors=True)


def full_mesh(work: Path, bl=None, solids=True, near=0.5, near_block=0.4, far=4.0):
    """check I's meshes (cached): the full block, conforming air + solid
    without a boundary layer, or the air alone with one."""
    from kitherm import mesh_io
    tag = f"full_n{near}_b{near_block}_f{far}".replace(".", "p")
    if bl:
        tag += f"_bl{bl['n']}x{bl['h1']}g{bl.get('growth', 1.3)}".replace(".", "p")
    if not solids:
        tag += "_air"
    d = work / "block_mesh" / tag
    f = d / "mesh.npz"
    if not f.exists():
        d.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        m = C.block_full(d / "block.msh", near=near, far=far, near_block=near_block, bl=bl, solids=solids)
        mesh_io.save_npz(m, f)
        (d / "block.msh").unlink()
        print(f"block mesh {tag}: {len(m['X'])} nodes, {len(m['bulk'])} tets ({time.time() - t0:.0f} s)", flush=True)
    return mesh_io.load_npz(f), tag


I_VARIANTS = [None, dict(n=3, h1=0.03, growth=1.3)]


def check_i(work: Path, U=2.0, variants=None):
    """Boundary-layer cells in the air (the full block, no symmetry plane):
    the own (SPARTA) loop with the same board mesh and an air mesh without /
    with thin prism layers on the solid's faces. Gmsh cannot mesh the layers
    together with the solid volumes, so there is no coupled run here; the
    reference is check F's extrapolated value (same flow and power density)."""
    m, mtag = full_mesh(work)
    out = load().get("I", [])
    for bl in variants or I_VARIANTS:
        air, atag = (full_mesh(work, bl=bl, solids=False) if bl else (A.submesh(m, ["air"]), mtag))
        tag = atag
        wd = work / f"I_loop_own_{tag}"
        if wd.exists():
            shutil.rmtree(wd)
        wd.mkdir(parents=True)
        t0 = time.time()
        B = Block(wd, m, 3.0, U, "own", flow_cache=work / "flow_cache" / f"{tag}_U{U}".replace(".", "p"),
                  air_mesh=air, full=True)
        B.flow()
        res = A.run_loop(B.solid_solve, B.air_solve, B.area, T_IN, B.h0(), max_rounds=15,
                         log=lambda s_: print("   " + s_, flush=True))
        B.last_q = res["q_tiles"]
        rec = dict(bl=bl, mesh=tag, air_tets=len(B.air["bulk"]), solid_tets=len(B.solid["bulk"]),
                   metrics=res["metrics"], rounds=res["rounds"], converged=res["converged"], energy=B.energy(),
                   times=dict(B.times, total=round(time.time() - t0, 1)))
        print(f"I {tag}: air {rec['air_tets']:,} tets; loop Tmax {res['metrics']['Tmax']:.3f} in {res['rounds']} rounds; "
              f"flow {B.times['flow']} s; air energy {rec['energy']['air_err_pct']:+.1f} %", flush=True)
        out = [r for r in out if r["mesh"] != tag] + [rec]
        save("I", out)
        shutil.rmtree(wd, ignore_errors=True)


def check_j(work: Path, plate_nears=(0.5, 0.3), plate_speeds=(2.0, 5.0), speeds=SPEEDS, q_flux=100.0, tile=3.0):
    """The air temperature solve in the convective form (u.grad T, Elmer's and
    the own solver's until now) against the divergence (energy-conserving)
    form. Plate: local h against the correlation and the energy balance.
    Block: the own loop against check B's coupled Elmer run."""
    from kitherm import fem
    out = load().get("J", {})
    plate = []
    for near in plate_nears:
        d = work / f"J_plate_n{str(near).replace('.', 'p')}"
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        m = C.plate(d / "plate.msh", near=near)
        m = A.retag(m, {"plate": lambda c, a: np.array([f"p{int(i):03d}" for i in np.floor(c[:, 0] / tile)], object)})
        A.write_mesh(m, d / "mesh")
        bcs = m["boundaries"]
        tiles = sorted(k for k in bcs if re.fullmatch(r"p\d{3}", k))
        x = np.array([(int(t[1:]) + 0.5) * tile for t in tiles])
        far = x > 10
        area = sum(m["_area"][t] for t in tiles) * 1e-6
        for U in plate_speeds:
            flow = dict(C.PLATE_FLOW)
            flow.pop("plate")
            flow.update({t: "wall" for t in tiles})
            A.run_sif(d, _flow(d, bcs, flow, U))
            v = A.read_vtu(d / "mesh" / "flow_t0001.vtu", m["bnd_id"])
            vel = v["fields"]["velocity"]
            rec = dict(near_mm=near, U=U)
            ref = A.flat_plate_h(x * 1e-3, U, uniform_flux=True)
            refi = A.flat_plate_h(x * 1e-3, U)
            for cons in (False, True):
                key = "cons" if cons else "conv"
                # uniform flux: local h
                T, L, info = fem.solve_advection(m["X"] * 1e-3, m["bulk"], m["bnd"], m["bnd_id"], vel, A.AIR["k"],
                                                 A.AIR["rho"] * A.AIR["cp"], {bcs["inlet"]: T_IN + A.K0},
                                                 {bcs[t]: q_flux for t in tiles}, log=lambda *_: None,
                                                 conservative=cons, T_ref=T_IN + A.K0)
                vv = dict(v, fields=dict(v["fields"], temperature=T))
                Tm = A.tile_means(vv, bcs)
                h = np.array([q_flux / (Tm[t] - T_IN) for t in tiles])
                qo = A.outlet_enthalpy(vv, bcs["outlet"], (1, 0, 0), T_IN)
                # isothermal: mean h
                Ti, Li, infi = fem.solve_advection(m["X"] * 1e-3, m["bulk"], m["bnd"], m["bnd_id"], vel, A.AIR["k"],
                                                   A.AIR["rho"] * A.AIR["cp"],
                                                   {bcs["inlet"]: T_IN + A.K0, **{bcs[t]: T_IN + 20 + A.K0 for t in tiles}},
                                                   log=lambda *_: None, conservative=cons, T_ref=T_IN + A.K0)
                vi = dict(v, fields=dict(v["fields"], temperature=Ti, **{"temperature loads": Li}))
                ql = A.tile_loads(vi, bcs, tiles + ["inlet"])
                hbar = sum(ql[t] for t in tiles) / (area * 20.0)
                rec[key] = dict(h=h.tolist(), flux_err_mean=float(100 * np.mean(h[far] / ref[far] - 1)),
                                flux_err_max=float(100 * np.max(np.abs(h[far] / ref[far] - 1))),
                                flux_energy_err=float(100 * (qo - q_flux * area) / (q_flux * area)),
                                hbar=hbar, hbar_err=float(100 * (hbar / (2 * A.flat_plate_h(C.PLATE["L"] * 1e-3, U)) - 1)),
                                iso_exact_out_in=(infi.get("heat_out_W"), infi.get("heat_in_W")))
            print(f"J plate {near} mm {U} m/s: local h {rec['conv']['flux_err_mean']:+.1f} -> {rec['cons']['flux_err_mean']:+.1f} %; "
                  f"mean h {rec['conv']['hbar_err']:+.1f} -> {rec['cons']['hbar_err']:+.1f} %; energy "
                  f"{rec['conv']['flux_energy_err']:+.1f} -> {rec['cons']['flux_energy_err']:+.1f} %", flush=True)
            plate.append(rec)
            out["plate"] = plate
            save("J", out)
        shutil.rmtree(d, ignore_errors=True)
    m, tag = block_mesh(work)
    blk = []
    B_ = {b["U"]: b for b in load().get("B", [])}
    for U in speeds:
        c = B_[U]["coupled"]
        rec = dict(U=U, coupled_Tmax=c["metrics"]["Tmax"])
        for cons in (False, True):
            lp = run_loop_case(work / f"J_loop_U{U}_{int(cons)}".replace(".", "p"), m, 3.0, U, engine="own", tag=tag,
                               conservative=cons)
            rec["cons" if cons else "conv"] = dict(Tmax=lp["metrics"]["Tmax"], rounds=lp["rounds"], energy=lp["energy"],
                                                    err_pct_of_rise=100 * (lp["metrics"]["Tmax"] - c["metrics"]["Tmax"]) /
                                                    (c["metrics"]["Tmax"] - T_IN))
            shutil.rmtree(work / f"J_loop_U{U}_{int(cons)}".replace(".", "p"), ignore_errors=True)
        print(f"J block {U} m/s: coupled {c['metrics']['Tmax']:.2f}; loop convective {rec['conv']['Tmax']:.2f} "
              f"({rec['conv']['err_pct_of_rise']:+.2f} %), conservative {rec['cons']['Tmax']:.2f} "
              f"({rec['cons']['err_pct_of_rise']:+.2f} %); air energy {rec['conv']['energy']['air_err_pct']:+.1f} -> "
              f"{rec['cons']['energy']['air_err_pct']:+.1f} %", flush=True)
        blk.append(rec)
        out["block"] = blk
        save("J", out)


def check_e(work: Path, speeds=SPEEDS):
    """Coupled runs with buoyancy (Boussinesq, gravity -z); the forced runs
    without it are check B's coupled runs on the same mesh."""
    m, tag = block_mesh(work)
    out = load().get("E", [])
    for U in speeds:
        c1 = run_coupled(work / f"E_buoy_U{U}".replace(".", "p"), m, U, buoyancy=True, relax=0.5)
        print(f"E U {U}: buoyant {'ok' if c1['ok'] else 'FAILED'} Tmax {c1.get('metrics', {}).get('Tmax')} "
              f"({c1['seconds']} s)", flush=True)
        out = [r for r in out if r["U"] != U] + [dict(U=U, mesh=tag, buoyant=c1)]
        save("E", out)
    summarize_e()


def summarize_e():
    """Buoyancy effect against Ri, from E's buoyant runs and B's forced ones."""
    r = load()
    B = {b["U"]: b["coupled"] for b in r.get("B", [])}
    out = []
    for e in r.get("E", []):
        c0 = B.get(e["U"])
        if not c0 or not c0.get("ok"):
            out.append(e)
            continue
        rise = c0["metrics"]["Tmax"] - T_IN
        e = dict(e, Ri=A.richardson(rise, C.BOARD["L"] * 1e-3, e["U"]), forced_Tmax=c0["metrics"]["Tmax"])
        if e["buoyant"].get("ok"):
            e["effect_pct_of_rise"] = 100 * (e["buoyant"]["metrics"]["Tmax"] - c0["metrics"]["Tmax"]) / rise
        out.append(e)
        print(f"E U {e['U']}: Ri {e['Ri']:.3g}, buoyancy effect {e.get('effect_pct_of_rise', float('nan')):+.2f} % "
              "of the rise", flush=True)
    save("E", out)


CHECKS = {"A": check_a, "B": check_b, "C": check_c, "D": check_d, "E": check_e, "F": check_f, "H": check_h,
          "I": check_i, "J": check_j}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="A,B,C,D,E,F")
    ap.add_argument("--quick", action="store_true", help="fewer cases (one mesh, one speed)")
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    for k in a.only.split(","):
        t0 = time.time()
        if a.quick and k == "A":
            check_a(work, speeds=(2.0,), nears=(0.4,))
        else:
            CHECKS[k](work)
        print(f"check {k}: {time.time() - t0:.0f} s", flush=True)
