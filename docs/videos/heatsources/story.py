"""Heat sources, the die and 3D part models: the story of the second video (record_heatsources.js).
make_quickstart.py and make_voice.py read it with --story docs/videos/heatsources/story.py."""

TITLE = ("Heat sources, the die and 3D part models", "The heat source card, real STEP models, and a die inside a package")
END = ["3D thermal simulation for KiCad boards",
       "Free and open source",
       "github.com/samerps/KiTherm"]

# Q2 and L4 as boxes in the quick start (same board, powers and cold plate): their T max, °C
Q2_BOX, L4_BOX = 44.0, 37.4

# (anchor, heading, line under it). The anchor is an event: (type, label-or-name); the caption shows from that
# event until the next caption's anchor.
CAPTIONS = [
    (("beat", "board"), "This video: parts from their 3D STEP models", "Instead of boxes: a MOSFET with its die, and an inductor"),
    (("beat", "card"), "2 · The heat source card", "Every heat source starts as a box"),
    (("click", "Body"), "2 · The body", "Its size: the package outline, the courtyard, or your own"),
    (("click", "Type"), "2 · The type", "Bare die, SMD package, exposed pad, chip resistor or custom"),
    (("view", "point Contact"), "2 · Contact", "Heat goes in through the whole body, or the pads only"),
    (("view", "point Body size"), "2 · Body", "Size, element size, material and conductivity"),
    (("view", "point Solder"), "2 · Attach", "The solder under the part: material, thickness and k"),
    (("beat", "q2"), "3 · Part models: the MOSFET Q2", "Use the 3D model… builds it from its STEP file"),
    (("view", "point STEP file"), "3 · The STEP model", "From KiCad's 3D library, or embedded in the board"),
    (("view", "point Split by colour"), "3 · Split by colour", "One solid: each silver patch (a lead or the pad) is cut out of the body"),
    (("view", "point Role: Q2 body"), "3 · Suggested roles", "From each part's size, colour and position"),
    (("view", "point why"), "3 · Click a row to see why", "Every suggestion says where it came from, and you can change it"),
    (("click", "add a die inside the package"), "3 · Add a die inside the package", "KiCad's 3D models have no die"),
    (("view", "point Inside"), "3 · The die", "On the lead frame's paddle, on silver epoxy, at a size you can change"),
    (("move", "explode"), "3 · Inside the package", "The die makes Q2's 2 W; the rest of the body is mould compound"),
    (("beat", "l4"), "3 · Part models: the inductor L4", "Its STEP model, solid by solid"),
    (("view", "point L4 STEP file"), "3 · Separate solids", "L4's model already has five solids: one row each, no split needed"),
    (("view", "point Role: makes heat"), "3 · Each solid gets a role", "The moulded body makes the heat, the copper terminals carry it"),
    (("view", "point Pads"), "3 · Contact through the solder", "Every pad touches the model"),
    (("click", "On the board"), "3 · On the board", "Drawn to true scale, with its neighbours"),
    (("click", "Heat sources"), "2 · Back on the cards", "Q2 and L4 are 3D models now: their watts come from their solids"),
    (("beat", "mesh"), "Mesh", "Auto all sizes: finer elements inside the 3D parts"),
    (("wait", "mesh"), "Mesh", "{mesh}"),
    (("beat", "solve"), "Solve", "{solve}"),
    (("beat", "results"), "Results", "One row per solid: the die, the moulding, the lead frame"),
    (("view", "point die row"), "Results: Q2's die", "{q2}"),
    (("view", "point L4 rows"), "Results: L4", "{l4}"),
    (("click", "Cross-section"), "Results: a cross-section through Q2", "{slice}"),
    (("click", "3D"), "Results in 3D", "Every part, every solid"),
]

# (caption anchor or "title" / "end", the line spoken)
LINES = [
    ("title", "Heat sources, the die, and 3D parts."),
    (("beat", "board"), "By default, each heat source is a simple box. In this video, we model parts from their 3D STEP files "
                        "instead: a MOSFET with its die, and an inductor. We use the buck DC-DC example, as in the quick start video."),
    (("beat", "card"), "Every heat source starts as a box, set up on its card."),
    (("click", "Body"), "The box is the package outline, the courtyard, or your own size."),
    (("click", "Type"), "The type sets the defaults: bare die, SMD package, exposed pad, chip resistor, or custom."),
    (("view", "point Contact"), "Heat goes in through the whole body, or the pads only."),
    (("view", "point Body size"), "Then the body, and the solder under it."),
    (("beat", "q2"), "For the parts that matter, use the real 3D model. First, the MOSFET Q2."),
    (("view", "point STEP file"), "The tool reads the footprint's STEP model, from KiCad's 3D library or embedded in the board."),
    (("view", "point Split by colour"), "KiCad's models are usually one solid: a dark body with silver leads. So the tool splits it by "
                                        "colour. Each silver patch, a lead or the thermal pad, is cut out as its own part."),
    (("view", "point Role: Q2 body"), "Each part then gets a suggested role, from its size, colour and position. "
                                      "The largest, the body, makes the heat. The metal parts carry it."),
    (("view", "point why"), "Click a row to see why. You can change any of them."),
    (("click", "add a die inside the package"), "KiCad's 3D models have no die, so add one inside the package."),
    (("view", "point Inside"), "It sits on the lead frame's paddle, on silver epoxy, at a default size you can change."),
    (("move", "explode"), "The die now makes Q2's heat. The rest of the body becomes mould compound."),
    (("beat", "l4"), "Next, the inductor L4."),
    (("view", "point L4 STEP file"), "Its model is embedded in the board, and already has five separate solids, so each gets its own row."),
    (("view", "point Role: makes heat"), "Each solid gets a role. The moulded body makes the heat, and the copper terminals carry it."),
    (("view", "point Pads"), "Every pad touches the model through the solder."),
    (("click", "On the board"), "On the board, it's drawn to scale with its neighbours."),
    (("click", "Heat sources"), "Back on the cards, Q2 and L4 are now 3D models."),
    (("beat", "mesh"), "Build the mesh. The 3D parts get finer elements."),
    (("wait", "mesh"), "With part models, meshing takes longer. It's sped up here."),
    (("beat", "solve"), "Then solve."),
    (("beat", "results"), "The results now have one row per solid."),
    (("view", "point die row"), "{q2_line}"),
    (("view", "point L4 rows"), "{l4_line}"),
    (("click", "Cross-section"), "A cross-section through Q2, the hottest part, with the tall inductor L4 beside it."),
    (("click", "3D"), "And every solid, in 3D."),
]

def _rows(ev):
    """The results table's rows: [(name, power or None, T max)]. Per-solid rows start with '↳'."""
    out = []
    for line in (ev.get("table") or "").splitlines()[1:]:
        c = [x.strip() for x in line.split("\t")]
        if len(c) < 3:
            continue
        try:
            t = float(c[2])
        except ValueError:
            continue
        try:
            p = float(c[1])
        except ValueError:
            p = None
        out.append((c[0], p, t))
    return out


def die_t(ev, ref):
    """The T max of a part's die (its '↳ die (added)' row), else None."""
    in_part = False
    for name, _, t in _rows(ev):
        if not name.startswith("↳"):
            in_part = name == ref
        elif in_part and "die" in name and "attach" not in name:
            return t
    return None

def part_t(ev, ref):
    """A part's own T max (its row, not a solid's)."""
    return next((t for name, _, t in _rows(ev) if name == ref), None)


def results_meta(ev):
    """Caption values from the take's own results table ({q2}, {l4}, {slice})."""
    die, l4 = die_t(ev, "Q2"), part_t(ev, "L4")
    meta = {"slice": "Q2 in the middle, the hottest  ·  L4 the tall one beside it"}
    if die:
        meta["q2"] = f"{die:.1f} °C at the die  ·  {Q2_BOX:.1f} °C as a box"
    if l4:
        meta["l4"] = f"{l4:.1f} °C with its real model  ·  {L4_BOX:.1f} °C as a box"
    return meta

_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
          "seventeen eighteen nineteen").split()
_TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}


def words(n: int) -> str:
    if n < 20:
        return _WORDS[n]
    if n < 100:
        t, u = divmod(n, 10)
        return _TENS[t * 10] + ("-" + _WORDS[u] if u else "")
    return str(n)


def _diff(t, box, what):
    d = round(t - box)
    if not d:
        return f"{what} comes out about the same as the box."
    return f"{what} runs about {words(abs(d))} degree{'s' if abs(d) != 1 else ''} {'hotter' if d > 0 else 'cooler'} than the box."


def say(ev):
    """Values for the spoken lines ({q2_line}, {l4_line})."""
    die, l4 = die_t(ev, "Q2"), part_t(ev, "L4")
    out = {"q2_line": "Q2 now shows its die, moulding and lead frame separately.",
           "l4_line": "L4's solids each get their own row too."}
    if die:
        d = round(die - Q2_BOX)
        out["q2_line"] = (f"Q2's die reaches about {words(round(die))} degrees, "
                          + ("close to the box: the die sits right on the thermal pad." if abs(d) <= 1 else
                             f"{words(abs(d))} degrees {'above' if d > 0 else 'below'} the box."))
    if l4:
        out["l4_line"] = _diff(l4, L4_BOX, "With its real model, L4")
    return out
