"""Charts for the airflow verification study (README and the deck).

    python case_studies/airflow_verification/plots.py [--work <scratch>]

From results.json; with --work also the sections through the air (the
coupled run's VTU on the symmetry plane) and the tile maps.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import PatchCollection  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
FIG = HERE / "figs"
R = json.loads((HERE / "results.json").read_text())

BLUE, PURPLE, TEAL, ORANGE, GREY, RED = "#2563eb", "#7c3aed", "#0d9488", "#ea580c", "#98a2b3", "#dc2626"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 12, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.color": "#e8ebf0", "figure.dpi": 150})


def save(fig, name):
    FIG.mkdir(exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=200)
    plt.close(fig)
    print("wrote", FIG / name)


def plate_h():
    """Check A: local h along the plate, uniform flux, against 0.453 Re^1/2 Pr^1/3."""
    A = R.get("A")
    if not A:
        return
    speeds = sorted({r["U"] for r in A})
    nears = sorted({r["near_mm"] for r in A})
    fine = min(nears)
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    cols = {1.0: TEAL, 2.0: BLUE, 5.0: PURPLE}
    for U in speeds:
        r = next(r for r in A if r["U"] == U and r["near_mm"] == fine)
        x = np.array(r["flux"]["x_mm"])
        xs = np.linspace(1, x.max() + 1.5, 200)
        from kitherm.airflow import flat_plate_h
        ax.plot(xs, flat_plate_h(xs * 1e-3, U, uniform_flux=True), color=cols.get(U, GREY), lw=2, alpha=0.6)
        ax.plot(x, r["flux"]["h"], "o", color=cols.get(U, GREY), ms=5, label=f"{U:g} m/s, Elmer")
        if "flux_own" in r:
            ax.plot(x, r["flux_own"]["h"], "x", color=cols.get(U, GREY), ms=6, label=f"{U:g} m/s, own solver")
    ax.set_xlabel("distance from the leading edge x (mm)")
    ax.set_ylabel("local h (W/m²K)")
    ax.set_ylim(0, None)
    ax.set_title(f"Heated plate, uniform flux: lines = laminar correlation, near size {fine:g} mm", fontsize=11)
    ax.legend(fontsize=9, ncol=3, loc="upper right")
    save(fig, "plate_h.png")

    # mesh: mean error away from the leading edge against the near size
    fig, ax = plt.subplots(figsize=(6.2, 3.8))
    for U in speeds:
        rs = sorted([r for r in A if r["U"] == U], key=lambda r: r["near_mm"])
        ax.plot([r["near_mm"] for r in rs], [r["flux_err_pct"]["mean"] for r in rs], "o-", color=cols.get(U, GREY),
                label=f"{U:g} m/s, local h (uniform flux)")
        ax.plot([r["near_mm"] for r in rs], [r["iso"]["hbar_err_pct"] for r in rs], "s--", color=cols.get(U, GREY),
                label=f"{U:g} m/s, mean h (isothermal)", alpha=0.7)
    ax.axhline(0, color="#344054", lw=1)
    ax.set_xlabel("element size at the plate (mm)")
    ax.set_ylabel("error against the correlation (%)")
    ax.legend(fontsize=8, ncol=2)
    save(fig, "plate_mesh.png")


def starting_h():
    """Check C: Tmax per round from three starting h."""
    Cc = R.get("C")
    if not Cc:
        return
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    cols = [ORANGE, BLUE, PURPLE]
    for c, r in zip(cols, sorted(Cc, key=lambda r: r["h_scale"])):
        h = r["loop"]["history"]
        ax.plot([x["round"] for x in h], [x["Tmax"] for x in h], "o-", color=c, lw=2,
                label=f"start {r['h_scale']:g} × flat-plate h ({r['loop']['rounds']} rounds)")
    co = next((b["coupled"]["metrics"]["Tmax"] for b in R.get("B", []) if b["U"] == Cc[0]["loop"]["U"]), None)
    if co:
        ax.axhline(co, color="#344054", ls=":", lw=1.5, label=f"coupled run {co:.2f} °C")
    ax.set_xlabel("round")
    ax.set_ylabel("block Tmax (°C)")
    lo = min(x["Tmax"] for r in Cc for x in r["loop"]["history"])
    hi = max(x["Tmax"] for r in Cc for x in r["loop"]["history"])
    ax.set_ylim(max(lo - 2, 25), min(hi + 2, co + 15 if co else hi + 2))
    ax.legend(fontsize=9)
    save(fig, "starting_h.png")


def loop_vs_coupled():
    """Check B: Tmax, loop (both engines) against the coupled run, per speed."""
    B = sorted(R.get("B", []), key=lambda r: r["U"])
    if not B:
        return
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    x = np.arange(len(B))
    w = 0.26
    rc = [b["coupled"]["metrics"]["Tmax"] - 25 for b in B]
    re = [b["loop_elmer"]["metrics"]["Tmax"] - 25 for b in B]
    ro = [b["loop_own"]["metrics"]["Tmax"] - 25 for b in B]
    for k, (vals, c, lab) in enumerate([(rc, GREY, "one coupled run"), (re, BLUE, "loop, Elmer"),
                                        (ro, TEAL, "loop, own solver")]):
        ax.bar(x + (k - 1) * w, vals, w * 0.92, color=c, label=lab)
        for xi, v in zip(x, vals):
            ax.text(xi + (k - 1) * w, v + 0.5, f"{v:.1f}", ha="center", fontsize=8)
    ax.set_xticks(x, [f"{b['U']:g} m/s" for b in B])
    ax.set_ylabel("block Tmax rise above the inlet air (K)")
    ax.legend(fontsize=9)
    save(fig, "loop_vs_coupled.png")


def tile_size():
    D = sorted(R.get("D", []), key=lambda r: r["tile_mm"])
    if not D:
        return
    fig, ax = plt.subplots(figsize=(5.8, 3.8))
    ax.plot([d["tile_mm"] for d in D], [d["err_pct_of_rise"] for d in D], "o-", color=BLUE, lw=2, label="block Tmax")
    ax.plot([d["tile_mm"] for d in D], [d["board_err_pct_of_rise"] for d in D], "s--", color=TEAL, lw=2,
            label="board top, mean")
    ax.axhline(0, color="#344054", lw=1)
    ax.set_xlabel("tile size (mm)")
    ax.set_ylabel("loop − coupled run (% of the rise)")
    ax.legend(fontsize=9)
    save(fig, "tile_size.png")


def buoyancy():
    E = sorted(R.get("E", []), key=lambda r: r["Ri"])
    E = [e for e in E if "effect_pct_of_rise" in e]
    if not E:
        return
    fig, ax = plt.subplots(figsize=(6.0, 3.9))
    ax.semilogx([e["Ri"] for e in E], [e["effect_pct_of_rise"] for e in E], "o-", color=ORANGE, lw=2)
    for e in E:
        ax.annotate(f"{e['U']:g} m/s", (e["Ri"], e["effect_pct_of_rise"]), textcoords="offset points",
                    xytext=(6, 6), fontsize=10)
    ax.axhline(0, color="#344054", lw=1)
    ax.axhspan(-5, 5, color="#e8f5e9", zorder=0)
    ax.set_xlabel("Richardson number Ri = Gr / Re²  (L = board length)")
    ax.set_ylabel("with buoyancy − without (% of the rise)")
    save(fig, "buoyancy.png")


def mesh_study():
    F = sorted(R.get("F", []), key=lambda r: -r["near_mm"])
    if not F:
        return
    fig, ax = plt.subplots(figsize=(6.2, 3.9))
    x = [r["near_mm"] for r in F]
    ax.plot(x, [r["coupled"]["metrics"]["Tmax"] for r in F], "o-", color=GREY, lw=2, label="one coupled run")
    ax.plot(x, [r["loop_elmer"]["metrics"]["Tmax"] for r in F], "s-", color=BLUE, lw=2, label="loop, Elmer")
    ax.plot(x, [r["loop_own"]["metrics"]["Tmax"] for r in F], "^-", color=TEAL, lw=2, label="loop, own solver")
    ax.invert_xaxis()
    ax.set_xlabel("element size at the board (mm), finer →")
    ax.set_ylabel("block Tmax (°C)")
    ax.legend(fontsize=9)
    save(fig, "mesh.png")


def surface_cells():
    """Checks F, H and I: block Tmax against the number of tets, per recipe."""
    F, H, I_ = R.get("F", []), R.get("H", []), R.get("I", [])
    if not (F or H):
        return
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    if F:
        fs = sorted(F, key=lambda r: r["tets"])
        ax.plot([r["tets"] / 1e3 for r in fs], [r["coupled"]["metrics"]["Tmax"] for r in fs], "o-", color=GREY, lw=2,
                label="uniform refinement (check F)")
        for r in fs:
            ax.annotate(f"{r['near_mm']:g} mm", (r["tets"] / 1e3, r["coupled"]["metrics"]["Tmax"]),
                        textcoords="offset points", xytext=(6, -12), fontsize=8, color="#475467")
    lab = {"block": "on the block's faces", "near": "on the block and the board around it", "all": "on every face"}
    cols = {"block": BLUE, "near": TEAL, "all": PURPLE}
    for r in H:
        w = r["wall"]
        ax.plot(r["tets"] / 1e3, r["coupled"]["metrics"]["Tmax"], "s", color=cols[w["where"]], ms=8,
                label=f"surface cells {w['h']:g} mm {lab[w['where']]} (H)")
    for r in I_:
        if r.get("bl"):
            tets = r["air_tets"] + r["solid_tets"]
            ax.plot(tets / 1e3, r["metrics"]["Tmax"], "x", color=RED, ms=10, mew=2,
                    label="boundary-layer prisms (I): mass not conserved, not usable")
    ax.set_xlabel("tets (thousands; check I: full model, so ≈ 2× the half model)")
    ax.set_ylabel("block Tmax (°C)")
    ax.legend(fontsize=8, loc="lower right")
    save(fig, "surface_cells.png")


def planes():
    """Check J on the 4-layer buck DC-DC board: heat carried by the air through planes behind the board, both forms."""
    J = (R.get("J") or {}).get("board")
    if not J:
        return
    fig, ax = plt.subplots(figsize=(6.4, 3.8))
    for key, c, lab in (("conv", ORANGE, "convective form (before)"), ("cons", BLUE, "energy-conserving form")):
        pl = {float(k): v for k, v in J[key]["planes_W"].items()}
        xs = sorted(pl)
        ax.plot(xs, [pl[x] for x in xs], "o-", color=c, lw=2, label=lab)
        ax.axhline(J[key]["q_in_W"], color=c, ls=":", lw=1.5)
    ax.set_xlabel("plane behind the board's trailing edge (mm)")
    ax.set_ylabel("heat carried by the air (W)")
    ax.set_title("4-layer buck DC-DC board, one-way check: dotted = heat the board gives the air", fontsize=10)
    ax.legend(fontsize=9)
    save(fig, "planes.png")


def low_speed():
    """Slowing the fan: each part's Tmax against the air speed, the airflow
    simulation (no buoyancy), one textbook h, the mixed blend, and natural
    convection (the U = 0 reference); Ri on top."""
    L = R.get("low_speed")
    if not L or not L.get("rows"):
        return
    rows = sorted(L["rows"], key=lambda r: -r["U"])
    nat = L["natural"]["sources"]
    refs = list(nat)
    AMBER = "#d97706"
    fig, axs = plt.subplots(1, len(refs), figsize=(3.1 * len(refs), 3.9), sharey=False)
    x = np.arange(len(rows))
    lab = [f"{r['U']:g}" for r in rows]
    for a_, ref in zip(axs, refs):
        for key, col, mk, name in (("simulation", BLUE, "o", "airflow simulation (no buoyancy)"),
                                   ("quick", AMBER, "s", "one textbook h (forced)"),
                                   ("mixed", TEAL, "^", "mixed: (h_F³ + h_N³)^⅓")):
            a_.plot(x, [r[key]["sources"][ref] for r in rows], mk + "-", color=col, ms=4, lw=1.4, label=name)
        # phase 6: the simulation with buoyancy, where it has been run (buoyancy_check.py)
        bz = {r["U"]: r for r in ((R.get("buoyancy_buck") or {}).get("rows") or [])}
        pts = [(i, bz[r["U"]]["sources"][ref]) for i, r in enumerate(rows) if r["U"] in bz]
        if pts:
            a_.plot([p[0] for p in pts], [p[1] for p in pts], "D-", color="#7c3aed", ms=4, lw=1.6,
                    label="airflow simulation with buoyancy")
        a_.axhline(nat[ref], color=GREY, ls="--", lw=1.2, label="natural convection (calculations)")
        a_.set_xticks(x, lab, fontsize=8)
        a_.set_title(ref, fontsize=11)
        a_.set_xlabel("air speed (m/s)")
        ri = [r.get("Ri") for r in rows]
        for i, v in enumerate(ri):
            if v is not None and v >= 1.0:
                a_.axvspan(i - 0.5, len(rows) - 0.5, color="#fde68a", alpha=0.35, lw=0)
                break
    axs[0].set_ylabel("hottest point (°C)")
    h, l = axs[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=3, fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.84))
    fig.text(0.995, 0.005, "shaded: Ri ≥ 1 (buoyancy stronger than the fan); with buoyancy: obstacles off, box 40 mm above",
             ha="right", fontsize=7, color="#92400e")
    fig.savefig(FIG / "low_speed.png", dpi=200)
    plt.close(fig)
    print("wrote", FIG / "low_speed.png")


def buck_textbook():
    """4-layer buck DC-DC board at 2 m/s: part rises with one textbook h, the parts' own textbook h and the loop; h per face."""
    B = R.get("buck_textbook")
    lp = HERE / "loop_board4l.json"
    if not B or not lp.exists():
        return
    faces = json.loads(lp.read_text()).get("faces", [])
    AMBER = "#d97706"
    T0 = B["T_in_C"]
    refs = list(B["loop"]["sources"])
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw=dict(width_ratios=[1.05, 1]))
    w = 0.2
    x = np.arange(len(refs))
    sets = [("still air (natural h)", GREY, B["still"]["sources"]), ("one textbook h", AMBER, B["textbook"]["one"]["sources"]),
            ("parts' own textbook h", "#fbbf24", B["textbook"]["surface"]["sources"]), ("airflow loop", BLUE, B["loop"]["sources"])]
    for k, (lab, col, src) in enumerate(sets):
        v = [src[r] - T0 for r in refs]
        a1.bar(x + (k - 1.5) * w, v, w * 0.95, color=col, label=lab)
    a1.set_xticks(x, refs)
    a1.set_ylabel(f"rise above the {T0:g} °C air (K)")
    a1.set_title(f"4-layer buck DC-DC board, {B['speed_m_s']:g} m/s: hottest point of each part", fontsize=10)
    a1.legend(fontsize=8, ncol=2, loc="upper left")
    a1.set_ylim(0, max(B["still"]["sources"][r] - T0 for r in refs) * 1.3)
    names = [f["name"] for f in faces]
    hl = [f["h_W_m2K"] or 0 for f in faces]
    ht = [B["h_parts"].get(n, B["h_board"]) for n in names]
    xx = np.arange(len(names))
    a2.bar(xx - 0.2, ht, 0.38, color=AMBER, label="textbook (board h; parts: their own h)")
    a2.bar(xx + 0.2, hl, 0.38, color=BLUE, label="airflow loop")
    a2.axhline(B["h_board"], color=AMBER, lw=1, ls="--")
    a2.set_xticks(xx, [n.replace("board ", "board\n") for n in names], fontsize=8)
    a2.set_ylabel("h (W/m²K)")
    a2.set_title("h per face (dashed: the one textbook h)", fontsize=10)
    a2.legend(fontsize=8)
    save(fig, "board4l_textbook.png")


def an1520():
    """Check K: theta_JA measured (AN-1520 Table 2, 1 W) against ours: still air and the loop."""
    K = R.get("K", [])
    if not K:
        return
    TB = R.get("K_textbook", [])
    AMBER = "#d97706"
    boards = [b for b in ("ideal", "jedec_mod") if any(k["board"] == b for k in K)]
    conds = ["still", "200 LFPM -y", "400 LFPM -y"]
    lab = {"still": "still air", "200 LFPM -y": "200 LFPM", "400 LFPM -y": "400 LFPM"}
    fig, ax = plt.subplots(figsize=(8.4, 4.4))
    w = 0.27
    xt, xl = [], []
    first = set()

    def once(k, s):
        if k in first:
            return None
        first.add(k)
        return s
    for i, b in enumerate(boards):
        for j, c in enumerate(conds):
            r = next((k for k in K if k["board"] == b and k["condition"] == c), None)
            if not r:
                continue
            x = i * 3.9 + j * 1.2
            m = r["measured"]
            ax.bar(x - w, m, w * 0.95, color=GREY, label=once("m", "measured (AN-1520)"))
            # still air: the natural-convection h (textbook) is the only model, one bar for "ours"
            t1 = next((t for t in TB if t["board"] == b and t["condition"] == c and t["variant"] == "one"), None)
            ts = next((t for t in TB if t["board"] == b and t["condition"] == c and t["variant"] == "surface"), None)
            th_tb = t1["theta_ja"] if t1 else (r["theta_ja"] if c == "still" else None)
            if th_tb is not None:
                ax.bar(x, th_tb, w * 0.95, color=AMBER, label=once("t", "textbook h (one h; still air: natural h)"))
                ax.text(x, th_tb + 0.4, f"{100 * (th_tb / m - 1):+.1f}", ha="center", fontsize=7, color="#92400e")
            if ts:
                ax.plot([x], [ts["theta_ja"]], "_", color="#78350f", ms=11, mew=2,
                        label=once("s", "textbook h, package's own h"))
            if c != "still":
                ax.bar(x + w, r["theta_ja"], w * 0.95, color=BLUE, label=once("l", "airflow loop"))
                ax.text(x + w, r["theta_ja"] + 0.4, f"{100 * (r['theta_ja'] / m - 1):+.1f}", ha="center", fontsize=7,
                        color="#1e3a8a")
            xt.append(x)
            xl.append(f"{lab[c]}\n{'Ideal' if b == 'ideal' else 'mod. JEDEC'}")
    ax.set_xticks(xt, xl, fontsize=8)
    ax.set_ylabel("θJA at 1 W (°C/W)")
    ax.set_ylim(0, max(max(k["theta_ja"], k["measured"]) for k in K) * 1.32)
    hs, ls = ax.get_legend_handles_labels()
    order = sorted(range(len(ls)), key=lambda k: ["measured", "textbook h (", "textbook h,", "airflow"].index(
        next(p for p in ["measured", "textbook h (", "textbook h,", "airflow"] if ls[k].startswith(p))))
    ax.legend([hs[k] for k in order], [ls[k] for k in order], fontsize=8, loc="upper right", ncol=2)
    ax.set_title("air along the board's long side; numbers: % from measured", fontsize=9)
    save(fig, "an1520.png")


# ------------------------------------------------------------------ pictures from the solved fields
def section(work: Path, U=2.0):
    """The coupled run's symmetry plane (y = 0): air speed and temperature."""
    import cases as C
    import run as RR
    from kitherm import airflow as A
    d = work / f"B_coupled_U{U}".replace(".", "p")
    f = d / "mesh" / "coupled_t0001.vtu"
    if not f.exists():
        return
    m, _ = RR.block_mesh(work)
    mt = A.retag(m, RR.tiling(3.0))
    v = A.read_vtu(f, mt["bnd_id"])
    b = mt["boundaries"]
    s = np.isin(v["tri_id"], [b["sym_air"], b["sym_solid"]])
    tri = v["tri"][s]
    X = v["X"]
    T = v["fields"]["temperature"] - A.K0
    sp = np.linalg.norm(v["fields"]["velocity"], axis=1)
    import matplotlib.tri as mtri
    tr = mtri.Triangulation(X[:, 0], X[:, 2], tri)
    fig, axs = plt.subplots(2, 1, figsize=(10, 3.9), sharex=True)
    xl = (-15, C.BOARD["L"] + 45)
    zl = (-6, C.BOARD["t"] + 12)
    c0 = axs[0].tripcolor(tr, sp, shading="gouraud", cmap="viridis", vmin=0, vmax=sp.max())
    fig.colorbar(c0, ax=axs[0], label="air speed (m/s)", fraction=0.03)
    hi = np.percentile(T[tri].ravel(), 99.9)
    c1 = axs[1].tripcolor(tr, T, shading="gouraud", cmap="inferno", vmin=25, vmax=hi)
    fig.colorbar(c1, ax=axs[1], label="temperature (°C)", fraction=0.03)
    for ax in axs:
        ax.add_patch(Rectangle((0, 0), C.BOARD["L"], C.BOARD["t"], fill=False, ec="white", lw=1))
        ax.add_patch(Rectangle((C.BLOCK["x"], C.BOARD["t"]), C.BLOCK["l"], C.BLOCK["h"], fill=False, ec="white", lw=1))
        ax.set_xlim(*xl)
        ax.set_ylim(*zl)
        ax.set_aspect("equal")
        ax.grid(False)
        ax.set_ylabel("z (mm)")
    axs[0].set_title(f"Section through the middle of the block, air from the left at {U:g} m/s (one coupled run)",
                     fontsize=11)
    axs[1].set_xlabel("x (mm)")
    save(fig, "section.png")


def tile_map(work: Path):
    """Board top from above: the tiles, coloured by the h the loop found (2 m/s, 3 mm)."""
    import cases as C
    B = next((b for b in R.get("B", []) if b["U"] == 2.0), None)
    if not B:
        return
    h = B["loop_elmer"]["h_tiles"]
    tile = B["loop_elmer"]["tile_mm"]
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, pre, title in ((axs[0], "bt", "top"), (axs[1], "bb", "bottom")):
        patches, vals = [], []
        for t, v in h.items():
            if not t.startswith(pre + "_") or v is None:
                continue
            i, j = int(t.split("_")[1]), int(t.split("_")[2])
            x0, y0 = i * tile, j * tile
            w = min(tile, C.BOARD["L"] - x0)
            hh = min(tile, C.BOARD["W"] / 2 - y0)
            for sgn in (1, -1):                        # mirror the half model
                patches.append(Rectangle((x0, sgn * y0 if sgn > 0 else -y0 - hh), w, hh))
                vals.append(v)
        pc = PatchCollection(patches, cmap="viridis", edgecolor="white", linewidth=0.4)
        pc.set_array(np.array(vals))
        pc.set_clim(0, np.percentile([v for v in h.values() if v], 98))
        ax.add_collection(pc)
        if pre == "bt":
            ax.add_patch(Rectangle((C.BLOCK["x"], -C.BLOCK["w"] / 2), C.BLOCK["l"], C.BLOCK["w"], fc="#344054",
                                   ec="white"))
            ax.text(C.BLOCK["x"] + C.BLOCK["l"] / 2, 0, "block", color="white", ha="center", va="center", fontsize=9)
        ax.set_xlim(-2, C.BOARD["L"] + 2)
        ax.set_ylim(-C.BOARD["W"] / 2 - 2, C.BOARD["W"] / 2 + 2)
        ax.set_aspect("equal")
        ax.grid(False)
        ax.set_title(f"board {title}: h per {tile:g} mm tile (air from the left)", fontsize=11)
        ax.annotate("", xy=(12, C.BOARD["W"] / 2 - 3), xytext=(1, C.BOARD["W"] / 2 - 3),
                    arrowprops=dict(arrowstyle="->", color="white", lw=2))
        fig.colorbar(pc, ax=ax, label="h (W/m²K)", fraction=0.035)
    save(fig, "tile_map.png")


def buck_obstacles(setup: str = "study", fig_name: str = "buck_obstacles_sweep.png"):
    """A board with its obstacles, still air to 2 m/s (buck_obstacles_sweep.py;
    The 4-layer buck DC-DC board by default, or another board's setup such as "mhz"): each part's
    Tmax against the air speed for our solver laminar and with
    LVEL, the quick method, and Elmer's buoyant runs without obstacles; a
    laminar flow that did not settle is a cross on the axis."""
    import buck_obstacles_sweep as S
    cells, off, refs_ = S.gather(setup, R)
    if not cells:
        return
    B = next((v for k, v in R.items() if isinstance(v, dict) and "cells" in v
              and (k.startswith("buck_obstacles") or v.get("setup"))
              and (v.get("setup") or "study") == setup and v.get("obstacles", True)), {})
    speeds = sorted({c["U"] for c in cells.values() if c.get("method") in ("laminar", "lvel", "quick")}, reverse=True)
    refs = S.parts_of(setup, R)
    # another board's parts in the order of its power_W (hottest first is the
    # caller's job); the 4-layer buck DC-DC board keeps its four in one row
    if B.get("power_W") and B.get("board") not in (None, "4-layer buck DC-DC board"):
        refs = sorted(refs, key=lambda r_: -max((c.get("sources") or {}).get(r_, 0) for c in cells.values()))
    bz = {float(k): v for k, v in (refs_.get("elmer_buoyant_no_obstacles") or {}).items()}
    AMBER = "#d97706"
    ncol = min(len(refs), 4) if len(refs) != 6 else 3
    nrow = -(-len(refs) // ncol)
    fig, axs = plt.subplots(nrow, ncol, figsize=(3.1 * ncol, 3.9 + 2.9 * (nrow - 1)), squeeze=False)
    for a_ in axs.flat[len(refs):]:
        a_.set_visible(False)
    axs = list(axs.flat[:len(refs)])
    x = {U: i for i, U in enumerate(speeds)}
    for a_, ref in zip(axs, refs):
        for meth, col, mk, name in (("laminar", BLUE, "o", "ours, laminar"),
                                    ("lvel", RED, "v", "ours, LVEL turbulence"),
                                    ("quick", AMBER, "s", "quick (textbook h)")):
            pts = [(x[U], cells[f"{meth}@{U:g}"]["sources"][ref]) for U in speeds
                   if (cells.get(f"{meth}@{U:g}") or {}).get("sources")]
            if pts:
                a_.plot(*zip(*pts), mk + "-", color=col, ms=4, lw=1.4, label=name)
        pts = [(x[U], off[f"laminar-forced@{U:g}"]["sources"][ref]) for U in speeds
               if (off.get(f"laminar-forced@{U:g}") or {}).get("sources")]
        if pts:
            a_.plot(*zip(*pts), "o:", color=GREY, mfc="white", ms=4, lw=1.2, label="ours, laminar, no obstacles (forced)")
        pts = [(x[U], bz[U][ref]) for U in speeds if U in bz]
        if pts:
            a_.plot(*zip(*pts), "D--", color=PURPLE, ms=4, lw=1.2, label="Elmer with buoyancy, no obstacles")
        snap = refs_.get("elmer_snapshot_obstacles_2")
        if snap and 2.0 in x:
            a_.plot([x[2.0]], [snap[ref]], "*", color=PURPLE, ms=10, label="Elmer snapshot, obstacles (no buoyancy)")
        lo = a_.get_ylim()[0]
        fail = [x[U] for U in speeds if (cells.get(f"laminar@{U:g}") or {}).get("settled") is False]
        if fail:
            a_.plot(fail, [lo] * len(fail), "x", color=BLUE, ms=9, mew=2, clip_on=False,
                    label="ours, laminar: did not settle")
        a_.set_xticks(range(len(speeds)), [f"{U:g}" for U in speeds], fontsize=8)
        a_.set_title(ref, fontsize=11)
        a_.set_xlabel("air speed (m/s)")
    for i, a_ in enumerate(axs):
        if i % ncol == 0:
            a_.set_ylabel("hottest point (°C)")
    h, l = [], []
    for a_ in axs:
        for hh, ll in zip(*a_.get_legend_handles_labels()):
            if ll not in l:
                h.append(hh)
                l.append(ll)
    fig.legend(h, l, loc="upper center", ncol=3, fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.84) if nrow == 1 else (0, 0.02, 1, 0.95))
    pw = B.get("power_W") or {}
    obs = B.get("obstacle_list")
    obs = (", ".join(f"{o['ref']} {o['height_mm']:g} mm" for o in sorted(obs, key=lambda o: -o["height_mm"])[:4])
           + (f" and {len(obs) - 4} more" if len(obs) > 4 else "")) if obs else "C1, J1, J2, L2, L1, L3"
    fig.text(0.995, 0.005, f"buoyancy on at ≤ {B.get('buoyancy_max_m_s', 0.5):g} m/s; obstacles: {obs}"
             + (f"; {sum(pw.values()):g} W (" + ", ".join(f"{k} {v:g}" for k, v in pw.items()) + ")" if pw else ""),
             ha="right", fontsize=7, color="#475467")
    fig.savefig(FIG / fig_name, dpi=200)
    plt.close(fig)
    print("wrote", FIG / fig_name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--work")
    a = ap.parse_args()
    plate_h()
    starting_h()
    loop_vs_coupled()
    tile_size()
    buoyancy()
    mesh_study()
    surface_cells()
    planes()
    an1520()
    buck_textbook()
    low_speed()
    buck_obstacles()
    buck_obstacles("user", "buck_obstacles_sweep_user.png")
    buck_obstacles("mhz", "mhz_obstacles_sweep.png")
    tile_map(Path(a.work) if a.work else None)
    if a.work:
        section(Path(a.work))
