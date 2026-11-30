"""Generate the HDI test board for the tool's 2D via cells: ThinPAK 8x8 V7
(4 layers, 153 through vias of 0.3 mm on a 0.75 mm grid under the drain pad)
with a 75 um top prepreg and a laser microvia (0.10 mm, F.Cu -> In1.Cu) in the
middle of each square of the via grid.

    python case_studies/via_validation/fixtures/make_hdi.py

Writes hdi_microvia.kicad_pcb and hdi_microvia.thermal.json next to this file.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "infineon_thinpak8x8"


def main():
    pcb = (SRC / "thinpak8x8_V7.kicad_pcb").read_text()
    pcb = pcb.replace('(layer "dielectric 1" (type "prepreg") (thickness 0.5)',
                      '(layer "dielectric 1" (type "prepreg") (thickness 0.075)')
    pcb = pcb.replace('(layer "dielectric 2" (type "core") (thickness 0.46)',
                      '(layer "dielectric 2" (type "core") (thickness 0.885)')
    pts = sorted({(float(x), float(y)) for x, y in re.findall(r'\(via \(at ([\d.]+) ([\d.]+)\)', pcb)})
    xs, ys = sorted({p[0] for p in pts}), sorted({p[1] for p in pts})
    have = set(pts)
    micro = []
    for x0, x1 in zip(xs[:-1], xs[1:]):
        for y0, y1 in zip(ys[:-1], ys[1:]):
            if {(x0, y0), (x1, y0), (x0, y1), (x1, y1)} <= have:
                micro.append(((x0 + x1) / 2, (y0 + y1) / 2))
    vias = "".join(f'\t(via micro (at {x:.4f} {y:.4f}) (size 0.25) (drill 0.1) (layers "F.Cu" "In1.Cu")\n'
                   f'\t\t(net "DRAIN") (uuid "{uuid.uuid4()}"))\n' for x, y in micro)
    i = pcb.rindex(")")
    pcb = pcb[:i] + vias + pcb[i:]
    (HERE / "hdi_microvia.kicad_pcb").write_text(pcb)
    proj = json.loads((SRC / "thinpak8x8_V7.thermal.json").read_text())
    proj["board"] = "hdi_microvia.kicad_pcb"
    proj.pop("output_dir", None)
    proj["materials"]["dielectric_k"] = {"dielectric 1": 0.3, "dielectric 2": 0.3, "dielectric 3": 0.3}
    proj.pop("reference", None)
    (HERE / "hdi_microvia.thermal.json").write_text(json.dumps(proj, indent=1))
    print(f"{len(pts)} through vias, {len(micro)} microvias -> {HERE / 'hdi_microvia.kicad_pcb'}")


if __name__ == "__main__":
    main()
