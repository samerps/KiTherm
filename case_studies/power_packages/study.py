"""Run every TO-247 and DPAK variant (make_boards.VARIANTS) one after the other and
collect the results in study_results.json.

    python case_studies/power_packages/study.py              # all variants
    python case_studies/power_packages/study.py plain_die    # some
    python case_studies/power_packages/study.py --mesh-check # + dpak_min_die and to247_plain_die at half the sizes

Copper from KiCad needs kicad-cli (KICAD_CLI); one run at a time.
"""
import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))


def run(proj_path: Path) -> dict:
    t0 = time.time()
    p = subprocess.run([sys.executable, "-m", "kitherm", "run", str(proj_path)], cwd=ROOT,
                       capture_output=True, text=True)
    log = HERE / "logs" / (proj_path.stem.replace(".thermal", "") + ".log")
    log.parent.mkdir(exist_ok=True)
    log.write_text(p.stdout + p.stderr)
    if p.returncode:
        raise SystemExit(f"{proj_path.name} failed (exit {p.returncode}); see {log}")
    proj = json.loads(proj_path.read_text())
    res = json.loads((HERE / proj["output_dir"] / proj["case"] / "results.json").read_text())
    s = res["sources"][0]
    surf = res["surfaces"]
    part = sum(v["heat_out_W"] for k, v in surf.items() if k.startswith("src_"))
    return dict(T_max_C=round(s["T_max_C"], 2), rise_K=round(s["rise_K"], 2), theta_JA=round(s["rth_K_per_W"], 2),
                solids={x["name"]: dict(T_max_C=round(x["T_max_C"], 2), T_mean_C=round(x["T_mean_C"], 2))
                        for x in s["solids"]},
                heat_from_part_W=round(part, 4), heat_from_board_W=round(res["heat_out_W"] - part, 4),
                part_conv_W=round(sum(v["conv_W"] for k, v in surf.items() if k.startswith("src_")), 4),
                part_rad_W=round(sum(v["rad_W"] for k, v in surf.items() if k.startswith("src_")), 4),
                energy_error_pct=res["energy_error_pct"], elements=res["elements"], seconds=round(time.time() - t0, 1))


def main():
    import make_boards as MB
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--mesh-check", action="store_true")
    a = ap.parse_args()
    out_f = HERE / "study_results.json"
    out = json.loads(out_f.read_text()) if out_f.exists() else {}
    names = a.names or list(MB.VARIANTS)
    for n in names:
        print(f"== {n}", flush=True)
        r = run(HERE / f"{n}.thermal.json")
        r.update(board=MB.VARIANTS[n][0], setup=MB.VARIANTS[n][1], power_W=MB.POWER)
        out[n] = r
        print(f"   theta_JA {r['theta_JA']} K/W, Tmax {r['T_max_C']} C, part {r['heat_from_part_W']} W, "
              f"board {r['heat_from_board_W']} W, {r['elements']} elements, {r['seconds']} s", flush=True)
        out_f.write_text(json.dumps(out, indent=1) + "\n")
    if a.mesh_check:
        for base in ("dpak_min_die", "to247_plain_die"):
            proj = json.loads((HERE / f"{base}.thermal.json").read_text())
            fine = copy.deepcopy(proj)
            fine["mesh"] = {k: v / 2 for k, v in proj["mesh"].items()}
            fine["output_dir"] = proj["output_dir"] + "_fine"
            fine_f = HERE / f"_mesh_check_{base}.thermal.json"
            fine_f.write_text(json.dumps(fine, indent=1))
            try:
                r = run(fine_f)
            finally:
                fine_f.unlink()
            out[f"mesh_check_{base}_half_sizes"] = r
            print(f"   {base} half sizes: theta_JA {r['theta_JA']} K/W, {r['elements']} elements", flush=True)
            out_f.write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
