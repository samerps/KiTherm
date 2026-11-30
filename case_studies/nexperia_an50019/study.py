"""Run the AN50019 study, one solve at a time, and plot it against Tables 1 and 2.

    export ELMER_CMD=...                           # if Elmer is not on the PATH
    python case_studies/nexperia_an50019/study.py      # --collect: reuse finished cases

Per board (3 packages x 4 substrates): cold plate (base project), cold plate
with h / 3 (carbon-paper contact unknown), still air (JESD51-2 enclosure:
natural convection on a horizontal 70 x 50 mm board, h 9.7 up / 4.8 down /
9.7 edges W/m2K at about 40 K rise, emissivity 0.9). LFPAK56 only: still air
h x0.7 / x1.3; IMS dielectric k 1.0 / 3.0; mesh halved (2-layer, cold plate).
Diagnostic: 2- and 4-layer boards with no vias under the drain tab, cold
plate and still air.
All but the halved mesh reuse the board's mesh. R_th(j-amb) = (T_max in the
calibrated package box - 25 C) / P.
"""
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACKAGES = ["LFPAK33", "LFPAK56", "LFPAK88"]
SUBS = ["fr4_1l", "fr4_2l", "fr4_4l", "ims"]
H_UP, H_DN = 9.7, 4.8


def still_air(p, f=1.0):
    q = copy.deepcopy(p)
    q["boundaries"] = [
        dict(name="Still air, up-facing", type="convection", h=round(H_UP * f, 2), T=25.0, emissivity=0.9,
             surfaces=["top_cu", "top_bare", "sources_top", "sources_sides"]),
        dict(name="Still air, down-facing", type="convection", h=round(H_DN * f, 2), T=25.0, emissivity=0.9,
             surfaces=["bottom_cu", "bottom_bare"]),
        dict(name="Still air, edges", type="convection", h=round(H_UP * f, 2), T=25.0, emissivity=0.9,
             surfaces=["edges"]),
    ]
    return q


def variants(pkg, sub, p):
    out = [("coldplate", copy.deepcopy(p))]
    q = copy.deepcopy(p)
    q["boundaries"][0]["h"] = round(q["boundaries"][0]["h"] / 3, 1)
    out.append(("coldplate_h_div3", q))
    out.append(("stillair", still_air(p)))
    if pkg == "LFPAK56":
        out.append(("stillair_h_x0_7", still_air(p, 0.7)))
        out.append(("stillair_h_x1_3", still_air(p, 1.3)))
        if sub == "ims":
            for k, tag in ((1.0, "ims_k1"), (3.0, "ims_k3")):
                q = copy.deepcopy(p)
                q["materials"]["dielectric_k"]["dielectric 1"] = k
                out.append((tag, q))
        if sub == "fr4_2l":
            q = copy.deepcopy(p)
            q["mesh"] = {kk: v / 2 for kk, v in p["mesh"].items()}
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
    for pkg in PACKAGES:
        for sub in SUBS:
            base = json.loads((HERE / f"an50019_{pkg}_{sub}.thermal.json").read_text())
            ref = base["reference"]
            for name, q in variants(pkg, sub, base):
                q["board"] = str((HERE / base["board"]).resolve())
                q["output_dir"] = str((HERE / q["output_dir"]).resolve())
                f = vdir / f"{pkg}_{sub}_{name}.thermal.json"
                f.write_text(json.dumps(q, indent=1))
                res_f = Path(q["output_dir"]) / name / "results.json"
                t0 = time.time()
                if not (collect and res_f.exists()):
                    r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                                       capture_output=True, text=True)
                    (vdir / f"{pkg}_{sub}_{name}.log").write_text(r.stdout + r.stderr)
                dt = time.time() - t0
                if not res_f.exists():
                    print(f"{pkg} {sub} {name}: FAILED", flush=True)
                    rows.append(dict(package=pkg, substrate=sub, case=name, ok=False))
                    continue
                res = json.loads(res_f.read_text())
                meas = ref["measured_stillair"] if name.startswith("stillair") else ref["measured_coldplate"]
                row = dict(package=pkg, substrate=sub, case=name, ok=True,
                           rth=round(res["sources"][0]["rth_K_per_W"], 3), measured=meas,
                           energy_error_pct=res.get("energy_error_pct"), elements=res.get("elements"),
                           seconds=None if collect else round(dt, 1))
                row["error_pct"] = round(100 * (row["rth"] / meas - 1), 1)
                rows.append(row)
                print(f"{pkg} {sub:7s} {name:17s} R_th {row['rth']:6.2f} K/W  measured {meas:5.1f}  "
                      f"{row['error_pct']:+6.1f} %  {row['elements']} tets {dt:.0f} s", flush=True)
    # diagnostic boards without vias under the drain tab (multi-layer only)
    for pkg in PACKAGES:
        for sub in ("fr4_2l", "fr4_4l"):
            base = json.loads((HERE / f"an50019_{pkg}_{sub}_tabfree.thermal.json").read_text())
            ref = base["reference"]
            for name, q in (("tabfree_coldplate", copy.deepcopy(base)), ("tabfree_stillair", still_air(base))):
                q["case"] = name
                q["board"] = str((HERE / base["board"]).resolve())
                q["output_dir"] = str((HERE / base["output_dir"]).resolve())
                f = vdir / f"{pkg}_{sub}_{name}.thermal.json"
                f.write_text(json.dumps(q, indent=1))
                res_f = Path(q["output_dir"]) / name / "results.json"
                if not (collect and res_f.exists()):
                    r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                                       capture_output=True, text=True)
                    (vdir / f"{pkg}_{sub}_{name}.log").write_text(r.stdout + r.stderr)
                if not res_f.exists():
                    print(f"{pkg} {sub} {name}: FAILED", flush=True)
                    continue
                res = json.loads(res_f.read_text())
                meas = ref["measured_stillair"] if "stillair" in name else ref["measured_coldplate"]
                row = dict(package=pkg, substrate=sub, case=name, ok=True,
                           rth=round(res["sources"][0]["rth_K_per_W"], 3), measured=meas,
                           energy_error_pct=res.get("energy_error_pct"), elements=res.get("elements"))
                row["error_pct"] = round(100 * (row["rth"] / meas - 1), 1)
                rows.append(row)
                print(f"{pkg} {sub:7s} {name:17s} R_th {row['rth']:6.2f} K/W  measured {meas:5.1f}  "
                      f"{row['error_pct']:+6.1f} %", flush=True)
    (HERE / "study_results.json").write_text(json.dumps(rows, indent=1))
    plot(rows)


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = {(r["package"], r["substrate"], r["case"]): r for r in rows if r.get("ok")}
    names = {"fr4_1l": "FR4\n1-layer", "fr4_2l": "FR4\n2-layer", "fr4_4l": "FR4\n4-layer", "ims": "IMS"}
    cols = {"LFPAK33": "#d9822b", "LFPAK56": "#2a6fdb", "LFPAK88": "#2f7d4f"}
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.8), dpi=150)
    for ax, case, title, ymax in ((axs[0], "coldplate", "Cold plate (Table 1)", 26),
                                  (axs[1], "stillair", "Still air, JESD51-2 enclosure (Table 2)", 55)):
        w = 0.13
        for j, pkg in enumerate(["LFPAK33", "LFPAK56", "LFPAK88"]):
            xs = [i + (j - 1) * 2.2 * w for i in range(4)]
            meas = [ok[(pkg, s, case)]["measured"] if (pkg, s, case) in ok else float("nan") for s in SUBS]
            sim = [ok[(pkg, s, case)]["rth"] if (pkg, s, case) in ok else float("nan") for s in SUBS]
            ax.bar([x - w / 2 for x in xs], meas, w, color=cols[pkg], alpha=0.45, edgecolor=cols[pkg],
                   label=f"{pkg} measured")
            ax.bar([x + w / 2 for x in xs], sim, w, color=cols[pkg], label=f"{pkg} kitherm")
            tf = [ok[(pkg, s, "tabfree_" + case)]["rth"] if (pkg, s, "tabfree_" + case) in ok else float("nan")
                  for s in SUBS]
            ax.plot([x + w / 2 for x in xs], tf, "v", color="k", mfc="white", ms=5,
                    label="no vias under the tab" if j == 0 else None)
            if case == "coldplate":
                lo = [ok[(pkg, s, "coldplate_h_div3")]["rth"] if (pkg, s, "coldplate_h_div3") in ok else float("nan")
                      for s in SUBS]
                ax.plot([x + w / 2 for x in xs], lo, "_", color="k", ms=9, mew=2,
                        label="cold plate h / 3" if j == 0 else None)
        ax.set_xticks(range(4), [names[s] for s in SUBS])
        ax.set_ylabel("R_th(j-amb) (K/W)")
        ax.set_ylim(0, ymax)
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.3)
    axs[0].legend(fontsize=7, ncol=2, loc="upper right")
    fig.suptitle("Nexperia AN50019: LFPAK MOSFETs on a 70 x 50 x 1.6 mm board, 1\" square 2 oz copper "
                 "(light bars: measured; solid: kitherm)", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "rth_by_substrate.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
