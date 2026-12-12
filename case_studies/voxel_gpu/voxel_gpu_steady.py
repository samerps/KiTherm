"""The buck DC-DC example in air with the steady voxel flow solver (voxel/steady.py).

    python case_studies/voxel_gpu/voxel_gpu_steady.py [--only laminar,lvel-wake,lvel,still] [--h 0.8]

Same cases as voxel_gpu_mac_flow.py (--speed, 2 m/s by default, or still air with buoyancy; obstacles off unless --obstacles),
which marches them in time. Writes voxel_gpu_steady_<date>.json next to this file.
"""
import argparse, json, sys, time
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="laminar,lvel-wake,lvel,still")
    ap.add_argument("--h", type=float, default=0.8)
    ap.add_argument("--obstacles", action="store_true", help="the board's tall parts stand in the air")
    ap.add_argument("--speed", type=float, default=2.0, help="inlet speed of the forced cases (m/s)")
    ap.add_argument("--buoyancy", action="store_true", help="buoyancy in the forced cases too (a slow fan)")
    ap.add_argument("--dz-wall", type=float, default=None, help="first air cell above and below the parts (mm)")
    ap.add_argument("--dz-part", type=float, default=None, help="cell height inside the parts (mm; default 0.5)")
    ap.add_argument("--cfl", type=float, default=None)
    ap.add_argument("--scheme", default="quick", choices=("quick", "upwind"))
    a = ap.parse_args()
    from kitherm import project as P
    from voxel.steady import run_steady
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    base = P.load(str(REPO / "examples/buck_dcdc/buck_dcdc.thermal.json"))
    out = {}
    for case in a.only.split(","):
        still = case == "still"
        air = {"enabled": True, "speed_m_s": 0.0 if still else a.speed, "inlet": "-x", "method": "simulation",
               "turbulence": "laminar" if still else case, "obstacles": {"enabled": a.obstacles}}
        if still or a.buoyancy:
            air["buoyancy"] = True
        print(f"== {case}", flush=True)
        out[case] = run_steady(dict(base, airflow=air), a.h * 1e-3, device=dev, kernels=dev == "mps", cfl=a.cfl,
                               dz_wall=a.dz_wall and a.dz_wall * 1e-3, dz_body=a.dz_part and a.dz_part * 1e-3,
                               scheme=a.scheme, log=lambda *x: print(*x, flush=True))
    f = HERE / f"voxel_gpu_steady_{time.strftime('%Y%m%d_%H%M%S')}.json"
    f.write_text(json.dumps(out, indent=1, default=float))
    print("wrote", f.name)


if __name__ == "__main__":
    main()
