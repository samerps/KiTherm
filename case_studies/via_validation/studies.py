"""Board-level part of the via validation: the GN005 and ThinPAK 8x8 study
boards (case_studies/gn005_gs66508p, case_studies/infineon_thinpak8x8) solved again
with other via inputs, to see how much of each study's gap to its reference
the via conductance can explain.

  ThinPAK V1, V3, V6, V7, V10 (measured, Infineon AN_201708_PL52_023):
    plating 25 (nominal) / 35 / 50 um, copper-filled vias (25 um plating, core k 398)
    Rth = (T_max on the package top - 25 C) / P, as in that study
  GN005 L1, L5, L8 (simulated, GaN Systems GN005 Fig. 6):
    plating 25 (nominal) / 12.5 um
    R_PCB = (T_max top copper - T_max bottom copper) / P, as in that study
  AN50019 LFPAK56 on FR4 2-layer and 4-layer, cold plate, with and without
  vias under the drain tab (measured, Nexperia AN50019 Table 1):
    plating 25 (nominal) / 35 um, copper-filled vias (25 um plating, core k 398)
    Rth = R_th of the package source, as in case_studies/nexperia_an50019
  EPC90153 6-layer and 4-layer, as built, still air (simulated, EPC PCIM Asia
  2024 slide 8, vias in pad: 30 K/W):
    plating 20 (nominal) / 25 um, IPC-4761 type VII epoxy fill (k 0.3), copper fill
    R_thJA of the hotter FET, as in docs/epc2619_halfbridge
    STORED: the EPC90153 boards are EPC's design files and are not in the
    repository, so these rows are kept from studies_results.json and not re-run.
  AN-1520 (TI) LM2652 28L e-TSSOP on the Real#2 and modified JEDEC boards, 2 W,
  still air (measured, Table 2), at the study's TI-FEA boundary settings:
    plating 25 (nominal) / 35 um, copper-filled vias
    theta_JA of the die, as in case_studies/ti_an1520_htssop

Only material values change, so each board is meshed once. Cases run one at a
time with `python -m kitherm run`.

    python case_studies/via_validation/studies.py --work /path/to/scratch   # --collect: reuse solved cases
Writes studies_results.json next to this file.
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EX = ROOT / "case_studies"

def thinpak_metric(res, ref):
    """Rth = (T_max on the package top - 25 C) / P, as in case_studies/infineon_thinpak8x8."""
    return dict(rth=(res["surfaces"]["src_U1_top"]["T_max_C"] - 25.0) / ref["power_W"], rth_measured=ref["rth_measured"],
                rth_err=ref["rth_err"], vias=ref["vias"], pitch=ref["pitch_outer"], covered_mm2=ref["covered_mm2"])


def gn005_metric(res, ref):
    """R_PCB = (T_max top copper - T_max bottom copper) / P, as in case_studies/gn005_gs66508p."""
    b, P = res["bodies"], ref["power_W"]
    return dict(r_pcb=(b["cu_F_Cu"]["T_max_C"] - b["cu_B_Cu"]["T_max_C"]) / P,
                r_tim=(b["cu_B_Cu"]["T_max_C"] - 25.0) / P, gn005_r_pcb=ref["r_pcb"], gn005_r_tim=ref["r_tim"],
                vias=ref["vias_drawn"])


def an50019_metric(res, ref):
    """Rth = the package source's R_th (T_max - 25 C) / P, as in case_studies/nexperia_an50019."""
    return dict(rth=res["sources"][0]["rth_K_per_W"], rth_measured=ref["measured_coldplate"],
                package=ref["package"], substrate=ref["substrate"])


def epc_metric(res, ref):
    """R_thJA of the hotter FET, 1 W each, as in docs/epc2619_halfbridge."""
    return dict(rth=max(s_["rth_K_per_W"] for s_ in res["sources"]), rth_epc_inpad=30.0, stack=ref["stack"])


def an1520_metric(res, ref):
    """theta_JA = (T_die,max - 25 C) / P, as in case_studies/ti_an1520_htssop."""
    return dict(rth=res["sources"][0]["rth_K_per_W"], rth_measured=ref["theta_ja_measured"])


# One entry per board-level study. To add a study: its folder under case_studies/,
# the project-file pattern, the boards to re-run, the via-input cases (material
# values only, so each board keeps one mesh) and a metric(results.json, the
# project's "reference" block) -> dict, computed exactly as that study does.
CASES = {
    "thinpak": dict(dir="infineon_thinpak8x8", file="thinpak8x8_V{n}.thermal.json", boards=(1, 3, 6, 7, 10),
                    metric=thinpak_metric,
                    cases=[("nominal", dict(via_plating=0.025, via_fill_k=0.0)),
                           ("plating_35um", dict(via_plating=0.035, via_fill_k=0.0)),
                           ("plating_50um", dict(via_plating=0.050, via_fill_k=0.0)),
                           ("copper_filled", dict(via_plating=0.025, via_fill_k=398.0)),
                           # k per via type from the 2D axisymmetric cell (axisym.py), instead of k_area
                           ("axisym", dict(via_plating=0.025, via_fill_k=0.0, via_k="axisym:nominal")),
                           ("axisym_cu_filled", dict(via_plating=0.025, via_fill_k=398.0, via_k="axisym:copper_filled")),
                           # via_mode "blocks": each via array one anisotropic block (own mesh: "geometry" key)
                           ("blocks", dict(via_plating=0.025, via_fill_k=0.0, geometry=dict(via_mode="blocks"))),
                           ("blocks_2d", dict(via_plating=0.025, via_fill_k=0.0, geometry=dict(via_mode="blocks"),
                                              via_block_kz="axisym:nominal")),
                           # a finer mesh near the vias (own mesh), with k_area and k_cal; board V1 only
                           ("fine_mesh", dict(via_plating=0.025, via_fill_k=0.0, mesh=dict(copper=0.15, fine=0.1), boards=(1,))),
                           ("fine_mesh_axisym", dict(via_plating=0.025, via_fill_k=0.0, mesh=dict(copper=0.15, fine=0.1),
                                                     via_k="axisym:nominal", boards=(1,))),
                           # the tool's own via models (kitherm/via_cell.py): auto must equal nominal
                           # (through vias only), 2d must equal the axisym case
                           ("tool_auto", dict(via_plating=0.025, via_fill_k=0.0, via_model="auto")),
                           ("tool_2d", dict(via_plating=0.025, via_fill_k=0.0, via_model="2d"))]),
    "gn005": dict(dir="gn005_gs66508p", file="gn005_L{n}.thermal.json", boards=(1, 5, 8),
                  metric=gn005_metric,
                  cases=[("nominal", dict(via_plating=0.025, via_fill_k=0.0)),
                         ("plating_12p5um", dict(via_plating=0.0125, via_fill_k=0.0)),   # no dots: case names become folders
                         ("axisym", dict(via_plating=0.025, via_fill_k=0.0, via_k="axisym:nominal")),
                         ("axisym_plating_12p5um", dict(via_plating=0.0125, via_fill_k=0.0, via_k="axisym:plating_12p5um")),
                         ("blocks", dict(via_plating=0.025, via_fill_k=0.0, geometry=dict(via_mode="blocks"))),
                         ("blocks_2d", dict(via_plating=0.025, via_fill_k=0.0, geometry=dict(via_mode="blocks"),
                                            via_block_kz="axisym:nominal")),
                         ("tool_auto", dict(via_plating=0.025, via_fill_k=0.0, via_model="auto")),
                         ("tool_2d", dict(via_plating=0.025, via_fill_k=0.0, via_model="2d"))]),
    "an50019": dict(dir="nexperia_an50019", file="an50019_LFPAK56_{n}.thermal.json",
                    boards=("fr4_2l", "fr4_2l_tabfree", "fr4_4l", "fr4_4l_tabfree"), metric=an50019_metric,
                    cases=[("nominal", dict(via_plating=0.025, via_fill_k=0.0)),
                           ("plating_35um", dict(via_plating=0.035, via_fill_k=0.0)),
                           ("copper_filled", dict(via_plating=0.025, via_fill_k=398.0)),
                           # the tool's via models on sample boards: 2D axisymmetric cell vs the area formula
                           ("tool_auto", dict(via_plating=0.025, via_fill_k=0.0, via_model="auto", boards=("fr4_2l", "fr4_4l"))),
                           ("tool_2d", dict(via_plating=0.025, via_fill_k=0.0, via_model="2d", boards=("fr4_2l", "fr4_4l")))]),
    "epc2619": dict(dir="../docs/epc2619_halfbridge", file="epc90153_{n}_asbuilt.thermal.json", boards=("6l", "4l"),
                    metric=epc_metric, stored=True,   # boards not published: rows kept, not re-run
                    cases=[("nominal", dict(via_plating=0.020, via_fill_k=0.0)),
                           ("plating_25um", dict(via_plating=0.025, via_fill_k=0.0)),
                           ("epoxy_filled", dict(via_plating=0.020, via_fill_k=0.3)),
                           ("copper_filled", dict(via_plating=0.020, via_fill_k=398.0)),
                           # the tool's via models on sample boards: 2D axisymmetric cell vs the area formula
                           ("tool_auto", dict(via_plating=0.020, via_fill_k=0.0, via_model="auto", boards=("6l", "4l"))),
                           ("tool_2d", dict(via_plating=0.020, via_fill_k=0.0, via_model="2d", boards=("6l", "4l")))]),
    "an1520": dict(dir="ti_an1520_htssop", file="an1520_{n}.thermal.json", boards=("real2", "jedec_mod"),
                   metric=an1520_metric,
                   cases=[("nominal", dict(via_plating=0.025, via_fill_k=0.0)),
                          ("plating_35um", dict(via_plating=0.035, via_fill_k=0.0)),
                          ("copper_filled", dict(via_plating=0.025, via_fill_k=398.0)),
                          # the tool's via models on sample boards: 2D axisymmetric cell vs the area formula
                          ("tool_auto", dict(via_plating=0.025, via_fill_k=0.0, via_model="auto", boards=("real2", "jedec_mod"))),
                          ("tool_2d", dict(via_plating=0.025, via_fill_k=0.0, via_model="2d", boards=("real2", "jedec_mod")))]),
}


def block_kz(r: dict) -> float:
    """k_z of a homogeneous block that gives the 2D via cell's resistance R_ref:
    the cell is a series column of pad, copper planes and the block (resin + via)."""
    c = r["params"]
    A = c["pitch"] ** 2 * 1e-6                       # the disc has the p x p cell's area
    lay = [tuple(x) for x in c["layers"]]
    t_d = sum(z1 - z0 for z0, z1, m in lay if m == "fr4") * 1e-3
    R_cu = sum((z1 - z0) * 1e-3 / (c["k_plane"] * A) for z0, z1, m in lay if m == "cu")
    R_lid = sum((z1 - z0) * 1e-3 / (c["k_lid"] * A) for z0, z1, m in lay if m == "lid")
    return t_d / ((r["R_ref"] - R_cu - R_lid) * A)


def resolve_via_k(mat: dict, src: Path) -> dict:
    """via_k = "axisym:<variant>" -> {drill: k_cal} of that board's via types;
    via_block_kz = "axisym:<variant>" -> {drill: k_z of a block}; both from
    axisym_results.json (run axisym.py for the board first)."""
    stem = src.name.replace(".thermal.json", "")
    for key in ("via_k", "via_block_kz"):
        v = mat.get(key)
        if not (isinstance(v, str) and v.startswith("axisym:")):
            continue
        ax = json.loads((HERE / "axisym_results.json").read_text())["boards"][stem][v.split(":", 1)[1]]
        mat = dict(mat, **{key: {d: (r["k_cal"] if key == "via_k" else block_kz(r)) for d, r in ax.items()}})
    return mat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--only", help="comma-separated case names to run (others are skipped)")
    ap.add_argument("--study", nargs="*", help="studies to run (default: all); rows of the others are kept")
    a = ap.parse_args()
    work = Path(a.work)
    outf = HERE / "studies_results.json"
    # keep the rows of cases not run now (--only), replace the ones that are
    old = json.loads(outf.read_text()) if outf.exists() else []
    rows = []

    def save():
        done = {(r["study"], r["board"], r["case"]) for r in rows}
        outf.write_text(json.dumps([r for r in old if (r["study"], r["board"], r["case"]) not in done] + rows, indent=1))
    for study, spec in CASES.items():
        if a.study and study not in a.study:
            continue
        if spec.get("stored"):                        # board files not in the repo: keep the stored rows
            print(f"{study}: stored results kept (board files not in the repository)", flush=True)
            continue
        for n in spec["boards"]:
            src = EX / spec["dir"] / spec["file"].format(n=n)
            base = json.loads(src.read_text())
            ref = base["reference"]
            odir = work / study / f"{n}"
            for name, mat in spec["cases"]:
                if a.only and name not in a.only.split(","):
                    continue
                if mat.get("boards") and n not in mat["boards"]:
                    continue
                mat = resolve_via_k(mat, src)
                q = copy.deepcopy(base)
                q["board"] = str((src.parent / base["board"]).resolve())
                mat = dict(mat)
                mat.pop("boards", None)
                geo = mat.pop("geometry", None)
                msh = mat.pop("mesh", None)
                q["output_dir"] = str(odir)           # one mesh per board: only materials change
                if geo or msh:                        # a geometry or mesh change: its own mesh
                    q.setdefault("geometry", {}).update(geo or {})
                    q.setdefault("mesh", {}).update(msh or {})
                    tag = "_".join(f"{k}-{v}" for k, v in sorted({**(geo or {}), **(msh or {})}.items()))
                    q["output_dir"] = str(work / study / f"{n}_{tag}")
                q["materials"].update(mat)
                q["case"] = name
                q.setdefault("solver", {})["study"] = {"type": "general"}
                f = work / f"{study}_{n}_{name}.thermal.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(q, indent=1))
                res_f = Path(q["output_dir"]) / name / "results.json"
                t0 = time.time()
                if not (a.collect and res_f.exists()):
                    r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT,
                                       capture_output=True, text=True)
                    (work / f"{study}_{n}_{name}.log").write_text(r.stdout + r.stderr)
                if not res_f.exists():
                    print(f"{study} {n} {name}: FAILED", flush=True)
                    rows.append(dict(study=study, board=n, case=name, ok=False))
                    continue
                res = json.loads(res_f.read_text())
                row = dict(study=study, board=n, case=name, ok=True, **mat, via_mode=(geo or {}).get("via_mode", "prisms"), elements=res.get("elements"),
                           energy_error_pct=res.get("energy_error_pct"), seconds=round(time.time() - t0, 1),
                           **spec["metric"](res, ref))
                rows.append(row)
                v = row.get("rth", row.get("r_pcb"))
                r_ = row.get("rth_measured", row.get("gn005_r_pcb"))
                print(f"{study:8s} {str(n):14s} {name:15s} {v:6.2f}  (reference {r_})  {row['elements']} tets  {row['seconds']:.0f} s", flush=True)
                save()
    save()


if __name__ == "__main__":
    main()
