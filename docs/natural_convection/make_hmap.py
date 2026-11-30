"""The board map of the natural-convection deck: every exposed surface of a
solved case coloured by the heat-transfer coefficient h it got.

    python docs/natural_convection/make_hmap.py <output_dir> <case>   -> hmap_top.png, hmap_bottom.png, hmap.json

<output_dir>/<case> is a solved case whose convection boundaries use
h_mode "natural" (the deck uses the 4-layer buck DC-DC board, 3.5 W, horizontal, still air,
"Natural convection + radiation" on every surface, ε 0.9). The surfaces are
the case's boundary triangles; each surface group takes the h and mean
temperature that results.json reports for it. Drawn with PIL (painter's
order, flat Lambert shading), no matplotlib needed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
from kitherm.results import Case  # noqa: E402

# a perceptual-ish ramp (low h: dark blue -> high h: yellow), sampled from viridis
RAMP = [(68, 1, 84), (59, 82, 139), (33, 145, 140), (94, 201, 98), (253, 231, 37)]


def ramp(t):
    t = min(max(t, 0.0), 1.0) * (len(RAMP) - 1)
    i = min(int(t), len(RAMP) - 2)
    f = t - i
    return tuple(RAMP[i][k] + (RAMP[i + 1][k] - RAMP[i][k]) * f for k in range(3))


def render(c, hgrp, view, path, hmin, hmax, zscale=2.0, W=1400, H=900):
    X = c.X.copy()
    X[:, 2] *= zscale
    T = c.tri
    groups = c.tri_group.astype(str)
    if view == "bottom":
        X[:, 2] *= -1
        X[:, 1] *= -1
    az, el = np.radians(-35), np.radians(32)
    ca, sa, ce, se = np.cos(az), np.sin(az), np.cos(el), np.sin(el)
    x, y, z = X[:, 0], X[:, 1], X[:, 2]
    u = ca * x - sa * y
    w_ = sa * x + ca * y
    v = ce * z + se * w_                       # screen up: higher, or farther back
    d = ce * w_ - se * z                       # depth: larger = farther from the viewer
    P = np.stack([u, -v], axis=1)
    lo, hi = P.min(0), P.max(0)
    s = 0.9 * min(W / (hi[0] - lo[0]), H / (hi[1] - lo[1]))
    P = (P - lo) * s + [(W - s * (hi[0] - lo[0])) / 2, (H - s * (hi[1] - lo[1])) / 2]
    a, b, cc = X[T[:, 0]], X[T[:, 1]], X[T[:, 2]]
    n = np.cross(b - a, cc - a)
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
    light = np.array([-0.35, 0.45, 0.82])
    light /= np.linalg.norm(light)
    shade = 0.55 + 0.45 * np.abs(n @ light)
    depth = d[T].mean(axis=1)
    order = np.argsort(-depth)
    img = Image.new("RGB", (W, H), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    for i in order:
        h = hgrp.get(groups[i])
        if h is None:
            continue
        col = ramp((h - hmin) / (hmax - hmin))
        col = tuple(int(cv * shade[i]) for cv in col)
        dr.polygon([tuple(P[T[i, k]]) for k in range(3)], fill=col)
    img = img.resize((W // 2, H // 2), Image.LANCZOS)
    img.save(path)


def main():
    out, case = Path(sys.argv[1]), sys.argv[2]
    c = Case(out, case)
    res = json.loads((out / case / "results.json").read_text())
    surf = res["surfaces"]
    hgrp = {g: v["h_W_m2K"] for g, v in surf.items() if v.get("h_W_m2K") is not None}
    hmin, hmax = 0.0, max(hgrp.values())
    render(c, hgrp, "top", HERE / "hmap_top.png", hmin, hmax)
    render(c, hgrp, "bottom", HERE / "hmap_bottom.png", hmin, hmax)
    rows = [dict(group=g, h=v["h_W_m2K"], T_mean=round(v["T_mean_C"], 1), area=round(v["area_mm2"]),
                 conv_W=round(v.get("conv_W", 0), 4), rad_W=round(v.get("rad_W", 0), 4))
            for g, v in sorted(surf.items(), key=lambda kv: -(kv[1].get("h_W_m2K") or 0)) if v.get("h_W_m2K") is not None]
    (HERE / "hmap.json").write_text(json.dumps(dict(hmin=hmin, hmax=hmax, ambient=25.0,
                                                    rows=rows, sources=[dict(ref=s["ref"], T_max=round(s["T_max_C"], 1))
                                                                        for s in res["sources"]]), indent=1))
    print(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
