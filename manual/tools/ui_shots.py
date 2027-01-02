"""Retake the annotated UI screenshots in docs/images/ui/ (the docs' step pages).

Start KiTherm with a solved copy of the buck DC-DC example first (case
`still_air`, meshed with *Auto all sizes*), then:

    python -m kitherm ui --no-browser --port 8765 &
    python manual/tools/ui_shots.py /path/to/buck_dcdc.thermal.json OUT_DIR [shot ...]

Shots: steps_nav board_open board_browse board_3d sources bcs mesh solve
results results_more bc_fan settings materials vias parts, currents and
results_current on a project with currents (Check copper pressed once, and a
case solved with them); and for the voxel
method board_method voxel_grid solve_voxel results_voxel voxel_air, on a copy
switched to Board › Method › Voxel grid with a solved case "voxel"
(`kitherm run <project> --method voxel --case voxel`; on a computer with no
Apple GPU, KITHERM_VOXEL_BACKEND=shim solves with the same kernels on the
CPU, slowly). *parts* switches
U1 to its 3D model and *bc_fan* picks a fan (then Off again), so they change
the project: run them on a copy. The page is taken at 2x
(deviceScaleFactor 2); the docs show the files at half their width.
Controls to click get an orange outline and a numbered badge, which the
caption explains. Then quantise the PNGs (not the temperature maps) and copy
them to docs/images/ui/. Headless Chromium draws the 3D views with
SwiftShader; the mesh and results views need tens of seconds each.
"""
import sys, traceback, urllib.parse
from playwright.sync_api import sync_playwright
ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
CHROME = "/opt/pw-browsers/chromium" if __import__("os").path.exists("/opt/pw-browsers/chromium") else None

MARK_JS = """
(specs) => {
  for (const [sel, label, shape] of specs) {
    const el = document.querySelector(sel);
    if (!el) { console.error('mark: no ' + sel); continue; }
    const r = el.getBoundingClientRect();
    const d = document.createElement('div');
    d.className = 'kt-doc-mark';
    const p = 5;
    Object.assign(d.style, {position: 'absolute', zIndex: 100000, pointerEvents: 'none',
      left: (r.left + scrollX - p) + 'px', top: (r.top + scrollY - p) + 'px',
      width: (r.width + 2 * p) + 'px', height: (r.height + 2 * p) + 'px',
      border: '3px solid #ff5722', borderRadius: shape === 'round' ? '999px' : '9px',
      boxShadow: '0 0 0 2px rgba(255,255,255,0.85), 0 0 12px rgba(255,87,34,0.45)'});
    document.body.appendChild(d);
    if (label) {
      const b = document.createElement('div');
      b.className = 'kt-doc-mark';
      b.textContent = label;
      Object.assign(b.style, {position: 'absolute', zIndex: 100001, pointerEvents: 'none',
        left: (r.left + scrollX - p - 13) + 'px', top: (r.top + scrollY - p - 13) + 'px',
        minWidth: '24px', height: '24px', padding: '0 4px', borderRadius: '12px', boxSizing: 'border-box',
        background: '#ff5722', color: '#fff', font: 'bold 14px/24px system-ui, sans-serif',
        textAlign: 'center', boxShadow: '0 0 0 2px #fff'});
      document.body.appendChild(b);
    }
  }
}
"""

BOX_JS = """
(sels) => {
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9, n = 0;
  for (const sel of sels) {
    const el = document.querySelector(sel);
    if (!el) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    n++;
    x0 = Math.min(x0, r.left + scrollX); y0 = Math.min(y0, r.top + scrollY);
    x1 = Math.max(x1, r.right + scrollX); y1 = Math.max(y1, r.bottom + scrollY);
  }
  return n ? [x0, y0, x1, y1] : null;
}
"""


def mark(page, specs):
    page.evaluate(MARK_JS, [[s[0], s[1] if len(s) > 1 else "", s[2] if len(s) > 2 else ""] for s in specs])


def unmark(page):
    page.evaluate("() => document.querySelectorAll('.kt-doc-mark').forEach(e => e.remove())")


def crop(page, path, region, marks=(), pad=14, max_h=None, min_w=None):
    """Screenshot the box around the `region` selectors, with `marks` drawn."""
    box = page.evaluate(BOX_JS, list(region))
    if not box:
        raise RuntimeError(f"nothing visible for {region}")
    x0, y0, x1, y1 = box
    if marks:   # keep every mark and its badge (13 px up and left of the outline) inside
        mb = page.evaluate(BOX_JS, [m[0] for m in marks])
        if mb:
            x0, y0 = min(x0, mb[0] - 20), min(y0, mb[1] - 20)
            x1, y1 = max(x1, mb[2] + 8), max(y1, mb[3] + 8)
    if min_w and x1 - x0 < min_w:
        x1 = x0 + min_w
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
    x1, y1 = x1 + pad, y1 + pad
    if max_h:
        y1 = min(y1, y0 + max_h)
    width = page.evaluate("() => document.documentElement.scrollWidth")
    x1 = min(x1, width)
    if marks:
        mark(page, marks)
    page.screenshot(path=path, clip={"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
                    full_page=True, animations="disabled")
    if marks:
        unmark(page)
    return path


def go_step(page, step, wait=600):
    page.click(f'#steps button[data-step="{step}"]')
    page.wait_for_timeout(wait)

PROJ = sys.argv[1]
OUT = sys.argv[2]
ONLY = set(sys.argv[3:])
URL = "http://127.0.0.1:8765/?open=" + urllib.parse.quote(PROJ)


def shot(name, fn):
    if ONLY and name not in ONLY:
        return
    try:
        fn()
        print("ok  ", name)
    except Exception:
        print("FAIL", name)
        traceback.print_exc()
        try:
            unmark(pg)
        except Exception:
            pass


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=ARGS) if CHROME else p.chromium.launch(args=ARGS)
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2,
                        color_scheme="light")
    pg = ctx.new_page()
    errs = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(URL, wait_until="networkidle")
    pg.wait_for_timeout(4000)
    f = lambda n: f"{OUT}/{n}.png"

    # --- the step list (Start page)
    # without the tool list at its foot, which differs from computer to computer
    shot("steps_nav", lambda: crop(pg, f("steps_nav"), ["#steps > button", "#steps .setbtn"], pad=8))

    # --- 1 Board
    def board_open():
        go_step(pg, 1)
        crop(pg, f("board_open"), ["#pathInput", "#openBtn", "#boardCards"],
             marks=[("#browseBtn", "1"), ("#openBtn", "2")])
    shot("board_open", board_open)

    def board_browse():
        go_step(pg, 1)
        pg.click("#browseBtn")
        pg.wait_for_timeout(1500)
        crop(pg, f("board_browse"), ["#browseModal .modalbox"], pad=2, max_h=300)
        pg.click("#fbClose")
        pg.wait_for_timeout(300)
    shot("board_browse", board_browse)

    def board_3d():
        go_step(pg, 1)
        pg.click('#v1Seg button[data-v="3d"]')
        pg.wait_for_timeout(4000)
        crop(pg, f("board_3d"), [".box:has(#v1Seg)"], marks=[('#v1Seg button[data-v="3d"]', "")], pad=6)
        pg.click('#v1Seg button[data-v="2d"]')
    shot("board_3d", board_3d)

    # --- 2 Heat sources
    def sources():
        go_step(pg, 2, 2500)
        crop(pg, f("sources_pick"), [".box:has(#v2Seg)"],
             marks=[("#refFilter", "1"), ("#addMatching", "")], pad=6)
        crop(pg, f("sources_card"), ['#srcList .src[data-i="0"]'],
             marks=[('#srcList .src[data-i="0"] label:has(input[data-k="power"])', "2")], pad=6, max_h=430)
    shot("sources", sources)

    # --- 2 Heat sources, the tab for currents: the project needs currents and one Check copper
    def currents():
        go_step(pg, 2, 2500)
        pg.click('#srcSeg button[data-tab="cu"]')
        pg.wait_for_timeout(4000)
        if not pg.query_selector("#cuBox .src.cu.act"):
            pg.click("#cuBox .src.cu .tog")
            pg.wait_for_timeout(1000)
        crop(pg, f("sources_current"), [".box:has(#v2Seg)", ".box:has(#srcSeg)"],
             marks=[('#srcSeg button[data-tab="cu"]', "1"), ("#cuBox .src.cu", "2"), ("#cuCheck", "3")], pad=2, max_h=900)
    shot("currents", currents)

    # --- 6 Boundary conditions (internal step 4)
    def bcs():
        go_step(pg, 4, 1500)
        crop(pg, f("bc_presets"), [".box:has([data-preset])", ".box:has(#bcList)"],
             marks=[('[data-preset="air"]', "1"), ("#addBc", "2")], pad=8)
    shot("bcs", bcs)

    # --- 7 Mesh (internal step 5)
    def mesh():
        go_step(pg, 5, 1500)
        crop(pg, f("mesh_sizes"), [".box:has(#mAutoAll)"],
             marks=[("#mAutoAll", "1"), ("#meshBtn", "2")], pad=8)
        # 3D painted preview
        pg.click('#mpSeg button:has-text("3D")')
        pg.wait_for_timeout(1000)
        pg.wait_for_timeout(40000)
        crop(pg, f("mesh_preview"), [".box:has(#mpSeg)"], marks=[('#mpSeg button:last-child', '')], pad=6)
    shot("mesh", mesh)

    # --- 8 Solve (internal step 6)
    def solve():
        go_step(pg, 6, 1500)
        crop(pg, f("solve_run"), [".box:has(#studySeg)"],
             marks=[("#studySeg", "1"), ("#caseName", "2"), ("#solveBtn", "3")], pad=8)
    shot("solve", solve)

    # --- 9 Results (internal step 7)
    def results():
        go_step(pg, 7, 1500)
        pg.wait_for_timeout(15000)
        crop(pg, f("results_top"), ["#caseSel", "#resCards", ".box:has(#viewSeg)"],
             marks=[("#caseSel", "1"), ("#viewSeg", "2")], pad=8)
        pg.click('#viewSeg button:has-text("3D")')
        pg.wait_for_timeout(20000)
        crop(pg, f("results_3d"), [".box:has(#viewSeg)"], pad=6)
        pg.click('#viewSeg button:has-text("Top")')
    shot("results", results)

    # --- 9 Results of a case solved with currents (the one that opens first)
    def results_current():
        go_step(pg, 7, 1500)
        pg.wait_for_timeout(8000)
        pg.click('#qtySeg button[data-q="J"]')
        pg.wait_for_timeout(4000)
        crop(pg, f("results_current"), [".box:has(#viewSeg)"],
             marks=[("#qtySeg", "1"), ("#cuResLayers", "2")], pad=6)
        crop(pg, f("results_copper"), ["#cuRes"], pad=6)
        pg.click('#qtySeg button[data-q="T"]')
    shot("results_current", results_current)

    # --- 4 Materials (internal 3) and 5 Vias (internal 10)
    def materials():
        go_step(pg, 3, 4000)
        crop(pg, f("materials_stack"), [".box:has(#v3Seg)"], pad=6)
    shot("materials", materials)

    def vias():
        go_step(pg, 10, 4000)
        crop(pg, f("vias_model"), [".box:has(#viaModelBox)"], pad=6)
    shot("vias", vias)

    # --- 9 Results, more views: cross-section, h map, heat paths
    def results_more():
        go_step(pg, 7, 1500)
        pg.wait_for_timeout(15000)
        pg.click('#viewSeg button[data-view="slice"]')
        pg.wait_for_timeout(8000)
        crop(pg, f("results_section"), [".box:has(#viewSeg)"],
             marks=[('#viewSeg button[data-view="slice"]', "1"), ("#sliceSrc", "2"), ("#sliceAx", "3")], pad=6)
        pg.click('#viewSeg button[data-view="h"]')
        pg.wait_for_timeout(20000)
        crop(pg, f("results_hmap"), [".box:has(#viewSeg)"], marks=[("#viewH", "")], pad=6)
        pg.click('#viewSeg button[data-view="top"]')
        pg.click("#anaBtns button:has-text('Heat paths')")
        pg.wait_for_timeout(1000)
        pg.click(".anaRun")
        pg.wait_for_timeout(60000)
        crop(pg, f("results_heatpaths"), [".box:has(#anaBtns)"],
             marks=[('#anaBtns button[data-k="heatpaths"]', "1")], pad=8, max_h=1300)
    shot("results_more", results_more)

    # --- 6 Boundary conditions: a fan (changes the project's airflow; run on a copy)
    def bc_fan():
        go_step(pg, 4, 1500)
        pg.click('#airMode button[data-mode="fan"]')
        pg.wait_for_timeout(2500)
        crop(pg, f("bc_fan"), [".box:has(#airMode)"],
             marks=[('#airMode button[data-mode="fan"]', "1"), ("#airMethod", "2"), ("#airSpeed", "3")],
             pad=8, max_h=268)
        pg.click('#airMode button[data-mode="off"]')
        pg.wait_for_timeout(1000)
    shot("bc_fan", bc_fan)

    # --- Settings (internal 11) and the tool check at the bottom left
    def settings():
        go_step(pg, 11, 1500)
        crop(pg, f("settings_experimental"), [".box:has(#featList)"], pad=6)
    shot("settings", settings)

    # --- 3 Part models (internal 9): changes the project, so last
    def parts():
        go_step(pg, 9, 1500)
        pg.click('#pmList [data-ref="U1"]')
        pg.wait_for_timeout(800)
        pg.click('#pmMode button[data-m="step"]')
        pg.wait_for_timeout(60000)
        crop(pg, f("parts_model"), ["#pmMain"], marks=[('#pmMode button[data-m="step"]', "1")], pad=8,
             max_h=900)
    shot("parts", parts)

    # --- The voxel method: run these on a copy of the buck example switched to
    # Board › Method › Voxel grid, with a solved case named "voxel" (see the
    # docstring); voxel_air switches the fan on, so it comes last.
    def board_method():
        pg.set_viewport_size({"width": 1000, "height": 900})     # a narrower card: its text fills the shot
        go_step(pg, 1, 1500)
        crop(pg, f("board_method"), ["#methodBox .box"],
             marks=[('#methodSeg button[data-m="voxel"]', "1"), ("#methodBox p[data-keep] b", "")], pad=8)
        pg.set_viewport_size({"width": 1440, "height": 900})
    shot("board_method", board_method)

    def gv_part(ref):
        opts = pg.eval_on_selector_all("#gvJump option", "os => os.map(o => [o.value, o.textContent])")
        pg.select_option("#gvJump", [v for v, t in opts if t.startswith(ref + " ")][0])
        pg.wait_for_timeout(5000)

    def voxel_grid():
        go_step(pg, 5, 8000)
        pg.click("#gvAutoWhy details.gvwhy summary")
        pg.wait_for_timeout(500)
        crop(pg, f("voxel_sizes"), [".box:has(#gridSizes)", ".box:has(#gridStats)"],
             marks=[("label:has(#gvAuto)", "1"), ("#gvAutoWhy details.gvwhy summary", "2"), ("#gvCheckBtn", "3")],
             pad=8)
        pg.click("#gvAutoWhy details.gvwhy summary")
        gv_part("Q2")                    # zoom to Q2, then down to the F.Cu layer
        gv_part("F.Cu")
        crop(pg, f("voxel_planes"), [".gridview"],
             marks=[("#gvAx", "1"), ("#gvPos", "2"), ("#gvJump", "3")], pad=6)
        pg.click('#gvAx button[data-ax="y"]')
        pg.wait_for_timeout(5000)
        crop(pg, f("voxel_section"), [".gridview .gvplane"], pad=4)
        pg.click('#gvAx button[data-ax="z"]')
    shot("voxel_grid", voxel_grid)

    def solve_voxel():
        go_step(pg, 6, 1500)
        crop(pg, f("solve_voxel"), [".box:has(#studySeg)"],
             marks=[("#voxSolver", "1"), ("#gridChkRow td:nth-child(2)", "2"), ("#solveBtn", "3")], pad=8)
    shot("solve_voxel", solve_voxel)

    def results_voxel():
        go_step(pg, 7, 1500)
        pg.select_option("#caseSel", "voxel")
        pg.wait_for_timeout(15000)
        pg.click('#viewSeg button[data-view="slice"]')
        pg.wait_for_timeout(8000)
        crop(pg, f("results_voxel_section"), [".box:has(#viewSeg)"], pad=6)
        pg.click('#viewSeg button[data-view="top"]')
    shot("results_voxel", results_voxel)

    def voxel_air():
        go_step(pg, 4, 1500)
        pg.click('#airMode button[data-mode="fan"]')
        pg.wait_for_timeout(2500)
        crop(pg, f("bc_fan_voxel"), [".box:has(#airMode)"],
             marks=[('#airMode button[data-mode="fan"]', "1")], pad=8, max_h=345)
        go_step(pg, 5, 10000)
        gv_part("Q2")
        pg.click('#gvAx button[data-ax="y"]')
        pg.wait_for_timeout(6000)
        crop(pg, f("voxel_air"), [".gridview"], pad=6)
        go_step(pg, 4, 1500)
        pg.click('#airMode button[data-mode="off"]')
        pg.wait_for_timeout(1500)
    shot("voxel_air", voxel_air)

    print("errors:", errs[:10])
    b.close()
