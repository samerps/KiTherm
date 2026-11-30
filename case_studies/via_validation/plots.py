"""Plots and tables from cells_results.json (cells.py).

    python case_studies/via_validation/plots.py

Writes PNGs next to this file and prints the tables used in REPORT.md.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
R = json.loads((HERE / "cells_results.json").read_text())
SWEEP_NAMES = {"baseline", "drill_0.2", "drill_0.45", "drill_0.6", "plating_15um", "plating_35um", "pitch_0.8", "pitch_1.5",
               "pitch_2.5", "board_0.8", "copper_70um", "fill_epoxy", "fill_epoxy_hi", "fill_copper", "inner_planes_2",
               "inner_planes_4"}

# fixed categorical order (validated palette): reference, ours fine, ours coarse, analytic
COL = dict(ref="#2a78d6", ours_fine="#eb6834", ours_prod="#1baf7a", analytic="#6250d6", app="#e87ba4")
LAB = dict(ref="detailed via (reference)", ours_fine="our via model, fine mesh (~60 k tets)", ours_prod="our via model, coarse mesh (0.35 mm, ~3 k tets)",
           analytic="parallel formula (AND8432 Eq. 1)", app="L / (k·A_barrel)")
plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.alpha": 0.3, "figure.dpi": 150})

GROUPS = [
    ("drill", "drill (mm)", ["drill_0.2", "baseline", "drill_0.45", "drill_0.6"], lambda p: p["drill"]),
    ("plating", "plating (µm)", ["plating_15um", "baseline", "plating_35um"], lambda p: p["plating"] * 1000),
    ("pitch", "via pitch (mm)", ["pitch_0.8", "baseline", "pitch_1.5", "pitch_2.5"], lambda p: p["pitch"]),
    ("board", "board thickness (mm)", ["board_0.8", "baseline"], lambda p: p["H"]),
    ("copper", "plane copper (µm)", ["baseline", "copper_70um"], lambda p: p["tcu"] * 1000),
]
CATS = [("fill", ["baseline", "fill_epoxy", "fill_epoxy_hi", "fill_copper"], ["open", "epoxy 0.25", "epoxy 3", "copper"]),
        ("inner", ["baseline", "inner_planes_2", "inner_planes_4"], ["2 planes", "4 planes", "6 planes"])]


def val(case, kind, model, key):
    r = R.get(case, {}).get(f"{kind}_{model}_L1", {})
    return r.get(key)


def err(case, kind, model, key):
    a, b = val(case, kind, model, key), val(case, kind, "ref", key)
    return None if a is None or b is None else 100 * (a - b) / b


def rows():
    out = []
    # the one-parameter sweep only (cells.SWEEP); the follow-up cases (thin
    # boards, microvias, non-uniform vias) are reported by axisym_plots.py
    for case, rec in R.items():
        if case.startswith(("sanity", "gn005", "thinpak")) or case not in SWEEP_NAMES:
            continue
        out.append(dict(case=case, R_ref=val(case, "z", "ref", "R_cell"), R_fine=val(case, "z", "ours_fine", "R_cell"),
                        R_prod=val(case, "z", "ours_prod", "R_cell"), R_par=rec["analytic"]["R_parallel_bound"],
                        R_app=rec["analytic"]["R_barrel"],
                        e_fine=err(case, "z", "ours_fine", "R_cell"), e_prod=err(case, "z", "ours_prod", "R_cell"),
                        G_ref=val(case, "x", "ref", "G"), eG_fine=err(case, "x", "ours_fine", "G"), eG_prod=err(case, "x", "ours_prod", "G"),
                        share=val(case, "z", "ref", "via_share")))
    return out


def main():
    rs = rows()
    # 1) through-plane error per parameter
    fig, axs = plt.subplots(1, len(GROUPS), figsize=(16, 4), sharey=True)
    for ax, (g, xl, cases, xv) in zip(axs, GROUPS):
        cs = [c for c in cases if c in R]
        xs = [xv(R[c]["params"]) for c in cs]
        for m in ("ours_fine", "ours_prod"):
            ax.plot(xs, [err(c, "z", m, "R_cell") for c in cs], "o-", color=COL[m], lw=2, ms=7, label=LAB[m])
        ax.plot(xs, [100 * (R[c]["analytic"]["R_parallel_bound"] - val(c, "z", "ref", "R_cell")) / val(c, "z", "ref", "R_cell")
                     if val(c, "z", "ref", "R_cell") else None for c in cs], "s--", color=COL["analytic"], lw=1.5, ms=6, label=LAB["analytic"])
        ax.axhline(0, color="#888", lw=1)
        ax.set_xlabel(xl)
    axs[0].set_ylabel("error in R through the board vs reference (%)")
    axs[0].legend(loc="best", fontsize=9)
    fig.tight_layout()
    fig.savefig(HERE / "err_through_plane.png", bbox_inches="tight")
    plt.close(fig)
    # 2) fill and inner planes (categories)
    fig, axs = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for ax, (g, cases, labels) in zip(axs, CATS):
        cs = [(c, l) for c, l in zip(cases, labels) if c in R]
        x = range(len(cs))
        w = 0.36
        for i, m in enumerate(("ours_fine", "ours_prod")):
            ax.bar([k + (i - 0.5) * w for k in x], [err(c, "z", m, "R_cell") or 0 for c, _ in cs], w - 0.04, color=COL[m], label=LAB[m])
        ax.set_xticks(list(x), [l for _, l in cs])
        ax.axhline(0, color="#888", lw=1)
        ax.set_title({"fill": "via fill", "inner": "copper planes"}[g])
    axs[0].set_ylabel("error in R vs reference (%)")
    axs[0].legend(fontsize=9)
    fig.tight_layout()
    fig.savefig(HERE / "err_fill_planes.png", bbox_inches="tight")
    plt.close(fig)
    # 3) absolute R: reference vs ours vs formulas, all cases
    cs = [r for r in rs if r["R_ref"]]
    fig, ax = plt.subplots(figsize=(13, 4.5))
    x = range(len(cs))
    for key, m in (("R_ref", "ref"), ("R_fine", "ours_fine"), ("R_prod", "ours_prod"), ("R_par", "analytic"), ("R_app", "app")):
        ax.plot(list(x), [r[key] for r in cs], "o" if m != "analytic" else "s", color=COL[m], ms=7, label=LAB[m], lw=0)
    ax.set_xticks(list(x), [r["case"].replace("_", " ") for r in cs], rotation=35, ha="right")
    ax.set_yscale("log")
    ax.set_ylabel("R of one via cell (K/W)")
    ax.legend(fontsize=9, ncol=3)
    fig.tight_layout()
    fig.savefig(HERE / "R_all_cases.png", bbox_inches="tight")
    plt.close(fig)
    # 4) in-plane conductance error
    cg = [r for r in rs if r["G_ref"]]
    if cg:
        fig, ax = plt.subplots(figsize=(13, 4))
        x = range(len(cg))
        w = 0.38
        for i, (k, m) in enumerate((("eG_fine", "ours_fine"), ("eG_prod", "ours_prod"))):
            ax.bar([j + (i - 0.5) * w for j in x], [r[k] or 0 for r in cg], w - 0.04, color=COL[m], label=LAB[m])
        ax.set_xticks(list(x), [r["case"].replace("_", " ") for r in cg], rotation=35, ha="right")
        ax.axhline(0, color="#888", lw=1)
        ax.set_ylabel("error in in-plane conductance (%)")
        ax.legend(fontsize=9)
        fig.tight_layout()
        fig.savefig(HERE / "err_in_plane.png", bbox_inches="tight")
        plt.close(fig)
    # tables
    print("| case | R ref K/W | ours fine | ours prod | parallel formula | L/(kA) | via share | in-plane ours fine | ours prod |")
    print("|---|---|---|---|---|---|---|---|---|")
    f = lambda v, d=1: "–" if v is None else f"{v:.{d}f}"
    s = lambda v: "–" if v is None else f"{v:+.1f} %"
    for r in rs:
        print(f"| {r['case']} | {f(r['R_ref'])} | {f(r['R_fine'])} ({s(r['e_fine'])}) | {f(r['R_prod'])} ({s(r['e_prod'])}) | "
              f"{f(r['R_par'])} | {f(r['R_app'])} | {f(100 * r['share'] if r['share'] else None, 0)} % | {s(r['eG_fine'])} | {s(r['eG_prod'])} |")
    san = R.get("sanity_isothermal_planes")
    if san:
        print("\nsanity:", {k: round(v.get("R_cell", 0), 2) for k, v in san.items() if k.startswith("z_")},
              "analytic", round(san["analytic"]["R_isothermal_planes"], 2))
    b = R.get("baseline", {})
    print("convergence:", {k: (v.get("tets"), round(v.get("R_cell", 0), 3)) for k, v in b.items() if k.startswith("z_ref")})


STUDY_CELLS = [("gn005", "GN005 via field\n0.64 mm, 2 oz"), ("gn005_plating_12.5um", "GN005, half plating\n(12.5 µm)"),
               ("thinpak_1.5", "ThinPAK outer\n1.5 mm, 4 layers"), ("thinpak_0.75", "ThinPAK dense\n0.75 mm, 4 layers"),
               ("an50019_2l", "AN50019\n1.2 mm, 2 layers"), ("an50019_4l", "AN50019\n1.2 mm, 4 layers"),
               ("epc2619_6l", "EPC90153 in-pad\n0.46 mm, 6 layers"), ("epc2619_4l", "EPC90153 in-pad\n0.46 mm, 4 layers"),
               ("an1520_dap", "AN-1520 pad vias\n0.95 mm, 4 layers")]


STUDY_NAME = {"thinpak": "ThinPAK (measured)", "gn005": "GN005 (sim.)", "an50019": "AN50019 (measured)",
              "epc2619": "EPC90153 (sim.)", "an1520": "AN-1520 (measured)"}
BOARD_NAME = {"fr4_2l": "2-layer", "fr4_4l": "4-layer", "6l": "6-layer", "4l": "4-layer", "real2": "Real#2", "jedec_mod": "mod. JEDEC"}


def two_d_rows(S):
    """tool_2d against tool_auto, per study board: the study's metric (rth, or r_pcb for GN005)."""
    out = []
    for study in STUDY_NAME:
        boards = list(dict.fromkeys(r["board"] for r in S if r["study"] == study and r["case"] == "tool_2d"))
        for b in (sorted(boards) if all(isinstance(x, int) for x in boards) else boards):
            a = next((r for r in S if r["study"] == study and r["board"] == b and r["case"] == "tool_auto"), None)
            t = next((r for r in S if r["study"] == study and r["board"] == b and r["case"] == "tool_2d"), None)
            if not a or not t:
                continue
            key = "r_pcb" if study == "gn005" else "rth"
            lab = {"thinpak": f"V{b}", "gn005": f"L{b}"}.get(study, BOARD_NAME.get(b, str(b)))
            out.append(dict(study=study, board=b, label=lab, auto=a[key], d2=t[key], pct=100 * (t[key] - a[key]) / a[key]))
    return out


def studies():
    """Board-level charts from studies_results.json (studies.py) and the unit cells at
    the studies' via geometry."""
    f = HERE / "studies_results.json"
    if not f.exists():
        return
    S = [r for r in json.loads(f.read_text()) if r.get("ok")]
    # ThinPAK: measured vs model with the via inputs
    tp = [r for r in S if r["study"] == "thinpak"]
    if tp:
        vs = sorted({r["board"] for r in tp})
        fig, ax = plt.subplots(figsize=(10, 4.6))
        meas = {r["board"]: (r["rth_measured"], r["rth_err"]) for r in tp}
        ax.errorbar(range(len(vs)), [meas[v][0] for v in vs], yerr=[meas[v][1] for v in vs], fmt="D", color="#1d2330",
                    ms=8, capsize=5, lw=1.5, label="measured (Infineon), ± error")
        for k, (case, lab) in enumerate((("nominal", "model: empty vias, 25 µm plating"), ("plating_35um", "model: 35 µm plating"),
                                         ("plating_50um", "model: 50 µm plating"), ("copper_filled", "model: copper-filled vias"))):
            ys = [next((r["rth"] for r in tp if r["board"] == v and r["case"] == case), None) for v in vs]
            ax.plot(range(len(vs)), ys, "o-", color=list(COL.values())[k], lw=2, ms=7, label=lab)
        ax.set_xticks(range(len(vs)), [f"V{v}\n{next(r['vias'] for r in tp if r['board'] == v)} vias @ {next(r['pitch'] for r in tp if r['board'] == v)} mm" for v in vs])
        ax.set_ylabel("Rth, package top to heatsink (K/W)")
        ax.legend(fontsize=9)
        fig.tight_layout()
        fig.savefig(HERE / "study_thinpak.png", bbox_inches="tight")
        plt.close(fig)
    # GN005: R_PCB with nominal and half plating vs GN005's
    gn = [r for r in S if r["study"] == "gn005"]
    if gn:
        ls = sorted({r["board"] for r in gn})
        fig, ax = plt.subplots(figsize=(8, 4.4))
        x = [next(r["vias"] for r in gn if r["board"] == l) for l in ls]
        ax.plot(x, [next(r["gn005_r_pcb"] for r in gn if r["board"] == l) for l in ls], "D--", color="#1d2330", ms=8, lw=1.5, label="GN005 (ElectroFlo)")
        for k, (case, lab) in enumerate((("nominal", "kitherm, 25 µm plating"), ("plating_12p5um", "kitherm, 12.5 µm plating"))):
            ax.plot(x, [next(r["r_pcb"] for r in gn if r["board"] == l and r["case"] == case) for l in ls], "o-", color=list(COL.values())[k], lw=2, ms=7, label=lab)
        for l, xv in zip(ls, x):
            ax.annotate(f"L{l}", (xv, next(r["gn005_r_pcb"] for r in gn if r["board"] == l)), textcoords="offset points", xytext=(6, 6), fontsize=9)
        ax.set_xlabel("thermal vias")
        ax.set_ylabel("R_PCB (K/W)")
        ax.legend(fontsize=9)
        fig.tight_layout()
        fig.savefig(HERE / "study_gn005.png", bbox_inches="tight")
        plt.close(fig)
    # AN50019: LFPAK56 cold plate, measured vs model per board and via input
    an = [r for r in S if r["study"] == "an50019"]
    if an:
        bs = ["fr4_2l", "fr4_2l_tabfree", "fr4_4l", "fr4_4l_tabfree"]
        lab = {"fr4_2l": "2-layer\nvias under tab", "fr4_2l_tabfree": "2-layer\nnone under tab",
               "fr4_4l": "4-layer\nvias under tab", "fr4_4l_tabfree": "4-layer\nnone under tab"}
        fig, ax = plt.subplots(figsize=(10, 4.6))
        w = 0.24
        for k, (case, cl) in enumerate((("nominal", "model: empty vias, 25 µm"), ("plating_35um", "model: 35 µm plating"),
                                        ("copper_filled", "model: copper-filled vias"))):
            ax.bar([i + (k - 1) * w for i in range(len(bs))],
                   [next((r["rth"] for r in an if r["board"] == b and r["case"] == case), 0) for b in bs], w - 0.03,
                   color=list(COL.values())[k], label=cl)
        for i, b in enumerate(bs):
            m = next(r["rth_measured"] for r in an if r["board"] == b)
            ax.plot([i - 1.6 * w, i + 1.6 * w], [m, m], color="#1d2330", lw=2.5, label="measured (Nexperia)" if i == 0 else None)
        ax.set_xticks(range(len(bs)), [lab[b] for b in bs])
        ax.set_ylabel("Rth(j-amb), cold plate (K/W)")
        ax.set_ylim(0, 10)
        ax.legend(fontsize=9, ncol=2, loc="upper center")
        fig.tight_layout()
        fig.savefig(HERE / "study_an50019.png", bbox_inches="tight")
        plt.close(fig)
    # EPC2619: R_thJA of the hotter FET vs via input, both stack-ups
    ep = [r for r in S if r["study"] == "epc2619"]
    if ep:
        cases = (("nominal", "empty, 20 µm"), ("plating_25um", "25 µm plating"), ("epoxy_filled", "epoxy fill (type VII)"),
                 ("copper_filled", "copper fill"))
        fig, ax = plt.subplots(figsize=(9, 4.4))
        w = 0.19
        for k, (case, cl) in enumerate(cases):
            ax.bar([i + (k - 1.5) * w for i in range(2)],
                   [next((r["rth"] for r in ep if r["board"] == st and r["case"] == case), 0) for st in ("6l", "4l")],
                   w - 0.03, color=list(COL.values())[k], label=cl)
        ax.axhline(30, color="#1d2330", lw=2, ls="--", label="EPC simulation, vias in pad (slide 8)")
        ax.set_xticks(range(2), ["6-layer (Gerbers)", "4-layer (slides)"])
        ax.set_ylabel("R_thJA, hotter FET (K/W)")
        ax.set_ylim(0, 66)
        ax.legend(fontsize=9, ncol=3, loc="upper center")
        fig.tight_layout()
        fig.savefig(HERE / "study_epc2619.png", bbox_inches="tight")
        plt.close(fig)
    # AN-1520: LM2652 on Real#2 and modified JEDEC, measured vs model with the via inputs
    ti = [r for r in S if r["study"] == "an1520"]
    if ti:
        bs = ["real2", "jedec_mod"]
        lab = {"real2": "Real#2\n(dog bone + hatch)", "jedec_mod": "Modified JEDEC\n(pad landing only)"}
        fig, ax = plt.subplots(figsize=(8.5, 4.4))
        w = 0.24
        for k, (case, cl) in enumerate((("nominal", "model: empty vias, 25 µm"), ("plating_35um", "model: 35 µm plating"),
                                        ("copper_filled", "model: copper-filled vias"))):
            ax.bar([i + (k - 1) * w for i in range(len(bs))],
                   [next((r["rth"] for r in ti if r["board"] == b and r["case"] == case), 0) for b in bs], w - 0.03,
                   color=list(COL.values())[k], label=cl)
        for i, b in enumerate(bs):
            m = next(r["rth_measured"] for r in ti if r["board"] == b)
            ax.plot([i - 1.6 * w, i + 1.6 * w], [m, m], color="#1d2330", lw=2.5, label="measured (TI)" if i == 0 else None)
        ax.set_xticks(range(len(bs)), [lab[b] for b in bs])
        ax.set_ylabel("θJA, 2 W, still air (°C/W)")
        ax.set_ylim(0, 40)
        ax.legend(fontsize=9, ncol=2, loc="upper left")
        fig.tight_layout()
        fig.savefig(HERE / "study_an1520.png", bbox_inches="tight")
        plt.close(fig)
    # the tool's 2D via model against its default (area formula) on sample boards of every study
    d2 = two_d_rows(S)
    if d2:
        fig, ax = plt.subplots(figsize=(11, 4.6))
        studs = list(dict.fromkeys(r["study"] for r in d2))
        cols = dict(zip(studs, COL.values()))
        ax.bar(range(len(d2)), [r["pct"] for r in d2], 0.7, color=[cols[r["study"]] for r in d2])
        for i, r in enumerate(d2):
            ax.annotate(f"{r['pct']:+.1f} %", (i, r["pct"]), textcoords="offset points", xytext=(0, -13), ha="center", fontsize=8.5)
        ax.set_xticks(range(len(d2)), [r["label"] for r in d2], fontsize=8.5)
        for s in studs:
            ax.bar(0, 0, color=cols[s], label=STUDY_NAME.get(s, s))
        ax.axhline(0, color="#888", lw=1)
        ax.axhspan(-2, 2, color="#eef2f6", zorder=0)
        ax.set_ylim(-3, 0.5)
        ax.set_ylabel("2D via model vs default (%)")
        ax.text(len(d2) - 0.5, -1.93, "shaded: within ±2 %", ha="right", va="bottom", fontsize=8.5, color="#667085")
        ax.legend(fontsize=9, ncol=5, loc="lower center")
        fig.tight_layout()
        fig.savefig(HERE / "study_2d.png", bbox_inches="tight")
        plt.close(fig)
        for r in d2:
            print("2d", r["study"], r["board"], round(r["auto"], 3), round(r["d2"], 3), round(r["pct"], 2))
    # unit cells at the studies' via geometry
    cs =[(c, l) for c, l in STUDY_CELLS if c in R]
    if cs:
        fig, ax = plt.subplots(figsize=(16, 4.4))
        w = 0.2
        series = [("z", "ours_fine", "through, fine mesh"), ("z", "ours_prod", "through, coarse mesh"),
                  ("x", "ours_fine", "sideways, fine mesh"), ("x", "ours_prod", "sideways, coarse mesh")]
        for k, (kind, m, lab) in enumerate(series):
            ax.bar([i + (k - 1.5) * w for i in range(len(cs))],
                   [err(c, kind, m, "R_cell" if kind == "z" else "G") or 0 for c, _ in cs], w - 0.03,
                   color=list(COL.values())[k], label=lab)
        ax.set_xticks(range(len(cs)), [l for _, l in cs], fontsize=8.5)
        ax.axhline(0, color="#888", lw=1)
        ax.set_ylabel("our via model vs detailed barrel (%)")
        ax.legend(fontsize=9, ncol=2)
        fig.tight_layout()
        fig.savefig(HERE / "study_cells.png", bbox_inches="tight")
        plt.close(fig)
    for r in S:
        print(r["study"], r["board"], r["case"], round(r.get("rth", r.get("r_pcb")), 3))
    for c, _ in cs:
        print(c, {k: round(v.get("R_cell", v.get("G", 0)), 4) for k, v in R[c].items() if k[:2] in ("z_", "x_")},
              "err z fine/prod", round(err(c, "z", "ours_fine", "R_cell"), 2), round(err(c, "z", "ours_prod", "R_cell"), 2))


if __name__ == "__main__":
    main()
    studies()
