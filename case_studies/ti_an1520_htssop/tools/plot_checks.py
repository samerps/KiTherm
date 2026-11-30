"""Comparison charts for the AN-1520 study and its slide deck, from study_results.json.

    python case_studies/ti_an1520_htssop/tools/plot_checks.py

cmp_base.png           the six boards: measured, TI FEA, ours at TI's settings, ours per-surface (base case)
checks_waterfall.png   Ideal and Real#2: theta_JA step by step through the checks, against measured
ideal_minus_jedec.png  the outer-copper benefit (Ideal - modified JEDEC) for each setting, against measured
tornado.png            sensitivities on Real#2 against the base case
power.png              theta_JA against power, Real#2
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
R = [r for r in json.loads((HERE / "study_results.json").read_text()) if r.get("ok")]
BOARDS = ["ideal", "real1", "real2", "real3", "jedec_mod", "old2l"]
LAB = {"ideal": "Ideal", "real1": "Real#1", "real2": "Real#2", "real3": "Real#3\n(solder resist)",
       "jedec_mod": "Modified\nJEDEC", "old2l": "Old\n2-layer"}
MEAS = {"ideal": 25.5, "real1": 27.7, "real2": 26.3, "real3": 25.0, "jedec_mod": 30.3, "old2l": 43.4}
FEA = {"ideal": 23.6, "real1": 24.1, "real2": 23.8, "real3": 20.7, "jedec_mod": 26.1}
MEAS_P = {0.5: 27.3, 1.0: 27.1, 1.5: 26.7, 2.0: 26.3}
C = dict(meas="#4a5560", fea="#c8a95a", ti="#9db7e6", base="#1f5fd1", warn="#d9822b", good="#2f8f4f")


def get(kind, value):
    return next((r["theta_ja"] for r in R if r["kind"] == kind and r["value"] == value), float("nan"))


def style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.3)


def cmp_base():
    fig, ax = plt.subplots(figsize=(12, 5), dpi=150)
    x = range(len(BOARDS))
    w = 0.2
    series = [("measured, 2 W (Table 2)", [MEAS[b] for b in BOARDS], C["meas"]),
              ("TI FEA, 1.84 W (Table 4)", [FEA.get(b, float("nan")) for b in BOARDS], C["fea"]),
              ("kitherm, TI's settings (ε 0.5, h at 40 K)", [get("table2", b) for b in BOARDS], C["ti"]),
              ("kitherm, base case (per-surface ε, h at 15 K)", [get("check_surf", b) for b in BOARDS], C["base"])]
    for k, (lab, ys, col) in enumerate(series):
        bars = ax.bar([i + (k - 1.5) * w for i in x], ys, w - 0.02, color=col, label=lab)
        if k == 3:
            for i, (bb, y) in enumerate(zip(bars, ys)):
                d = 100 * (y / MEAS[BOARDS[i]] - 1)
                ax.text(bb.get_x() + bb.get_width() / 2, y + 0.8, f"{d:+.0f}%", ha="center", fontsize=8,
                        color=C["base"], weight="bold")
    ax.set_xticks(list(x), [LAB[b] for b in BOARDS])
    ax.set_ylabel("θJA (°C/W)")
    ax.set_ylim(0, 60)
    ax.legend(fontsize=8.5, loc="upper left")
    style(ax)
    ax.set_title("θJA by board: TI's measurements and FEA against kitherm (labels: base case vs measured)",
                 fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "cmp_base.png")
    plt.close(fig)


def waterfall():
    steps = [("TI's settings\nε 0.5, h at 40 K", "table2"), ("h at the solved\n15 K rise", "check_h15"),
             ("+ ε 0.15\neverywhere", "check_h15_eps"), ("per-surface ε\n(base case)", "check_surf")]
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.8), dpi=150, sharey=True)
    for ax, b in zip(axs, ("ideal", "real2")):
        ys = [get(k, b) for _, k in steps]
        labs = [s for s, _ in steps]
        if b == "real2":
            ys.append(get("check_float_surf", "real2"))
            labs.append("+ floating\nhatch")
        cols = [C["ti"]] + [C["base"]] * (len(ys) - 1)
        ax.bar(range(len(ys)), ys, 0.6, color=cols)
        for i, y in enumerate(ys):
            ax.text(i, y + 0.4, f"{y:.1f}", ha="center", fontsize=9)
        ax.axhline(MEAS[b], color=C["meas"], ls="--", lw=1.5, label=f"measured {MEAS[b]}")
        if b in FEA:
            ax.axhline(FEA[b], color=C["fea"], ls=":", lw=1.5, label=f"TI FEA {FEA[b]}")
        ax.set_xticks(range(len(ys)), labs, fontsize=8.5)
        ax.set_ylim(0, 32)
        ax.set_title(LAB[b].replace("\n", " "), fontsize=10.5)
        ax.legend(fontsize=8.5, loc="lower right")
        style(ax)
    axs[0].set_ylabel("θJA (°C/W)")
    fig.suptitle("Hunting the ~20 % gap: each check, one at a time", fontsize=11)
    fig.tight_layout()
    fig.savefig(HERE / "checks_waterfall.png")
    plt.close(fig)


def outer_copper():
    sets = [("TI's settings", "table2"), ("h at 15 K", "check_h15"), ("ε 0.15", "check_eps"),
            ("h 15 K + ε 0.15", "check_h15_eps"), ("per-surface ε\n(base case)", "check_surf")]
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
    ys = [get(k, "jedec_mod") - get(k, "ideal") for _, k in sets]
    cols = [C["warn"]] * 4 + [C["good"]]
    ax.bar(range(len(ys)), ys, 0.6, color=cols)
    for i, y in enumerate(ys):
        ax.text(i, y + 0.2, f"{y:.1f}", ha="center", fontsize=9.5)
    ax.axhline(MEAS["jedec_mod"] - MEAS["ideal"], color=C["meas"], ls="--", lw=1.5, label="measured: 4.8 °C/W")
    ax.axhline(FEA["jedec_mod"] - FEA["ideal"], color=C["fea"], ls=":", lw=1.5, label="TI FEA: 2.5 °C/W")
    ax.set_xticks(range(len(ys)), [s for s, _ in sets], fontsize=9)
    ax.set_ylabel("θJA(mod. JEDEC) − θJA(Ideal), °C/W")
    ax.set_ylim(0, 12.5)
    ax.legend(fontsize=9)
    style(ax)
    ax.set_title("What the outer copper is worth: only per-surface emissivity gets it right", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "ideal_minus_jedec.png")
    plt.close(fig)


def tornado():
    base = get("check_surf", "real2")
    items = [("die attach film (k 1.1 → 0.36)*", get("sens", "die attach k 0.36") - get("table2", "real2")),
             ("no board radiation*", get("sens", "no board radiation") - get("table2", "real2")),
             ("ε 0.15 everywhere (vs per-surface)", get("check_h15_eps", "real2") - base),
             ("h at 40 K instead of 15 K*", get("table2", "real2") - get("check_h15", "real2")),
             ("hatch floating", get("check_float_surf", "real2") - base),
             ("board ε 0.9 (vs 0.5)*", get("sens", "board emissivity 0.9") - get("table2", "real2")),
             ("mesh halved*", get("sens", "mesh halved") - get("table2", "real2"))]
    items.sort(key=lambda t: abs(t[1]))
    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=150)
    ys = range(len(items))
    ax.barh(list(ys), [v for _, v in items], color=[C["warn"] if v > 0 else C["base"] for _, v in items])
    for i, (_, v) in enumerate(items):
        ax.text(v + (0.08 if v >= 0 else -0.08), i, f"{v:+.2f}", va="center", ha="left" if v >= 0 else "right",
                fontsize=9)
    ax.set_yticks(list(ys), [n for n, _ in items], fontsize=9)
    ax.axvline(0, color="#333", lw=1)
    ax.set_xlabel("change in θJA, Real#2 (°C/W)")
    ax.set_xlim(-2.6, 5.2)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="x", alpha=0.3)
    ax.set_title("What moves θJA on Real#2 (*: against TI's settings; others against the base case)", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "tornado.png")
    plt.close(fig)


def power():
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=150)
    ps = [0.5, 1.0, 1.5, 2.0]
    ax.plot(ps, [MEAS_P[p] for p in ps], "s--", color=C["meas"], mfc="none", ms=8, label="measured, Real#2")
    sim = [get("power", p) for p in ps[:3]] + [get("table2", "real2")]
    ax.plot(ps, sim, "o-", color=C["ti"], ms=7, label="kitherm, TI's settings (fixed h)")
    ax.set_xlabel("device power (W)")
    ax.set_ylabel("θJA (°C/W)")
    ax.set_ylim(20, 28.5)
    ax.legend(fontsize=9)
    style(ax)
    ax.set_title("Power: measured θJA falls 4 % from 0.5 to 2 W, the model 1 %\n(h does not follow the board "
                 "temperature; only radiation does)", fontsize=10)
    fig.tight_layout()
    fig.savefig(HERE / "power.png")
    plt.close(fig)


if __name__ == "__main__":
    cmp_base()
    waterfall()
    outer_copper()
    tornado()
    power()
    print("done")
