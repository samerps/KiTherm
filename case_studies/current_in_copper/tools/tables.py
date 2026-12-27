"""The study's tables, from study_results.json: (head, rows) of text for the
README (this script prints them as Markdown) and the slides.

    python case_studies/current_in_copper/tools/tables.py
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
import make_boards as MB  # noqa: E402
import study as S  # noqa: E402

R = json.loads(S.RESULTS.read_text())
ROOM = 25.0


def key(method, k, mil, amps, tag=""):
    return f"via_{method}_{k}_{mil}mil_{str(amps).replace('.', 'p')}A{tag}"


def via():
    head = ["Track", "Current", "Place", "Measured", "TRM (authors)", "KiTherm mesh", "KiTherm voxel", "Mesh − measured", "Voxel − measured"]
    rows = []
    for (mil, amps), ref in S.MEASURED.items():
        m, v = R[key("mesh", "paper", mil, amps)], R[key("voxel", "paper", mil, amps, "_c02")]
        for j, (place, f) in enumerate((("track", "track_C"), ("via", "via_C"))):
            gap = [f"{x[f] - ref[j]:+.1f}K ({100 * (x[f] - ref[j]) / (ref[j] - ROOM):+.0f}%)".replace("-", "−") for x in (m, v)]
            rows.append([f"{mil}mil", f"{amps}A", place, f"{ref[j]:.1f}°C", f"{ref[2 + j]:.0f}°C", f"{m[f]:.1f}°C", f"{v[f]:.1f}°C", *gap])
    return head, rows


def fr4():
    head = ["FR4 (in-plane / through)"] + [f"{m}mil, {a}A" for m, a in S.MEASURED]
    name = {"paper": "0.679 / 0.512W/mK, as measured", "inplane": "0.679 / 0.3W/mK", "default": "0.3 / 0.3W/mK, KiTherm's default"}
    rows = [["Measured, on the track"] + [f"{r[0]:.1f}°C" for r in S.MEASURED.values()]]
    return head, rows + [[name[k]] + [f"{R[key('mesh', k, m, a)]['track_C']:.1f}°C" for m, a in S.MEASURED] for k in S.FR4]


def ipc():
    head = ["Copper", "Track", "Fit 10K", "Fit 30K", "Fit 60K"]
    rows = []
    for oz in (2, 3):
        for mil in MB.IPC["y"]:
            row = [f"{oz}oz", f"{mil}mil"]
            for rise in (10, 30, 60):
                r = R.get(f"ipc_{oz}oz_mesh_{mil}mil_{rise}K")
                row.append(f"{r['amps']}A: {r['rise_K']:.1f}K ({r['rise_K'] - r['fit_K']:+.1f}K)".replace("-", "−").replace("−0.0K", "0.0K").replace("+0.0K", "0.0K") if r else "–")
            rows.append(row)
    return head, rows


def buck():
    head = ["Output", "Copper loss (mesh / voxel)", "Q2", "Q1", "L4", "U1"]
    rows = []
    run = {m: [R[f"buck_{m}_{a}A"] for a in (0, 10, 20, 30)] for m in ("mesh", "voxel")}
    for i, r in enumerate(run["mesh"]):
        v = run["voxel"][i]
        add = [[x[i]["T_max_C"][p] - x[0]["T_max_C"][p] for x in run.values()] for p in ("Q2", "Q1", "L4", "U1")]
        rows.append([f"{r['amps']}A", f"{r['loss_W']:.3f}W / {v['loss_W']:.3f}W" if i else "0"]
                    + [f"+{a:.1f}K / +{b:.1f}K" if i else f"{r['T_max_C'][p]:.1f}°C / {v['T_max_C'][p]:.1f}°C"
                       for (a, b), p in zip(add, ("Q2", "Q1", "L4", "U1"))])
    return head, rows


def markdown(t):
    head, rows = t
    return "\n".join("| " + " | ".join(r) + " |" for r in (head, ["---"] * len(head), *rows))


def html(t, cls="t small"):
    head, rows = t
    return (f"<table class='{cls}'><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


if __name__ == "__main__":
    for f in (via, fr4, ipc, buck):
        print(f"\n{f.__name__}\n\n{markdown(f())}")
