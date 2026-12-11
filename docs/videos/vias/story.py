"""Vias and thermal vias: the story of the third video (record_vias.js).
make_quickstart.py and make_voice.py read it with --story docs/videos/vias/story.py.
Three cases on the buck DC-DC example: plated (the vias as on the board: 25 µm of copper, an empty hole), no_vias and
filled (filled solid with copper, 398 W/mK)."""
import re


TITLE = ("Vias and thermal vias", "How vias are modelled, and how much they carry")
END = ["3D thermal simulation for KiCad boards",
       "Free and open source",
       "github.com/samerps/KiTherm"]

# (anchor, heading, line under it). The anchor is an event: (type, label-or-name); the caption shows from that
# event until the next caption's anchor. Anchors are found in order, so a label can come back (three meshes).
CAPTIONS = [
    (("beat", "board"), "This video: vias", "How they are modelled, and how much they matter"),
    (("beat", "vias"), "5 · Vias", "Every via and plated hole: a solid 8-sided prism through the layers it connects"),
    (("view", "point Board vias"), "5 · Holes modelled", "{holes}"),
    (("view", "point Vias in U1"), "5 · Thermal vias in a footprint", "U1's exposed pad: 4 vias in the footprint"),
    (("view", "point Pins"), "5 · Plated holes", "The connector pins and the large mounting holes too"),
    (("beat", "via_views"), "5 · Each via type, cut open", "Copper barrel, empty hole, pads on the layers it connects"),
    (("click", "On the board"), "5 · On the board", "Coloured by kind: the via fields under Q1 and Q2"),
    (("beat", "models"), "5 · Via model", "Two ways to find the prism's k, and Auto to choose between them"),
    (("view", "point k_eff"), "5 · Area formula: the fastest", "Barrel and fill in parallel along the hole: {k_area} W/mK"),
    (("click", "2D cell"), "5 · 2D cell: the most detailed", "Each via type solved as an r–z cell in Elmer"),
    (("view", "point k_cal"), "5 · The prism calibrated to the cell", "{k_cal}"),
    (("click", "Auto"), "5 · Auto: recommended", "Area formula for through vias; a 2D cell for blind, buried, micro vias or a set option"),
    (("view", "point Plating"), "5 · Plating and fill", "25 µm of copper; fill 0 = an empty hole"),
    (("beat", "mesh_plated"), "Case 1: plated, not filled", "As on the board: 25 µm of copper, an empty hole"),
    (("wait", "mesh"), "Mesh", "{mesh}"),
    (("beat", "solve_plated"), "Solve", "Case name: plated"),
    (("beat", "no_vias"), "Case 2: no vias", "Model vias turned off"),
    (("view", "point none modelled"), "Case 2: no vias", "None of the holes modelled"),
    (("wait", "mesh"), "Mesh", "Sped up here"),
    (("beat", "solve_no_vias"), "Solve", "Case name: no_vias"),
    (("beat", "filled"), "Case 3: copper-filled vias", "Back on, filled solid with copper: 398 W/mK"),
    (("view", "point k_eff filled"), "Case 3: copper-filled vias", "{k_filled}"),
    (("wait", "mesh"), "Mesh", "Sped up here"),
    (("beat", "solve_filled"), "Solve", "Case name: filled"),
    (("beat", "results"), "Results: Compare cases", "plated against the other two, part by part"),
    (("beat", "compare_no_vias"), "plated vs no_vias", "{cmp_no_vias}"),
    (("view", "diffmap_no_vias"), "The difference on the map", "no_vias − plated: hotter everywhere, most around Q1 and Q2"),
    (("beat", "compare_filled"), "plated vs filled", "{cmp_filled}"),
    (("click", "Cross-section"), "Cross-section through Q2: plated", "{slice_plated}"),
    (("click", "z x 6"), "Cross-section through Q2: plated", "Drawn 6× thicker  ·  {slice_plated}"),
    (("click", "one colour scale"), "One colour scale for both sections", "{range}  ·  so plated and no vias compare by colour"),
    (("beat", "slice_no_vias"), "The same section: no vias", "{slice_no_vias}"),
]

# Slides shown full screen while the recording holds still, just before their anchor event, for their line
# (anchor ("slide", name) in LINES) plus a beat, or at least `hold` seconds. The image sits next to this file.
SLIDES = [
    {"name": "q2_vias", "anchor": ("beat", "board"), "image": "slide_q2_vias.png", "hold": 10},
    {"name": "via_model", "anchor": ("beat", "models"), "image": "slide_via_model.png", "hold": 10},
    {"name": "cases", "anchor": "end", "image": "slide_cases.png", "hold": 10},
]

# (caption anchor, ("slide", name), or "title" / "end"; the line spoken)
LINES = [
    ("title", "Vias and thermal vias."),
    (("slide", "q2_vias"), "This is Q2, a power MOSFET making two watts, on a copper pad with eight vias under it. Vias "
                           "carry heat down through the board, to the planes and the cold plate below. In this video: how "
                           "vias are modelled, and how much they matter."),
    (("beat", "board"), "We use the buck DC-DC example, as in the quick start video."),
    (("beat", "vias"), "In the Vias step, every via, and every plated hole in a footprint, becomes a solid, eight-sided prism "
                       "through the layers it connects."),
    (("view", "point Board vias"), "This board has two hundred and seventy-eight vias, all point three millimetres, top to bottom."),
    (("view", "point Vias in U1"), "Four more are thermal vias in the exposed pad of U1."),
    (("view", "point Pins"), "Then the plated pins of the connectors, and the large mounting holes."),
    (("beat", "via_views"), "Each type is drawn cut open: the copper barrel, the empty hole, and the pads on each layer."),
    (("click", "On the board"), "On the board, they are coloured by kind. Note the via fields under the MOSFETs, Q1 and Q2."),
    (("slide", "via_model"), "In short: the geometry is always the same, one solid prism per via, with the drill's area. "
                             "Only its conductivity changes, and there are two ways to find it. The area formula spreads "
                             "the barrel's copper over the drill. The 2D cell solves the real barrel, planes and pad, "
                             "and sets the prism to carry the same heat."),
    (("beat", "models"), "In the app, the via model chooses between them."),
    (("view", "point k_eff"), "The area formula is the fastest. The copper barrel and the fill conduct in parallel along the hole. "
                              "Here, that gives about a hundred and twenty-two watts per metre kelvin."),
    (("click", "2D cell"), "The 2D cell is the most detailed."),
    (("view", "point r-z cell"), "Each via type is solved on its own, as an axisymmetric cell in Elmer: the barrel, its core, "
                                 "the planes it crosses, and the pad on top."),
    (("view", "point k_cal"), "{k_cal_line}"),
    (("click", "Auto"), "Auto, the recommended choice, uses the area formula for ordinary through vias like these, and a 2D "
                        "cell for blind, buried and micro vias, or when an option is set on a via type."),
    (("view", "point Plating"), "Two settings matter: the plating thickness, and the fill. Zero means an empty hole."),
    (("beat", "mesh_plated"), "First case: the vias as on this board, plated, not filled. Build the mesh."),
    (("wait", "mesh"), "It's sped up here."),
    (("beat", "solve_plated"), "Then solve, under the case name plated."),
    (("beat", "no_vias"), "Second case: no vias at all. Untick Model vias."),
    (("view", "point none modelled"), "Now none of the holes are modelled."),
    (("beat", "mesh_no_vias"), "Mesh and solve again, as no vias."),
    (("beat", "filled"), "Third case: the vias back on, filled solid with copper."),
    (("view", "point k_eff filled"), "{k_filled_line}"),
    (("beat", "mesh_filled"), "Mesh and solve, as filled."),
    (("beat", "results"), "In Results, open the plated case, and compare it with the other two."),
    (("beat", "compare_no_vias"), "{no_vias_line}"),
    (("view", "diffmap_no_vias"), "On the map, the whole board runs hotter without vias, most of all around the MOSFETs."),
    (("beat", "compare_filled"), "{filled_line}"),
    (("click", "Cross-section"), "A cross-section through Q2, with the board drawn six times thicker. With plated vias, the heat "
                                  "runs down the vias to the planes and the cold plate."),
    (("click", "one colour scale"), "Both on one colour scale, to compare by eye."),
    (("beat", "slice_no_vias"), "{slice_no_vias_line}"),
    (("slide", "cases"), "{summary_line}"),
]


def _compare(ev, other):
    """The Compare cases table against `other`: {ref: (plated °C, other °C, Δ K)}."""
    out = {}
    for line in ((ev.get("tables") or {}).get("compare_" + other) or "").splitlines()[1:]:
        c = [x.strip() for x in line.split("\t")]
        try:
            out[c[0]] = (float(c[1]), float(c[2]), float(c[3].replace("+", "").replace("−", "-")))
        except (ValueError, IndexError):
            continue
    return out


_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
          "seventeen eighteen nineteen").split()
_TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}


def words(n: int) -> str:
    if n < 20:
        return _WORDS[n]
    if n < 100:
        t, u = divmod(n, 10)
        return _TENS[t * 10] + ("-" + _WORDS[u] if u else "")
    if n < 200:
        return "a hundred" + (" and " + words(n - 100) if n > 100 else "")
    return str(n)


def _deg(x: float) -> str:
    """A temperature difference, spoken: 'two degrees', 'half a degree', 'a tenth of a degree'."""
    x = abs(x)
    if x >= 1.5:
        return f"about {words(round(x))} degrees"
    if x >= 0.75:
        return "about one degree"
    if x >= 0.35:
        return "about half a degree"
    if x >= 0.15:
        return "about two tenths of a degree"
    return "less than a tenth of a degree"


def _cells(ev):
    """k_cal and k_area of the 0.3 mm vias, from the recorder's log of the holes table."""
    import re
    m = re.search(r"0\.30 mm through via[^0-9]*278 2D cell ([\d.]+) area ([\d.]+)", (ev.get("tables") or {}).get("holes_2d") or "")
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)


def kc_area_empty(ev):
    return _cells(ev)[1]


def results_meta(ev):
    """Caption values from the take ({holes}, {k_area}, {k_cal}, {k_filled}, {cmp_no_vias}, {cmp_filled})."""
    meta = {"holes": "278 board vias, 0.3 mm, F.Cu to B.Cu", "k_area": "122", "k_cal": "Within a few % of the area formula",
            "k_filled": "The area formula: about 398 W/mK, up from 122", "cmp_no_vias": "", "cmp_filled": ""}
    import re
    m = re.search(r"0\.30 mm through via[^0-9]*278 area formula ([\d.]+)", (ev.get("tables") or {}).get("holes_filled") or "")
    if m and kc_area_empty(ev):
        meta["k_filled"] = f"The area formula: {float(m.group(1)):.1f} W/mK, up from {kc_area_empty(ev):.1f}"
    rg = ((ev.get("tables") or {}).get("range") or [25, 61])
    meta["range"] = f"{rg[0]:g} to {rg[1]:g} °C"
    meta["slice_plated"] = "Heat runs down the vias to the planes and the cold plate"
    meta["slice_no_vias"] = "Heat crosses the dielectric on its own"
    hot = (ev.get("tables") or {}).get("hot") or {}
    if hot.get("plated") and hot.get("no_vias"):
        meta["slice_plated"] = f"Q2 {hot['plated']:.1f} °C  ·  heat runs down the vias to the planes and the cold plate"
        meta["slice_no_vias"] = f"Q2 {hot['no_vias']:.1f} °C  ·  the heat crosses the dielectric on its own"
    kc, ka = _cells(ev)
    if kc:
        meta["k_cal"] = f"k_cal {kc:.1f} W/mK  ·  area formula {ka:.1f} ({100 * (kc / ka - 1):+.1f} %)"
    for other in ("no_vias", "filled"):
        c = _compare(ev, other)
        if c:
            meta["cmp_" + other] = "  ·  ".join(f"{r} {d:+.2f} K".replace("-", "−") for r, (_, _, d) in c.items())
    return meta


def say(ev):
    """Values for the spoken lines."""
    kc, ka = _cells(ev)
    out = {"k_cal_line": "The prism is then calibrated to carry the same heat as the cell.",
           "k_filled_line": "Solid copper: the prism's conductivity rises to the copper's own, more than three "
                            "times the empty via's.",
           "no_vias_line": "Without vias, the MOSFETs run hotter.",
           "filled_line": "Filling the vias with copper cools the parts further.",
           "slice_no_vias_line": "And the same section with no vias: the heat has to cross the dielectric on its own, "
                                 "and Q2 runs much hotter."}
    hot = (ev.get("tables") or {}).get("hot") or {}
    if hot.get("no_vias"):
        out["slice_no_vias_line"] = ("And the same section with no vias: the heat has to cross the dielectric on its own, "
                                     f"and Q2 reaches about {words(round(hot['no_vias']))} degrees.")
    if kc:
        out["k_cal_line"] = (f"The prism is then calibrated to carry the same heat as the cell: about {words(round(kc))}, "
                             f"within {words(max(1, round(abs(100 * (kc / ka - 1)))))} percent of the formula.")
    m = re.search(r"0\.30 mm through via[^0-9]*278 area formula ([\d.]+)", (ev.get("tables") or {}).get("holes_filled") or "")
    if m and kc_area_empty(ev):
        kf, ke = float(m.group(1)), kc_area_empty(ev)
        out["k_filled_line"] = (f"Solid copper: the prism's conductivity rises to about "
                                f"{words(round(kf)) if kf < 200 else words(round(kf / 100)) + ' hundred'}, "
                                f"{words(round(kf / ke))} times the empty via's." if kf / ke >= 1.5 else
                                f"The prism's conductivity rises to about {words(round(kf))}.")
    nv, fl = _compare(ev, "no_vias"), _compare(ev, "filled")
    if nv:
        q2, q1 = nv.get("Q2"), nv.get("Q1")
        if q2:
            out["no_vias_line"] = (f"Without vias, Q2 runs {_deg(q2[2])} {'hotter' if q2[2] > 0 else 'cooler'}"
                                   + (f", and Q1 {_deg(q1[2])}." if q1 else "."))
    if fl and fl.get("Q2"):
        d = fl["Q2"][2]
        q1 = fl.get("Q1")
        out["filled_line"] = (f"Filling the vias with copper {'cools' if d < 0 else 'warms'} Q2 by {_deg(d)}"
                              + (f", and Q1 by {_deg(q1[2])}." if q1 else "."))
    out["summary_line"] = ("All three cases side by side. Without vias, the parts run much hotter. Filling them with "
                           "copper takes off a few more degrees.")
    if nv and fl and nv.get("Q2") and fl.get("Q2"):
        out["summary_line"] = (f"All three cases side by side. Without vias, Q2 runs {_deg(nv['Q2'][2])} hotter "
                               f"than with the plated vias. Filling them with copper takes off {_deg(fl['Q2'][2])} more.")
    return out
