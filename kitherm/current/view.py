"""The currents as pictures: current density and voltage drop of every copper
layer on a grid of pixels, for the app and the PDF report, and the quick check
of the copper alone (`kitherm current --save`, the app's *Check copper*).

A picture file (npz) holds, per copper layer (top first) and pixel row (y down,
as KiCad draws the board):

    net   0: no copper with a current; else 1 + the net's index in nets
    J     A/mm2, DC and ripple together (RMS), in steps of J_step
    V     mV below the net's highest pad, in steps of V_step[net] (the net's
          DC; its ripple when it has no DC)
"""
from __future__ import annotations

import hashlib
import json
import struct
import time
from pathlib import Path

import numpy as np

from .. import kicad
from .. import project as P
from . import run, spec

FILE = "copper_fields.npz"          # <case>/copper_fields.npz: a solved case's pictures
LONG, FINEST = 1200, 0.02           # pixels along the board's longer side; mm: no smaller pixels than this
TOP = 4095                          # J and V are stored in this many steps (16-bit numbers)
CHUNK = 4_000_000                   # pixels tried at a time


def _paint(xy, tri, w, h):
    """Which triangle covers each pixel centre: (pixel, triangle, barycentric
    weights). xy in pixels. A triangle too small to hold a centre gets the
    pixel its own centre is in, so a thin track has no gaps."""
    p = xy[tri]                                                    # (t, 3, 2)
    ctr = np.floor(p.mean(axis=1)).astype(np.int64)
    ok = (ctr >= 0).all(1) & (ctr[:, 0] < w) & (ctr[:, 1] < h)
    t0 = np.nonzero(ok)[0]
    yield ctr[t0, 1] * w + ctr[t0, 0], t0, np.full((len(t0), 3), 1 / 3)
    lo = np.clip(np.ceil(p.min(axis=1) - 0.5), 0, [w, h]).astype(np.int64)
    hi = np.clip(np.floor(p.max(axis=1) - 0.5), -1, [w - 1, h - 1]).astype(np.int64)
    n = np.clip(hi - lo + 1, 0, None)
    count = n[:, 0] * n[:, 1]
    d = p[:, 1:] - p[:, :1]
    det = d[:, 0, 0] * d[:, 1, 1] - d[:, 0, 1] * d[:, 1, 0]
    some = np.nonzero((count > 0) & (det != 0))[0]
    ends = np.cumsum(count[some])
    a = 0
    while a < len(some):
        b = max(a + 1, int(np.searchsorted(ends, (ends[a - 1] if a else 0) + CHUNK, "right")))
        t = np.repeat(some[a:b], count[some[a:b]])
        first = np.repeat(np.cumsum(count[some[a:b]]) - count[some[a:b]], count[some[a:b]])
        k = np.arange(len(t)) - first
        ix, iy = lo[t, 0] + k % n[t, 0], lo[t, 1] + k // n[t, 0]
        qx, qy = ix + 0.5 - p[t, 0, 0], iy + 0.5 - p[t, 0, 1]
        l1 = (qx * d[t, 1, 1] - qy * d[t, 1, 0]) / det[t]
        l2 = (qy * d[t, 0, 0] - qx * d[t, 0, 1]) / det[t]
        inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l1 + l2 <= 1 + 1e-9)
        yield (iy * w + ix)[inside], t[inside], np.column_stack([1 - l1 - l2, l1, l2])[inside]
        a = b


def fields(board: kicad.Board, nets: list) -> dict:
    """The pictures (what save() writes) of [(name, sheet.Net, currents per
    kind, their solutions)]."""
    x0, y0, x1, y1 = board.bbox
    px = max(max(x1 - x0, y1 - y0) / LONG, FINEST)
    w, h = max(1, int(np.ceil((x1 - x0) / px))), max(1, int(np.ceil((y1 - y0) / px)))
    layers = board.copper_layers()
    net_at = np.zeros((len(layers), h * w), np.uint8)
    J, V = np.zeros(net_at.shape, np.float32), np.zeros(net_at.shape, np.float32)
    peak, info, tops = np.zeros(len(layers)), [], []
    for i, (name, net, sets, sols) in enumerate(nets[:255]):
        j = np.sqrt(sum(s["J"] ** 2 for s in sols))
        kind = "dc" if "dc" in sets else next(iter(sets))
        k = list(sets).index(kind)
        v = np.nan_to_num(sols[k]["V_node"], nan=0.0)
        high = max(sols[k]["V"][q] for q, a in enumerate(sets[kind]) if a)
        drop = np.clip(high - v, 0, None) * 1e3
        drop[np.isnan(sols[k]["V_node"])] = 0.0
        xy = np.column_stack([(net.xy[:, 0] - x0) / px, (-net.xy[:, 1] - y0) / px])
        for lay in np.unique(net.tri_layer):
            on = np.nonzero(net.tri_layer == lay)[0]
            for at, t, b in _paint(xy, net.tri[on], w, h):
                net_at[lay, at] = i + 1
                J[lay, at] = j[on[t]]
                V[lay, at] = (drop[net.tri[on[t]]] * b).sum(1)
            peak[lay] = max(peak[lay], _share(j[on], net.area[on], 0.999))
        info.append(dict(name=name, kind=kind, drop_mV=float(drop.max())))
        tops.append((j, net.area))
    js, area = (np.concatenate([t[q] for t in tops]) if tops else np.zeros(1) for q in (0, 1))
    J_step = float(J.max()) / TOP or 1.0
    V_step = np.array([1.0] + [n["drop_mV"] / TOP or 1.0 for n in info])
    head = dict(x0=x0, y0=y0, px=px, w=w, h=h, layers=layers, nets=info, J_step=J_step, V_step=V_step.tolist(),
                peak=peak.tolist(), J_show=_round_up(_share(js, area, 0.995)))
    shape = (len(layers), h, w)
    return dict(head=head, net=net_at.reshape(shape), J=np.rint(J / J_step).astype(np.uint16).reshape(shape),
                V=np.minimum(np.rint(V / V_step[net_at]), TOP).astype(np.uint16).reshape(shape))


def _share(v, weight, q: float) -> float:
    """The value that the share q of the weight stays below."""
    o = np.argsort(v)
    c = np.cumsum(weight[o])
    return float(v[o][min(np.searchsorted(c, q * c[-1]), len(v) - 1)]) if len(v) and c[-1] > 0 else 0.0


def _round_up(v: float) -> float:
    """1, 2, 3, 4, 5, 6, 8 or 10 times a power of ten, from v up: a scale's end."""
    if not v > 0:
        return 1.0
    e = 10.0 ** np.floor(np.log10(v))
    return float(next(m * e for m in (1, 2, 3, 4, 5, 6, 8, 10) if m * e >= v * (1 - 1e-9)))


def save(path: Path, f: dict):
    np.savez_compressed(path, head=json.dumps(f["head"]), net=f["net"], J=f["J"], V=f["V"])


def load(path: Path) -> dict:
    with np.load(path) as z:
        return dict(head=json.loads(str(z["head"])), net=z["net"], J=z["J"], V=z["V"])


def payload(f: dict, layer: str | None = None) -> bytes:
    """One layer for the browser: the head's length, the head (JSON), then the
    layer's net (u8), J (u16) and V (u16). No layer: the one with the highest
    density."""
    head = f["head"]
    k = head["layers"].index(layer) if layer in head["layers"] else int(np.argmax(head["peak"]))
    h = json.dumps(dict(head, layer=head["layers"][k])).encode()
    return struct.pack("<I", len(h)) + h + f["net"][k].tobytes() + f["J"][k].astype("<u2").tobytes() + f["V"][k].astype("<u2").tobytes()


# ---------------------------------------------------------------- the copper check
def check_files(proj: dict) -> tuple[Path, Path]:
    d = P.output_dir(proj) / "current"
    return d / "check.json", d / "check.npz"


def key(proj: dict) -> str:
    """Changes with everything the check depends on, but its temperature."""
    geo, mat = proj.get("geometry") or {}, proj.get("materials") or {}
    cur = [[e["net"], e.get("kind", "dc"), [[p["pad"], a] for p, a in zip(e["pads"], spec.amps(e))]] for e in spec.enabled(proj)]
    return hashlib.sha256(json.dumps(
        [cur, P.board_path(proj).stat().st_mtime_ns, geo.get("copper_source", "kicad"), geo.get("custom_pads", True),
         geo.get("layer_thickness") or {}, float(mat.get("via_plating", 0.025))], sort_keys=True).encode()).hexdigest()[:16]


def check(proj: dict, T: float = 20.0, size: float = run.SIZE, log=print) -> dict:
    """Solve the currents with all copper at T (C), and keep the tables and the
    pictures for the app. -> run.run's tables"""
    t = time.perf_counter()
    k, nets = key(proj), []
    r = run.run(proj, T, size, log=log, solved=lambda *a: nets.append(a))
    table, pictures = check_files(proj)
    table.parent.mkdir(parents=True, exist_ok=True)
    table.unlink(missing_ok=True)
    save(pictures, fields(P.load_board(proj), nets))
    table.write_text(json.dumps(dict(r, key=k, seconds=round(time.perf_counter() - t, 1)), default=float))
    return r


def last_check(proj: dict) -> dict | None:
    """The tables of the last check, fresh=False when the project has changed
    since; None when there is none."""
    f = check_files(proj)[0]
    if not f.exists():
        return None
    r = json.loads(f.read_text())
    try:
        fresh = r.get("key") == key(proj)
    except ValueError:                  # amps still missing: not the currents that were checked
        fresh = False
    return dict(r, fresh=fresh)
