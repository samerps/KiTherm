// Voxel grid step (step 7 of a voxel project): cell sizes, the grid's size, and
// the grid itself (openEMS style): one plane at a time (a z plane seen from
// above, or a section at y or at x; buttons switch), each cell painted with
// what fills it and the cell faces drawn over it, next to an isometric 3D view
// of the board that shows where the three planes are. The server rasterises
// the project as the solve will (api voxel_grid, kitherm/voxel/gridview.py)
// and sends one plane at a time. Zoom as in the other viewers (KT_ZOOM:
// Ctrl/⌘ + wheel or pinch, or a plain wheel if Settings › Appearance says so).
// With the air simulated (Boundary conditions › Airflow) the step shows the air run's grid: the air
// box around the board, its cells from the Airflow card, the parts in the air's way (gridview.py).
// The grid follows the board file: saved again in KiCad while the step is on show, the board and
// the grid are fetched again (gvWatch).
const GV_COL = ["#ffffff", "#5f8f6b", "#c8834a", "#ec008c", "#a3a3a3", "#ea580c", "#bcdcf5", "#6f7f9c"];   // kitherm/preview.py COLORS; air, obstacle
const GV_CLS = ["nothing", "laminate", "copper", "via", "solder / attach", "part", "air", "part in the air's way"];
const GV_SEL = { x: "#2563eb", y: "#059669", z: "#dc2626" };
const GV = { G: null, key: "", ax: "z", k: 0, j: 0, i: 0, ex: 0, planes: {}, views: {}, seq: 0, timer: null, iso: null };
// with the air simulated: the air run's own sizes (also on the Airflow card; kitherm/voxel/air.py DEFAULTS)
const GV_AIR_SIZES = [["air_cell_mm", "Air cells near the board", "0.8", "0.1", "the cell size in the board's plane, near the board, with the air simulated (also on the Airflow card); the air cells grow to 4 mm far from it"],
  ["air_dz_part_mm", "Air cells in the parts", "0.5", "0.05", "the cells' height inside the heat-source bodies, with the air simulated"]];
const GV_SIZES = [["cell_mm", "Cell size", "0.2", "0.05", "in the board's plane (x and y), away from the heat sources. Auto: from the board (below)"],
  ["cell_part_mm", "Cells under the parts", "", "0.05", "in the board's plane under each heat source and its pads (and 1 mm around); the cells grow from this size to the cell size away from them. Empty: the cell size everywhere"],
  ["dz_dielectric_mm", "Dielectric cells", "0.2", "0.05", "the most a cell spans in z inside a dielectric layer"],
  ["dz_part_mm", "Cells in the parts", "0.1", "0.05", "their height inside the heat-source bodies and 3D part models, next to each flat face"],
  ["dz_part_max_mm", "Tallest part cells", "", "0.1", "part cells grow from the size above, away from the flat faces, up to this. Empty: no growth"]];
// the in-plane cell size is automatic unless the project sets a number (kitherm/voxel/autosize.py)
const gvIsAuto = (v) => v === undefined || v === null || v === "" || v === 0 || (typeof v === "string" && v.trim().toLowerCase() === "auto");

function renderGrid() {
  const p = S.proj, v = p.voxel || {}, air = gvAir();
  const auto = gvIsAuto(v.cell_mm), aval = GV.G && GV.G.auto && !GV.G.auto.error ? GV.G.auto.cell_mm : null;
  const about = $("#gvAbout");
  if (about && GV.about == null) GV.about = about.innerHTML;
  if (about) about.innerHTML = air
    ? `With the air simulated (Boundary conditions › Airflow) the board, its parts and the air around it are one grid: the box the air flows through, with these cells near the board, growing to 4 mm far from it. The other cell sizes (cell size, dielectric and part cells) are for runs without the air, and the grid check is too. The grid is made again with every solve, so there is nothing to build here.`
    : GV.about;
  $("#gridSizes").innerHTML = air
    ? GV_AIR_SIZES.map(([k, l, ph, st, h]) => `<tr><td>${l}</td><td><input type="number" step="${st}" min="0" data-vx="${k}" value="${v[k] ?? ""}" placeholder="${ph}" class="short"> mm</td><td class="hint">${h}</td></tr>`).join("")
    : GV_SIZES.map(([k, l, ph, st, h]) => k === "cell_mm"
    ? `<tr><td>${l}</td><td><label class="chk"><input type="checkbox" id="gvAuto"${auto ? " checked" : ""}> auto</label> <input type="number" step="${st}" min="0" data-vx="${k}" value="${auto ? "" : v[k]}" placeholder="${auto ? (aval ?? "auto") : ph}" class="short"${auto ? " disabled" : ""}> mm</td><td class="hint">${h}</td></tr>`
    : `<tr><td>${l}</td><td><input type="number" step="${st}" min="0" data-vx="${k}" value="${v[k] ?? ""}" placeholder="${ph}" class="short"> mm</td><td class="hint">${h}</td></tr>`).join("");
  const setVx = (k, x) => {
    const nv = Object.assign({}, p.voxel || {});
    nv[k] = x;
    p.voxel = Object.values(nv).some((y) => y !== undefined) ? nv : undefined;
  };
  $$("#gridSizes [data-vx]").forEach((i) => (i.onchange = () => {
    const x = parseFloat(i.value);
    setVx(i.dataset.vx, x > 0 ? x : undefined);
    changed(); gvLoad();
  }));
  if ($("#gvAuto")) $("#gvAuto").onchange = (e) => {           // off: start from the automatic size, as a number to edit
    const a = GV.G && GV.G.auto && !GV.G.auto.error ? GV.G.auto.cell_mm : 0.2;
    setVx("cell_mm", e.target.checked ? undefined : a);
    changed(); renderGrid();
  };
  gvLegend(air);
  gvWire();
  gvLoad();
}
// the air is simulated (Airflow on): the grid is the air run's (kitherm/voxel/gridview.py)
const gvAir = () => !!(S.proj && (S.proj.airflow || {}).enabled);
function gvLegend(air) {
  const items = air ? [[6, "air"], [1, "laminate"], [2, "copper"], [3, "via"], [4, "solder / attach"], [5, "part"], [7, "part in the air's way (no air, no heat)"]]
    : [[0, "nothing (air, not solved)"], [1, "laminate"], [2, "copper"], [3, "via"], [4, "solder / attach"], [5, "part"]];
  $("#gvLegend").innerHTML = items.map(([c, n]) => `<span><i style="background:${c ? GV_COL[c] : "var(--inset)"}"></i>${n}</span>`).join("");
}

// the automatic size: what it picked and why, what it looked at, the cell budget
function gvAutoShow(G) {
  const el = $("#gvAutoWhy"), a = G.auto;
  if (!el) return;
  if (!a) { el.innerHTML = ""; return; }
  if (G.air) {                   // the air run's grid: its own cell size (the Airflow card's), not the automatic one
    el.innerHTML = `<p class="hint">Without the air, the cell size would be ${a.error ? "worked out from the board" : `${+a.cell_mm} mm${a.on ? " (automatic)" : ""}`}; with it, the cells near the board are ${+G.air.cell_mm} mm.</p>`;
    return;
  }
  if (a.error) { el.innerHTML = `<p class="warnc">The automatic cell size could not be worked out: ${esc(a.error)}</p>`; return; }
  const inp = $('#gridSizes [data-vx="cell_mm"]');
  if (inp && a.on) inp.placeholder = a.cell_mm;
  const M = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)} M` : `${Math.round(n / 1e3)} k`;
  const R = a.rule || {};
  const head = a.on
    ? `<b>Automatic: ${+a.cell_mm} mm.</b> ${esc(a.why.charAt(0).toUpperCase() + a.why.slice(1))}.`
    : `The automatic size would be ${+a.cell_mm} mm (${esc(a.why)}); this project sets its own.`;
  const co = a.coarsened ? `<p class="warnc">The board asks for ${fmt(a.coarsened.from_mm, 3)} mm, but that grid would hold ${M(a.coarsened.cells)} cells, more than this GPU can hold (${M(a.max_cells)}), so the cells were made ${fmt(a.cell_mm, 3)} mm. Cells under the parts keep fine cells where they matter.</p>` : "";
  const ob = a.over_budget ? `<p class="warnc">Even at ${fmt(a.cell_mm, 3)} mm the grid holds ${M(a.cells)} cells, over this GPU's ${M(a.max_cells)}: crop the region (Materials &amp; geometry) or use cells under the parts with a larger cell size.</p>` : "";
  const rows = a.features.slice().sort((x, y) => x.cell_mm - y.cell_mm).map((f) =>
    `<tr${f.ref === a.driver && Math.abs(f.cell_mm - Math.min(...a.features.map((g) => g.cell_mm))) < 1e-9 ? ' class="on"' : ""}><td>${esc(f.ref)}</td><td>${f.kind === "source" ? "its body, smaller side" : "copper the heat must pass"}</td><td>${fmt(f.width_mm, 3)} mm</td><td>≤ ${fmt(f.cell_mm, 3)} mm</td></tr>`).join("");
  el.innerHTML = `<p>${head}</p>${co}${ob}<details class="gvwhy"><summary>How it is chosen</summary>
<p class="hint">At most ${R.cells_across} cells across the narrowest copper the heat must pass through within ${R.margin_mm} mm of each heat source (a track leaving its pad, thermal-relief spokes, a narrow neck, or the pad itself; copper beside a wider path does not count), and ${R.cells_per_source} cells across each source's smaller side; the smallest of these, rounded down to a common size and kept within ${R.min_mm}–${R.max_mm} mm. If that grid would not fit the GPU (${M(a.max_cells)} cells: ${esc(a.max_cells_why)}), the cells grow until it fits.</p>
<table class="form"><tr><th>Part</th><th>Looked at</th><th>Width</th><th>Asks for</th></tr>${rows}</table></details>`;
}

// Check this cell size: the case on cells x 1.5, x 1 and x 0.75 (kitherm/voxel/refine.check)
async function gvCheckShow(retry = 1) {
  const el = $("#gvCheck");
  if (!el || !S.path) return;
  let r = null;
  const cs = S.proj.case || "baseline";
  try {
    const l = await api("cases", undefined, { project: S.path });
    if ((l.cases || []).some((c) => c.case === cs && c.solved)) r = await api("result", undefined, { project: S.path, case: cs });
  } catch (e) {                  // the project file being saved just then: once more
    if (retry > 0) setTimeout(() => gvCheckShow(retry - 1), 1000);
    return;
  }
  const c = r && r.grid_check;
  if (!c) { el.innerHTML = ""; return; }
  const now = GV.G && GV.G.settings ? GV.G.settings.cell_mm : null;
  const stale = now != null && Math.abs(now - c.cell_mm) > 1e-9;
  const [f0, f1] = c.factors;
  const rows = c.sources.map((s) => `<tr><td>${esc(s.ref)}</td><td>${fmt(s.T_coarse, 2)}</td><td><b>${fmt(s.T, 2)}</b></td><td>${fmt(s.T_fine, 2)}</td>` +
    `<td class="${s.ok ? "" : "warnc"}">${-s.error_K >= 0 ? "+" : ""}${fmt(-s.error_K, 2)} K (${-s.error_pct >= 0 ? "+" : ""}${fmt(-s.error_pct, 1)} %)${s.steady ? "" : " *"}</td></tr>`).join("");
  el.innerHTML = `<p>${c.ok ? `<b>Fine enough:</b> the finer grid moves every source's Tmax by ${+c.tol_pct} % of its rise or less`
    : `<b class="warnc">Too coarse:</b> the finer grid moves at least one source's Tmax by more than ${+c.tol_pct} % of its rise`} (checked at ${+c.cell_mm} mm${c.auto ? ", automatic" : ""}, ${fmt(c.seconds, 0)} s).` +
    (stale ? ` <span class="warnc">The cell size is now ${fmt(now, 3)} mm: check again.</span>` : "") + `</p>
<table class="form"><tr><th>Source</th><th>Tmax °C, cells × ${f0}</th><th>× 1</th><th>× ${f1}</th><th>Finer grid moves it</th></tr>${rows}</table>` +
    (c.sources.some((s) => !s.steady) ? `<p class="hint">* the three grids jump rather than settle: copper edges fall on one side of a cell face or the other. The change is about the size of the error left.</p>` : "") +
    (c.ok ? "" : `<p class="hint">Make the cell size smaller (untick auto), or set cells under the parts, and check again.</p>`);
}

async function gvLoad() {
  const seq = ++GV.seq;
  GV.loading = true;
  $("#gridStats").textContent = "Making the grid…";
  let G;
  try { G = await api("voxel_grid", { project: S.proj, project_path: S.path }); }
  catch (e) { if (seq === GV.seq) { GV.loading = false; $("#gridStats").innerHTML = `<span class="warnc">${esc(e.message)}</span>`; } return; }
  if (seq !== GV.seq) return;
  GV.loading = false;
  const first = !GV.G, old = GV.G;
  // the grid's extent changed (the air box on or off, another board outline): views fit it again
  const ext = (H) => [H.xf[0], H.xf[H.xf.length - 1], H.yf[0], H.yf[H.yf.length - 1], H.zf[0], H.zf[H.zf.length - 1]];
  const moved = !first && ext(old).some((v, n) => Math.abs(v - ext(G)[n]) > 1e-3 * Math.max(1, Math.abs(v)));
  const boardNote = GV.boardNote; GV.boardNote = false;
  const mid = (f, n) => (f[n] + f[n + 1]) / 2;
  const at = (f, x) => Math.max(0, Math.min(f.length - 2, gvFind(f, Math.min(Math.max(x, f[0]), f[f.length - 1]))));
  GV.G = G; GV.planes = {}; GV.key = seq + ":";
  const st = G.stats, nx = st.nx, ny = st.ny, nz = st.nz;
  if (!first) {                  // a new grid (other cell sizes): the planes stay where they were, in mm; the zoom stays
    const zb0 = old.levels.length ? old.levels[0].z0 : 0, zb1 = G.levels.length ? G.levels[0].z0 : 0;
    GV.i = at(G.xf, mid(old.xf, GV.i)); GV.j = at(G.yf, mid(old.yf, GV.j)); GV.k = at(G.zf, mid(old.zf, GV.k) - zb0 + zb1);
    if (moved) GV.views = {};
  } else {
    const top = G.levels[G.levels.length - 1];
    GV.k = top ? top.k0 : nz - 1;
    const hot = G.parts[0];
    GV.i = hot ? Math.round((hot.i[0] + hot.i[1]) / 2) : nx >> 1;
    GV.j = hot ? Math.round((hot.j[0] + hot.j[1]) / 2) : ny >> 1;
    GV.views = {};
  }
  GV.k = Math.min(GV.k, nz - 1); GV.j = Math.min(GV.j, ny - 1); GV.i = Math.min(GV.i, nx - 1);
  const r = (a, d = 3) => `${+a[0].toFixed(d)}–${+a[1].toFixed(d)} mm`;
  const M = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(2)} M` : `${(n / 1e3).toFixed(0)} k`;
  const gi = (S.env && S.env.voxel) || {};
  const vt = (G.via_types || []).map((t) => `<tr><td>${t.count} × ${fmt(t.drill, 2)} mm ${t.pth ? "hole in a footprint" : "via"}</td><td>${fmt(t.k, 1)} W/mK</td><td class="hint">${esc(t.model)}</td></tr>`).join("");
  const au = G.auto && !G.auto.error ? G.auto : null, A = G.air;
  $("#gridStats").innerHTML = `<table>
<tr><td>Cells</td><td><b>${nx} × ${ny} × ${nz} = ${M(st.cells)}</b></td><td class="hint">${A ? `${M(st.active)} board and parts, the rest air: all solved` : `${M(st.active)} hold material and are solved`}</td></tr>` +
  (au && !A ? `<tr><td>GPU budget</td><td${st.cells > au.max_cells ? ' class="warnc"' : ""}>${M(au.max_cells)}${st.cells > au.max_cells ? ": this grid is larger" : ""}</td><td class="hint">${esc(au.max_cells_why)}</td></tr>` : "") + `
<tr><td>Cell sizes</td><td>x ${r(st.dx)}, y ${r(st.dy)}</td><td class="hint">z ${r(st.dz)}</td></tr>` +
  (A ? `<tr><td>Air box</td><td>${fmt(A.box[1] - A.box[0], 0)} × ${fmt(A.box[3] - A.box[2], 0)} × ${fmt(A.box[5] - A.box[4], 0)} mm</td><td class="hint">${A.inlet ? `the air comes in at the ${esc(A.inlet)} side` : "still air, open on every side"}${A.buoyancy ? ", with buoyancy" : ""} (Airflow card)</td></tr>
<tr><td>Air</td><td>${M(A.cells)} cells</td><td class="hint">${A.obstacle_cells ? `${M(A.obstacle_cells)} taken by ${G.obstacles.length} part${G.obstacles.length === 1 ? "" : "s"} in the air's way` : "no parts in the air's way"}</td></tr>`
    : `<tr><td>Memory</td><td>about ${st.memory_MB >= 1000 ? (st.memory_MB / 1000).toFixed(1) + " GB" : st.memory_MB + " MB"}</td><td class="hint">GPU and host together (1.2 GB for 3.15 M cells measured)</td></tr>`) + `
<tr><td>GPU</td><td>${gi.available ? esc(gi.device || "Metal") : `<span class="warnc">none usable here</span>`}</td><td class="hint">${gi.available ? "the solve runs here" : esc(gi.why || "")}</td></tr>
</table>` + (vt ? `<p class="hint" style="margin:.5em 0 .2em">Vias and plated holes on the grid (Vias step):</p><table>${vt}</table>` : "") +
    `<p class="hint">Grid made in ${fmt(st.seconds, 1)} s${A ? " (the air run's grid)" : ""}.${boardNote ? " The board file changed: board and grid made again." : ""}</p>`;
  const opts = [`<option value="">layer or part…</option>`];
  G.levels.filter((l) => l.type === "copper").slice().reverse().forEach((l) => opts.push(`<option value="L${l.k0}">${esc(l.name)} (copper)</option>`));
  G.parts.forEach((pt, n) => opts.push(`<option value="P${n}">${esc(pt.ref)} (part)</option>`));
  (G.obstacles || []).forEach((pt, n) => opts.push(`<option value="O${n}">${esc(pt.ref)} (in the air's way)</option>`));
  $("#gvJump").innerHTML = opts.join("");
  gvLegend(!!A);
  gvAutoShow(G);
  gvCheckShow();                 // after the grid: the project file is saved by now
  gvSlider(); gvLabels(); gvDraw(); gvFetch1(); gvIso(true, first || moved);
}

const GV_N = { z: "k", y: "j", x: "i" };
const gvCount = (ax) => ({ z: GV.G.stats.nz, y: GV.G.stats.ny, x: GV.G.stats.nx }[ax]);
function gvSlider() {
  const e = $("#gvPos");
  e.max = gvCount(GV.ax) - 1; e.value = GV[GV_N[GV.ax]];
  $$("#gvAx button").forEach((b) => b.classList.toggle("on", b.dataset.ax === GV.ax));
}
function gvPlaneKey(ax, n) { return `${GV.key}${ax}${n}`; }
async function gvFetch(ax, n) {
  const key = gvPlaneKey(ax, n);
  if (GV.planes[key]) return GV.planes[key];
  const r = await api("voxel_grid", { project: S.proj, project_path: S.path, plane: { ax, index: n }, key: GV.G.key });
  if (r.stale) {                 // the project or the board file changed since this grid: make it again
    if (!GV.loading) gvLoad();
    throw new Error("the grid changed");
  }
  if (key !== gvPlaneKey(ax, n)) throw new Error("the grid changed");
  const bin = atob(r.data), a = new Uint8Array(bin.length);
  for (let q = 0; q < bin.length; q++) a[q] = bin.charCodeAt(q);
  return (GV.planes[key] = { rows: r.rows, cols: r.cols, a });
}
function gvFetch1() {          // the plane on show (and the z plane, for its label)
  clearTimeout(GV.timer);
  GV.timer = setTimeout(async () => {
    try { await Promise.all([gvFetch(GV.ax, GV[GV_N[GV.ax]]), gvFetch("z", GV.k)]); } catch (e) { return; }
    gvLabels(); gvDraw();
  }, 40);
}

// ---- the plane view: u (across) and v (up) face lists, in mm (sections: z stretched)
function gvEx() {
  const G = GV.G, c = $("#gvCan");
  if (GV.ex > 0) return GV.ex;
  const W = G.xf[G.xf.length - 1] - G.xf[0], Hz = G.zf[G.zf.length - 1] - G.zf[0];
  const ratio = (c.clientHeight || 400) / (c.clientWidth || 600);
  return Math.max(1, Math.min(20, Math.round(0.5 * ratio * W / Hz)));
}
function gvAxes() {
  const G = GV.G, ax = GV.ax;
  if (ax === "z") return { u: G.xf, v: G.yf, ax, n: GV.k };
  const ex = gvEx(), z = G.zf.map((t) => t * ex);
  return ax === "y" ? { u: G.xf, v: z, ax, n: GV.j } : { u: G.yf, v: z, ax, n: GV.i };
}
function gvXform() {
  const c = $("#gvCan"), A = gvAxes(), W = c.clientWidth, H = c.clientHeight;
  const u0 = A.u[0], u1 = A.u[A.u.length - 1], v0 = A.v[0], v1 = A.v[A.v.length - 1];
  const s0 = 0.96 * Math.min(W / (u1 - u0), H / (v1 - v0));
  const vw = GV.views[A.ax] || (GV.views[A.ax] = { z: 1, cu: (u0 + u1) / 2, cv: (v0 + v1) / 2 });
  const s = s0 * vw.z;
  return { s, W, H, px: (u) => W / 2 + (u - vw.cu) * s, py: (v) => H / 2 - (v - vw.cv) * s,
           iu: (x) => vw.cu + (x - W / 2) / s, iv: (y) => vw.cv - (y - H / 2) / s, vw, A };
}
const gvFind = (f, x) => { let lo = 0, hi = f.length - 2; if (x < f[0] || x > f[f.length - 1]) return -1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (f[m] <= x) lo = m; else hi = m - 1; } return lo; };

function gvDraw() {
  const G = GV.G, c = $("#gvCan");
  if (!G || !c || !c.clientWidth) return;
  const dpr = window.devicePixelRatio || 1;
  c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr;
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, c.clientWidth, c.clientHeight);
  const css = getComputedStyle(document.documentElement);
  const ink = gvRGB(css.getPropertyValue("--ink")) || [25, 30, 40], panel = css.getPropertyValue("--panel").trim() || "#fff";
  const lineCol = (a) => `rgba(${ink[0]},${ink[1]},${ink[2]},${a})`;
  const T = gvXform(), A = T.A, u = A.u, v = A.v, view = A.ax;
  const P = GV.planes[gvPlaneKey(A.ax, A.n)];
  if (P) {                     // cells, as runs of one class along a row
    for (let r = 0; r < P.rows; r++) {
      const y0 = T.py(v[r]), y1 = T.py(v[r + 1]);
      if (Math.max(y0, y1) < 0 || Math.min(y0, y1) > T.H) continue;
      let c0 = 0;
      for (let cc = 1; cc <= P.cols; cc++) {
        const k = P.a[r * P.cols + c0];
        if (cc < P.cols && P.a[r * P.cols + cc] === k) continue;
        if (k) { g.fillStyle = GV_COL[k]; const x0 = T.px(u[c0]), x1 = T.px(u[cc]); g.fillRect(x0, y1, x1 - x0, y0 - y1); }
        c0 = cc;
      }
    }
  }
  // cell faces: lighter where they crowd, thinned out below ~1 px apart
  const ux0 = T.px(u[0]), ux1 = T.px(u[u.length - 1]), vy0 = T.py(v[0]), vy1 = T.py(v[v.length - 1]);
  const lines = (f, horiz) => {
    const p = f.map((t) => (horiz ? T.py(t) : T.px(t)));
    for (let q = 0; q < p.length; q++) {
      const gap = Math.min(Math.abs(p[q] - (p[q - 1] ?? -1e9)), Math.abs((p[q + 1] ?? 1e9) - p[q]));
      if (gap < 1.2 && q % Math.ceil(3 / Math.max(gap, 0.05)) !== 0 && q !== 0 && q !== p.length - 1) continue;
      g.strokeStyle = lineCol(gap >= 4 ? 0.45 : gap >= 2 ? 0.28 : 0.16);
      g.beginPath();
      if (horiz) { g.moveTo(ux0, p[q] + 0.5); g.lineTo(ux1, p[q] + 0.5); } else { g.moveTo(p[q] + 0.5, vy0); g.lineTo(p[q] + 0.5, vy1); }
      g.stroke();
    }
  };
  g.lineWidth = 1;
  lines(u, false); lines(v, true);
  const mark = (col, horiz, a, b) => {           // where another plane cuts this one
    g.fillStyle = col; g.globalAlpha = 0.25;
    if (horiz) g.fillRect(ux0, Math.min(a, b), ux1 - ux0, Math.max(1.5, Math.abs(b - a)));
    else g.fillRect(Math.min(a, b), Math.min(vy0, vy1), Math.max(1.5, Math.abs(b - a)), Math.abs(vy0 - vy1));
    g.globalAlpha = 1; g.strokeStyle = col; g.lineWidth = 1.5; g.beginPath();
    const m = (a + b) / 2;
    if (horiz) { g.moveTo(ux0, m); g.lineTo(ux1, m); } else { g.moveTo(m, vy0); g.lineTo(m, vy1); }
    g.stroke(); g.lineWidth = 1;
  };
  if (view === "z") { mark(GV_SEL.x, false, T.px(G.xf[GV.i]), T.px(G.xf[GV.i + 1])); mark(GV_SEL.y, true, T.py(G.yf[GV.j]), T.py(G.yf[GV.j + 1])); }
  else {
    mark(GV_SEL.z, true, T.py(v[GV.k]), T.py(v[GV.k + 1]));
    if (view === "y") mark(GV_SEL.x, false, T.px(G.xf[GV.i]), T.px(G.xf[GV.i + 1]));
    else mark(GV_SEL.y, false, T.px(G.yf[GV.j]), T.px(G.yf[GV.j + 1]));
  }
  // part names where a part's cells meet this plane
  g.font = "600 11px system-ui"; g.textAlign = "center"; g.textBaseline = "middle";
  for (const p of G.parts.concat(G.obstacles || [])) {        // heat sources, and the parts in the air's way
    let cu, cv, inPlane;
    if (view === "z") { inPlane = GV.k >= p.k[0] - 1 && GV.k <= p.k[1] + 1; cu = (G.xf[p.i[0]] + G.xf[p.i[1] + 1]) / 2; cv = (G.yf[p.j[0]] + G.yf[p.j[1] + 1]) / 2; }
    else {
      const n = view === "y" ? GV.j : GV.i, r = view === "y" ? p.j : p.i, f = view === "y" ? G.xf : G.yf, q = view === "y" ? p.i : p.j;
      inPlane = n >= r[0] && n <= r[1]; cu = (f[q[0]] + f[q[1] + 1]) / 2; cv = v[p.side === "bottom" ? p.k[0] : p.k[1] + 1];
    }
    if (!inPlane) continue;
    const x = T.px(cu), y = T.py(cv) + (view === "z" ? 0 : p.side === "bottom" ? 9 : -9);
    if (x < 0 || x > T.W || y < 0 || y > T.H) continue;
    const w = g.measureText(p.ref).width + 8;
    g.fillStyle = panel; g.globalAlpha = 0.85; g.fillRect(x - w / 2, y - 8, w, 16); g.globalAlpha = 1;
    g.fillStyle = css.getPropertyValue("--ink").trim() || "#1d2330"; g.fillText(p.ref, x, y);
  }
  g.textAlign = "start"; g.textBaseline = "alphabetic";
  const tag = view === "z" ? "z plane, seen from above (x right, y up)" : `${view === "y" ? "section at y (x across, z up)" : "section at x (y across, z up)"}, height × ${gvEx()}`;
  g.font = "11px system-ui";
  g.fillStyle = panel; g.globalAlpha = 0.85; g.fillRect(2, 2, g.measureText(tag).width + 10, 16); g.globalAlpha = 1;
  g.fillStyle = css.getPropertyValue("--muted").trim() || "#444"; g.fillText(tag, 7, 14);
}

function gvRGB(h) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec((h || "").trim());
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : null;
}
function gvHas(ax, n, cls) { const P = GV.planes[gvPlaneKey(ax, n)]; return !!P && P.a.includes(cls); }
function gvLabels() {
  const G = GV.G; if (!G) return;
  const lev = G.levels.find((l) => GV.k >= l.k0 && GV.k < l.k1);
  const part = G.parts.concat(G.obstacles || []).filter((p) => GV.k >= p.k[0] && GV.k <= p.k[1]).map((p) => p.ref);
  const zc = (G.zf[GV.k] + G.zf[GV.k + 1]) / 2, z0 = G.levels.length ? G.levels[0].z0 : 0;
  const fr = G.frame || { cx: 0, cy: 0 };
  const L = {
    z: `z ${fmt(zc - z0, 3)} mm (row ${GV.k + 1} of ${G.stats.nz}): ` + (lev ? lev.name : part.length ? "parts " + part.join(", ")
      : gvHas("z", GV.k, 4) ? "solder / attach layer" : zc < z0 ? "below the board" : "above the board"),
    y: `y ${fmt(fr.cy - (G.yf[GV.j] + G.yf[GV.j + 1]) / 2, 2)} mm`,
    x: `x ${fmt(fr.cx + (G.xf[GV.i] + G.xf[GV.i + 1]) / 2, 2)} mm`,
  };
  $("#gvPosL").textContent = L[GV.ax];
  $("#gvAll").innerHTML = ["z", "y", "x"].map((a) => `<span class="gvsw gv${a}"></span>${esc(L[a])}`).join(" &nbsp; ") + " &nbsp; (x, y in board coordinates as in KiCad; z up from the board's underside)";
}
function gvMoved() { gvSlider(); gvLabels(); gvDraw(); gvFetch1(); gvIsoPlanes(); }

// ---- isometric 3D view: the board (as in the other steps) and the three planes
async function gvIso(rebuild, refit = rebuild) {
  const el = $("#v3dGrid"), G = GV.G;
  if (!el || !G || !el.clientWidth || !S.data?.board) return;
  const V = await v3();
  const vw = await viewer("v3dGrid", { onPick: (ref) => { if (String(ref).startsWith("gvplane:")) { GV.ax = ref.slice(8); gvMoved(); } } });
  if (rebuild || !GV.iso || GV.iso.vw !== vw) {
    const T = V.THREE;
    const board = V.boardScene(withBodies(S.data.board), { netKeep: netKeep(), zScale: 1, explode: 0, showParts: true, partFilter: (f) => (GV.extraRefs || []).includes(f.ref),
      sources: sourceMap(V), dimOthers: true, sourceLabels: true, stepParts: pmBoardParts(), obstacles: GV.obst?.map });
    // the board see-through so the planes show inside it; heat sources solid, the other parts
    // light (the opacity slider still applies); parts give up their pick ref so a click
    // reaches the plane behind them
    const srcRefs = new Set(S.proj.sources.map((x) => x.ref));
    const partOf = (o) => { for (let q = o; q; q = q.parent) if (q.userData && q.userData.ref) return q.userData.ref; return null; };
    const kinds = [];
    board.traverse((o) => { if (o.material && !o.userData.obstacleFill && !o.userData.obstacleEdge) kinds.push([o, partOf(o)]); });   // obstacles keep the Results look
    for (const [o, ref] of kinds) {
      const fade = ref ? (srcRefs.has(ref) ? 1.25 : 0.95) : 0.45;
      for (const m of [].concat(o.material)) { m.userData.fade = fade; m.depthWrite = fade >= 1; }
    }
    board.traverse((o) => { if (o.userData && o.userData.ref) { o.userData.part = o.userData.ref; delete o.userData.ref; } });
    const root = new T.Group();
    root.add(board);
    const planes = {};
    for (const a of ["z", "y", "x"]) {
      const m = new T.Mesh(new T.PlaneGeometry(1, 1), new T.MeshBasicMaterial({ color: GV_SEL[a], transparent: true, opacity: 0.25, side: T.DoubleSide, depthWrite: false }));
      const e = new T.LineSegments(new T.EdgesGeometry(new T.PlaneGeometry(1, 1)), new T.LineBasicMaterial({ color: GV_SEL[a], depthTest: false }));
      e.renderOrder = 2;
      m.userData.ref = "gvplane:" + a;                       // a click on a plane shows it
      const g = new T.Group(); g.add(m); g.add(e); g.userData.noFit = true;
      root.add(g); planes[a] = { g, m };
    }
    if (G.air) {                 // the air box's edges (the grid's extent); the board stays the focus, as in Results
      const zb = G.levels.length ? G.levels[0].z0 : 0, x0 = G.xf[0], x1 = G.xf[G.xf.length - 1], y0 = G.yf[0], y1 = G.yf[G.yf.length - 1];
      const z0 = G.zf[0] - zb, z1 = G.zf[G.zf.length - 1] - zb;
      const bx = new T.LineSegments(new T.EdgesGeometry(new T.BoxGeometry(x1 - x0, z1 - z0, y1 - y0)), new T.LineBasicMaterial({ color: "#5b9bd5" }));
      bx.position.set((x0 + x1) / 2, (z0 + z1) / 2, -(y0 + y1) / 2); bx.userData.noFit = true;
      root.add(bx);
    }
    GV.iso = { vw, root, planes };
    gvIsoPlanes(false);
    vw.show(root, { refit: refit || !vw._shown, view: new T.Vector3(1.0, 0.9, 1.3) }); vw._shown = true;
    pmEnsureBoardParts(() => gvIso(true));
    gvObstacles();
  } else gvIsoPlanes();
}
// heat sources always; other parts only when listed in GV.extraRefs (the airflow
// obstacles fill it, PR 49), then gvIso(true, false) rebuilds the view
// with the airflow simulated, the parts in the air's way (the air run's own list: height,
// exclusions and minimum height applied; server api_airbox) join the heat sources in 3D
async function gvObstacles() {
  const a = S.proj.airflow || {};
  const on = !!a.enabled && (a.obstacles || {}).enabled !== false;
  const key = on ? JSON.stringify([S.path, a.obstacles || {}, S.proj.sources.map((x) => x.ref), S.data?.board_stamp]) : "";
  if ((GV.obst?.key || "") === key) return;
  let map = null;
  if (on) {
    try {
      const r = await api("airbox", { project: S.proj, project_path: S.path });
      map = new Map((r.obstacles || []).map((o) => [o.ref, +o.height_mm]));
    } catch (e) { map = null; }
  }
  GV.obst = { key, map };
  GV.extraRefs = map ? [...map.keys()] : [];
  if (GV.iso) gvIso(true, false);
}
// three.js frame (view3d.js): X = KiCad x - cx, Z = KiCad y - cy, Y = height above the board's underside
function gvIsoPlanes(draw = true) {
  const I = GV.iso, G = GV.G;
  if (!I || !G) return;
  const zb = G.levels.length ? G.levels[0].z0 : 0;
  const x0 = G.xf[0], x1 = G.xf[G.xf.length - 1], y0 = G.yf[0], y1 = G.yf[G.yf.length - 1];
  const z0 = G.zf[0] - zb, z1 = G.zf[G.zf.length - 1] - zb;
  const mid = (f, n) => (f[n] + f[n + 1]) / 2;
  const set = (a, pos, rot, sx, sy) => { const g = I.planes[a].g; g.position.set(...pos); g.rotation.set(...rot); g.scale.set(sx, sy, 1);
    I.planes[a].m.material.opacity = a === GV.ax ? 0.28 : 0.14; };
  set("z", [(x0 + x1) / 2, mid(G.zf, GV.k) - zb, -(y0 + y1) / 2], [-Math.PI / 2, 0, 0], x1 - x0, y1 - y0);
  set("y", [(x0 + x1) / 2, (z0 + z1) / 2, -mid(G.yf, GV.j)], [0, 0, 0], x1 - x0, z1 - z0);
  set("x", [mid(G.xf, GV.i), (z0 + z1) / 2, -(y0 + y1) / 2], [0, Math.PI / 2, 0], y1 - y0, z1 - z0);
  if (draw) I.vw.render();
}

function gvWire() {
  const air = !!(S.proj.airflow || {}).enabled;
  $("#gvCheckBtn").disabled = air || !!S.polling;
  $("#gvCheckBtn").title = air ? "With the air simulated the grid is not checked yet: turn the airflow off to check the board's grid" : "";
  if (GV.wired) return;
  GV.wired = true;
  $("#gvCheckBtn").onclick = () => startJob("gridcheck");
  $$("#gvAx button").forEach((b) => (b.onclick = () => { GV.ax = b.dataset.ax; gvMoved(); }));
  $("#gvPos").oninput = () => { GV[GV_N[GV.ax]] = +$("#gvPos").value; gvMoved(); };
  $("#gvEx").onchange = () => { GV.ex = +$("#gvEx").value; GV.views.y = GV.views.x = null; gvDraw(); };
  $("#gvJump").onchange = (e) => {
    const s = e.target.value, G = GV.G; e.target.value = "";
    if (!s || !G) return;
    if (s[0] === "L") { GV.k = +s.slice(1); GV.ax = "z"; }
    else {
      const ob = s[0] === "O", p = (ob ? G.obstacles : G.parts)[+s.slice(1)];
      // a heat source: the plane where it meets the board; a part in the air's way: through its middle
      GV.k = ob ? (p.k[0] + p.k[1]) >> 1 : p.side === "bottom" ? p.k[1] : p.k[0]; GV.i = (p.i[0] + p.i[1]) >> 1; GV.j = (p.j[0] + p.j[1]) >> 1;
      const w = G.xf[p.i[1] + 1] - G.xf[p.i[0]], h = G.yf[p.j[1] + 1] - G.yf[p.j[0]];
      const c = $("#gvCan"), W = G.xf[G.xf.length - 1] - G.xf[0], H = G.yf[G.yf.length - 1] - G.yf[0];
      const s0 = Math.min(c.clientWidth / W, c.clientHeight / H), s1 = Math.min(c.clientWidth / (4 * w), c.clientHeight / (4 * h));
      const z = Math.max(1, s1 / s0), cu = (G.xf[p.i[0]] + G.xf[p.i[1] + 1]) / 2, cv = (G.yf[p.j[0]] + G.yf[p.j[1] + 1]) / 2;
      GV.views.z = { z, cu, cv };
      GV.views.y = { z, cu, cv: (G.zf[p.k[0]] + G.zf[p.k[1] + 1]) / 2 * gvEx() };
      GV.views.x = { z, cu: cv, cv: GV.views.y.cv };
    }
    gvMoved();
  };
  const c = $("#gvCan"), wrap = $("#gvWrap");
  const Z = window.KT_ZOOM;
  if (Z) Z.decorate(wrap);
  let drag = null;
  c.addEventListener("wheel", (e) => {
    if (!GV.G) return;
    if (Z && !Z.allowed(e)) { Z.nudge(wrap); return; }          // the page scrolls
    e.preventDefault();
    const T = gvXform(), r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const u = T.iu(mx), v = T.iv(my);
    // follows the amount: a mouse notch (~100 px) about 1.2x, a trackpad pinch's many small events smoothly
    const d = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
    const pinch = e.ctrlKey && e.deltaMode === 0 && Math.abs(e.deltaY) < 50;     // a trackpad pinch: small deltas, ctrlKey set
    T.vw.z = Math.min(400, Math.max(0.5, T.vw.z * Math.min(2, Math.max(0.5, Math.exp(-d * (pinch ? 0.01 : 0.002))))));
    const T2 = gvXform();
    T.vw.cu += u - T2.iu(mx); T.vw.cv += v - T2.iv(my);
    gvDraw();
  }, { passive: false });
  c.onpointerdown = (e) => { drag = { x: e.clientX, y: e.clientY, moved: false }; c.setPointerCapture(e.pointerId); };
  c.onpointermove = (e) => {
    if (!GV.G) return;
    const T = gvXform(), r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    if (drag && (drag.moved || Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 4)) {
      T.vw.cu -= (e.clientX - drag.x) / T.s; T.vw.cv += (e.clientY - drag.y) / T.s;
      drag.x = e.clientX; drag.y = e.clientY; drag.moved = true; c.style.cursor = "grabbing"; gvDraw(); return;
    }
    const a = gvFind(T.A.u, T.iu(mx)), b = gvFind(T.A.v, T.iv(my)), P = GV.planes[gvPlaneKey(T.A.ax, T.A.n)];
    if (a < 0 || b < 0 || !P) { $("#gvHover").textContent = ""; return; }
    const G = GV.G, cls = GV_CLS[P.a[b * P.cols + a]];
    const du = T.A.u[a + 1] - T.A.u[a], dv = GV.ax === "z" ? G.yf[b + 1] - G.yf[b] : G.zf[b + 1] - G.zf[b];
    $("#gvHover").textContent = `${cls} · cell ${fmt(du, 3)} × ${fmt(dv, 3)} mm`;
  };
  c.onpointerup = (e) => {
    const d = drag; drag = null; c.style.cursor = "";
    if (!d || d.moved || !GV.G) return;
    const T = gvXform(), r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const a = gvFind(T.A.u, T.iu(mx)), b = gvFind(T.A.v, T.iv(my));
    if (a < 0 || b < 0) return;
    if (GV.ax === "z") { GV.i = a; GV.j = b; }
    else { GV.k = b; if (GV.ax === "y") GV.i = a; else GV.j = a; }
    gvMoved();
  };
  c.onpointerleave = () => ($("#gvHover").textContent = "");
  c.ondblclick = () => { GV.views[GV.ax] = null; gvDraw(); };
  window.addEventListener("resize", () => { if (S.step === 5 && isVoxel()) gvDraw(); });
}

// The board file saved again (in KiCad) while the step is on show: fetch the board (the 3D view)
// and the grid again. Checked every 2 s while the step is on show and the page visible, and when
// the page gets the focus back (no grid is made for the check: api voxel_grid with stamp).
async function gvWatch() {
  if (GV.watching || GV.loading || S.step !== 5 || !S.proj || !GV.G || document.hidden || !isVoxel()) return;
  GV.watching = true;
  try {
    const st = await api("voxel_grid", { project: S.proj, project_path: S.path, stamp: 1 });
    if (S.step !== 5 || !GV.G || GV.loading) return;
    if (S.data && st.board_stamp && st.board_stamp !== S.data.board_stamp) {
      const b = await api("board", { project: S.proj, project_path: S.path });
      S.data.board = b.board; S.data.board_stamp = b.board_stamp; applyThickness();
      GV.boardNote = true;
      gvLoad();
    } else if (st.key !== GV.G.key) gvLoad();
  } catch (e) { /* the next check tries again */ }
  finally { GV.watching = false; }
}
setInterval(gvWatch, 2000);
window.addEventListener("focus", gvWatch);
document.addEventListener("visibilitychange", gvWatch);
// another project opened: its grid starts afresh (planes at its hottest part, views fitted)
function gvReset() { GV.seq++; GV.G = null; GV.planes = {}; GV.views = {}; GV.loading = false; GV.obst = null; GV.extraRefs = []; }
