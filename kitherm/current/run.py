"""Voltage drop and copper loss of every net a project gives a current."""
from __future__ import annotations

import time

import numpy as np

from .. import kicad
from .. import project as P
from . import copper as C
from . import sheet, spec

SIZE = 0.5            # mm: largest triangle (narrow copper gets smaller ones by itself)


def _copper_source(proj: dict, board: kicad.Board, net: str, log):
    """How to get the net's faces: [(name, faces_of)] to try in turn."""
    custom = (proj.get("geometry") or {}).get("custom_pads", True)

    def own(gmsh, barrels):
        return C.from_board(gmsh, board, net, barrels, custom), set()
    out = [("board file", own)]
    if (proj.get("geometry") or {}).get("copper_source", "kicad") == "kicad":
        from .. import kicad_step

        def exact(gmsh, barrels):
            folder = P.output_dir(proj) / "current" / P.safe(net)
            folder.mkdir(parents=True, exist_ok=True)
            step = kicad_step.export(P.board_path(proj), folder, log=log, nets={net})
            return C.from_kicad(gmsh, step, board, barrels, log)
        if kicad_step.find_cli()["cmd"]:
            out.insert(0, ("KiCad", exact))
        else:
            log(f"note: {kicad_step.find_cli()['note']}; copper read from the board file instead")
    return out


def build(proj: dict, board: kicad.Board, net: str, terminals: list, size: float = SIZE, log=print):
    """The sheet.Net of one net, from KiCad's copper when it can be had, else
    from the board file. -> (Net, where the copper came from)"""
    from ..gmsh_loader import import_gmsh
    from ..model.options import gmsh_threads
    gmsh = import_gmsh()
    z = board.layer_z()
    layers = [(sum(z[c]) / 2, z[c][1] - z[c][0]) for c in board.copper_layers()]
    plating = float((proj.get("materials") or {}).get("via_plating", 0.025))
    custom = (proj.get("geometry") or {}).get("custom_pads", True)
    mine = not gmsh.isInitialized()
    if mine:
        gmsh.initialize(interruptible=False)
    term, threads = gmsh.option.getNumber("General.Terminal"), gmsh.option.getNumber("General.NumThreads")
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", gmsh_threads())
    try:
        ways = _copper_source(proj, board, net, log)
        for i, (name, faces_of) in enumerate(ways):
            try:
                return sheet.Net(gmsh, faces_of, terminals, C.barrels(board, net), layers, plating, size, custom), name
            except Exception as e:     # noqa: BLE001
                if i == len(ways) - 1:
                    raise
                log(f"note: {net}: KiCad's copper could not be used ({e}); reading it from the board file")
    finally:
        if mine:
            gmsh.finalize()
        else:
            gmsh.option.setNumber("General.Terminal", term)
            gmsh.option.setNumber("General.NumThreads", threads)


def table(net: sheet.Net, sets: dict, sols: list) -> dict:
    """The net's table: each current set's voltages and loss, and the vias.
    sets: {"dc" | "ripple": amps per terminal} (spec.by_net); sols: net.solve
    of each, in the same order."""
    out = dict(sets={}, loss_W=sum(s["loss_W"] for s in sols), via_loss_W=sum(s["via_W"] for s in sols))
    for k, s in zip(sets, sols):
        used = [i for i, a in enumerate(sets[k]) if a]
        v = [s["V"][i] for i in used]
        drop, through = max(v) - min(v), sum(a for a in sets[k] if a > 0)
        out["sets"][k] = dict(
            current_A=through, drop_V=drop, loss_W=s["loss_W"],
            resistance_ohm=s["loss_W"] / through ** 2,
            pads=[dict(pad=net.terminals[i].name, A=sets[k][i], V=s["V"][i] - max(v)) for i in used])
    # RMS over both sets: density per triangle, current per barrel (its busiest stretch)
    J = np.sqrt(sum(s["J"] ** 2 for s in sols))
    order = np.argsort(J)
    vol = np.cumsum((net.area * net.thick)[order])
    out["J_A_per_mm2"] = float(J[order][min(np.searchsorted(vol, 0.999 * vol[-1]), len(J) - 1)])
    I2, W = sum(s["link_I"] ** 2 for s in sols), sum(s["barrel_W"] for s in sols)
    vias = []
    for i in np.unique(net.link_barrel):
        m, b = net.link_barrel == i, net.barrels[i]
        vias.append(dict(x=round(b.x, 4), y=round(-b.y, 4), drill=b.drill, I_A=float(np.sqrt(I2[m].max())), loss_W=float(W[i])))
    out["vias"] = sorted(vias, key=lambda v: -v["I_A"])
    return out


def run(proj: dict, T: float = 20.0, size: float = SIZE, only=None, log=print, solved=None) -> dict:
    """Solve the project's currents at one copper temperature T (C); only:
    these nets. Raises ValueError with the problems when the currents aren't
    valid. solved(name, net, currents per kind, solutions): called for each net.
    -> dict(T_C, nets={net: table's + source, triangles}, loss_W)"""
    board = P.load_board(proj)
    if not spec.enabled(proj):
        raise ValueError("the project has no currents yet: add some with  kitherm current PROJECT set NET PAD=AMPS PAD=rest")
    errs = spec.validate(proj, board)
    if errs:
        raise ValueError("problems with the project's currents:\n  " + "\n  ".join(errs))
    nets = spec.by_net(proj, board)
    for n in only or []:
        if n not in nets:
            raise ValueError(f"no current is set on net {n} (there is on: {', '.join(nets)})")
    out = dict(T_C=T, nets={})
    for name in only or nets:
        t = time.perf_counter()
        terminals, sets = nets[name]
        try:
            net, source = build(proj, board, name, terminals, size, log)
            sols = net.solve(list(sets.values()), T)
        except sheet.NotConnected as e:
            raise ValueError(f"{name}: {e}") from None
        if solved:
            solved(name, net, sets, sols)
        out["nets"][name] = dict(table(net, sets, sols), source=source, triangles=len(net.tri))
        log(f"{name}: {len(net.tri)} triangles, copper from {'KiCad' if source == 'KiCad' else 'the board file'}, "
            f"{time.perf_counter() - t:.1f} s")
    out["loss_W"] = sum(n["loss_W"] for n in out["nets"].values())
    return out


def _si(v: float, unit: str) -> str:
    """0.0341, "W" -> "34.1mW"."""
    for f, p in ((1, ""), (1e3, "m"), (1e6, "u")):
        if abs(v) * f >= 1 or p == "u":
            return f"{v * f:.3g}{p}{unit}"


def text(r: dict, vias: int = 5) -> str:
    """The result as the lines `kitherm current` prints."""
    out = [f"copper at {r['T_C']:g}C: {_si(r['loss_W'], 'W')} lost in {len(r['nets'])} net(s)"]
    for name, n in r["nets"].items():
        out.append(f"{name}: {_si(n['loss_W'], 'W')} (vias {_si(n['via_loss_W'], 'W')}), "
                   f"0.1% of the copper is above {n['J_A_per_mm2']:.3g}A/mm2")
        for k, s in n["sets"].items():
            rms = " RMS" if k == "ripple" else ""
            out.append(f"  {'ripple' if rms else 'DC':6s} {s['current_A']:g}A{rms}: drop {_si(s['drop_V'], 'V')}, "
                       f"{_si(s['resistance_ohm'], 'ohm')}, {_si(s['loss_W'], 'W')}")
            for p in s["pads"]:
                out.append(f"    {p['pad']:>8s} {p['A']:+.4g}A  {_si(p['V'], 'V')}")
        for v in n["vias"][:vias]:
            if v["I_A"] > 0:
                out.append(f"  via at ({v['x']:g}, {v['y']:g})mm, {v['drill']:g}mm drill: {_si(v['I_A'], 'A')}, {_si(v['loss_W'], 'W')}")
    if any("ripple" in n["sets"] for n in r["nets"].values()):
        out.append("ripple loss leaves out skin and proximity effects, so it reads low at high frequency")
    return "\n".join(out)
