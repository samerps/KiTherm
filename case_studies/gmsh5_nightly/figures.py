"""Figures for the Gmsh 5 nightly study (results.json -> PNGs next to this file).

    python case_studies/gmsh5_nightly/figures.py charts
    python case_studies/gmsh5_nightly/figures.py board BOARD.kicad_pcb --kicad-cli CLI --models DIR
    python case_studies/gmsh5_nightly/figures.py section THERMAL_SIM_DIR
    python case_studies/gmsh5_nightly/figures.py mesh3d PROJECT.thermal.json --port 8765

charts   stages.png (fresh BMS C1 build, Gmsh 4 vs 5), cores.png (cores busy
         per stage), rebuild.png (volume mesh: Delaunay vs HXT, BMS C1 and buck).
board    board_iso.png and board_top.png: `kicad-cli pcb render` of the board
         (KiCad 9 or later), the simulated region outlined on the top view.
         --models: a folder of KiCad 3D models (the KISYS3DMOD /
         KICAD*_3DMODEL_DIR variables are pointed at it); parts without a model
         are left out.
section  mesh_section.png: the mesh cut through Q2 (board y = 86 mm), from
         KiTherm's own section of the tetrahedra (preview.MeshPreview._cut).
mesh3d   mesh_3d.png: KiTherm's Mesh › 3D view, from a KiTherm server already
         running on --port with the project's mesh built.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
R = json.loads((HERE / "results.json").read_text())
REGION = (84.37, 60.41, 142.53, 99.63)        # x0, y0, x1, y1 (mm), the simulated region
C4, C5 = "#94a3b8", "#c2410c"                 # Gmsh 4.15.2, Gmsh 5 nightly
CD, CH = "#2563eb", "#15803d"                 # Delaunay, HXT


def _s(v) -> str:
    """Whole seconds, halves rounded up (484.5 -> 485, as the text says)."""
    return str(int(v + 0.5))


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False})
    return plt


def charts():
    plt = _plt()
    # 1. the fresh BMS C1 build, stage by stage
    st = R["bms_fresh"]["stages_s"]
    names = list(st)
    fig, ax = plt.subplots(figsize=(10, 4.4), dpi=150)
    y = range(len(names))
    b4 = ax.barh([i + 0.2 for i in y], [st[n]["g4"] for n in names], 0.38, color=C4, label="Gmsh 4.15.2")
    b5 = ax.barh([i - 0.2 for i in y], [st[n]["g5"] for n in names], 0.38, color=C5, label="Gmsh 5.0 nightly")
    for bars in (b4, b5):
        for b in bars:
            ax.text(b.get_width() + 8, b.get_y() + b.get_height() / 2, f"{_s(b.get_width())} s", va="center", fontsize=10)
    ax.set_yticks(list(y), names)
    ax.set_xlim(0, 860)
    ax.invert_yaxis()
    ax.set_xlabel("seconds (one run each, same machine)")
    t = R["bms_fresh"]["mesh_total_s"]
    ax.set_title(f"LibreSolar BMS C1, fresh build: mesh {t['g4']} s → {t['g5']} s "
                 f"({100 * (t['g5'] / t['g4'] - 1):+.0f} %)", fontsize=12, loc="left")
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(HERE / "stages.png")
    plt.close(fig)

    # 2. cores busy per stage (the buck board, fresh, both Gmsh; 4 cores)
    bs = R["buck_fresh"]["stages"]
    names = list(bs)
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=150)
    x = range(len(names))
    for off, g, col, lab in ((-0.2, "g4", C4, "Gmsh 4.15.2"), (0.2, "g5", C5, "Gmsh 5.0 nightly")):
        bars = ax.bar([i + off for i in x], [bs[n][g][1] for n in names], 0.38, color=col, label=lab)
        for b, n in zip(bars, names):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.05, f"{_s(bs[n][g][0])} s", ha="center", fontsize=9)
    ax.axhline(R["machine"]["cpus"], color="#667085", ls="--", lw=1)
    ax.text(len(names) - 0.5, R["machine"]["cpus"] - 0.25, "all 4 cores", ha="right", color="#667085", fontsize=10)
    ax.set_xticks(list(x), [n.replace(" (", "\n(") for n in names], fontsize=10)
    ax.set_ylim(0, 4.4)
    ax.set_ylabel("cores busy (mean over the stage)")
    ax.set_title("Which stages use the cores (the buck DC-DC board, fresh build; label = stage time)", fontsize=12, loc="left")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(0, 0.9))
    fig.tight_layout()
    fig.savefig(HERE / "cores.png")
    plt.close(fig)

    # 3. the volume mesh from the cached geometry: Delaunay vs HXT
    bm, bk = R["bms_rebuild"]["runs"], R["buck_rebuild"]["runs"]
    bk = dict(bk, g4_delaunay={"volume_s": R["buck_fresh"]["stages"]["volume mesh (Delaunay)"]["g4"][0],
                               "volume_cores": R["buck_fresh"]["stages"]["volume mesh (Delaunay)"]["g4"][1]})
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    for ax, runs, title in ((axes[0], bm, "LibreSolar BMS C1 (9.2 M tets)"), (axes[1], bk, "buck DC-DC (2.0 M tets)")):
        keys = ["g4_delaunay", "g4_hxt", "g5_delaunay", "g5_hxt"]
        labs = ["Gmsh 4\nDelaunay", "Gmsh 4\nHXT", "Gmsh 5\nDelaunay", "Gmsh 5\nHXT"]
        cols = [CD, CH, CD, CH]
        bars = ax.bar(range(4), [runs[k]["volume_s"] for k in keys], 0.6, color=cols)
        for b, k in zip(bars, keys):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() * 1.01,
                    f"{_s(runs[k]['volume_s'])} s\n{runs[k]['volume_cores']:.1f} cores", ha="center", va="bottom", fontsize=9.5)
        ax.set_xticks(range(4), labs, fontsize=10)
        ax.set_ylim(0, max(runs[k]["volume_s"] for k in keys) * 1.3)
        ax.set_title(title, fontsize=12, loc="left")
        ax.set_ylabel("volume mesh, seconds")
    fig.suptitle("Volume mesh from the cached geometry: HXT uses several cores; which is faster depends on the board",
                 fontsize=12, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(HERE / "rebuild.png")
    plt.close(fig)
    print("charts: stages.png cores.png rebuild.png")


def _outline_bbox(pcb):
    sys.path.insert(0, str(ROOT))
    from kitherm import kicad
    pts = [p for poly in kicad.load_board(pcb).outline for p in poly]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def board(pcb, cli, models=None):
    from PIL import Image, ImageDraw
    env = dict(os.environ)
    if models:
        for v in ("KISYS3DMOD", "KICAD6_3DMODEL_DIR", "KICAD7_3DMODEL_DIR", "KICAD8_3DMODEL_DIR",
                  "KICAD9_3DMODEL_DIR", "KICAD10_3DMODEL_DIR"):
            env[v] = str(models)
    tmp = Path(pcb).parent / "_render"          # beside the board: a kicad-cli in a container sees that folder
    tmp.mkdir(exist_ok=True)
    common = ["--quality", "high", "--background", "transparent"]
    subprocess.run([cli, "pcb", "render", *common, "--side", "top", "--rotate", "-42,0,-22", "--perspective", "--floor",
                    "--width", "2000", "--height", "1200", "--zoom", "1.15", "--pan", "-1.0,0.4,0",
                    "-o", str(tmp / "iso.png"), str(pcb)], check=True, env=env, capture_output=True)
    subprocess.run([cli, "pcb", "render", *common, "--side", "top", "--width", "2000", "--height", "1100",
                    "-o", str(tmp / "top.png"), str(pcb)], check=True, env=env, capture_output=True)

    def flat(im):
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        return bg.convert("RGB")

    iso = Image.open(tmp / "iso.png")
    x0, y0, x1, y1 = iso.getbbox()
    flat(iso).crop((max(0, x0 - 20), max(0, y0 - 20), min(iso.width, 1730), min(iso.height, y1 + 20))).save(HERE / "board_iso.png")
    # top view: the board is the columns that are mostly opaque (the stack-up note beside it is sparse text)
    top = Image.open(tmp / "top.png")
    a = top.getchannel("A").point(lambda v: 255 if v > 128 else 0)
    w, h = a.size
    colfill = [sum(1 for yy in range(0, h, 4) if a.getpixel((xx, yy))) for xx in range(w)]
    dense = [xx for xx, n in enumerate(colfill) if n > 0.3 * max(colfill)]
    rowfill = [sum(1 for xx in range(dense[0], dense[-1], 4) if a.getpixel((xx, yy))) for yy in range(h)]
    rows = [yy for yy, n in enumerate(rowfill) if n > 0.3 * max(rowfill)]
    px0, px1, py0, py1 = dense[0], dense[-1], rows[0], rows[-1]
    bx0, by0, bx1, by1 = _outline_bbox(pcb)
    sx, sy = (px1 - px0) / (bx1 - bx0), (py1 - py0) / (by1 - by0)
    im = flat(top)
    d = ImageDraw.Draw(im)
    rx0, ry0, rx1, ry1 = REGION
    box = [px0 + (rx0 - bx0) * sx, py0 + (ry0 - by0) * sy, px0 + (rx1 - bx0) * sx, py0 + (ry1 - by0) * sy]
    for k in range(5):
        d.rectangle([box[0] - k, box[1] - k, box[2] + k, box[3] + k], outline=(37, 99, 235))
    im.crop((px0 - 20, py0 - 20, px1 + 20, py1 + 20)).save(HERE / "board_top.png")
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    print("board: board_iso.png board_top.png")


def section(out_dir):
    import numpy as np
    from matplotlib.collections import PolyCollection
    sys.path.insert(0, str(ROOT))
    from kitherm.preview import MeshPreview
    plt = _plt()
    mp = MeshPreview(Path(out_dir))
    yb, x0, x1, zs = 86.0, 122.0, 138.5, 2.0          # board y = 86 (the Q2-Q5 row), around Q2 (x 130); z x2
    polys, cols = mp._cut(1, mp.cy - yb)
    P, C = [], []
    for p, c in zip(polys, cols):
        hx = p[..., 0] + mp.cx
        keep = (hx.max(1) > x0) & (hx.min(1) < x1)
        P += list(np.stack([hx[keep], p[keep][..., 2] * zs], axis=2))
        C += list(c[keep] / 255.0)
    fig, ax = plt.subplots(figsize=(13, 4.2), dpi=150)
    ax.add_collection(PolyCollection(P, facecolors=C, edgecolors=(0.1, 0.12, 0.16, 0.85), linewidths=0.15))
    allz = np.concatenate([q[:, 1] for q in P])
    ax.set_xlim(x0, x1)
    ax.set_ylim(allz.min() - 0.05, allz.max() + 0.05)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.tight_layout(pad=0.1)
    fig.savefig(HERE / "mesh_section.png", facecolor="white")
    plt.close(fig)
    print(f"section: mesh_section.png ({len(P)} cut cells)")


def mesh3d(project, port):
    js = HERE / "_shot.js"
    js.write_text(f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1500, height: 1000 }}, deviceScaleFactor: 2 }});
  await p.goto('http://127.0.0.1:{port}/?open=' + encodeURIComponent({json.dumps(str(project))}));
  await p.waitForTimeout(5000);
  await p.click('#steps button[data-step="5"]'); await p.waitForTimeout(5000);
  await p.click('#mpSeg button[data-k="3d"]'); await p.waitForTimeout(90000);
  await p.locator('#v3d5').screenshot({{ path: {json.dumps(str(HERE / "_mesh3d.png"))} }});
  await b.close();
}})();
""")
    subprocess.run(["node", str(js)], check=True, cwd="/tmp")
    js.unlink()
    from PIL import Image
    im = Image.open(HERE / "_mesh3d.png")
    w, h = im.size                              # drop the view's corner controls, keep the board
    im.crop((int(0.03 * w), int(0.27 * h), int(0.97 * w), int(0.83 * h))).save(HERE / "mesh_3d.png")
    (HERE / "_mesh3d.png").unlink()
    print("mesh3d: mesh_3d.png")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["charts", "board", "section", "mesh3d"])
    ap.add_argument("path", nargs="?")
    ap.add_argument("--kicad-cli", default=os.environ.get("KICAD_CLI", "kicad-cli"))
    ap.add_argument("--models")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if a.what == "charts":
        charts()
    elif a.what == "board":
        board(Path(a.path).resolve(), a.kicad_cli, a.models)
    elif a.what == "section":
        section(a.path)
    else:
        mesh3d(Path(a.path).resolve(), a.port)
