"""Run the AN-1520 study one solve at a time, recording the results and the
plot after every case (the run may be stopped early).

    export ELMER_CMD=...                              # if Elmer is not on the PATH
    python case_studies/ti_an1520_htssop/study.py         # --collect: reuse finished cases

Cases:
  table2   the six test boards at 2 W (measured theta_JA, Table 2)
  power    Real#2 at 0.5 / 1 / 1.5 W (Table 2 columns), same mesh
  sens     Real#2: no radiation from the board, die attach k 0.36 (film),
           board emissivity 0.9, halved mesh
theta_JA = (T_die,max - 25 C) / P.
"""
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BOARDS = ["ideal", "real1", "real2", "real3", "jedec_mod", "old2l"]
LABEL = {"ideal": "Ideal", "real1": "Real#1", "real2": "Real#2", "real3": "Real#3\n(+ solder resist)",
         "jedec_mod": "Modified\nJEDEC", "old2l": "Old 2-layer"}


def load(name):
    return json.loads((HERE / f"an1520_{name}.thermal.json").read_text())


def set_eps(q, eps):
    for b in q["boundaries"]:
        if b["name"] != "Package":
            b["emissivity"] = eps


H15 = (7.18, 3.59)        # natural_h(67.31, 86.36, 15 K): the solved boards average ~15 K above ambient


def set_h(q, up, dn):
    for b in q["boundaries"]:
        b["h"] = dn if b["name"].startswith("Down") else up


def surf_bc(q, board):
    """Per-surface boundaries: h from the actual board rise; emissivity 0.15 on bare copper /
    HASL, 0.9 on bare laminate and edges, 0.7 on the package; Real#3 (solder resist over
    copper and laminate) 0.9 everywhere on the board."""
    up, dn = H15
    cu = 0.9 if board.startswith("real3") else 0.15
    q["boundaries"] = [
        dict(name="Package", type="convection", h=up, T=25.0, emissivity=0.7, surfaces=["sources_top", "sources_sides"]),
        dict(name="Up-facing copper", type="convection", h=up, T=25.0, emissivity=cu, surfaces=["top_cu"]),
        dict(name="Up-facing laminate", type="convection", h=up, T=25.0, emissivity=0.9, surfaces=["top_bare"]),
        dict(name="Down-facing copper", type="convection", h=dn, T=25.0, emissivity=cu, surfaces=["bottom_cu"]),
        dict(name="Down-facing laminate", type="convection", h=dn, T=25.0, emissivity=0.9, surfaces=["bottom_bare"]),
        dict(name="Edges", type="convection", h=up, T=25.0, emissivity=0.9, surfaces=["edges"]),
    ]


def low_eps(q, board):
    set_eps(q, 0.9 if board.startswith("real3") else 0.15)    # bare copper / HASL 0.15, solder resist 0.9


def cases():
    for b in BOARDS:
        yield "table2", b, "base", load(b)
    base = load("real2")
    for p in (0.5, 1.0, 1.5):
        q = copy.deepcopy(base)
        q["sources"][0]["power"] = p
        for s in q["sources"][0]["body_model"]["solids"]:
            if s["role"] == "source":
                s["power"] = p
        q["reference"]["power_W"] = p
        yield "power", p, f"p{str(p).replace('.', 'p')}", q
    q = copy.deepcopy(base)
    set_eps(q, 0.0)
    yield "sens", "no board radiation", "eps0", q
    q = copy.deepcopy(base)
    set_eps(q, 0.9)
    yield "sens", "board emissivity 0.9", "eps0p9", q
    q = copy.deepcopy(base)
    for s in q["sources"][0]["body_model"]["solids"]:
        if s["name"] == "die attach":
            s["k"] = 0.36
    yield "sens", "die attach k 0.36", "attach_film", q
    q = copy.deepcopy(base)
    q["mesh"] = {k: v / 2 for k, v in q["mesh"].items()}
    q["output_dir"] += "_fine"
    yield "sens", "mesh halved", "base", q
    # three checks on the ~20 % gap: h from the actual board rise, lower board emissivity,
    # both together; and the cross-hatch as a floating dummy region (Real boards)
    for b in BOARDS:
        q = load(b)
        set_h(q, *H15)
        yield "check_h15", b, "h15", q
    for b in BOARDS:
        q = load(b)
        low_eps(q, b)
        yield "check_eps", b, "eps_low", q
    for b in BOARDS:
        q = load(b)
        set_h(q, *H15)
        low_eps(q, b)
        yield "check_h15_eps", b, "h15_eps_low", q
    for b in ("real1", "real2", "real3"):
        yield "check_float", b, "base", load(f"{b}_float")
        q = load(f"{b}_float")
        set_h(q, *H15)
        low_eps(q, b)
        yield "check_float_h15_eps", b, "h15_eps_low", q
    # per-surface emissivity (copper 0.15, laminate 0.9) with h from the board rise
    for b in BOARDS:
        q = load(b)
        surf_bc(q, b)
        yield "check_surf", b, "surf", q
    for b in ("real1", "real2", "real3"):
        q = load(f"{b}_float")
        surf_bc(q, b)
        yield "check_float_surf", b, "surf", q


def main():
    collect = "--collect" in sys.argv
    vdir = HERE / "thermal_sim" / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for kind, val, name, q in cases():
        q["case"] = name
        q["board"] = str((HERE / q["board"]).resolve())
        q["output_dir"] = str((HERE / q["output_dir"]).resolve())
        tag = f"{kind}_{str(val).replace('.', 'p').replace(' ', '_')}"
        f = vdir / f"{tag}.thermal.json"
        f.write_text(json.dumps(q, indent=1))
        res_f = Path(q["output_dir"]) / name / "results.json"
        t0 = time.time()
        if not (collect and res_f.exists()):
            r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                               capture_output=True, text=True)
            (vdir / f"{tag}.log").write_text(r.stdout + r.stderr)
        if not res_f.exists():
            print(f"{tag}: FAILED", flush=True)
            rows.append(dict(kind=kind, value=val, ok=False))
            save(rows)
            continue
        res = json.loads(res_f.read_text())
        P = q["reference"]["power_W"]
        s0 = res["sources"][0]
        row = dict(kind=kind, value=val, case=name, ok=True, power_W=P, theta_ja=round(s0["rth_K_per_W"], 3),
                   T_die=s0.get("T_max_C"), elements=res.get("elements"), energy_error_pct=res.get("energy_error_pct"),
                   seconds=round(time.time() - t0, 1), ref=q["reference"])
        top = res.get("surfaces", {}).get("src_U1_top", {}).get("T_max_C")
        if top is not None and s0.get("T_max_C") is not None:
            row["psi_jt"] = round((s0["T_max_C"] - top) / P, 3)
        rows.append(row)
        refv = q["reference"].get("theta_ja_measured") or q["reference"].get("theta_ja_ti_fea")
        print(f"{kind:6s} {str(val):22s} theta_JA {row['theta_ja']:6.2f}  (reference {refv})  "
              f"{row['elements']} tets  {row['seconds']:.0f} s", flush=True)
        save(rows)
    save(rows)


def save(rows):
    (HERE / "study_results.json").write_text(json.dumps(rows, indent=1))
    try:
        plot(rows)
    except Exception as e:            # noqa: BLE001
        print(f"plot skipped: {e}", flush=True)


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = [r for r in rows if r.get("ok")]
    fig, axs = plt.subplots(1, 2, figsize=(14, 4.8), dpi=150, gridspec_kw=dict(width_ratios=[1.6, 1]))
    a = axs[0]
    t2 = {r["value"]: r for r in ok if r["kind"] == "table2"}
    x = range(len(BOARDS))
    meas = [load(b)["reference"]["theta_ja_measured"] for b in BOARDS]
    fea = [load(b)["reference"].get("ti_fea_1p84W") or float("nan") for b in BOARDS]
    a.bar([i - 0.27 for i in x], meas, 0.26, color="#9aa3ad", label="measured, 2 W (Table 2)")
    a.bar(list(x), fea, 0.26, color="#c8b273", label="TI FEA, 1.84 W (Table 4)")
    a.bar([i + 0.27 for i in x], [t2[b]["theta_ja"] if b in t2 else float("nan") for b in BOARDS], 0.26,
          color="#2a6fdb", label="kitherm, 2 W")
    a.set_xticks(list(x), [LABEL[b] for b in BOARDS], fontsize=8.5)
    a.set_ylabel("θJA (°C/W)")
    a.set_title("Test boards (Table 2)", fontsize=10)
    a.grid(axis="y", alpha=0.3)
    a.legend(fontsize=8)
    a = axs[1]
    mp = load("real2")["reference"]["measured_by_power"]
    ps = [0.5, 1.0, 1.5, 2.0]
    a.plot(ps, [mp[str(p)] if str(p) in mp else mp.get(p) for p in ps], "s--", color="#555", mfc="none",
           label="measured, Real#2 (Table 2)")
    sim = {r["value"]: r["theta_ja"] for r in ok if r["kind"] == "power"}
    if "real2" in t2:
        sim[2.0] = t2["real2"]["theta_ja"]
    a.plot([p for p in ps if p in sim], [sim[p] for p in ps if p in sim], "o-", color="#2a6fdb",
           label="kitherm, Real#2")
    a.set_xlabel("device power (W)")
    a.set_ylabel("θJA (°C/W)")
    a.set_title("Power (Table 2 columns)", fontsize=10)
    a.grid(alpha=0.3)
    a.legend(fontsize=8)
    fig.suptitle("TI AN-1520: LM2652 28L e-TSSOP (KiCad HTSSOP-28 model with a die), kitherm against "
                 "TI's measurements and FEA", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(HERE / "an1520_results.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
