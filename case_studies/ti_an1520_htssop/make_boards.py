"""Boards and kitherm projects for the TI AN-1520 (SNVA183B) study.

    python case_studies/ti_an1520_htssop/tools/make_package.py   # the package model (once)
    python case_studies/ti_an1520_htssop/make_boards.py           # [board ...]

Table 2 boards (measured theta_JA, 2 W, still air), 2.65 x 3.4 in, LM2652 in
a 28-lead e-TSSOP: KiCad's footprint HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP2.85x5.4mm
and tools/LM2652_HTSSOP28_die.step (KiCad's HTSSOP-28 STEP with the LM2652
pad and a die inside) as the 3D part model.
  ideal      copper maximised on top and bottom; full inner planes
  real1      dog bone 0.0663 in^2 on top and bottom, 50 % cross-hatch
             elsewhere on top and bottom, full inner planes
  real2      dog bone twice real1
  real3      real2 with solder resist on top and bottom (emissivity 0.9)
  jedec_mod  no copper on top and bottom except the DAP landing; vias to layer 2
  old2l      2-layer, 1 / 1 oz, 2 in square ground on the back, DAP vias

Assumed where AN-1520 is silent (listed in each project's "reference"):
15 DAP vias (3 x 5, 0.2 mm), dog-bone vias 0.46 mm (6 on real1, 12 on
real2, real3 and ideal), the dog bone as end tabs on the DAP landing, a 4 mm
hatch pitch (same 50 % copper and in-plane conduction as the fine hatch),
25 um plating, 1.6 mm FR4 (k 0.35), 0.5 mm clearance around the signal pins.
"""
import json
import math
import re
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from kitherm import models3d  # noqa: E402

OX, OY = 100.0, 100.0
T_AMB = 25.0
OZ = 0.035
PKG = json.loads((HERE / "tools" / "package.json").read_text())
FP_FILE = HERE / "tools" / "HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP2.85x5.4mm.kicad_mod"
STEP = HERE / "tools" / "LM2652_HTSSOP28_die.step"     # embedded in each board as U1's model
MODEL_LIB = "${KICAD10_3DMODEL_DIR}/Package_SO.3dshapes/HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP2.85x5.4mm.step"
MEASURED = {"ideal": 25.5, "real1": 27.7, "real2": 26.3, "real3": 25.0, "jedec_mod": 30.3, "old2l": 43.4}
MEASURED_P = {"ideal": {0.5: 27.7, 1.0: 26.7, 1.5: 25.9, 2.0: 25.5}, "real1": {0.5: 28.0, 1.0: 27.8, 1.5: 27.8, 2.0: 27.7},
              "real2": {0.5: 27.3, 1.0: 27.1, 1.5: 26.7, 2.0: 26.3}, "real3": {0.5: 26.4, 1.0: 25.9, 1.5: 25.4, 2.0: 25.0},
              "jedec_mod": {0.5: 33.5, 1.0: 32.4, 1.5: 31.3, 2.0: 30.3}, "old2l": {0.5: 47.6, 1.0: 44.7, 2.0: 43.4}}
TI_FEA = {"ideal": 23.6, "real1": 24.1, "real2": 23.8, "real3": 20.7, "jedec_mod": 26.1}   # Table 4, 1.84 W


def u():
    return str(uuid.uuid4())


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def fractured(ext, holes):
    """One zone outline with holes (each joined to its nearest outer vertex)."""
    pts = list(ext)
    at = {i: [] for i in range(len(ext))}
    for h in holes:
        j, i = min(((j, i) for j in range(len(h)) for i in range(len(ext))),
                   key=lambda t: math.dist(h[t[0]], ext[t[1]]))
        at[i].append(list(h[j:]) + list(h[:j]) + [h[j]])
    out = []
    for i, p in enumerate(ext):
        out.append(p)
        for loop in at[i]:
            out += loop + [p]
    return out


def zone(layer, ext, holes=(), net="GND"):
    xy = " ".join(f"(xy {OX + x:.4f} {OY + y:.4f})" for x, y in fractured(ext, holes))
    return (f'\t(zone (net "{net}") (layer "{layer}") (uuid "{u()}") (hatch edge 0.5)\n'
            f'\t\t(connect_pads yes (clearance 0)) (min_thickness 0.05) (fill yes)\n'
            f'\t\t(polygon (pts {xy}))\n\t\t(filled_polygon (layer "{layer}") (pts {xy})))\n')


def hatch_holes(region, keep_out, pitch=4.0, frac=0.5):
    """Square holes of a 50 % copper grid inside region, none touching keep_out."""
    a = pitch * math.sqrt(1 - frac)
    x0, y0, x1, y1 = region
    holes = []
    nx, ny = int((x1 - x0) // pitch), int((y1 - y0) // pitch)
    sx, sy = x0 + ((x1 - x0) - nx * pitch) / 2, y0 + ((y1 - y0) - ny * pitch) / 2
    for i in range(nx):
        for j in range(ny):
            cx, cy = sx + (i + 0.5) * pitch, sy + (j + 0.5) * pitch
            h = (cx - a / 2, cy - a / 2, cx + a / 2, cy + a / 2)
            if any(not (h[2] < k[0] or h[0] > k[2] or h[3] < k[1] or h[1] > k[3]) for k in keep_out):
                continue
            holes.append(rect(*h))
    return holes


# ---------------------------------------------------------------- packages
def footprint(cx, cy):
    """KiCad's footprint file placed at (cx, cy): pad 29 (exposed pad) on GND,
    the pins on SIG (not connected to the planes)."""
    t = FP_FILE.read_text().strip()
    t = t.replace('(layer "F.Cu")', f'(layer "F.Cu") (uuid "{u()}") (at {OX + cx:.4f} {OY + cy:.4f})', 1)
    t = t.replace('"REF**"', '"U1"', 1)
    assert MODEL_LIB in t, "footprint model path changed"
    t = t.replace(MODEL_LIB, "kicad-embed://" + STEP.name, 1)      # the die model travels with the board
    t = re.sub(r'\(pad "(\d+)" smd (\w+)', lambda m: f'(pad "{m.group(1)}" smd {m.group(2)} (net "'
               + ("GND" if m.group(1) == "29" else "SIG") + '")', t)
    return "\t" + t + "\n"


# ---------------------------------------------------------------- boards
def stackup(two_layer):
    if two_layer:
        cu = [("F.Cu", OZ), ("B.Cu", OZ)]
        diel = [1.6 - 2 * OZ]
    else:
        cu = [("F.Cu", 2 * OZ), ("In1.Cu", OZ), ("In2.Cu", OZ), ("B.Cu", 2 * OZ)]
        diel = [0.2, 1.6 - 6 * OZ - 0.4, 0.2]
    return cu, diel


def board_text(title, W, H, cu, diel, fp, zones, vias):
    ids = {"F.Cu": 0, "In1.Cu": 4, "In2.Cu": 6, "B.Cu": 2}
    layers = "\n".join(f'\t\t({ids[n]} "{n}" signal)' for n, _ in cu)
    st = ['\t\t\t(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))']
    for i, (n, t) in enumerate(cu):
        st.append(f'\t\t\t(layer "{n}" (type "copper") (thickness {t:.4f}))')
        if i < len(diel):
            st.append(f'\t\t\t(layer "dielectric {i + 1}" (type "core") (thickness {diel[i]:.4f}) (material "FR4") '
                      f'(epsilon_r 4.5) (loss_tangent 0.02))')
    st.append('\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))')
    vtxt = "".join(f'\t(via (at {OX + x:.4f} {OY + y:.4f}) (size {d + 0.25:.4f}) (drill {d:.4f}) '
                   f'(layers "F.Cu" "B.Cu") (net "GND") (uuid "{u()}"))\n' for x, y, d in vias)
    thick = sum(t for _, t in cu) + sum(diel)
    return f"""(kicad_pcb
	(version 20260206)
	(generator "kicad_thermal_an1520_example")
	(generator_version "10.0")
	(general (thickness {thick:.4f}) (legacy_teardrops no))
	(paper "A4")
	(title_block (title "{title}") (comment 1 "TI AN-1520 (SNVA183B) study, kitherm"))
	(layers
{layers}
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(25 "Edge.Cuts" user)
		(35 "F.Fab" user)
		(5 "F.SilkS" user "F.Silkscreen")
	)
	(setup
		(stackup
{chr(10).join(st)}
			(copper_finish "HAL SnPb")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
{fp}	(gr_rect (start {OX:.4f} {OY:.4f}) (end {OX + W:.4f} {OY + H:.4f})
		(stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "{u()}"))
{"".join(zones)}{vtxt}	(embedded_fonts no)
{models3d.embedded_files_block({STEP.name: STEP.read_bytes()})})
"""


def an1520_board(name):
    """name: a board of Table 2; '<real board>_float' makes its cross-hatch a separate, floating
    copper region (TI's 'dummy region', Fig. 7(d)) instead of part of the ground copper."""
    floating = name.endswith("_float")
    name = name.removesuffix("_float")
    W, H = 2.65 * 25.4, 3.4 * 25.4                     # 67.31 x 86.36 mm
    cx, cy = W / 2, H / 2
    two = name == "old2l"
    cu, diel = stackup(two)
    fp = footprint(cx, cy)
    dap = [(cx + x, cy + y, 0.2) for x in (-0.9, 0.0, 0.9) for y in (-2.0, -1.0, 0.0, 1.0, 2.0)]
    pin_box = (cx - 4.1, cy - 4.95, cx + 4.1, cy + 4.95)      # signal pins plus 0.5 mm clearance
    # dog bone: the DAP landing with a tab beyond each end of the package
    area = {"real1": 0.0663, "real2": 0.1326, "real3": 0.1326, "ideal": 0.1326}.get(name, 0.0) * 645.16
    tab_w = 4.4
    tab_l = max(0.0, (area - 2.85 * 5.4) / 2 / tab_w)
    bone = None
    if tab_l:
        y0, y1 = cy - 4.95 - tab_l, cy + 4.95 + tab_l
        bone = [(cx - 1.425, cy - 4.95), (cx - 1.425, cy - 2.7), (cx + 1.425, cy - 2.7), (cx + 1.425, cy - 4.95),
                (cx + tab_w / 2, cy - 4.95), (cx + tab_w / 2, y0), (cx - tab_w / 2, y0), (cx - tab_w / 2, cy - 4.95)]
    nbv = {"real1": 6, "real2": 12, "real3": 12, "ideal": 12}.get(name, 0)
    bvias = []
    if nbv:
        per = nbv // 2
        cols = 3
        rows_ = per // cols
        for sgn in (-1, 1):
            for r in range(rows_):
                yy = cy + sgn * (4.95 + tab_l * (r + 0.5) / rows_)
                for c in range(cols):
                    bvias.append((cx + (c - 1) * 1.3, yy, 0.46))
    zones = []
    outer = rect(0, 0, W, H)
    if name in ("real1", "real2", "real3", "ideal"):
        # top and bottom: everything outside the pin keep-out is ground (hatched on the Real boards),
        # joined to the DAP landing through the dog bone tabs at both ends
        # the copper-free band is around the signal pins only; the tabs run on into the
        # ground copper (solid under the tabs: no hatch holes there)
        y0, y1 = cy - 4.95 - tab_l, cy + 4.95 + tab_l
        keep = pin_box
        holes = [rect(*keep)]
        tabs = (cx - tab_w / 2 - 0.5, y0 - 0.5, cx + tab_w / 2 + 0.5, y1 + 0.5)
        hh = [] if name == "ideal" else hatch_holes((0.3, 0.3, W - 0.3, H - 0.3),
                                                    [(keep[0] - 0.5, keep[1] - 0.5, keep[2] + 0.5, keep[3] + 0.5), tabs])
        for lay in ("F.Cu", "B.Cu"):
            if floating:
                # ground copper: the dog bone region (around the pins and the tabs), solid;
                # the hatch around it is a separate zone, 0.3 mm away, not connected
                reg = (keep[0] - 1.0, y0 - 0.5, keep[2] + 1.0, y1 + 0.5)
                zones.append(zone(lay, rect(*reg), holes))
                gap = (reg[0] - 0.3, reg[1] - 0.3, reg[2] + 0.3, reg[3] + 0.3)
                hf = hatch_holes((0.3, 0.3, W - 0.3, H - 0.3), [(gap[0] - 0.5, gap[1] - 0.5, gap[2] + 0.5, gap[3] + 0.5)])
                zones.append(zone(lay, outer, [rect(*gap)] + hf, net="HATCH"))
            else:
                zones.append(zone(lay, outer, holes + hh))
            # the dog bone inside the keep-out: DAP landing plus end tabs (a plus-shaped zone)
            zones.append(zone(lay, [(cx - tab_w / 2, y0), (cx + tab_w / 2, y0), (cx + tab_w / 2, cy - 2.7),
                                    (cx + 1.425, cy - 2.7), (cx + 1.425, cy + 2.7), (cx + tab_w / 2, cy + 2.7),
                                    (cx + tab_w / 2, y1), (cx - tab_w / 2, y1), (cx - tab_w / 2, cy + 2.7),
                                    (cx - 1.425, cy + 2.7), (cx - 1.425, cy - 2.7), (cx - tab_w / 2, cy - 2.7)]))
    elif name == "jedec_mod":
        zones.append(zone("B.Cu", rect(cx - 1.425, cy - 2.7, cx + 1.425, cy + 2.7)))   # via landing only
    elif name == "old2l":
        s = 50.8
        zones.append(zone("B.Cu", rect(cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2)))
    if not two:
        zones.append(zone("In1.Cu", outer))                                       # GND plane, vias tied in
        zones.append(zone("In2.Cu", outer, [rect(x - 0.35, y - 0.35, x + 0.35, y + 0.35)
                                            for x, y, _ in dap + bvias], net="VCC"))   # VCC plane with antipads
    vias = dap + bvias
    title = f"AN-1520 {name}{' (floating hatch)' if floating else ''}: LM2652 28L e-TSSOP, {'2' if two else '4'}-layer"
    return board_text(title, W, H, cu, diel, fp, zones, vias), dict(W=W, H=H, vias=len(vias), dap_vias=len(dap),
                                                                   dogbone_vias=len(bvias), tab_l=round(tab_l, 2))


# ---------------------------------------------------------------- projects
def natural_h(w, h, dT):
    """As case_studies/lm1117_to252: laminar natural convection, horizontal plate."""
    L = (w * h) / (2 * (w + h)) * 1e-3
    Tf = T_AMB + dT / 2 + 273.15
    k, nu, alpha = 0.0274, 1.8e-5, 2.55e-5
    ra = 9.81 * (1 / Tf) * dT * L ** 3 / (nu * alpha)
    return 0.54 * k / L * ra ** 0.25, 0.27 * k / L * ra ** 0.25


def project(bf, power, eps_board, W, H, ref):
    from kitherm import parts3d
    from kitherm import project as P
    proj = P.default_project(bf)
    proj["_path"] = str(bf.with_suffix(".thermal.json"))
    proj["case"] = "base"
    proj["output_dir"] = f"thermal_sim/{bf.stem}"
    proj["materials"].update({"dielectric_k": {f"dielectric {i + 1}": 0.35 for i in range(4)},
                              "via_plating": 0.025, "via_fill_k": 0.0, "copper_k": 377.0})
    proj["geometry"]["copper_source"] = "builtin"
    B = P.load_board(proj)
    src = P.new_source(B.footprint("U1"), "exposed_pad", power)
    info = parts3d.part_info(proj, "U1", log=lambda m: None)    # the model embedded in the board
    if not info.get("ok"):
        raise SystemExit(f"{bf.name}: package model not readable: {info.get('note')}")
    rows_ref = PKG["solids"]
    solids = []
    for r in info["rows"]:
        m = min(rows_ref, key=lambda q: abs(q["volume_mm3"] - r["volume"]))
        solids.append(dict(id=r["id"], name=m["name"], rgb=r["rgb"], volume_mm3=round(r["volume"], 4),
                           role=m["role"], material=f"AN-1520 {m['material']}", k=m["k"],
                           power=power if m["role"] == "source" else 0))
    if sum(1 for s in solids if s["role"] == "source") != 1:
        raise SystemExit(f"{bf.name}: die not identified in the package model")
    b = info["box"]
    src["body"].update({k: round(b[k], 4) for k in ("w", "h", "cx", "cy", "t")})
    src["contact"], src["attach"] = "pads", {"t": 0.05, "k": 57.3}
    src["body_model"] = dict(enabled=True, file="", split=info.get("split", {}), key=info["key"],
                             path=info["path"], solids=solids)
    proj["sources"] = [src]
    h_up, h_dn = natural_h(W, H, 40.0)
    proj["boundaries"] = [
        dict(name="Package", type="convection", h=round(h_up, 2), T=T_AMB, emissivity=0.7,
             surfaces=["sources_top", "sources_sides"]),
        dict(name="Up-facing board", type="convection", h=round(h_up, 2), T=T_AMB, emissivity=eps_board,
             surfaces=["top_cu", "top_bare"]),
        dict(name="Down-facing board", type="convection", h=round(h_dn, 2), T=T_AMB, emissivity=eps_board,
             surfaces=["bottom_cu", "bottom_bare"]),
        dict(name="Edges", type="convection", h=round(h_up, 2), T=T_AMB, emissivity=eps_board, surfaces=["edges"]),
    ]
    proj["ambient_C"] = T_AMB
    proj["mesh"] = {"fine": 0.12, "copper": 1.0, "max": 3.0}
    proj["reference"] = dict(power_W=power, emissivity_board=eps_board, emissivity_package=0.7,
                             h_up=round(h_up, 2), h_dn=round(h_dn, 2), **ref,
                             note="theta_JA = (T_die,max - 25 C) / P")
    return proj


def main():
    from kitherm import project as P
    only = set(sys.argv[1:])
    for name in ("ideal", "real1", "real2", "real3", "jedec_mod", "old2l", "real1_float", "real2_float", "real3_float"):
        if (only and name not in only) or (not only and name.endswith("_float")):
            continue
        base = name.removesuffix("_float")
        txt, meta = an1520_board(name)
        bf = HERE / f"an1520_{name}.kicad_pcb"
        bf.write_text(txt)
        proj = project(bf, 2.0, 0.9 if base == "real3" else 0.5, meta["W"], meta["H"],
                       dict(board=name, theta_ja_measured=MEASURED[base], measured_by_power=MEASURED_P[base],
                            ti_fea_1p84W=TI_FEA.get(base), floating_hatch=name.endswith("_float"), **meta))
        P.save(proj, bf.with_suffix(".thermal.json"))
        print(f"{name:9s}: {meta}")


if __name__ == "__main__":
    main()
