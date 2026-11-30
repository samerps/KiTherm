"""The LM2652 28-lead e-TSSOP for the AN-1520 study, built from KiCad's own
STEP model with a die inside.

    python case_studies/ti_an1520_htssop/tools/make_package.py

Input (KiCad library, CC-BY-SA 4.0 with the KiCad library exception):
  HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP3.4x9.5mm.step   (kicad-packages3D, the
  only 28-lead exposed-pad TSSOP model KiCad has: one solid, black body and
  silver leads / exposed pad)
Output: LM2652_HTSSOP28_die.step, and package.json (solids, materials, k).

What changes against KiCad's model:
  - KiCad's solid is cut into the mould body (above z = 0.1 mm, inside the
    4.4 mm body) and the 28 leads (outside the body);
  - its 3.4 x 9.5 mm exposed pad is replaced by the LM2652's 2.85 x 5.4 mm
    (KiCad's footprint HTSSOP-28-1EP_..._EP2.85x5.4mm), continued up into
    the body as the leadframe paddle (z 0 ... 0.25 mm);
  - on the paddle: die attach 25 um and a silicon die 2.0 x 3.6 x 0.25 mm
    (the die size is assumed; AN-1520 does not give it), cut out of the mould.
Materials from AN-1520 section 5: die 111, die attach 1.1, mould 0.92,
leadframe 370 W/m K.
"""
import json
import sys
from pathlib import Path

import gmsh

HERE = Path(__file__).resolve().parent
SRC = HERE / "HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP3.4x9.5mm.step"
OUT = HERE / "LM2652_HTSSOP28_die.step"
BODY_X, BODY_Y, BODY_Z0 = 4.4, 9.7, 0.1           # KiCad model: body 4.4 x 9.7, 0.1 mm off the board
PAD = (2.85, 5.4)                                  # LM2652 exposed pad (KiCad footprint EP2.85x5.4mm)
PADDLE_T = 0.25
ATTACH_T = 0.025
DIE = (2.0, 3.6, 0.25)
K = {"mould": 0.92, "leadframe": 370.0, "die attach": 1.1, "die": 111.0}


def main():
    gmsh.initialize(sys.argv[:1])
    gmsh.option.setNumber("General.Terminal", 0)
    occ = gmsh.model.occ
    src = occ.importShapes(str(SRC))
    occ.synchronize()
    vols = [e for e in src if e[0] == 3]
    if len(vols) != 1:
        raise SystemExit(f"expected one solid in KiCad's model, found {len(vols)}")
    x0, y0, z0, x1, y1, z1 = occ.getBoundingBox(*vols[0])
    big = 20.0
    # mould: KiCad's solid inside the body footprint, above the stand-off
    body_box = occ.addBox(-BODY_X / 2, -BODY_Y / 2, BODY_Z0, BODY_X, BODY_Y, z1 - BODY_Z0 + 1)
    mould, _ = occ.intersect([vols[0]], [(3, body_box)], removeObject=False, removeTool=True)
    # leads: KiCad's solid outside the body footprint (both sides)
    left = occ.addBox(-big, -big, -1, big - BODY_X / 2, 2 * big, big)
    right = occ.addBox(BODY_X / 2, -big, -1, big, 2 * big, big)
    leads, _ = occ.intersect([vols[0]], [(3, left), (3, right)], removeObject=True, removeTool=True)
    leads = [e for e in leads if e[0] == 3]
    # the LM2652 leadframe paddle (exposed pad), die attach and die
    paddle = occ.addBox(-PAD[0] / 2, -PAD[1] / 2, 0.0, PAD[0], PAD[1], PADDLE_T)
    attach = occ.addBox(-DIE[0] / 2, -DIE[1] / 2, PADDLE_T, DIE[0], DIE[1], ATTACH_T)
    die = occ.addBox(-DIE[0] / 2, -DIE[1] / 2, PADDLE_T + ATTACH_T, DIE[0], DIE[1], DIE[2])
    inner = [(3, paddle), (3, attach), (3, die)]
    mould, _ = occ.cut([e for e in mould if e[0] == 3], inner, removeObject=True, removeTool=False)
    occ.synchronize()
    parts = [(t, "mould", "mould") for _, t in mould] + [(paddle, "exposed pad / paddle", "leadframe"),
                                                         (attach, "die attach", "die attach"), (die, "die", "die")]
    parts += [(t, f"lead {i + 1}", "leadframe") for i, (_, t) in enumerate(leads)]
    keep = {t for t, _, _ in parts}
    extra = [e for e in gmsh.model.getEntities(3) if e[1] not in keep]
    if extra:
        occ.remove(extra, recursive=True)
        occ.synchronize()
    gmsh.write(str(OUT))
    rows = [dict(name=n, material=m, k=K[m], role="source" if m == "die" else "conductor",
                 volume_mm3=round(occ.getMass(3, t), 4)) for t, n, m in parts]
    gmsh.finalize()
    meta = dict(source=f"KiCad {SRC.name} (kicad-packages3D) with the LM2652 pad and a die added",
                kicad_bbox=[round(v, 3) for v in (x0, y0, z0, x1, y1, z1)],
                assumed=dict(pad_mm=PAD, paddle_t=PADDLE_T, attach_t=ATTACH_T, die_mm=DIE), k=K, solids=rows)
    (HERE / "package.json").write_text(json.dumps(meta, indent=1))
    from collections import Counter
    c = Counter(r["material"] for r in rows)
    print(f"{OUT.name}: {len(rows)} solids {dict(c)}")
    for r in rows[:5]:
        print(f"  {r['name']:22s} {r['material']:10s} k {r['k']:6.2f}  {r['volume_mm3']} mm3")


if __name__ == "__main__":
    main()
