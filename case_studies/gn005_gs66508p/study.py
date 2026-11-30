"""Run the GN005 via study, one solve at a time, and plot it against
GN005 Figure 6 / Table 1.

    export ELMER_CMD=...                       # if Elmer is not on the PATH
    python case_studies/gn005_gs66508p/study.py    # --collect: reuse finished cases

Cases: baseline for all 8 layouts; solder-filled vias for all 8 (material
change only: reuses the mesh); all mesh sizes halved for layouts 1 and 8.
R_PCB = (T_max top copper - T_max bottom copper) / P, R_TIM = (T_max bottom
copper - 25 C) / P, R_JHS = R_JC (0.5) + R_PCB + R_TIM, as in GN005.
"""
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LAYOUTS = range(1, 9)
SOLDER_K = 58.0


def variants(n, p):
    out = [("baseline", copy.deepcopy(p))]
    q = copy.deepcopy(p)
    q["materials"]["via_fill_k"] = SOLDER_K
    out.append(("filled", q))
    if n in (1, 8):
        q = copy.deepcopy(p)
        q["mesh"] = {k: v / 2 for k, v in p["mesh"].items()}
        q["output_dir"] = p["output_dir"] + "_fine"
        out.append(("mesh_half", q))
    for name, q in out:
        q["case"] = name
    return out


def main():
    collect = "--collect" in sys.argv
    vdir = HERE / "thermal_sim" / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for n in LAYOUTS:
        base = json.loads((HERE / f"gn005_L{n}.thermal.json").read_text())
        ref = base["reference"]
        for name, q in variants(n, base):
            q["board"] = str((HERE / base["board"]).resolve())
            q["output_dir"] = str((HERE / q["output_dir"]).resolve())
            f = vdir / f"L{n}_{name}.thermal.json"
            f.write_text(json.dumps(q, indent=1))
            res_f = Path(q["output_dir"]) / name / "results.json"
            t0 = time.time()
            if not (collect and res_f.exists()):
                r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                                   capture_output=True, text=True)
                (vdir / f"L{n}_{name}.log").write_text(r.stdout + r.stderr)
            dt = time.time() - t0
            if not res_f.exists():
                print(f"L{n} {name}: FAILED (see {vdir / f'L{n}_{name}.log'})", flush=True)
                rows.append(dict(layout=n, case=name, ok=False))
                continue
            res = json.loads(res_f.read_text())
            b = res["bodies"]
            P = ref["power_W"]
            t_top, t_bot = b["cu_F_Cu"]["T_max_C"], b["cu_B_Cu"]["T_max_C"]
            row = dict(layout=n, case=name, ok=True, vias_drawn=ref["vias_drawn"], vias_table=ref["vias_table"],
                       r_pcb=round((t_top - t_bot) / P, 3), r_tim=round((t_bot - 25.0) / P, 3),
                       t_die_max=round(res["sources"][0]["T_max_C"], 2), t_top=round(t_top, 2),
                       t_bot=round(t_bot, 2), gn005_r_pcb=ref["r_pcb"], gn005_r_tim=ref["r_tim"],
                       gn005_r_jhs=ref["r_jhs"], energy_error_pct=res.get("energy_error_pct"),
                       elements=res.get("elements"), seconds=None if collect else round(dt, 1))
            row["r_jhs"] = round(ref["r_jc"] + row["r_pcb"] + row["r_tim"], 3)
            rows.append(row)
            print(f"L{n} {name:9s} vias {row['vias_drawn']:3d}  R_PCB {row['r_pcb']:5.2f} (GN005 {ref['r_pcb']:5.2f})"
                  f"  R_TIM {row['r_tim']:5.2f} ({ref['r_tim']:4.2f})  R_JHS {row['r_jhs']:5.2f} ({ref['r_jhs']:5.2f})"
                  f"  {row['elements']} tets {dt:.0f} s", flush=True)
    (HERE / "study_results.json").write_text(json.dumps(rows, indent=1))
    plot(rows)


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    base = sorted([r for r in rows if r.get("ok") and r["case"] == "baseline"], key=lambda r: r["layout"])
    fill = sorted([r for r in rows if r.get("ok") and r["case"] == "filled"], key=lambda r: r["layout"])
    if not base:
        return
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.4), dpi=150)
    cols = {"r_pcb": "#2a6fdb", "r_tim": "#d9822b", "r_jhs": "#6b7280"}
    names = {"r_pcb": "R_PCB", "r_tim": "R_TIM", "r_jhs": "R_JHS"}
    for k, c in cols.items():
        a1.plot([r["vias_table"] for r in base], [r["gn005_" + k] for r in base], "--", color=c, marker="s",
                mfc="none", ms=6, label=f"{names[k]} GN005 (ElectroFlo)")
        a1.plot([r["vias_drawn"] for r in base], [r[k] for r in base], "-", color=c, marker="o", ms=5,
                label=f"{names[k]} kitherm")
    if fill:
        a1.plot([r["vias_drawn"] for r in fill], [r["r_pcb"] for r in fill], ":", color=cols["r_pcb"],
                marker="^", ms=5, label="R_PCB kitherm, solder-filled vias")
    a1.axvline(123, color="#c0392b", lw=0.8, ls="--")
    a1.text(126, 0.3, "layout #5 (GN005 recommended minimum)", fontsize=7.5, color="#c0392b", va="bottom")
    a1.set_xlabel("number of thermal vias")
    a1.set_ylabel("thermal resistance (°C/W)")
    a1.set_title("Absolute values", fontsize=10)
    a1.set_xlim(0, 230)
    a1.set_ylim(0, None)
    a1.grid(alpha=0.3)
    a1.legend(fontsize=7, ncol=1, loc="upper right")
    for k in ("r_pcb", "r_tim"):
        g0 = base[0]["gn005_" + k]
        m0 = base[0][k]
        a2.plot([r["vias_table"] for r in base], [r["gn005_" + k] / g0 for r in base], "--", color=cols[k],
                marker="s", mfc="none", ms=6, label=f"{names[k]} GN005")
        a2.plot([r["vias_drawn"] for r in base], [r[k] / m0 for r in base], "-", color=cols[k], marker="o", ms=5,
                label=f"{names[k]} kitherm")
    if fill:
        a2.plot([r["vias_drawn"] for r in fill], [r["r_pcb"] / fill[0]["r_pcb"] for r in fill], ":",
                color=cols["r_pcb"], marker="^", ms=5, label="R_PCB filled vias")
    a2.set_xlabel("number of thermal vias")
    a2.set_ylabel("relative to layout #1")
    a2.set_title("Trend (each curve divided by its layout #1 value)", fontsize=10)
    a2.set_xlim(0, 230)
    a2.set_ylim(0, 1.08)
    a2.grid(alpha=0.3)
    a2.legend(fontsize=7, loc="upper right")
    fig.suptitle("GS66508P on a 2-layer 1.6 mm board, 2 oz, 10 W: GN005 Figure 6 reproduced", fontsize=11)
    fig.tight_layout()
    fig.savefig(HERE / "rpcb_vs_vias.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
