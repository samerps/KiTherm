"""The README's validation chart: KiTherm's θJA against the measured θJA of
the 22 still-air boards in this study (natural convection, the faces' own
lengths), from results.json.

    python case_studies/natural_check/parity_plot.py   -> docs/images/measured_vs_kitherm.png
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt   # noqa: E402
import numpy as np                # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "docs" / "images" / "measured_vs_kitherm.png"
SETS = {"AN-1520": ("TI AN-1520 (exposed-pad TSSOP)", "#2563eb", "o"),
        "LM1117": ("LM1117 TO-252", "#ea580c", "s"),
        "Nexperia AN50019": ("Nexperia AN50019 (LFPAK)", "#059669", "^")}


def main():
    d = json.loads((HERE / "results.json").read_text())
    rows = [r for r in d["rows"] if (r["cases"].get("nat_own") or {}).get("ok")]
    meas = [r["measured"] for r in rows]
    sim = [r["cases"]["nat_own"]["theta"] for r in rows]
    lo, hi = min(meas + sim) * 0.9, max(meas + sim) * 1.08
    fig, ax = plt.subplots(figsize=(5.2, 4.6), dpi=220)
    x = np.linspace(lo, hi, 10)
    ax.fill_between(x, x * 0.85, x * 1.15, color="#94a3b8", alpha=0.18, lw=0, label="±15 %")
    ax.plot(x, x, color="#475569", lw=1)
    for k, (lab, c, m) in SETS.items():
        rr = [r for r in rows if r["set"] == k]
        ax.scatter([r["measured"] for r in rr], [r["cases"]["nat_own"]["theta"] for r in rr], s=34, color=c, marker=m,
                   edgecolor="white", lw=0.6, label=f"{lab}, {len(rr)}", zorder=3)
    s = d["summary"]["all"]["nat_own"]
    ax.set_xlim(lo, hi); ax.set_ylim(lo, hi); ax.set_aspect("equal")
    ax.set_xlabel("measured θJA (K/W)"); ax.set_ylabel("KiTherm θJA (K/W)")
    ax.set_title(f"{s['n']} measured still-air boards: mean |error| {s['mean_abs_pct']:.1f} %", fontsize=10.5)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.grid(color="#e2e8f0", lw=0.6); ax.set_axisbelow(True)
    ax.legend(fontsize=8, frameon=False, loc="upper left")
    fig.savefig(OUT, bbox_inches="tight", pad_inches=0.12, facecolor="white")
    print(OUT)


if __name__ == "__main__":
    main()
