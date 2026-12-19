"""Suggested roles and materials for a part's solids (lead frame, mould
compound, die...) from their names, colours and the part's family.
"""
from __future__ import annotations

from .. import kicad
from .die import DIE_ATTACH_DEFAULT
from .shapes import colour_name
from .touching import resolve_conflicts

# ---------------------------------------------------------------- suggestions
FRAME = "Copper alloy leadframe (C194)"
PIN_NOTE = ("most lead frames (pins, exposed pads) are copper alloy C194, 260 W/mK, not pure copper; older "
            "SOIC / TSOP / QFP parts may use Alloy 42 (13 W/mK): check the datasheet")
MOULD = "Mold compound (package)"
EFFECTIVE = "IC package body (effective)"
KEYWORDS = [  # (words, kind) - whole words of the solid name
    (("wire", "winding", "coil", "turn", "turns"), "winding"),
    (("die", "chip", "silicon", "sic", "gan"), "die"),
    (("core", "toroid", "ferrite", "bobbin"), "core"),
    (("ball", "balls", "bump", "bumps", "solder"), "ball"),
    (("bond", "bondwire"), "bondwire"),
    # (not "ep": KiCad package names are full of it, e.g. "QFN-16-1EP_..._EP1.7x1.7mm")
    (("frame", "leadframe", "lf", "dap", "paddle", "epad", "exposed", "slug", "heatsink", "flag"), "frame"),
    (("pin", "pins", "lead", "leads", "terminal", "terminals", "plate", "pad", "pads", "tab", "clip", "leg",
      "electrode", "electrodes", "termination"), "lead"),
    (("cap", "mould", "mold", "body", "epoxy", "case", "housing", "package", "resin", "encapsulant",
      "encapsulation", "compound"), "body"),
    (("label", "text", "marking", "logo", "dot", "marker", "pin1"), "marking"),
]
METAL = ("silver", "grey", "gold", "copper", "brown")

FAMILY_HINTS = [   # (family, words/patterns in footprint, model file and value) - first match wins
    ("inductor", ("ihlp", "ihlm", "inductor", "choke", "l_", "xal", "xfl", "cdrh", "we-pd", "we-hci")),
    ("electrolytic", ("cp_elec", "elec", "radial", "polymer", "tantal")),
    ("resistor", ("r_0", "r_1", "r_2", "resistor", "shunt", "wsl", "wsk")),
    ("ceramic", ("c_0", "c_1", "c_2", "mlcc", "capacitor")),
    ("discrete", ("to-252", "to-263", "to-220", "to-247", "dpak", "d2pak", "powerpak", "lfpak", "tdson", "so-8fl",
                  "pqfn", "sot-223", "sma", "smb", "smc", "sod", "powerdi", "dfn5x6", "dfn3x3")),
    ("ic", ("qfn", "dfn", "son", "soic", "sop", "ssop", "tssop", "msop", "qfp", "bga", "lga", "sot-23", "sc-70",
            "sot-363", "wson", "vqfn", "uqfn", "rgy", "rte", "rgt", "dqfn", "plcc")),
]
REF_FAMILY = {"U": "ic", "IC": "ic", "Q": "discrete", "D": "discrete", "R": "resistor", "C": "ceramic",
              "L": "inductor", "FB": "inductor", "T": "inductor"}


def part_family(fp: kicad.Footprint, model_path: str = "") -> str:
    """ic / discrete / resistor / ceramic / electrolytic / inductor / other,
    from the footprint, the model file name, the value and the reference."""
    import os
    import re
    # the footprint name (after the library), the model's file name and the value;
    # each pattern must start a word ("l_" must not match "3dmodel_dir")
    name = (fp.lib_id or "").split(":")[-1]
    text = " ".join([name, os.path.basename(model_path or ""), fp.value or ""]).lower()
    for fam, words in FAMILY_HINTS:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w), text) for w in words):
            return fam
    m = re.match(r"[A-Za-z]+", fp.ref or "")
    return REF_FAMILY.get(m.group(0).upper(), "other") if m else "other"


FAMILY_LABEL = {"ic": "IC package", "discrete": "power discrete", "resistor": "resistor", "ceramic": "ceramic capacitor",
                "electrolytic": "electrolytic capacitor", "inductor": "inductor", "other": "part"}


def suggest(rows: list[dict], pairs=(), float_ids=(), ctx: dict | None = None) -> dict:
    """{row id: dict(role, material, why)} — a starting point the user confirms.

    ctx (from part_info): family (part_family), hmin / hmax per row id
    (height above the board surface, mm, placed), reach (solder reach)."""
    import re
    ctx = ctx or {}
    fam = ctx.get("family", "other")
    hmin, hmax = ctx.get("hmin") or {}, ctx.get("hmax") or {}
    reach = ctx.get("reach", 0.12)
    lead_mat = FRAME if fam in ("ic", "discrete") else "Copper"
    vol = {r["id"]: r.get("volume", 0.0) for r in rows}
    total = sum(vol.values()) or 1.0
    body = max(rows, key=lambda r: vol[r["id"]]) if rows else None
    top = max(hmax.values()) if hmax else None
    bb = body.get("bbox") if body else None
    label = FAMILY_LABEL[fam]
    out = {}
    for r in rows:
        rid = r["id"]
        words = set(re.findall(r"[a-z0-9]+", r["name"].lower()))
        kind = next((k for kws, k in KEYWORDS if words & set(kws)), None)
        cname = colour_name(r["rgb"])
        touches = rid in hmin and hmin[rid] <= reach
        small = body is not None and vol[rid] < 0.25 * vol[body["id"]]
        inside = bool(bb and r.get("bbox") and all(bb[k] - 1e-3 <= r["bbox"][k] for k in range(3))
                      and all(r["bbox"][k + 3] <= bb[k + 3] + 1e-3 for k in range(3)))
        why = None
        if r.get("added") == "attach":
            pick, kind = ("conductor", r.get("attach_mat") or DIE_ATTACH_DEFAULT, "die attach (added)"), "attach"
        elif r.get("added") == "die":
            pick, kind = ("source", "Silicon", "the die (added): makes the heat"), "die"
        elif kind == "winding":
            pick = ("source", "Copper", "winding: makes the copper loss")
        elif kind == "die":
            pick = ("source", "Silicon", "the die: makes the heat")
        elif kind == "core":
            pick = ("conductor", "Ferrite (inductor body)", "magnetic core")
        elif kind == "ball":
            pick = ("conductor", "SAC305 solder", "solder balls / bumps")
        elif kind == "bondwire":
            pick = ("conductor", "Gold bond wire", "bond wires (gold; copper wire: choose Copper)")
        elif kind in ("frame", "lead"):
            pick = ("conductor", lead_mat, "lead frame / exposed pad" if kind == "frame" else "leads / terminals")
            why = PIN_NOTE if lead_mat == FRAME else None
        elif kind == "marking":
            pick = ("ignore", None, "marking")
        elif r.get("split_colour"):
            pick = ("conductor", lead_mat, f"{cname} parts split from the body (leads)")
            why = PIN_NOTE if lead_mat == FRAME else None
        elif body is not None and rid == body["id"] and fam != "other":
            pick = {"ic": ("source", EFFECTIVE, "package body (largest solid): makes the heat; no die or lead frame "
                                                "inside the model, so an effective k"),
                    "discrete": ("source", EFFECTIVE, "package body (largest solid): makes the heat, effective k"),
                    "resistor": ("source", "Alumina (Al2O3)", "resistor body (largest solid): alumina, makes the heat"),
                    "ceramic": ("source", "Ceramic capacitor body", "capacitor body (largest solid): makes the ESR loss"),
                    "electrolytic": ("source", "Aluminium", "capacitor can (largest solid): makes the ripple loss"),
                    "inductor": ("source", "Moulded inductor body (effective)", "moulded inductor body (largest solid) "
                                 "with the winding inside: makes the copper and core loss, effective k")}[fam]
            kind = "body"
        elif vol[rid] < 0.002 * total and not touches and top is not None and hmax.get(rid, 0) >= top - 0.05:
            pick = ("ignore", None, "tiny solid on the top face (marking / pin-1 dot)")
        elif small and (touches or cname in METAL):
            pick = ("conductor", lead_mat, ("touches the board" if touches else f"{cname} colour (metal)")
                    + ", small next to the body: leads / terminals")
            kind = "lead"
            why = PIN_NOTE if lead_mat == FRAME else None
        elif inside and cname in METAL:
            pick = ("conductor", lead_mat, "metal inside the body: internal lead frame")
        elif cname in METAL:
            pick = ("conductor", "Copper", f"{cname} colour (metal)")
        elif cname == "black":
            pick = ("conductor", MOULD, "black colour (moulding)")
        else:
            pick = ("conductor", MOULD, "no hint; assumed moulding")
        out[rid] = dict(role=pick[0], material=pick[1], why=f"{label}: {pick[2]}" + (f"; {why}" if why else ""),
                        kind=kind)
    # family rules that depend on the other solids
    roles = lambda k: [i for i, v in out.items() if v.get("kind") == k]
    if fam in ("ic", "discrete") and roles("die") and body is not None and out[body["id"]].get("kind") == "body":
        out[body["id"]].update(role="conductor", material=MOULD,
                               why=f"{label}: moulding around the die (the die makes the heat)")
    if fam == "inductor" and roles("winding") and body is not None and out[body["id"]].get("kind") == "body":
        out[body["id"]].update(role="conductor", material="Ferrite (inductor body)",
                               why=f"{label}: core / body around the winding (the winding makes the heat)")
    # something must make the heat: for a known family the largest solid (the
    # body: e.g. a chip inductor's ferrite with the winding inside it) ...
    if not any(v["role"] == "source" for v in out.values()) and fam != "other" and body is not None \
            and out[body["id"]]["role"] != "ignore":
        out[body["id"]].update(role="source", why=out[body["id"]]["why"] + "; the largest solid, so the heat is assumed "
                               "in it (the winding or element is inside)")
    # ... else the largest dark body
    if not any(v["role"] == "source" for v in out.values()):
        bodies = [r for r in rows if out[r["id"]]["material"] == MOULD]
        if bodies:
            b = max(bodies, key=lambda r: vol[r["id"]])
            out[b["id"]].update(role="source", material=EFFECTIVE,
                                why=out[b["id"]]["why"] + "; heat assumed in the package body, which has no die "
                                "or leadframe inside, so an effective k (pure mould, 0.8 W/mK, is far too pessimistic)")
    names = {r["id"]: r["name"] for r in rows}
    drop, _ = resolve_conflicts(pairs, {k: v["role"] for k, v in out.items()})
    for k in drop:
        other = [names[b if a == k else a] for a, b in pairs if k in (a, b)]
        out[k].update(role="ignore", why=f"touches {', '.join(other)} only along curved faces (tangent surfaces): "
                      "the CAD booleans cannot merge them, and such a line contact carries no heat")
    for k in float_ids:
        if out[k]["role"] != "source":
            out[k].update(role="ignore", why="touches nothing that leads to the board (only air gaps or line contacts "
                          "in the model), so it cannot take part in the heat flow")
    for v in out.values():
        v.pop("kind", None)
    return out
