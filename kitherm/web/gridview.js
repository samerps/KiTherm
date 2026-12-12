// Voxel grid step (step 7 of a voxel project): cell sizes, the grid's size, and
// three linked planes through the grid (openEMS style): a z plane seen from
// above and two sections, each cell painted with what fills it and the cell
// faces drawn over it. The server rasterises the project as the solve will
// (api voxel_grid, kitherm/voxel/gridview.py) and sends one plane at a time.
const GV_COL = ["#ffffff", "#5f8f6b", "#c8834a", "#ec008c", "#a3a3a3", "#ea580c"];   // kitherm/preview.py COLORS
const GV_SEL = { x: "#2563eb", y: "#059669", z: "#dc2626" };
const GV = { G: null, key: "", k: 0, j: 0, i: 0, ex: 0, planes: {}, views: {}, seq: 0, timer: null };
const GV_SIZES = [["cell_mm", "Cell size", "0.2", "0.05", "in the board's plane (x and y)"],
  ["dz_dielectric_mm", "Dielectric cells", "0.2", "0.05", "the most a cell spans in z inside a dielectric layer"],
  ["dz_part_mm", "Cells in the parts", "0.1", "0.05", "their height inside the heat-source bodies and 3D part models"]];

function renderGrid() {
  const p = S.proj, v = p.voxel || {};
  $("#gridSizes").innerHTML = GV_SIZES.map(([k, l, ph, st, h]) =>
    `<tr><td>${l}</td><td><input type="number" step="${st}" min="0" data-vx="${k}" value="${v[k] ?? ""}" placeholder="${ph}" class="short"> mm</td><td class="hint">${h}</td></tr>`).join("");
  $$("#gridSizes [data-vx]").forEach((i) => (i.onchange = () => {
    const x = parseFloat(i.value);
    const nv = Object.assign({}, p.voxel || {});
    nv[i.dataset.vx] = x > 0 ? x : undefined;
    p.voxel = Object.values(nv).some((y) => y !== undefined) ? nv : undefined;
    changed(); gvLoad();
  }));
  $("#gvLegend").innerHTML = ["nothing (air)", "laminate", "copper", "via", "solder / attach", "part"].map((n, c) =>
    `<span><i style="background:${GV_COL[c]}"></i>${n}</span>`).join("");
  gvWire();
  gvLoad();
}

async function gvLoad() {
  const seq = ++GV.seq;
  $("#gridStats").textContent = "Making the grid…";
  let G;
  try { G = await api("voxel_grid", { project: S.proj, project_path: S.path }); }
  catch (e) { if (seq === GV.seq) $("#gridStats").innerHTML = `<span class="warnc">${esc(e.message)}</span>`; return; }
  if (seq !== GV.seq) return;
  const first = !GV.G;
  const sameShape = GV.G && GV.G.stats.nx === G.stats.nx && GV.G.stats.ny === G.stats.ny && GV.G.stats.nz === G.stats.nz;
  GV.G = G; GV.planes = {}; GV.key = seq + ":";
  const st = G.stats, nx = st.nx, ny = st.ny, nz = st.nz;
  if (first || !sameShape) {
    const top = G.levels[G.levels.length - 1];
    GV.k = top ? top.k0 : nz - 1;
    const hot = G.parts[0];
    GV.i = hot ? Math.round((hot.i[0] + hot.i[1]) / 2) : nx >> 1;
    GV.j = hot ? Math.round((hot.j[0] + hot.j[1]) / 2) : ny >> 1;
    GV.views = {};
  }
  GV.k = Math.min(GV.k, nz - 1); GV.j = Math.min(GV.j, ny - 1); GV.i = Math.min(GV.i, nx - 1);
  $("#gvK").max = nz - 1; $("#gvJ").max = ny - 1; $("#gvI").max = nx - 1;
  $("#gvK").value = GV.k; $("#gvJ").value = GV.j; $("#gvI").value = GV.i;
  const r = (a, d = 3) => `${+a[0].toFixed(d)}–${+a[1].toFixed(d)} mm`;
  const M = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(2)} M` : `${(n / 1e3).toFixed(0)} k`;
  const gi = (S.env && S.env.voxel) || {};
  const vt = (G.via_types || []).map((t) => `<tr><td>${t.count} × ${fmt(t.drill, 2)} mm ${t.pth ? "plated hole" : "via"}</td><td>${fmt(t.k, 1)} W/mK</td><td class="hint">${esc(t.model)}</td></tr>`).join("");
  $("#gridStats").innerHTML = `<table>
<tr><td>Cells</td><td><b>${nx} × ${ny} × ${nz} = ${M(st.cells)}</b></td><td class="hint">${M(st.active)} hold material and are solved</td></tr>
<tr><td>Cell sizes</td><td>x ${r(st.dx)}, y ${r(st.dy)}</td><td class="hint">z ${r(st.dz)}</td></tr>
<tr><td>Memory</td><td>about ${st.memory_MB >= 1000 ? (st.memory_MB / 1000).toFixed(1) + " GB" : st.memory_MB + " MB"}</td><td class="hint">GPU and host together (1.2 GB for 3.15 M cells measured)</td></tr>
<tr><td>GPU</td><td>${gi.available ? esc(gi.device || "Metal") : `<span class="warnc">none usable here</span>`}</td><td class="hint">${gi.available ? "the solve runs here" : esc(gi.why || "")}</td></tr>
</table>` + (vt ? `<p class="hint" style="margin:.5em 0 .2em">Vias and plated holes on the grid (Vias step):</p><table>${vt}</table>` : "") +
    `<p class="hint">Grid made in ${fmt(st.seconds, 1)} s.</p>`;
  const opts = [`<option value="">layer or part…</option>`];
  G.levels.filter((l) => l.type === "copper").slice().reverse().forEach((l) => opts.push(`<option value="L${l.k0}">${esc(l.name)} (copper)</option>`));
  G.parts.forEach((pt, n) => opts.push(`<option value="P${n}">${esc(pt.ref)} (part)</option>`));
  $("#gvJump").innerHTML = opts.join("");
  gvLabels(); gvDrawAll(); gvFetchAll();
}

function gvPlaneKey(ax, n) { return `${GV.key}${ax}${n}`; }
async function gvFetch(ax, n) {
  const key = gvPlaneKey(ax, n);
  if (GV.planes[key]) return GV.planes[key];
  const r = await api("voxel_grid", { project: S.proj, project_path: S.path, plane: { ax, index: n } });
  const bin = atob(r.data), a = new Uint8Array(bin.length);
  for (let q = 0; q < bin.length; q++) a[q] = bin.charCodeAt(q);
  return (GV.planes[key] = { rows: r.rows, cols: r.cols, a });
}
function gvFetchAll() {
  clearTimeout(GV.timer);
  GV.timer = setTimeout(async () => {
    try { await Promise.all([gvFetch("z", GV.k), gvFetch("y", GV.j), gvFetch("x", GV.i)]); } catch (e) { return; }
    gvLabels(); gvDrawAll();
  }, 40);
}

// ---- geometry of each view: u (across) and v (up) face lists, in mm (sections: z stretched)
function gvEx() {
  const G = GV.G, c = $("#gvY");
  if (GV.ex > 0) return GV.ex;
  const W = G.xf[G.xf.length - 1] - G.xf[0], Hz = G.zf[G.zf.length - 1] - G.zf[0];
  const ratio = (c.clientHeight || 170) / (c.clientWidth || 600);
  return Math.max(1, Math.round(0.9 * ratio * W / Hz));
}
function gvAxes(view) {
  const G = GV.G;
  if (view === "top") return { u: G.xf, v: G.yf, ax: "z", n: GV.k };
  const ex = gvEx(), z = G.zf.map((t) => t * ex);
  return view === "y" ? { u: G.xf, v: z, ax: "y", n: GV.j } : { u: G.yf, v: z, ax: "x", n: GV.i };
}
function gvCanvas(view) { return $({ top: "#gvTop", y: "#gvY", x: "#gvX" }[view]); }
function gvXform(view) {
  const c = gvCanvas(view), A = gvAxes(view), W = c.clientWidth, H = c.clientHeight;
  const u0 = A.u[0], u1 = A.u[A.u.length - 1], v0 = A.v[0], v1 = A.v[A.v.length - 1];
  const s0 = 0.96 * Math.min(W / (u1 - u0), H / (v1 - v0));
  const vw = GV.views[view] || (GV.views[view] = { z: 1, cu: (u0 + u1) / 2, cv: (v0 + v1) / 2 });
  const s = s0 * vw.z;
  return { s, W, H, px: (u) => W / 2 + (u - vw.cu) * s, py: (v) => H / 2 - (v - vw.cv) * s,
           iu: (x) => vw.cu + (x - W / 2) / s, iv: (y) => vw.cv - (y - H / 2) / s, vw, A };
}
const gvFind = (f, x) => { let lo = 0, hi = f.length - 2; if (x < f[0] || x > f[f.length - 1]) return -1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (f[m] <= x) lo = m; else hi = m - 1; } return lo; };

function gvDraw(view) {
  const G = GV.G, c = gvCanvas(view);
  if (!G || !c || !c.clientWidth) return;
  const dpr = window.devicePixelRatio || 1;
  c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr;
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, c.clientWidth, c.clientHeight);
  const T = gvXform(view), A = T.A, u = A.u, v = A.v;
  const P = GV.planes[gvPlaneKey(A.ax, A.n)];
  // cells (runs of one class along a row)
  if (P) {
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
  // cell faces: every line once the cells are 3 px or more on screen, lighter when denser
  const ux0 = T.px(u[0]), ux1 = T.px(u[u.length - 1]), vy0 = T.py(v[0]), vy1 = T.py(v[v.length - 1]);
  const lines = (f, horiz) => {
    const p = f.map((t) => (horiz ? T.py(t) : T.px(t)));
    for (let q = 0; q < p.length; q++) {
      const gap = Math.min(Math.abs(p[q] - (p[q - 1] ?? -1e9)), Math.abs((p[q + 1] ?? 1e9) - p[q]));
      if (gap < 1.2 && q % Math.ceil(3 / Math.max(gap, 0.05)) !== 0 && q !== 0 && q !== p.length - 1) continue;
      g.strokeStyle = gap >= 4 ? "rgba(25,30,40,.45)" : gap >= 2 ? "rgba(25,30,40,.28)" : "rgba(25,30,40,.16)";
      g.beginPath();
      if (horiz) { g.moveTo(ux0, p[q] + 0.5); g.lineTo(ux1, p[q] + 0.5); } else { g.moveTo(p[q] + 0.5, vy0); g.lineTo(p[q] + 0.5, vy1); }
      g.stroke();
    }
  };
  g.lineWidth = 1;
  lines(u, false); lines(v, true);
  // where the other planes cut this one
  const mark = (col, horiz, a, b) => {
    g.fillStyle = col; g.globalAlpha = 0.25;
    if (horiz) g.fillRect(ux0, Math.min(a, b), ux1 - ux0, Math.max(1.5, Math.abs(b - a)));
    else g.fillRect(Math.min(a, b), Math.min(vy0, vy1), Math.max(1.5, Math.abs(b - a)), Math.abs(vy0 - vy1));
    g.globalAlpha = 1; g.strokeStyle = col; g.lineWidth = 1.5; g.beginPath();
    const m = (a + b) / 2;
    if (horiz) { g.moveTo(ux0, m); g.lineTo(ux1, m); } else { g.moveTo(m, vy0); g.lineTo(m, vy1); }
    g.stroke(); g.lineWidth = 1;
  };
  if (view === "top") { mark(GV_SEL.x, false, T.px(G.xf[GV.i]), T.px(G.xf[GV.i + 1])); mark(GV_SEL.y, true, T.py(G.yf[GV.j]), T.py(G.yf[GV.j + 1])); }
  else {
    mark(GV_SEL.z, true, T.py(v[GV.k]), T.py(v[GV.k + 1]));
    if (view === "y") mark(GV_SEL.x, false, T.px(G.xf[GV.i]), T.px(G.xf[GV.i + 1]));
    else mark(GV_SEL.y, false, T.px(G.yf[GV.j]), T.px(G.yf[GV.j + 1]));
  }
  const tag = view === "top" ? "z plane, seen from above" : `${view === "y" ? "section at y" : "section at x"}, height × ${gvEx()}`;
  g.font = "11px system-ui";
  g.fillStyle = "rgba(255,255,255,.85)"; g.fillRect(2, 2, g.measureText(tag).width + 10, 16);
  g.fillStyle = "#444"; g.fillText(tag, 7, 14);
}
function gvDrawAll() { ["top", "y", "x"].forEach(gvDraw); }

function gvHas(ax, n, cls) { const P = GV.planes[gvPlaneKey(ax, n)]; return !!P && P.a.includes(cls); }
function gvLabels() {
  const G = GV.G; if (!G) return;
  const lev = G.levels.find((l) => GV.k >= l.k0 && GV.k < l.k1);
  const part = G.parts.filter((p) => GV.k >= p.k[0] && GV.k <= p.k[1]).map((p) => p.ref);
  const zc = (G.zf[GV.k] + G.zf[GV.k + 1]) / 2, z0 = G.levels.length ? G.levels[0].z0 : 0;
  const fr = G.frame || { cx: 0, cy: 0 };
  $("#gvKl").textContent = `cell row ${GV.k + 1} of ${G.stats.nz}, z ${fmt(zc - z0, 3)} mm: ` +
    (lev ? lev.name : part.length ? "parts " + part.join(", ") : gvHas("z", GV.k, 4) ? "solder / attach layer"
      : zc < z0 ? "below the board" : "above the board");
  $("#gvJl").textContent = `y ${fmt(fr.cy - (G.yf[GV.j] + G.yf[GV.j + 1]) / 2, 2)} mm (board)`;
  $("#gvIl").textContent = `x ${fmt(fr.cx + (G.xf[GV.i] + G.xf[GV.i + 1]) / 2, 2)} mm (board)`;
}

function gvWire() {
  if (GV.wired) return;
  GV.wired = true;
  const set = (id, key) => ($(id).oninput = () => { GV[key] = +$(id).value; gvLabels(); gvDrawAll(); gvFetchAll(); });
  set("#gvK", "k"); set("#gvJ", "j"); set("#gvI", "i");
  $("#gvEx").onchange = () => { GV.ex = +$("#gvEx").value; GV.views.y = GV.views.x = null; gvDrawAll(); };
  $("#gvJump").onchange = (e) => {
    const s = e.target.value, G = GV.G; e.target.value = "";
    if (!s || !G) return;
    if (s[0] === "L") GV.k = +s.slice(1);
    else {
      const p = G.parts[+s.slice(1)];
      GV.k = p.side === "bottom" ? p.k[1] : p.k[0]; GV.i = (p.i[0] + p.i[1]) >> 1; GV.j = (p.j[0] + p.j[1]) >> 1;
      const w = G.xf[p.i[1] + 1] - G.xf[p.i[0]], h = G.yf[p.j[1] + 1] - G.yf[p.j[0]];
      const c = gvCanvas("top"), W = G.xf[G.xf.length - 1] - G.xf[0], H = G.yf[G.yf.length - 1] - G.yf[0];
      const s0 = Math.min(c.clientWidth / W, c.clientHeight / H), s1 = Math.min(c.clientWidth / (4 * w), c.clientHeight / (4 * h));
      GV.views.top = { z: Math.max(1, s1 / s0), cu: (G.xf[p.i[0]] + G.xf[p.i[1] + 1]) / 2, cv: (G.yf[p.j[0]] + G.yf[p.j[1] + 1]) / 2 };
      for (const v of ["y", "x"]) {
        const T = gvXform(v), cu = v === "y" ? GV.views.top.cu : GV.views.top.cv;
        GV.views[v] = { z: Math.max(1, GV.views.top.z / 2), cu, cv: T.vw.cv };
      }
    }
    $("#gvK").value = GV.k; $("#gvJ").value = GV.j; $("#gvI").value = GV.i;
    gvLabels(); gvDrawAll(); gvFetchAll();
  };
  const CLS = ["nothing", "laminate", "copper", "via", "solder / attach", "part"];
  for (const view of ["top", "y", "x"]) {
    const c = gvCanvas(view);
    let drag = null;
    c.onwheel = (e) => {
      if (!GV.G) return;
      e.preventDefault();
      const T = gvXform(view), r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const u = T.iu(mx), v = T.iv(my), f = Math.exp(-e.deltaY * 0.0015);
      T.vw.z = Math.min(400, Math.max(0.5, T.vw.z * f));
      const T2 = gvXform(view);
      T.vw.cu += u - T2.iu(mx); T.vw.cv += v - T2.iv(my);
      gvDraw(view);
    };
    c.onpointerdown = (e) => { drag = { x: e.clientX, y: e.clientY, moved: false }; c.setPointerCapture(e.pointerId); };
    c.onpointermove = (e) => {
      if (!GV.G) return;
      const T = gvXform(view), r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      if (drag && (drag.moved || Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 3)) {
        T.vw.cu -= (e.clientX - drag.x) / T.s; T.vw.cv += (e.clientY - drag.y) / T.s;
        drag.x = e.clientX; drag.y = e.clientY; drag.moved = true; gvDraw(view); return;
      }
      const a = gvFind(T.A.u, T.iu(mx)), b = gvFind(T.A.v, T.iv(my)), P = GV.planes[gvPlaneKey(T.A.ax, T.A.n)];
      if (a < 0 || b < 0 || !P) { $("#gvHover").textContent = ""; return; }
      const G = GV.G, cls = CLS[P.a[b * P.cols + a]];
      const du = T.A.u[a + 1] - T.A.u[a], dv = view === "top" ? G.yf[b + 1] - G.yf[b] : G.zf[b + 1] - G.zf[b];
      $("#gvHover").textContent = `${cls} · cell ${fmt(du, 3)} × ${fmt(dv, 3)} mm` + (view === "top" ? "" : ` (${view === "y" ? "x" : "y"} × z)`);
    };
    c.onpointerup = (e) => {
      const d = drag; drag = null;
      if (!d || d.moved || !GV.G) return;
      const T = gvXform(view), r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const a = gvFind(T.A.u, T.iu(mx)), b = gvFind(T.A.v, T.iv(my));
      if (a < 0 || b < 0) return;
      if (view === "top") { GV.i = a; GV.j = b; }
      else { GV.k = b; if (view === "y") GV.i = a; else GV.j = a; }
      $("#gvK").value = GV.k; $("#gvJ").value = GV.j; $("#gvI").value = GV.i;
      gvLabels(); gvDrawAll(); gvFetchAll();
    };
    c.onpointerleave = () => ($("#gvHover").textContent = "");
    c.ondblclick = () => { GV.views[view] = null; gvDraw(view); };
  }
  window.addEventListener("resize", () => { if (S.step === 5 && isVoxel()) gvDrawAll(); });
}
