"""The project's currents (project file, ``currents``):

    "currents": [
      {"net": "VOUT", "kind": "dc",
       "pads": [{"pad": "L4.2", "A": 10}, {"pad": "J2.2", "A": "rest"}]},
      {"net": "VIN", "kind": "ripple",
       "pads": [{"pad": "C17.1", "A": 4.3}, {"pad": "Q1.5", "A": "rest"}]}
    ]

``A`` is the current that flows into the net's copper at the pad (negative:
out of it), in amps; for ``"kind": "ripple"`` in amps RMS. At most one pad of
an entry is ``"rest"``: it takes what the others leave, so the entry adds up
to zero. ``pad`` is REFERENCE.NUMBER; pads that share a number are one
terminal, and a bare REFERENCE is all of the part's pads on the net.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .. import kicad

KINDS = ("dc", "ripple")
REST = "rest"
SUM_TOL = 1e-6          # A, relative to the largest current: how close to zero an entry must add up


@dataclass
class Terminal:
    name: str           # as the project names it: "L4.2"
    pads: list          # kicad.Pad, all on the net


def find_pads(board: kicad.Board, net: str, name: str) -> list:
    """The pads `name` ("L4.2", or "L4" for all of L4's) stands for on `net`.
    Raises ValueError when there are none."""
    name = str(name).strip()
    fp = board.footprint(name)
    number = None
    if fp is None and "." in name:
        ref, number = name.rsplit(".", 1)
        fp = board.footprint(ref)
    if fp is None:
        raise ValueError(f"pad {name}: no such part on the board")
    pads = [p for p in fp.pads if number is None or p.number == number]
    if not pads:
        raise ValueError(f"pad {name}: {fp.ref} has no pad {number}")
    on = [p for p in pads if p.net == net and kicad.pad_solderable(p)]
    if not on:
        raise ValueError(f"pad {name} is not on net {net} (it is on {', '.join(sorted({p.net or 'no net' for p in pads}))})")
    return on


def amps(entry: dict) -> list[float]:
    """The entry's currents in the order of its pads, "rest" worked out.
    Raises ValueError when they don't add up to zero."""
    pads = entry.get("pads") or []
    rest = [i for i, p in enumerate(pads) if p.get("A") == REST]
    if len(rest) > 1:
        raise ValueError("only one pad can take the rest")
    out = []
    for i, p in enumerate(pads):
        if i in rest:
            out.append(0.0)
            continue
        try:
            a = float(p.get("A"))
        except (TypeError, ValueError):
            a = math.nan
        if not math.isfinite(a):
            raise ValueError(f"pad {p.get('pad')}: the current must be a number of amps or \"{REST}\"")
        out.append(a)
    if rest:
        out[rest[0]] = -math.fsum(out)
    elif abs(math.fsum(out)) > SUM_TOL * max(map(abs, out), default=0.0):
        raise ValueError(f"the currents add up to {math.fsum(out):g} A, not zero (let one pad take the \"{REST}\")")
    return out


def label(entry: dict) -> str:
    return f"{entry.get('net') or '?'} ({'ripple' if entry.get('kind') == 'ripple' else 'DC'})"


def enabled(project: dict) -> list[dict]:
    """The project's currents that are switched on."""
    return [e for e in project.get("currents") or [] if e.get("enabled", True)]


def track_nets(project: dict, board: kicad.Board) -> set[str]:
    """The nets with a current that have tracks: the mesh is finer along them."""
    return {str(e.get("net")) for e in enabled(project)} & {t[1] for t in board.tracks}


def validate(project: dict, board: kicad.Board) -> list[str]:
    """Problems in the project's currents, one line each (empty: none)."""
    errs, seen = [], set()
    nets = {p.net for f in board.footprints for p in f.pads if p.net}
    for e in enabled(project):
        who = f"Current in {label(e)}"
        kind = e.get("kind", "dc")
        if kind not in KINDS:
            errs.append(f"{who}: kind must be 'dc' or 'ripple'.")
        if e.get("net") not in nets:
            errs.append(f"{who}: no such net on the board.")
            continue
        if (e["net"], kind) in seen:
            errs.append(f"{who} is listed twice; put its pads in one entry.")
        seen.add((e["net"], kind))
        used: dict = {}
        for p in e.get("pads") or []:
            try:
                for q in find_pads(board, e["net"], p.get("pad", "")):
                    if id(q) in used:
                        errs.append(f"{who}: {used[id(q)]} and {p['pad']} name the same pad.")
                        break
                    used[id(q)] = p["pad"]
            except ValueError as x:
                errs.append(f"{who}: {x}.")
        if len(e.get("pads") or []) < 2:
            errs.append(f"{who}: needs at least two pads, one where the current enters and one where it leaves.")
            continue
        try:
            if not any(amps(e)):
                errs.append(f"{who}: every current is zero.")
        except ValueError as x:
            errs.append(f"{who}: {x}.")
    return errs


def by_net(project: dict, board: kicad.Board) -> dict:
    """{net: (terminals, {kind: [amps per terminal]})}. DC and ripple share
    one list of terminals, so that one mesh serves both; a pad that only one
    of them uses carries 0 A in the other."""
    out: dict = {}
    for e in enabled(project):
        terms, sets = out.setdefault(e["net"], ([], {}))
        cur = {}
        for p, a in zip(e["pads"], amps(e)):
            pads = find_pads(board, e["net"], p["pad"])
            keys = {id(q) for q in pads}
            i = next((k for k, t in enumerate(terms) if {id(q) for q in t.pads} == keys), None)
            if i is None:
                if any(keys & {id(q) for q in t.pads} for t in terms):
                    raise ValueError(f"{e['net']}: {p['pad']} is grouped differently in its DC and ripple currents; "
                                     "name the same pads in both")
                terms.append(Terminal(p["pad"], pads))
                i = len(terms) - 1
            cur[i] = a
        sets[e.get("kind", "dc")] = cur
    return {n: (terms, {k: [c.get(i, 0.0) for i in range(len(terms))] for k, c in sets.items()})
            for n, (terms, sets) in out.items()}
