"""The buck board (examples/buck_dcdc) with Q1, Q2, U1 and L4 as real parts
from their STEP models, with KiTherm's suggested roles and materials (the
Part models step's suggestion), all of each part's power in its heat-making
solid; Q1 and Q2 get KiTherm's default die.

    KICAD10_3DMODEL_DIR=<KiCad's 3D library> python case_studies/voxel_parts/make_buck_parts.py

Q1 and Q2 use KiCad's Package_TO_SOT_SMD.3dshapes/TDSON-8-1.step (from
github.com/KiCad/kicad-packages3D); U1 and L4 are embedded in the board file.
Writes buck_parts.thermal.json here.
"""
import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
SRC = ROOT / "examples/buck_dcdc/buck_dcdc.thermal.json"
SPLITS = {"Q1": {"1": ["d2d1c7"], "die": {}}, "Q2": {"1": ["d2d1c7"], "die": {}}, "U1": {}, "L4": {}}


def body_model(proj, ref, split):
    from kitherm import parts3d as X, project as P
    info = X.part_info(proj, ref, None, split=split, log=lambda *a: None)
    if not info["ok"]:
        raise SystemExit(f"{ref}: its model cannot be read ({info['note']})")
    power = float(next(s for s in proj["sources"] if s["ref"] == ref)["power"])
    n_src = sum(1 for r in info["rows"] if info["suggest"][r["id"]]["role"] == "source")
    solids = []
    for r in info["rows"]:
        g = info["suggest"][r["id"]]
        k = P.MATERIALS[g["material"]]
        k = k["k"] if isinstance(k, dict) else k[0] if isinstance(k, (list, tuple)) else k
        solids.append(dict(id=r["id"], name=r["name"], rgb=r["rgb"], volume_mm3=r["volume"], role=g["role"],
                           material=g["material"], k=float(k), power=power / n_src if g["role"] == "source" else 0.0))
    return dict(enabled=True, file="", split=split, solids=solids, key=info.get("key"), path=info.get("path", ""))


def main():
    from kitherm import project as P
    raw = json.loads(SRC.read_text())
    proj = P.load(str(SRC))
    out = copy.deepcopy(raw)
    out["board"] = "../../examples/buck_dcdc/buck_dcdc.kicad_pcb"
    out["output_dir"] = "thermal_sim/buck_parts"
    for s in out["sources"]:
        if s["ref"] in SPLITS:
            s["body_model"] = body_model(proj, s["ref"], SPLITS[s["ref"]])
            print(s["ref"], [(x["name"], x["role"], x["k"], x["power"]) for x in s["body_model"]["solids"]][:6])
    (HERE / "buck_parts.thermal.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
