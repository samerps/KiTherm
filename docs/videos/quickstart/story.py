"""The quick start's story: its captions, spoken lines, card text and the numbers read from its results.
make_quickstart.py and make_voice.py read it with --story (this file is their default)."""

TITLE = ("Quick Start", "Your first thermal simulation, with the basic minimum settings")
END = ["More advanced features in the next videos",
       "Part models  ·  natural convection  ·  airflow  ·  analysis",
       "github.com/samerps/KiTherm"]

# (anchor, heading, line under it). The anchor is an event: (type, label-or-name); the caption shows from that
# event until the next caption's anchor.
CAPTIONS = [
    (("beat", "board"), "1 · Open your KiCad board", "Browse…  ›  KiTherm examples  ›  buck_dcdc"),
    (("click", "Read sizes from 3D models"), "1 · Open your KiCad board", "Read the part sizes from their 3D models"),
    (("beat", "sources"), "2 · Add the heat sources", "Type the references, or click the parts in 3D"),
    (("view", "point Type"), "2 · Add the heat sources", "Package, body and solder: the defaults are fine"),
    (("type", "Q2 power"), "2 · Set the watts", "Q2 at 2 W, the others 0.5 W  ·  3.5 W in total"),
    (("beat", "defaults"), "3 · Part models", "Optional: real 3D bodies. Not needed for a first run"),
    (("click", "Materials & geometry"), "4 · Materials and geometry", "Stack-up thicknesses: all as in the board file"),
    (("view", "point Board materials"), "4 · Materials and geometry", "Board materials and copper features: the defaults"),
    (("click", "Model: all nets"), "4 · Materials and geometry", "Copper nets: model all nets"),
    (("view", "point Whole board"), "4 · Materials and geometry", "Region to simulate: the whole board"),
    (("click", "Vias"), "5 · Vias", "Via model on auto. The advanced options are below"),
    (("beat", "boundary"), "6 · Fix the temperature under the board", "A cold plate or heatsink at 25 °C under the whole board"),
    (("view", "cold_plate"), "How hot do the parts get above the bottom surface?", "Usually the very first thermal simulation you run"),
    (("view", "point Read the solder mask from the board"), "6 · Solder mask read from the board", "Masked and exposed areas each get their own settings"),
    (("beat", "mesh"), "7 · Build the mesh", "Auto all sizes, then Build mesh"),
    (("wait", "mesh"), "7 · Build the mesh", "{mesh}"),
    (("click", "3D (painted)"), "7 · The mesh in 3D", "{tets} tetrahedra"),
    (("beat", "solve"), "8 · Run the solver", "The built-in SPARTA solver"),
    (("wait", "solve"), "8 · Run the solver", "{solve}"),
    (("beat", "results"), "9 · Results", "{q2}"),
    (("click", "Bottom"), "9 · Results: the bottom", "The bottom stays at the plate temperature, 25 °C"),
    (("click", "Cross-section"), "9 · Results: a cross-section", "Through Q2, the hottest part"),
    (("click", "3D"), "9 · Results in 3D", "Every part, every layer"),
    (("click", "h map"), "9 · Results: the h map, from below", "How well each bottom face passes heat to the plate, through the mask"),
]



# (caption anchor or "title" / "end", the line spoken). The anchors are CAPTIONS' anchors in make_quickstart.py.
LINES = [
    ("title", "KiTherm quick start. Your first thermal simulation, with the basic minimum settings."),
    (("beat", "board"), "Open your KiCad board. Here, the buck converter from the KiTherm examples."),
    (("click", "Read sizes from 3D models"), "Read the part sizes from their 3D models."),
    (("beat", "sources"), "Next, add the heat sources. Type the references, or click the parts in the 3D view."),
    (("view", "point Type"), "Each card has the package, body and solder settings. The defaults are fine."),
    (("type", "Q2 power"), "Set Q2 to two watts. The others stay at half a watt."),
    (("beat", "defaults"), "Part models are optional. You don't need them for a first run."),
    (("click", "Materials & geometry"), "In materials and geometry, take the stack-up thicknesses as in the board file."),
    (("view", "point Board materials"), "Board materials and copper features keep their defaults."),
    (("click", "Model: all nets"), "Model all the copper nets, and simulate the whole board."),
    (("click", "Vias"), "Vias stay on auto. The advanced options are here when you need them."),
    (("beat", "boundary"), "Now fix the temperature under the board, as if it sat on a cold plate or a heatsink. "
                           "This shows how hot each part gets above the bottom surface: "
                           "usually the very first thermal simulation you run."),
    (("view", "point Read the solder mask from the board"), "The solder mask is read from the board."),
    (("beat", "mesh"), "Build the mesh, with auto sizes."),
    (("wait", "mesh"), "Meshing takes a few minutes. It's sped up here."),
    (("beat", "solve"), "Then run the built-in SPARTA solver. It takes seconds."),
    (("beat", "results"), "{q2_line}"),
    (("click", "Bottom"), "The bottom stays at the plate temperature, twenty-five degrees."),
    (("click", "Cross-section"), "A cross-section through Q2."),
    (("click", "3D"), "And every part and layer, in 3D."),
    (("click", "h map"), "The h map shows how well each bottom face passes heat to the plate, through the solder mask."),
    ("end", "More advanced features are shown in the next videos."),
]


def results_meta(ev):
    """Caption values from the take's own results table ({q2})."""
    meta = {}
    rows = [l.split("\t") for l in (ev.get("table") or "").splitlines()[1:] if l.strip()]
    if rows:
        top = max(rows, key=lambda r: float(r[2]))
        meta["q2"] = f"{top[0]} rises {float(top[3]):.0f} K above the 25 °C bottom  ·  {float(top[2]):.1f} °C"
    return meta


def say(ev):
    """Values for the spoken lines ({q2_line})."""
    return {"q2_line": q2_line(ev)}


def q2_line(ev):
    rows = [l.split("\t") for l in (ev.get("table") or "").splitlines()[1:] if l.strip()]
    if not rows:
        return "Here are the results."
    top = max(rows, key=lambda r: float(r[2]))
    words = {k: v for k, v in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                        "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
    rise = round(float(top[3]))
    say = words.get(rise, str(rise))
    return f"{top[0]} is the hottest part, about {say} degrees above the plate."

