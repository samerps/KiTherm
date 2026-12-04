"""Scene data for a cinematic Blender render of a solved case (blender_render.py).

    python docs/videos/tools/blender_prep.py <project.thermal.json> --case <case> -o scene.npz
        [--air across|along|level] [--air-through REF] [--air-level 1] [--air-max 70]
        [--t-range LO,HI] [--obstacles]

Writes one .npz with the board's outer surfaces and, optionally, one air section:
- board: vertices (model mm, z up), triangles, an RGB colour per vertex from the
  case's temperature, on the app's inferno scale (view3d.js CMAP), LO..HI (the
  case's range by default);
- air:   the section the Results › 3D › Air view draws (airview.field_payload), an
  RGBA colour per vertex: inferno on the air's own scale up to --air-max, alpha
  rising with the temperature above the inlet (cool air nearly see-through), as
  in the app.
--obstacles adds the boxes of the parts in the air's way, as the air was solved
with them (the case's air mesh meta.json), for a board whose tall parts are not
heat sources (they are not in the thermal mesh). The mesh comes from `python -m kitherm blender-export` (run here if its
view.npz is missing or older than the case).
"""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# the app's colour scale (kitherm/web/view3d.js CMAP), 0..255 RGB stops
CMAP = np.array([[0, 0, 4], [40, 11, 84], [101, 21, 110], [159, 42, 99], [212, 72, 66],
                 [245, 125, 21], [250, 193, 39], [252, 255, 164]], float) / 255.0


def cmap(t: np.ndarray) -> np.ndarray:
    t = np.clip(np.nan_to_num(t, nan=0.0), 0, 1) * (len(CMAP) - 1)
    i = np.minimum(t.astype(int), len(CMAP) - 2)
    f = (t - i)[:, None]
    return CMAP[i] * (1 - f) + CMAP[i + 1] * f


def surface(view: dict) -> tuple[np.ndarray, np.ndarray]:
    """The outer skin: boundary triangles that belong to exactly one tetrahedron's face set
    are hard to recover from tags alone, so take the faces used by one tet only."""
    tets = view["tets"]
    faces = np.concatenate([tets[:, [0, 2, 1]], tets[:, [0, 1, 3]], tets[:, [0, 3, 2]], tets[:, [1, 2, 3]]])
    key = np.sort(faces, axis=1)
    _, idx, cnt = np.unique(key, axis=0, return_index=True, return_counts=True)
    outer = faces[idx[cnt == 1]]
    used = np.unique(outer)
    remap = np.full(len(view["nodes"]), -1, np.int64)
    remap[used] = np.arange(len(used))
    return used, remap[outer].astype(np.int32)


def unpack(buf: bytes) -> dict:
    """airview's payload: uint32 header length, JSON header, then xyz, values, tris, lines, arrows."""
    n = struct.unpack("<I", buf[:4])[0]
    head = json.loads(buf[4:4 + n])
    o = 4 + n
    out = dict(head=head)
    for k, dt, w in (("pos", "<f4", 3), ("vals", "<f4", 1), ("tris", "<u4", 3), ("lines", "<f4", 6), ("arrows", "<f4", 6)):
        cnt = head.get({"pos": "nodes", "vals": "nodes", "tris": "triangles", "lines": "lines", "arrows": "arrows"}[k]) or 0
        if k == "vals" and not head.get("values"):
            continue
        size = cnt * w * 4
        out[k] = np.frombuffer(buf[o:o + size], dt).reshape(-1, w) if w > 1 else np.frombuffer(buf[o:o + size], dt)
        o += size
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--case", required=True)
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--air", choices=("across", "along", "level"))
    ap.add_argument("--air-through")
    ap.add_argument("--air-level", default="1")
    ap.add_argument("--air-max", type=float)
    ap.add_argument("--air-top", type=float, help="the air scale's top exactly (a scale shared by several cases)")
    ap.add_argument("--t-range")
    ap.add_argument("--obstacles", action="store_true", help="add the parts in the air's way as grey boxes")
    a = ap.parse_args(argv)
    from kitherm import airview, airbox, project as P
    a.project = str(Path(a.project).resolve())          # blender-export runs from the repository root
    proj = P.load(a.project)
    out = P.output_dir(proj)
    vf = out / "blender" / "view.npz"
    res = out / P.safe(a.case) / "results.json"
    if not vf.exists() or vf.stat().st_mtime < res.stat().st_mtime or str(np.load(vf).get("T_case", "")) != P.safe(a.case):
        subprocess.run([sys.executable, "-m", "kitherm", "blender-export", a.project, "--case", a.case], cwd=ROOT, check=True)
    view = dict(np.load(vf, allow_pickle=False))
    T = view["T"]
    lo, hi = (float(x) for x in a.t_range.split(",")) if a.t_range else (float(np.nanmin(T)), float(np.nanmax(T)))
    used, faces = surface(view)
    data = dict(board_v=view["nodes"][used].astype(np.float32), board_f=faces,
                board_c=cmap((T[used] - lo) / max(hi - lo, 1e-9)).astype(np.float32),
                t_range=np.array([lo, hi], np.float32))
    print(f"board: {len(used)} vertices, {len(faces)} outer triangles, {lo:.1f}..{hi:.1f} °C")
    if a.air:
        model = json.loads((out / "model.json").read_text())
        pos = a.air_level if a.air == "level" else ""
        if a.air != "level" and a.air_through:
            boxes = airbox.part_boxes(model)
            b = next((b for b in boxes if (b.get("ref") if isinstance(b, dict) else None) == a.air_through), None)
            st = airbox.settings(proj, model)
            ax, _ = airbox.flow_axis(st)
            k = ax if a.air == "across" else 1 - ax
            if b is not None:
                box = b["box"]
                pos = str(0.5 * (box[k] + box[k + 3]))
        p = unpack(airview.field_payload(out, P.safe(a.case), model, a.air, pos, field="T", frame="model"))
        h = p["head"]
        tl, th = float(h.get("T_in_C", h["T_min"])), float(h["T_max"])
        top = min(a.air_max, th) if a.air_max and a.air_max > tl else th
        if a.air_top and a.air_top > tl:
            top = a.air_top
        w = np.clip((p["vals"] - tl) / max(top - tl, 1e-9), 0, 1)
        rgba = np.concatenate([cmap(w), (0.06 + 0.94 * np.sqrt(w))[:, None]], axis=1)
        data.update(air_v=p["pos"].astype(np.float32), air_f=p["tris"].astype(np.int32), air_c=rgba.astype(np.float32),
                    air_range=np.array([tl, top], np.float32))
        print(f"air: {h.get('label')}, {len(p['pos'])} vertices, coloured {tl:.1f}..{top:.1f} °C (data to {th:.1f})")
    if a.obstacles:
        r = json.loads(res.read_text())
        key = (r.get("airflow") or {}).get("key")
        mf = out / "air" / str(key) / "meta.json"
        obs = json.loads(mf.read_text()).get("obstacles") or [] if key and mf.exists() else []
        boxes = np.array([o["box"] for o in obs if o.get("box")], np.float32).reshape(-1, 6)
        data["obst_boxes"] = boxes
        print(f"obstacles: {len(boxes)} ({', '.join(o.get('ref', '?') for o in obs)})")
    np.savez_compressed(a.out, **data)
    print(a.out)


if __name__ == "__main__":
    main()
