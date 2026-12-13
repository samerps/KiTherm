"""What the sweep says about the automatic cell size (case_studies/voxel_autosize).

For each board: the rise of each source on every cell size run, a reference
(the mean of the three finest sizes run) and its spread (half their range:
the answers jump with the cell size, see README), and how far the automatic
size and the old fixed 0.2 mm are from the reference, with their cell counts
and times. The automatic size is worked out again with today's rule
(kitherm/voxel/autosize.py); a board whose parts cannot be read here (the
STEP model of buck_parts) uses the size the sweep's machine recorded.

    python case_studies/voxel_autosize/analyse.py [results/<machine>/sweep.json]   # -> results/summary.json
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

LABELS = {"trace0": "0.25 mm track, straight", "trace45": "0.25 mm track, 45°", "spokes": "0.4 mm spokes, straight",
          "spokes45": "0.4 mm spokes, 45°", "qfn": "QFN-32, 3.3 mm pad", "buck": "Buck DC-DC, box parts",
          "buck_parts": "Buck DC-DC, STEP parts", "an1520": "HTSSOP (TI AN-1520)", "dpak_1in2": "DPAK, 1 in² pad",
          "dpak_min": "DPAK, minimum pad", "to220_pour": "TO-220 upright, pour", "to247_pour": "TO-247 upright, pour"}


def auto_now(name, rec):
    """Today's automatic size for a board (and why), or the recorded one."""
    import sweep
    from kitherm.voxel import autosize as A
    try:
        src, p = sweep.project_for(name, "auto")
        p["_path"] = str(src)
        A._CACHE.clear()
        a = A.choose(p)
        return a["cell_mm"], a["why"], a["cells"]
    except Exception:                              # noqa: BLE001
        a = rec.get("auto") or {}
        return a.get("cell_mm"), (a.get("why") or "") + " (as recorded)", a.get("cells")


def summary(f):
    d = json.loads(Path(f).read_text())
    out = {}
    for name, rec in d.items():
        if name.startswith("_"):
            continue
        runs = {float(k): r for k, r in (rec.get("runs") or {}).items() if "error" not in r}
        if len(runs) < 3:
            continue
        hs = sorted(runs)
        fine = hs[:3]
        refs = list(runs[hs[0]]["sources"])
        ref = {s: sum(runs[h]["sources"][s]["rise_K"] for h in fine) / 3 for s in refs}
        band = {s: (max(runs[h]["sources"][s]["rise_K"] for h in fine) - min(runs[h]["sources"][s]["rise_K"] for h in fine)) / 2
                for s in refs}
        a_mm, a_why, a_cells = auto_now(name, rec)

        def err(h):
            r = runs.get(h)
            if not r:
                return None
            e = {s: 100 * (r["sources"][s]["rise_K"] - ref[s]) / ref[s] for s in refs}
            w = max(e, key=lambda s: abs(e[s]))
            return dict(cell_mm=h, worst_pct=round(e[w], 2), worst=w, cells=r["cells"], seconds=r["seconds"],
                        pct={s: round(v, 2) for s, v in e.items()})
        out[name] = dict(label=LABELS.get(name, name), sizes=hs, finest=fine,
                         rise={s: {f"{h:g}": runs[h]["sources"][s]["rise_K"] for h in hs} for s in refs},
                         ref={s: round(v, 3) for s, v in ref.items()},
                         band_pct={s: round(100 * band[s] / ref[s], 2) for s in refs},
                         auto={"cells": a_cells, **(err(a_mm) or {}), "cell_mm": a_mm, "why": a_why},
                         fixed=err(0.2), all={f"{h:g}": err(h) for h in hs})
    return out


def main():
    f = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results" / "apple_m4" / "sweep.json"
    s = summary(f)
    (HERE / "results" / "summary.json").write_text(json.dumps(s, indent=1))
    print(f"{'board':12s} {'ref ±':>14s} {'auto':>5s} {'err %':>6s} {'cells':>7s} {'s':>6s} | {'0.2 err %':>9s} {'cells':>7s} {'s':>6s}")
    for n, r in s.items():
        a, x = r["auto"], r["fixed"] or {}
        s0 = next(iter(r["ref"]))
        print(f"{n:12s} {r['ref'][s0]:8.2f} ±{r['band_pct'][s0]:4.1f}% {a['cell_mm']:5g} {a.get('worst_pct', float('nan')):6.2f} "
              f"{(a.get('cells') or 0) / 1e6:6.2f}M {a.get('seconds', float('nan')):6.1f} | {x.get('worst_pct', float('nan')):9.2f} "
              f"{(x.get('cells') or 0) / 1e6:6.2f}M {x.get('seconds', float('nan')):6.1f}  {a['why'][:60]}")


if __name__ == "__main__":
    main()
