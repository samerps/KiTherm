"""Run the ThinPAK 8x8 via study, one solve at a time, and plot it against
the measurements of AN_201708_PL52_023 Figures 17 and 18.

    export ELMER_CMD=...                             # if Elmer is not on the PATH
    python case_studies/infineon_thinpak8x8/study.py     # --collect: reuse finished cases

Cases: baseline V1-V10; solder-filled vias V1-V10 (material only: reuses the
mesh); mesh halved on V1 and V6; TIM h x0.5 and x2 on V1,
V3 and V6; 2 oz copper on V1, V3, V6, V7, V10 (diagnostic) (boundary only: reuses the mesh). R_th = (T_max on the package top
face - 25 C) / P, like the thermal-camera measurement.
"""
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VARIANTS = range(1, 11)


def variants(n, p):
    out = [("baseline", copy.deepcopy(p))]
    q = copy.deepcopy(p)
    q["materials"]["via_fill_k"] = 58.0     # solder-filled vias (reflow wicking into via-in-pad)
    out.append(("filled", q))
    if n in (1, 3, 6, 7, 10):
        q = copy.deepcopy(p)
        q["geometry"]["layer_thickness"] = {l: 0.07 for l in ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")}
        q["output_dir"] = p["output_dir"] + "_2oz"
        out.append(("cu_2oz", q))
    if n in (1, 6):
        q = copy.deepcopy(p)
        q["mesh"] = {k: v / 2 for k, v in p["mesh"].items()}
        q["output_dir"] = p["output_dir"] + "_fine"
        out.append(("mesh_half", q))
    if n in (1, 3, 6):
        for f, tag in ((0.5, "tim_x0_5"), (2.0, "tim_x2")):
            q = copy.deepcopy(p)
            q["boundaries"][0]["h"] = round(q["boundaries"][0]["h"] * f, 1)
            out.append((tag, q))
    for name, q in out:
        q["case"] = name
    return out


def main():
    collect = "--collect" in sys.argv
    vdir = HERE / "thermal_sim" / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for n in VARIANTS:
        base = json.loads((HERE / f"thinpak8x8_V{n}.thermal.json").read_text())
        ref = base["reference"]
        for name, q in variants(n, base):
            q["board"] = str((HERE / base["board"]).resolve())
            q["output_dir"] = str((HERE / q["output_dir"]).resolve())
            f = vdir / f"V{n}_{name}.thermal.json"
            f.write_text(json.dumps(q, indent=1))
            res_f = Path(q["output_dir"]) / name / "results.json"
            t0 = time.time()
            if not (collect and res_f.exists()):
                r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                                   capture_output=True, text=True)
                (vdir / f"V{n}_{name}.log").write_text(r.stdout + r.stderr)
            dt = time.time() - t0
            if not res_f.exists():
                print(f"V{n} {name}: FAILED (see {vdir / f'V{n}_{name}.log'})", flush=True)
                rows.append(dict(variant=n, case=name, ok=False))
                continue
            res = json.loads(res_f.read_text())
            P = ref["power_W"]
            t_top = res["surfaces"]["src_U1_top"]["T_max_C"]
            row = dict(variant=n, case=name, ok=True, vias=ref["vias"], covered_mm2=ref["covered_mm2"],
                       pitch=ref["pitch_outer"], rth=round((t_top - 25.0) / P, 3),
                       rth_measured=ref["rth_measured"], rth_err=ref["rth_err"],
                       t_pcb_bottom=round(res["bodies"]["cu_B_Cu"]["T_max_C"], 2),
                       energy_error_pct=res.get("energy_error_pct"), elements=res.get("elements"),
                       seconds=None if collect else round(dt, 1))
            rows.append(row)
            print(f"V{n:2d} {name:9s} vias {row['vias']:3d}  R_th {row['rth']:5.2f} K/W  "
                  f"(measured {row['rth_measured']:4.1f} +- {row['rth_err']:.1f})  {row['elements']} tets {dt:.0f} s",
                  flush=True)
    (HERE / "study_results.json").write_text(json.dumps(rows, indent=1))
    plot(rows)


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    base = {r["variant"]: r for r in rows if r.get("ok") and r["case"] == "baseline"}
    if not base:
        return
    filled = {r["variant"]: r["rth"] for r in rows if r.get("ok") and r["case"] == "filled"}
    tim = {}
    for r in rows:
        if r.get("ok") and r["case"].startswith("tim_"):
            tim.setdefault(r["variant"], []).append(r["rth"])
    fig, axs = plt.subplots(1, 3, figsize=(14, 4.3), dpi=150, gridspec_kw=dict(width_ratios=[6, 5, 6]))
    for ax, sel, title in ((axs[0], [1, 2, 3, 4, 5, 6], "Figure 17: V1 to V6 (outer pitch 1.5 mm)"),
                           (axs[1], [1, 7, 8, 9, 10], "Figure 18: V1 and V7 to V10 (outer pitch 0.75 mm)")):
        sel = [n for n in sel if n in base]
        x = range(len(sel))
        ax.bar([i - 0.2 for i in x], [base[n]["rth_measured"] for n in sel], 0.38,
               yerr=[base[n]["rth_err"] for n in sel], capsize=3, color="#4f81bd", label="measured (Infineon)")
        ax.bar([i + 0.2 for i in x], [base[n]["rth"] for n in sel], 0.38, color="#d9822b",
               label="kitherm, empty vias")
        fl = [filled.get(n) for n in sel]
        if any(v is not None for v in fl):
            ax.plot([i + 0.2 for i in x], [v if v is not None else float("nan") for v in fl], "D", color="#2f7d4f",
                    ms=5, label="kitherm, solder-filled vias")
        for i, n in zip(x, sel):
            if n in tim:
                lo, hi = min(tim[n] + [base[n]["rth"]]), max(tim[n] + [base[n]["rth"]])
                ax.plot([i + 0.2, i + 0.2], [lo, hi], color="#5a3a10", lw=1.2)
                ax.plot([i + 0.13, i + 0.27], [lo, lo], color="#5a3a10", lw=1.2)
                ax.plot([i + 0.13, i + 0.27], [hi, hi], color="#5a3a10", lw=1.2)
        ax.set_xticks(list(x), [str(n) for n in sel])
        ax.set_xlabel("via variant")
        ax.set_ylabel("R_th (K/W)")
        ax.set_ylim(0, 25)
        ax.set_title(title, fontsize=9.5)
        ax.grid(axis="y", alpha=0.3)
    axs[0].legend(fontsize=8, loc="upper right")
    a = axs[2]
    for pitch, mk, col in ((1.5, "o", "#d9822b"), (0.75, "^", "#8e5a1f")):
        pts = sorted([r for r in base.values() if r["pitch"] == pitch or r["variant"] == 1],
                     key=lambda r: r["covered_mm2"])
        a.plot([r["covered_mm2"] for r in pts], [r["rth"] for r in pts], "-" + mk, color=col,
               label=f"kitherm, outer pitch {pitch} mm")
        fp = [r for r in pts if r["variant"] in filled]
        a.plot([r["covered_mm2"] for r in fp], [filled[r["variant"]] for r in fp], ":" + mk, color="#2f7d4f",
               label=f"kitherm filled, pitch {pitch} mm")
        a.errorbar([r["covered_mm2"] for r in pts], [r["rth_measured"] for r in pts],
                   yerr=[r["rth_err"] for r in pts], fmt=mk, mfc="none", color="#4f81bd", capsize=3,
                   label=f"measured, pitch {pitch} mm")
    a.set_xlabel("covered area (mm²), Table 3")
    a.set_ylabel("R_th (K/W)")
    a.set_ylim(0, 25)
    a.set_title("R_th against covered area", fontsize=9.5)
    a.grid(alpha=0.3)
    a.legend(fontsize=7.5)
    fig.suptitle("ThinPAK 8x8 (IPL65R230C7) on a 4-layer 1.6 mm board, Sil-Pad K-10 to the heatsink "
                 "(whiskers on our bars: TIM h x0.5 / x2)", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "rth_vs_variant.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
