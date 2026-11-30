"""Run the LM1117 TO-252 study: baseline plus sensitivity cases for every
layout, one solve at a time, and collect the results.

    export ELMER_CMD=...                 # if Elmer is not on the PATH
    export KICAD10_3DMODEL_DIR=...       # for the TO-252-2 STEP model
    python case_studies/lm1117_to252/study.py

Writes study_results.json and theta_vs_area.svg next to this file. Variant
project files go to thermal_sim/variants/ (not committed); cases that only
change boundary conditions reuse the layout's mesh.
"""
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LAYOUTS = [1, 3, 6, 9]


def variants(p):
    """(case name, what it tests, project) for one layout's base project."""
    out = [("baseline", "h from correlation, emissivity 0.9 everywhere", copy.deepcopy(p))]
    for f, tag in ((0.7, "h_x0_7"), (1.3, "h_x1_3")):
        q = copy.deepcopy(p)
        for bc in q["boundaries"]:
            bc["h"] = round(bc["h"] * f, 3)
        out.append((tag, f"all h x {f}", q))
    q = copy.deepcopy(p)
    for bc in q["boundaries"]:
        if bc["surfaces"] in (["top_cu"], ["bottom_cu"]):
            bc["emissivity"] = 0.1
    out.append(("eps_cu_0_1", "bare copper: emissivity 0.1 on copper faces", q))
    q = copy.deepcopy(p)
    q["mesh"] = {k: v / 2 for k, v in p["mesh"].items()}
    q["output_dir"] = p["output_dir"] + "_fine"
    out.append(("mesh_half", "all element sizes halved (convergence)", q))
    q = copy.deepcopy(p)
    q["geometry"]["layer_thickness"] = {"dielectric 1": 0.8 - 2 * 0.07}
    q["output_dir"] = p["output_dir"] + "_0p8"
    out.append(("board_0_8mm", "0.8 mm board instead of 1.6 mm", q))
    for name, _, q in out:
        q["case"] = name
    return out


def main():
    collect = "--collect" in sys.argv          # reuse finished cases (results.json present)
    rows = []
    vdir = HERE / "thermal_sim" / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    for n in LAYOUTS:
        base = json.loads((HERE / f"lm1117_to252_L{n}.thermal.json").read_text())
        for name, what, q in variants(base):
            q["board"] = str((HERE / base["board"]).resolve())
            q["output_dir"] = str((HERE / q["output_dir"]).resolve())
            f = vdir / f"L{n}_{name}.thermal.json"
            f.write_text(json.dumps(q, indent=1))
            res_f = Path(q["output_dir"]) / name / "results.json"
            t0 = time.time()
            if collect and res_f.exists():
                rc = 0
            else:
                r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                                   capture_output=True, text=True)
                (vdir / f"L{n}_{name}.log").write_text(r.stdout + r.stderr)
                rc = r.returncode
            dt = time.time() - t0
            if rc != 0 or not res_f.exists():
                print(f"L{n} {name}: FAILED (see {vdir / f'L{n}_{name}.log'})")
                rows.append(dict(layout=n, case=name, what=what, ok=False))
                continue
            res = json.loads(res_f.read_text())
            s = res["sources"][0]
            ref = base["reference"]
            row = dict(layout=n, case=name, what=what, ok=True, top_in2=ref["top_in2"], bottom_in2=ref["bottom_in2"],
                       theta_measured=ref["theta_ja_measured"], theta_sim=round(s["rth_K_per_W"], 2),
                       error_pct=round(100 * (s["rth_K_per_W"] / ref["theta_ja_measured"] - 1), 1),
                       energy_error_pct=res.get("energy_error_pct"), nodes=res.get("nodes"),
                       elements=res.get("elements"),
                       seconds=round(dt, 1) if not collect else None)
            rows.append(row)
            print(f"L{n} {name:12s} theta {row['theta_sim']:7.2f} C/W  measured {row['theta_measured']}  "
                  f"error {row['error_pct']:+6.1f} %  ({row['elements']} tets, {dt:.0f} s)", flush=True)
    (HERE / "study_results.json").write_text(json.dumps(rows, indent=1))
    plot(rows)


def plot(rows):
    """theta_JA vs copper area, measured vs simulated, with the sensitivity
    band (h x0.7 / x1.3, bare-copper emissivity) -> theta_vs_area.png."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    by = {}
    for row in rows:
        if row.get("ok"):
            by.setdefault(row["layout"], {})[row["case"]] = row
    fig, ax = plt.subplots(figsize=(7, 4.4), dpi=150)
    for n, cs in sorted(by.items()):
        bl = cs.get("baseline")
        if not bl:
            continue
        a = bl["top_in2"] or bl["bottom_in2"]
        top = bl["bottom_in2"] == 0
        col = "#2a6fdb" if top else "#d9822b"
        band = [c["theta_sim"] for k, c in cs.items() if k in ("baseline", "h_x0_7", "h_x1_3", "eps_cu_0_1")]
        ax.plot([a, a], [min(band), max(band)], color=col, lw=7, alpha=0.25, solid_capstyle="butt")
        ax.plot(a, bl["theta_sim"], "o", color=col, ms=8,
                label=("simulated, top copper" if top else "simulated, bottom copper (L9)")
                if n in (1, 9) else None)
        ax.plot(a, bl["theta_measured"], "s", mfc="none", mec="#222", mew=1.8, ms=9,
                label="measured (LM1117 datasheet, Table 1)" if n == 1 else None)
        ax.annotate(f"L{n}  {bl['error_pct']:+.0f} %", (a, bl["theta_sim"]), xytext=(9, -4),
                    textcoords="offset points", fontsize=9)
    ax.set_xlabel("copper area (in²), 2 oz")
    ax.set_ylabel("θJA (°C/W)")
    ax.set_title("LM1117 TO-252: θJA vs copper area, still air", fontsize=11)
    ax.set_xlim(-0.03, 1.12)
    ax.set_ylim(20, 150)
    ax.grid(alpha=0.3)
    ax.plot([], [], color="#777", lw=7, alpha=0.25, label="sensitivity: h ±30 %, bare copper ε 0.1")
    ax.legend(fontsize=8.5, loc="upper right")
    fig.tight_layout()
    fig.savefig(HERE / "theta_vs_area.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
