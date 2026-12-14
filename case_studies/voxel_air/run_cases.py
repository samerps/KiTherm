"""The voxel method's air cases on the 4-layer buck DC-DC board, through the app's code path
(kitherm.voxel.solve.run), one after the other on the GPU.

    python case_studies/voxel_air/run_cases.py [--solver metal|shim] [--cell 0.8] [--only laminar,lvel]

Writes results/<machine>/<case>.json (part temperatures, band, status, iterations, times, energy error) and
prints a Summary block at the end. Cases: the feasibility study's air runs (case_studies/voxel_gpu,
REPORT 5.4), so the numbers compare one to one: 2 m/s laminar / LVEL / wake-only LVEL without obstacles,
LVEL and laminar with the obstacles, 0.3 m/s with buoyancy, still air.
"""
import argparse
import json
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FAN = {"enabled": True, "method": "simulation", "inlet": "-x", "speed_m_s": 2.0}
CASES = {
    "laminar": dict(FAN, turbulence="auto", obstacles={"enabled": False}),
    "lvel": dict(FAN, turbulence="lvel", obstacles={"enabled": False}),
    "wake": dict(FAN, turbulence="lvel-wake", obstacles={"enabled": False}),
    "lvel_obst": dict(FAN, turbulence="lvel", obstacles={"enabled": True}),
    "laminar_obst": dict(FAN, turbulence="auto", obstacles={"enabled": True}),
    "buoy_0p3": dict(FAN, speed_m_s=0.3, buoyancy=True, obstacles={"enabled": False}),
    "still": dict(FAN, speed_m_s=0.0, buoyancy=True, obstacles={"enabled": False}),
    # the open-side rule's reach: still air in a box about twice as far out on every side
    "still_bigbox": dict(FAN, speed_m_s=0.0, buoyancy=True, obstacles={"enabled": False},
                         margins={"up": 100, "down": 200, "side": 46, "above": 80, "below": 40}),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--solver", default="metal")
    ap.add_argument("--cell", type=float, default=0.8)
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    from kitherm import project as P
    from kitherm.voxel.solve import run
    machine = "mac_m4" if platform.system() == "Darwin" else platform.node() or "cloud"
    out = Path(a.out) if a.out else Path(__file__).parent / "results" / machine
    out.mkdir(parents=True, exist_ok=True)
    names = [n for n in (a.only.split(",") if a.only else CASES) if a.only or n != "still_bigbox"]
    summary = []
    for name in names:
        tmp = Path(tempfile.mkdtemp(prefix="voxair_"))
        shutil.copytree(ROOT / "examples" / "buck_dcdc", tmp / "buck", ignore=shutil.ignore_patterns("thermal_sim"))
        pp = tmp / "buck" / "buck_dcdc.thermal.json"
        d = json.loads(pp.read_text())
        d.update(method="voxel", voxel={"air_cell_mm": a.cell, "air_dz_part_mm": 0.5}, airflow=CASES[name])
        d["geometry"]["copper_source"] = "builtin"
        pp.write_text(json.dumps(d))
        proj = P.load(pp)
        t0 = time.perf_counter()
        row = dict(case=name, cell_mm=a.cell, airflow=CASES[name])
        try:
            _, res = run(proj, name, solver=a.solver, log=lambda *m: print("   ", *m, flush=True))
            af = res["airflow"]
            row.update(ok=True, wall_s=time.perf_counter() - t0, status=af["status"],
                       iterations=af["flow"]["iterations"], T={s["ref"]: s["T_max_C"] for s in res["sources"]},
                       band={s["ref"]: s["band_K"] for s in res["sources"]}, energy_error_pct=res["energy_error_pct"],
                       outlet_rise_K=af["outlet_rise_K"], conv_W=af["conv_W"], rad_W=af["rad_W"],
                       times=af["times"], cells=af["flow"]["cells"], air_cells=af["flow"]["air_cells"],
                       backend=res.get("gpu"), nut_over_nu_max=af["flow"]["nut_over_nu_max"],
                       box_mm=af["box_mm"], history=af["history"])
        except Exception as e:      # noqa: BLE001 - recorded, the next case runs
            row.update(ok=False, wall_s=time.perf_counter() - t0, error=f"{type(e).__name__}: {e}")
        (out / f"{name}.json").write_text(json.dumps(row, indent=1, default=float))
        shutil.rmtree(tmp, ignore_errors=True)
        line = (f"{name:13s} " + (f"{row['status']:9s} it {row['iterations']:4d} Q2 {row['T']['Q2']:.2f} "
                                  f"± {row['band']['Q2']:.2f}  Q1 {row['T']['Q1']:.2f} L4 {row['T']['L4']:.2f} "
                                  f"U1 {row['T']['U1']:.2f}  err {row['energy_error_pct']:+.3f} %  "
                                  f"{row['wall_s']:.0f} s ({row['cells'] / 1e6:.2f} M cells)"
                                  if row["ok"] else f"FAILED after {row['wall_s']:.0f} s: {row['error']}"))
        print(line, flush=True)
        summary.append(line)
    print("\n=== Summary (" + machine + f", {a.solver}, {a.cell} mm) ===\n" + "\n".join(summary))


if __name__ == "__main__":
    main()
