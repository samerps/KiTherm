"use strict";
// ---- text size (Settings › Appearance): the UI scales with the window; this multiplies it.
// Remembered per browser (localStorage may be unavailable: then just Auto)
const remPx = () => parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
function applyUiScale(v) {
  const f = parseFloat(v) || 1;
  document.documentElement.style.setProperty("--ui-scale", String(f));
}
(() => {
  let v = "1";
  try { v = localStorage.getItem("kt_ui_scale") || "1"; } catch (e) { /* no storage */ }
  applyUiScale(v);
  const sel = document.getElementById("uiScale");
  if (!sel) return;
  sel.value = [...sel.options].some((o) => o.value === v) ? v : "1";
  sel.onchange = () => {
    applyUiScale(sel.value);
    try { localStorage.setItem("kt_ui_scale", sel.value); } catch (e) { /* no storage */ }
    window.dispatchEvent(new Event("resize"));      // viewers and maps redraw at the new size
  };
})();
// ---- wheel zoom in the viewers (Settings › Appearance): by default the wheel
// zooms only with Ctrl (or ⌘), so a plain wheel over a viewer scrolls the page.
// A Mac trackpad pinch arrives as a wheel event with ctrlKey: it still zooms.
// Shared by the 3D viewers (view3d.js) and the 2D board views (attachPanZoom).
window.KT_ZOOM = (() => {
  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
  const needsCtrl = () => { try { return localStorage.getItem("kt_wheel_zoom") !== "plain"; } catch (e) { return true; } };
  const allowed = (ev) => !needsCtrl() || ev.ctrlKey || ev.metaKey;
  function decorate(el) {                 // the corner note
    if (!el || el.querySelector(":scope > .zoomhint")) return;
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    const h = document.createElement("div");
    h.className = "zoomhint";
    h.textContent = `${mac ? "⌘/Ctrl" : "Ctrl"} + scroll to zoom`;
    el.appendChild(h);
  }
  function nudge(el) {                    // a plain wheel over the view: say how to zoom
    if (!el) return;
    let n = el.querySelector(":scope > .zoomnudge");
    if (!n) {
      n = document.createElement("div");
      n.className = "zoomnudge";
      n.setAttribute("aria-hidden", "true");
      n.textContent = `Hold ${mac ? "⌘ or Ctrl" : "Ctrl"} and scroll to zoom`;
      el.appendChild(n);
    }
    n.classList.add("on");
    clearTimeout(n._t);
    n._t = setTimeout(() => n.classList.remove("on"), 1200);
  }
  return { mac, needsCtrl, allowed, decorate, nudge };
})();
(() => {
  const apply = () => document.body && document.body.classList.toggle("wheel-plain", !window.KT_ZOOM.needsCtrl());
  if (document.body) apply(); else document.addEventListener("DOMContentLoaded", apply);
  const sel = document.getElementById("wheelZoom");
  if (!sel) return;
  sel.value = window.KT_ZOOM.needsCtrl() ? "ctrl" : "plain";
  sel.onchange = () => {
    try { localStorage.setItem("kt_wheel_zoom", sel.value); } catch (e) { /* no storage: Ctrl stays */ }
    apply();
  };
})();
// KiTherm wizard. Plain JS, talks to the local Python server (/api/*).

const S = {
  env: null, data: null, proj: null, path: null, step: 1, side: "top",
  activeBc: 0, view: "3d", sliceAx: "x", jobSince: 0, polling: null,
  result: null, viewData: null, viewRequest: 0, saveTimer: null, tempPalette: "inferno",
};
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v).toFixed(d));
// experimental features (Settings › Experimental; settings.json "features"): off is
// strictly off. Their controls are hidden; a board that uses one shows a notice
// (turn it on, or change the board) and won't mesh or run until one is chosen
const feat = (k) => !!(((S.env || {}).features) || {})[k];
function offInUse() {
  const p = S.proj, out = [];
  if (!p || !S.env) return out;
  const a = p.airflow || {}, g = p.geometry || {};
  const sim = p.method !== "voxel" && !!a.enabled && (a.method === "simulation" || a.method === "frozen");
  if (sim && !feat("airflow_simulation"))
    out.push({ key: "airflow_simulation", what: `the airflow simulation${a.method === "frozen" ? " (saved h)" : ""}${a.buoyancy ? " with buoyancy" : ""}`,
      where: "Boundary conditions › Airflow", fixLabel: "Switch this board to the quick method",
      fix: () => { a.method = "quick"; delete a.buoyancy; } });
  else if (sim && a.method === "simulation" && a.buoyancy && !feat("buoyancy"))
    out.push({ key: "buoyancy", what: "buoyancy in the airflow simulation", where: "Boundary conditions › Airflow",
      fixLabel: "Run this board without buoyancy", fix: () => { delete a.buoyancy; } });
  const ad = (p.solver || {}).adapt || {};
  if (ad.enabled && !feat("adaptive_mesh") && p.method !== "voxel")      // a voxel project's grid check needs no switch
    out.push({ key: "adaptive_mesh", what: "the adaptive mesh", where: "Solve › Adaptive mesh", fixLabel: "Run this board without the adaptive mesh",
      fix: () => { p.solver.adapt = { ...ad, enabled: false }; } });
  if (g.via_mode === "blocks" && !feat("via_blocks"))
    out.push({ key: "via_blocks", what: "dense via arrays as one block", where: "Vias", fixLabel: "Switch to the usual via model",
      fix: () => { delete g.via_mode; } });
  return out;
}
const offText = (o) => `This board uses ${o.what}, an experimental feature that is off in Settings. Turn it on there, or change the board (${o.where}). Until then it won't mesh or run.`;
function offNotice(keys, after) {
  const os = offInUse().filter((o) => keys.includes(o.key));
  return os.map((o) => `<div class="warn offnote">⚠ This board uses <b>${esc(o.what)}</b>, an experimental feature that is off in Settings. ` +
    `Until you choose, it won't mesh or run. <button class="linkbtn toSettings">Turn it on in Settings ›</button> or ` +
    `<button class="linkbtn" data-offfix="${o.key}">${esc(o.fixLabel)}</button></div>`).join("");
}
function wireOffFix(root, after) {
  $$("[data-offfix]", root).forEach((b) => (b.onclick = () => {
    const o = offInUse().find((x) => x.key === b.dataset.offfix);
    if (o) { o.fix(); changed(); after(); }
  }));
}
const toSettings = (t = "Settings ›") => `<a href="#" class="toSettings">${t}</a>`;
document.addEventListener("click", (e) => { const a = e.target.closest && e.target.closest(".toSettings"); if (a) { e.preventDefault(); setStep(11); } });
// the issue count in the save pill: the server's, plus experimental features in use while off
function saveStateShow() {
  if (!S.proj || !S.errors) return;
  const all = [...S.errors, ...offInUse().map(offText)];
  $("#saveState").textContent = all.length ? `saved · ${all.length} issue${all.length > 1 ? "s" : ""}` : "saved";
  $("#saveState").className = "pill " + (all.length ? "muted" : "ok");
  $("#saveState").title = all.join("\n");
}
const BC_COLORS = ["#2563eb", "#0d9488", "#9333ea", "#db2777", "#ca8a04", "#0891b2"];

async function api(name, body, query) {
  const url = "/api/" + name + (query ? "?" + new URLSearchParams(query) : "");
  const r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) { const e = new Error(j.error || r.statusText); e.status = r.status; e.data = j; throw e; }
  return j;
}

// ------------------------------------------------------------------ steps
function setStep(n) {
  if (n > 1 && n !== 11 && !S.proj) return;
  if (n === 3 && S.step !== 3) S.view3 = null;
  S.step = n;
  applyMethod();
  $$(".step").forEach((s) => s.classList.toggle("on", +s.dataset.step === n));
  $$("#steps button").forEach((b) => b.classList.toggle("on", +b.dataset.step === n));
  ({ 1: renderStep1, 2: renderStep2, 3: renderStep3, 10: renderStep10, 4: renderStep4, 5: renderStep5, 6: renderStep6, 7: renderStep7, 9: () => renderStep9(), 11: renderSettings })[n]();
  window.scrollTo(0, 0);
}
// Help & reading › Case studies (docs/decks.json): one link per group under it, with how many decks
const DECK_GROUPS = ["Overview", "Vias", "Packages", "Cooling", "Solver and mesh"];
const groupSlug = (g) => g.toLowerCase().replace(/[^a-z0-9]+/g, "-");
async function renderDeckGroups() {
  const box = $("#deckGroups"); if (!box) return;
  let ds = [];
  try { ds = ((await api("decks", undefined, {})).decks || []).filter((d) => d.present); } catch (e) { /* offline */ }
  const n = (g) => ds.filter((d) => (d.group || "Overview") === g).length;
  box.innerHTML = DECK_GROUPS.filter(n).map((g) =>
    `<a href="decks.html#${groupSlug(g)}" target="_blank" rel="noopener">${esc(g)}<i>${n(g)}</i></a>`).join("");
}
function updateNav() {
  $$("#steps button").forEach((b) => (b.disabled = +b.dataset.step > 1 && +b.dataset.step !== 11 && !S.proj));
  const p = S.proj;
  if (!p) return;
  const done = { 1: true, 2: p.sources.length > 0 || (p.currents || []).length > 0, 9: p.sources.length > 0 && p.sources.every((s) => !s.body_model || s.body_model.enabled === false || (s.body_model.solids || []).length), 3: true, 10: true, 4: p.boundaries.length > 0, 5: isVoxel() || S.data?.mesh?.fresh && !(S.data.mesh.air?.needed && !S.data.mesh.air?.exists), 6: false, 7: false };
  $$("#steps button").forEach((b) => b.classList.toggle("done", !!done[b.dataset.step] && +b.dataset.step !== S.step));
}

// ------------------------------------------------------------------ save
function changed() {
  updateNav();
  if (S.step === 3) draw3d3Soon();
  if (S.step === 2) draw3d2Soon();
  $("#saveState").textContent = "unsaved";
  $("#saveState").className = "pill muted";
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(save, 600);
}
async function save() {
  if (!S.proj) return;
  try {
    const r = await api("save", { project: S.proj, project_path: S.path });
    S.data.mesh = r.mesh;
    S.errors = r.errors;
    saveStateShow();
    updateNav();
    if (S.step === 5 || S.step === 6) showProblems();
  } catch (e) {
    $("#saveState").textContent = "save failed";
    $("#saveState").className = "pill bad";
    $("#saveState").title = e.message;
  }
}

// ------------------------------------------------------------------ env
// Settings › Tool locations › Gmsh: the copy the server loaded, and the one
// the next build will use when the Gmsh nightly switch or a fetch changed it
// (the server loads Gmsh once; builds run in a fresh process)
function showGmshWhere(e) {
  const el = $("#gmshWhere");
  if (!e || !el) return;
  const gnx = e.gmsh_nightly || {}, nx = gnx.next || {};
  const nextGmsh = gnx.on && nx.version && nx.version !== e.gmsh ? `\nNext build: Gmsh ${nx.version} from ${nx.source}`
    : !gnx.on && e.gmsh && /^5\./.test(e.gmsh) ? "\nNext build: the released Gmsh (the Gmsh nightly is off)" : "";
  el.textContent = (e.gmsh ? `Gmsh ${e.gmsh} from ${e.gmsh_where}` : e.gmsh_where) + nextGmsh;
  el.style.color = e.gmsh ? "" : "var(--err)";
  el.style.whiteSpace = "pre-wrap";
}

// ------------------------------------------------------------------ updates
// Settings › Updates and the top-bar notice (server: api_update, update.py)
async function checkUpdate(force) {
  let r;
  try { r = await api("update", undefined, force ? { force: 1, seen: 1 } : { seen: 1 }); }
  catch (e) { $("#updMsg").textContent = e.message; return; }
  S.update = r;
  renderUpdate();
}
function renderUpdate() {
  const r = S.update; if (!r) return;
  const lt = r.latest, inst = r.install || {};
  const pill = $("#updPill");
  pill.classList.toggle("hidden", !r.newer);
  if (r.newer) pill.textContent = `${lt.tag} available`;
  $("#updCheck").checked = !!r.enabled;
  const when = r.checked ? new Date(r.checked * 1000).toLocaleString() : "never";
  $("#updMsg").textContent = !r.enabled && !r.checked ? "off" : r.error && !lt ? `could not reach GitHub (checked ${when})`
    : r.newer ? `${lt.tag} is out (you have ${r.current})` : lt ? `${r.current} is the latest release (checked ${when})` : "";
  let h = "";
  const last = r.last;
  if (last && last.ok === false) h += `<p class="hint" style="color:var(--err)">The update to ${esc(last.tag)} failed (exit code ${esc(String(last.returncode))}); KiTherm ${esc(r.current)} is still installed. Log: <code>${esc(last.log)}</code></p>`;
  else if (last && last.ok) h += `<p class="hint" style="color:var(--ok, #15803d)">Updated to ${esc(last.tag)}.</p>`;
  if (r.newer) {
    h += `<p><b>KiTherm ${esc(lt.tag)}</b>${lt.date ? ` (${esc(lt.date)})` : ""} · <a href="${esc(lt.url)}" target="_blank" rel="noopener">release notes on GitHub ›</a></p>`;
    if (lt.notes) h += `<details><summary>What's new</summary><div class="notes">${esc(lt.notes)}</div></details>`;
    const cmd = (inst.command_text || "").replace("vX.Y.Z", lt.tag);
    h += inst.can_update
      ? `<div class="row tight"><button type="button" id="updGo" class="primary">Update to ${esc(lt.tag)} and restart</button>
         <span class="hint">saves the project, closes KiTherm, installs with uv and starts it again on this board; this page reloads</span></div>`
      : `<p class="hint">KiTherm can't update this copy by itself (${esc(inst.why || "?")}). Run:<br><code class="cmd">${esc(cmd)}</code></p>`;
  }
  $("#updInfo").innerHTML = h;
  const go = $("#updGo"); if (go) go.onclick = () => doUpdate(go);
}
async function doUpdate(btn) {
  const lt = S.update?.latest; if (!lt) return;
  if (!confirm(`Update KiTherm to ${lt.tag}?\n\nKiTherm closes, installs the new version and starts again on this board. This takes about a minute.`)) return;
  btn.disabled = true;
  clearTimeout(S.saveTimer);
  await save();
  const before = S.env?.version_text, path = S.path;
  try { await api("update", { action: "install", project_path: S.path || null }); }
  catch (e) { btn.disabled = false; alert("The update did not start: " + e.message); return; }
  $("#updMsg").textContent = `Updating to ${lt.tag}… this page reloads when KiTherm is back.`;
  document.body.style.cursor = "progress";
  const t0 = Date.now();
  await new Promise((ok) => setTimeout(ok, 3000));
  while (Date.now() - t0 < 5 * 60 * 1000) {
    try {
      const e = await api("env");
      if (e.version_text !== before || Date.now() - t0 > 20000) { location.href = location.pathname + (path ? "?open=" + encodeURIComponent(path) : ""); return; }
    } catch (e) { /* not back yet */ }
    await new Promise((ok) => setTimeout(ok, 2000));
  }
  document.body.style.cursor = "";
  $("#updMsg").textContent = "KiTherm did not come back: start it again, and see ~/.cache/kitherm/update.log.";
}

// the left column's tool list; on a voxel project the GPU leads and the mesh-only tools are dimmed
function renderEnvBox() {
  const e = S.env;
  if (!e || !$("#envBox")) return;
  const vx = isVoxel(), raw = e.voxel || {};
  const gi = vx && S.proj.voxel?.backend === "opencl"
    ? openclInfo()
    : raw;
  const row = (k, ok, v, dim) => `<div${dim ? ' class="envdim" title="used by the mesh method only"' : ""}><span>${k}</span><span class="${dim ? "" : ok ? "ok" : "bad"}" title="${esc(v)}">${dim ? "·" : ok ? "✓" : "✗"} ${esc(String(v).slice(0, 18))}</span></div>`;
  $("#envBox").innerHTML =
    row("Python", !e.py?.advice, e.python) + row("numpy", e.numpy, e.numpy ? "ok" : "not installed") +
    (e.py?.advice ? `<div class="envwarn" title="${esc(e.executable)}">${esc(e.py.advice)}</div>` : "") +
    `<div title="${esc(gi.available ? `the voxel method runs on ${gi.device || "the GPU"}` : gi.why || "")}"><span>${vx && S.proj.voxel?.backend === "opencl" ? "OpenCL" : "GPU"}</span><span class="${gi.available ? "ok" : vx ? "bad" : ""}">${gi.available ? "✓" : vx ? "✗" : "·"} ${esc(String(gi.available ? gi.device || "Metal" : "none usable").slice(0, 18))}</span></div>` +
    row("Gmsh", !!e.gmsh, e.gmsh || "not found — see Settings › Tool locations") +
    row("Elmer", !!e.elmer.mode, e.elmer.mode ? e.elmer.version || "found" : "not found", vx) +
    row("kicad-cli", !!e.kicad_cli?.found, e.kicad_cli?.found ? e.kicad_cli.version : "not found (optional)", vx) +
    row("matplotlib", !!e.matplotlib, e.matplotlib ? "ok" : "optional: report") +
    row("SPARTA", !!e.own?.sparta, e.own?.sparta ? e.own.sparta : "comes with KiTherm: fetched at the start, or Fetch SPARTA below", vx) +
    (e.memory?.total ? row("Memory", true, `${(e.memory.total / 2 ** 30).toFixed(1)} GB, ${(e.memory.available / 2 ** 30).toFixed(1)} free`) : "") +
    (!e.gmsh || (!vx && !e.elmer.mode) || !e.numpy ? `<div><a href="guide.html" target="_blank" rel="noopener">How to install them ›</a></div>` : "");
}

async function loadEnv() {
  try {
    S.env = await api("env");
  } catch (e) {
    $("#envBox").textContent = "server not reachable";
    return;
  }
  const e = S.env;
  $("#verInfo").textContent = e.version_text || "";
  $("#verInfo").title = `version ${e.build?.version} · build ${e.build?.build ?? "?"} (commit ${e.build?.commit ?? "?"}) · ${e.build?.date ?? ""}` +
    (e.build?.dirty ? " · with uncommitted changes" : "") + ` · from ${e.build?.source}`;
  renderEnvBox();
  $("#elmerBin").value = e.settings.elmer_bin || "";
  $("#gmshPy").value = e.settings.gmsh_python || "";
  $("#modelDirs").value = Object.entries(e.settings.model_dirs || {}).map(([k, v]) => `${k}=${v}`).join("\n");
  $("#pyPath").value = e.settings.python || "";
  $("#pyInfo").textContent = `Running on Python ${e.python}: ${e.executable} (${e.py?.why || "?"})` + (e.py?.advice ? ` — ${e.py.advice}` : "")
    + (e.settings.python && e.py?.chosen && e.settings.python !== e.executable && e.py?.why !== "your setting" ? " · the Python set above is used from the next start" : "");
  showGmshWhere(e);
  if (!e.gmsh || !e.elmer.mode) $("#elmerBox").open = true;
  $("#elmerCmd").value = e.settings.elmer_cmd || "";
  $("#kicadCli").value = e.settings.kicad_cli || "";
  $("#spartaPath").value = e.settings.sparta_path || "";
  const so = e.own || {};
  const sw = so.sparta_where || {};
  $("#spartaWhere").textContent = so.sparta ? `SPARTA ${so.sparta} from ${sw.source || "?"} (${sw.folder || sw.origin || "?"})`
    + (so.scipy ? "" : " · SciPy is missing (brew install scipy)") : so.sparta_error ? `SPARTA: ${so.sparta_error}` : "SPARTA not found yet (it comes with KiTherm: Fetch SPARTA)";
  $("#spartaWhere").style.color = so.sparta_error || (so.sparta && !so.scipy) ? "var(--err)" : "";
  $("#spartaFetchRow").style.display = so.sparta || !e.can_fetch?.sparta ? "none" : "";
  $("#kicadWhere").textContent = e.kicad_cli?.found ? `kicad-cli ${e.kicad_cli.version}: ${e.kicad_cli.path}` : (e.kicad_cli?.note || "");
  $("#memLimit").value = e.memory?.limit_pct ?? 90;
  $("#memAction").value = e.settings.memory_guard_action || "stop";
  $("#solverMemory").value = e.settings.solver_memory || "direct";
  // Settings › Meshing: the volume mesher tried first, Gmsh's threads (0 / empty: every core)
  const ms = e.meshing || {};
  $("#algo3d").value = e.settings.mesh_algo3d || "delaunay";
  $("#gmshThreads").value = e.settings.gmsh_threads || "";
  $("#gmshThreads").placeholder = `all ${e.cpus || "?"}`;
  $("#meshingInfo").textContent = (ms.env_algo3d || ms.env_threads)
    ? `the next build: ${ms.algo3d === "hxt" ? "HXT" : "Delaunay"}, ${ms.threads} threads (KT_ALGO3D / KT_THREADS set)`
    : `empty: every core (${e.cpus || "?"})`;
  $("#elmerSave").disabled = false;           // the fields now hold the saved values: saving can't blank them
  if (S.step === 11) renderSettings();
  if (S.proj && S.errors) saveStateShow();      // a board opened before the features were known
}

// ------------------------------------------------------------------ Settings (11)
const FEATURES = [
  ["airflow_simulation", "Airflow simulation and saved h",
    "Airflow around the board › <i>Fan</i> › <i>Airflow simulation</i> and <i>Saved h</i>: the air solved around the parts, then the board and the air in turn until they agree (minutes); within 1.1 % of TI AN-1520's measured θJA with a fan. Off: Forced air offers the quick method (forced + natural) only."],
  ["buoyancy", "Buoyancy: still air and slow fans",
    "Airflow around the board › <i>Still air</i>, or <i>Fan</i> › <i>include buoyancy</i>: the warm air rises, the flow solved again every round. Hours a run and about 4 GB; against measurement on two boards (TI AN-1520: +7 / −0.5 %). Needs the airflow simulation."],
  ["adaptive_mesh", "Adaptive mesh",
    "Solve › <i>Adaptive mesh</i>: starts from a coarse mesh and re-meshes where the estimated error is largest, pass by pass, until every source's Tmax moves by less than 0.5 % of its rise; each pass costs one mesh and one solve. The adapted mesh is kept for later solves."],
  ["gmsh_nightly", "Gmsh nightly (5.0, unreleased)",
    "Meshes with Gmsh's nightly development build (5.0) from gmsh.info instead of the released Gmsh 4.x. It meshed a 9 M-tetrahedron board 39 % faster with the same temperatures (see the user guide), but it changes every night and may break a build: meshes made with it are kept apart from 4.x meshes, and switching it off goes back to the released Gmsh. Ticking it fetches the nightly into KiTherm's own folder, beside your Gmsh (or point Tool locations at a Gmsh 5 of your own); update it now and then (below, or <code>kitherm setup --gmsh-nightly</code>)."],
  ["via_blocks", "Dense via arrays as one block",
    "Vias › each dense via array becomes one block of the equivalent conductivity: fewer elements; the mesh is rebuilt."],
];
const FLOW_ENGINES = [
  ["sparta", "SPARTA (default, no Elmer)", "The air's flow is assembled by our own code (<code>flow.py</code>: Elmer's stabilised equations) and solved with SPARTA; no Elmer for the air. The 4-layer buck DC-DC board at 2 m/s: the parts within 0.25 K of Elmer's flow, 1.8× its time, 3 GB. A run with each solver keeps its own flow."],
  ["elmer", "Elmer FlowSolve", "The air's flow is solved by Elmer's FlowSolve (the reference the airflow study was checked with). Needs Elmer."],
];
function themeNow() { try { return localStorage.getItem("kt_theme") || "system"; } catch (e) { return "system"; } }
function applyTheme(t) {
  const d = document.documentElement;
  if (t === "light" || t === "dark") d.setAttribute("data-theme", t); else d.removeAttribute("data-theme");
  try { localStorage.setItem("kt_theme", t); } catch (e) { /* no storage */ }
  themeRedraw();
}
// what bakes the theme's colours in: the 2D map (redrawn on resize), the air
// sections' arrows and the obstacle boxes (Results and the Mesh preview)
async function themeRedraw() {
  window.dispatchEvent(new Event("resize"));
  const V = await v3();
  for (const k of ["v3d7", "v3d5"]) {
    const g = viewers[k] && (viewers[k].content || viewers[k]._group);
    if (!g) continue;
    V.recolorAirArrows(g); V.recolorObstacles(g);
    viewers[k].render();
  }
}
window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", () => { if (themeNow() === "system") themeRedraw(); });
function renderSettings() {
  const t = themeNow();
  $$("#themeSeg button").forEach((b) => {
    b.classList.toggle("on", b.dataset.theme === t);
    b.onclick = () => { applyTheme(b.dataset.theme); renderSettings(); };
  });
  const f = (S.env && S.env.features) || null;
  $("#featList").innerHTML = !f ? `<p class="hint">Waiting for the server…</p>` : FEATURES.map(([k, l, d]) => {
    const dis = k === "buoyancy" && !f.airflow_simulation;
    return `<label class="chk feat${dis ? " dim" : ""}"><input type="checkbox" data-feat="${k}" ${f[k] ? "checked" : ""} ${dis ? "disabled" : ""}> <b>${l}</b></label>` +
      `<p class="hint feathint">${d}${dis ? " <i>Turn on the airflow simulation first.</i>" : ""}</p>`;
  }).join("");
  // the Gmsh nightly: the fetched build, and fetch / update
  const gn = S.env && S.env.gmsh_nightly;
  if (f && f.gmsh_nightly && gn) {
    const i = gn.info, old = i && i.age_days > gn.stale_days;
    const what = !gn.available ? "No nightly build for this computer at gmsh.info: the released Gmsh is used."
      : !i && gn.next && gn.next.version ? `Not fetched: ${esc(gn.next.source)}, Gmsh ${esc(gn.next.version)}, is used (Fetch to use the nightly instead).`
      : !i ? "Not fetched yet: the released Gmsh is used until it is."
      : `Gmsh ${esc(i.version || "?")}, build ${esc(i.build || "?")}, fetched ${fmt(i.age_days, 1)} day(s) ago${old ? " — <b>due an update</b>" : ""}.`;
    $("#featList").insertAdjacentHTML("beforeend", `<div class="feat gmshNightly"><b>Gmsh nightly</b>
      <div class="row tight"><span class="hint grow">${what}</span>${gn.available ? `<button id="gmshNightlyFetch">${i ? "Update" : "Fetch"}</button>` : ""}</div></div>`);
    const btn = $("#gmshNightlyFetch");
    if (btn) btn.onclick = async () => {
      btn.disabled = true; btn.textContent = "Fetching…";
      try { const r = await api("fetch", { kind: "gmsh-nightly" }); if (r.error) alert(r.error); else S.env = r; }
      catch (e) { alert(e.message); }
      renderSettings();
    };
  }
  // who solves the airflow (settings.json "flow_engine"; a project's airflow.flow_engine wins)
  const fe = ((S.env && S.env.settings) || {}).flow_engine || ((S.env && S.env.defaults) || {}).flow_engine || "sparta";
  if (f && f.airflow_simulation) {
    $("#featList").insertAdjacentHTML("beforeend", `<div class="feat flowEng"><b>Airflow solver</b>
      <div class="seg" id="flowEngSeg">${FLOW_ENGINES.map(([k, l]) => `<button data-fe="${k}" class="${fe === k ? "on" : ""}">${l}</button>`).join("")}</div>
      <p class="hint feathint">${FLOW_ENGINES.find(([k]) => k === fe)[2]}</p></div>`);
    $$("#flowEngSeg button").forEach((b) => (b.onclick = async () => {
      try { S.env = await api("settings", { flow_engine: b.dataset.fe }); }
      catch (e) { alert("Saving the setting failed: " + e.message); }
      renderSettings();
      if (S.proj && S.step === 4) renderAirCard();
    }));
  }
  $$("#featList [data-feat]").forEach((cb) => (cb.onchange = async () => {
    cb.disabled = true;
    try { S.env = await api("settings", { features: { [cb.dataset.feat]: cb.checked } }); }
    catch (e) { alert("Saving the setting failed: " + e.message); }
    renderSettings(); renderEnvBox();
    // switching the Gmsh nightly on with no copy (and none of the user's own Gmsh 5): fetch it now
    const gn = S.env && S.env.gmsh_nightly;
    if (cb.dataset.feat === "gmsh_nightly" && cb.checked && gn && gn.available && !gn.info && !(gn.next && gn.next.version)) {
      const btn = $("#gmshNightlyFetch");
      if (btn) btn.click();
    }
    if (S.proj) { saveStateShow(); updateNav(); if (S.data) showProblems(); }
  }));
  showGmshWhere(S.env);
}

// ------------------------------------------------------------------ step 1
// Step 1's file dialog: folder shortcuts, Up, a path field, the folders and
// the boards / projects of a folder with size and date. The last folder
// browsed is remembered in this browser.
const FB_KEY = "kt_browse_dir";
async function browse(path) {
  $("#browseModal").classList.remove("hidden");
  if (!path) { try { path = localStorage.getItem(FB_KEY) || null; } catch (e) { /* storage blocked */ } }
  let r;
  try {
    r = await api("browse", undefined, { ...(path ? { path } : {}), current: $("#pathInput").value.trim() });
  } catch (e) { $("#fbNote").textContent = e.message; return; }
  try { localStorage.setItem(FB_KEY, r.path); } catch (e) { /* storage blocked */ }
  const sep = r.sep || "/";
  const join = (name) => (r.path.endsWith(sep) ? r.path + name : r.path + sep + name);
  const size = (b) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${(b / 1024).toFixed(1)} KB`);
  const date = (s) => new Date(s * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  $("#fbPath").value = r.path;
  $("#fbUp").disabled = r.parent === r.path;
  $("#fbUp").dataset.p = r.parent;
  $("#fbShort").innerHTML = (r.shortcuts || []).map((s) =>
    `<button data-p="${esc(s.path)}" class="${s.path === r.path ? "on" : ""}" title="${esc(s.path)}">${esc(s.label)}</button>`).join("");
  $("#fbList").innerHTML = r.error ? `<p class="empty">${esc(r.error)}</p>`
    : (!r.dirs.length && !r.files.length ? `<p class="empty">No folders, boards or projects here.</p>` : "") +
      r.dirs.map((d) => `<a tabindex="0" data-d="${esc(join(d))}"><span>📁</span><span>${esc(d)}</span><span></span><span></span></a>`).join("") +
      r.files.map((f) => {
        const proj = f.name.endsWith(".thermal.json");
        return `<a tabindex="0" class="f" data-f="${esc(join(f.name))}"><span>${proj ? "🧾" : "🟩"}</span>` +
          `<span><span class="nm">${esc(f.name)}</span>${proj ? '<span class="tag">project</span>' : ""}</span>` +
          `<span class="meta dt">${date(f.mtime)}</span><span class="meta">${size(f.size)}</span></a>`;
      }).join("");
  $("#fbNote").textContent = r.error ? "" : `${r.dirs.length} folder${r.dirs.length === 1 ? "" : "s"}, ` +
    `${r.files.length} board${r.files.length === 1 ? "" : "s"} or project${r.files.length === 1 ? "" : "s"}`;
  $$("a", $("#fbList")).forEach((a) => {
    const go = () => {
      if (a.dataset.d) browse(a.dataset.d);
      else { $("#pathInput").value = a.dataset.f; closeBrowse(); openPath(a.dataset.f); }
    };
    a.addEventListener("click", go);
    a.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  });
  $("#fbList").scrollTop = 0;
}
function closeBrowse() { $("#browseModal").classList.add("hidden"); }
async function openPath(path) {
  try {
    const r = await api("open", { path });
    S.data = r; S.proj = r.project; S.path = r.project_path; S.activeBc = 0; applyThickness();
    if (typeof gvReset === "function") gvReset();
    $("#pathInput").value = path;
    $("#projName").textContent = r.project_path;
    $("#saveState").textContent = r.saved ? "saved" : "new project (saved on first change)";
    $("#saveState").className = "pill muted";
    S.errors = null;
    if (r.saved) { S.errors = r.errors || []; saveStateShow(); }     // with the experimental features it uses while they're off
    $$(".next").forEach((b) => (b.disabled = false));
    updateNav();
    await loadParts();
    renderStep1();
  } catch (e) {
    alert("Could not open: " + e.message);
  }
}
// stack-up thickness overrides (geometry.layer_thickness), applied in the browser
// so every view follows at once; the server applies the same ones (project.load_board)
function applyThickness() {
  const b = S.data && S.data.board;
  if (!b) return;
  const ov = (S.proj.geometry && S.proj.geometry.layer_thickness) || {};
  for (const l of b.stackup) {
    if (l.thickness_file == null) l.thickness_file = l.thickness;
    l.thickness = ov[l.name] > 0 ? ov[l.name] : l.thickness_file;
  }
  b.thickness = b.stackup.reduce((a, l) => a + l.thickness, 0);
}
function renderStep1() {
  const d = S.data;
  if (!d) return;
  $("#boardInfo").classList.remove("hidden");
  const b = d.board;
  applyThickness();
  const cu = b.stackup.filter((l) => l.type === "copper").length;
  const tFile = b.stackup.reduce((a, l) => a + (l.thickness_file ?? l.thickness), 0);
  $("#boardCards").innerHTML = [
    ["Board", b.name], ["Size", `${fmt(b.size[0], 1)} × ${fmt(b.size[1], 1)} mm`],
    ["Thickness", `${fmt(b.thickness, 3)} mm` + (Math.abs(tFile - b.thickness) > 1e-6 ? ` (file ${fmt(tFile, 3)})` : "")],
    ["Copper layers", cu], ["Footprints", b.footprints.length], ["Vias", b.vias.length],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("");
  $("#boardWarn").innerHTML = b.warnings.map((w) => `<div class="warn">⚠ ${esc(w)}</div>`).join("");
  const ov1 = S.proj.geometry.layer_thickness || {}, anyOv = b.stackup.some((l) => ov1[l.name] > 0);
  const stats1 = Object.fromEntries((b.layer_stats || []).map((x) => [x.name, x]));
  $("#stackup").innerHTML = `<table class="data"><tr><th>Layer</th><th>Material</th><th>Thickness in the file</th>${anyOv ? "<th>Thickness used</th>" : ""}<th>Zone fill</th><th>Tracks · pads</th></tr>` +
    b.stackup.map((l) => {
      const st_ = stats1[l.name], f = l.thickness_file ?? l.thickness, over = ov1[l.name] > 0;
      const sw = l.type === "copper" ? `<span class="sw" style="background:${LCOL(b.copper_layers.indexOf(l.name))};margin-right:6px"></span>` : "";
      return `<tr${over ? ' class="over"' : ""}><td>${sw}${esc(l.name)}</td><td>${esc(l.material || (l.type === "copper" ? "copper" : "–"))}</td><td>${fmt(f * 1000, 0)} µm</td>` +
        (anyOv ? `<td>${over ? `<b>${fmt(l.thickness * 1000, 0)} µm</b>` : `${fmt(l.thickness * 1000, 0)} µm`}</td>` : "") +
        (st_ ? `<td>${fmt(st_.zone_fill_pct, 1)} %</td><td>${st_.tracks} · ${st_.pads}</td>` : "<td></td><td></td>") + "</tr>";
    }).join("") + `</table>` + `<p class="hint">Thicknesses ${anyOv ? "are overridden" : "can be overridden"} in <a href="#" id="goThk">Materials &amp; geometry</a>.</p>`;
  $("#goThk").onclick = (ev) => { ev.preventDefault(); const bt = document.querySelector('#steps button[data-step="3"]'); if (bt) bt.click(); };
  if (!S.layer1) S.layer1 = "all";
  $("#layerSeg").innerHTML = ["all", ...b.copper_layers].map((n) => `<button data-l="${esc(n)}" class="${n === S.layer1 ? "on" : ""}">${n === "all" ? "All layers" : esc(n)}</button>`).join("");
  $$("#layerSeg button").forEach((bt) => (bt.onclick = () => { S.layer1 = bt.dataset.l; renderStep1(); }));
  boardView($("#bv1"), { mode: "preview", layer: S.layer1 });
  if (S.view1 === "3d") draw3d1();
  renderParts();
  renderMethod();
}

// Board › Method: the mesh method (Gmsh + Elmer / SPARTA) or the voxel method
// (a rectilinear grid, kitherm/voxel); always shown since 0.4.0
const METHODS = [["mesh", "Gmsh mesh", "Gmsh meshes the board and the parts; Elmer or SPARTA solves. Every feature, any computer."],
  ["voxel-gpu", "Voxel Grid (Metal/CUDA)", "A rectilinear grid whose layers follow the stack-up, solved with CUDA on NVIDIA or Metal on Apple Silicon. Supports board-only and simulated-airflow solves. Grid generation and solver setup run on the CPU; solver iterations run on the GPU. With simulated airflow, the coupling matrix, thermal network, sweeps, grid check and heat paths are not yet available."],
  ["voxel-opencl", "Voxel Grid (OpenCL)", "The same voxel solver through OpenCL, on the CPU or a supported GPU. Tested on an AMD CPU and NVIDIA GPU; AMD GPUs and Intel CPUs/GPUs still need hardware testing. Choose a device below to test the CPU explicitly; Automatic prefers a supported GPU (including NVIDIA), then a CPU. Supports board-only and simulated-airflow solves. Grid generation and solver setup run on the CPU; solver iterations run on the selected device. With simulated airflow, the coupling matrix, thermal network, sweeps, grid check and heat paths are not yet available."]];
const isVoxel = () => !!(S.proj && S.proj.method === "voxel");
function openclInfo() {
  const gi = S.env?.voxel || {}, selected = S.proj?.voxel?.opencl_device ?? "auto";
  if (selected === "auto") return { available: gi.opencl_available, device: gi.opencl_device,
    type: gi.opencl_device_type, why: gi.opencl_why };
  const d = (gi.opencl_devices || []).find(d => d.index === selected);
  return d ? { available: true, device: d.name, type: d.type }
    : { available: false, why: `OpenCL device ${selected} is unavailable. Select another device in Board › Method.` };
}
// body.voxel hides the mesh-only controls (.meshonly) and shows .voxelonly ones; step 7 becomes "Voxel grid"
function applyMethod() {
  const v = isVoxel();
  document.body.classList.toggle("voxel", v);
  if (S.env) renderEnvBox();
  if ($("#navMesh")) $("#navMesh").textContent = v ? "Voxel grid" : "Mesh";
  if ($("#nextMesh")) $("#nextMesh").textContent = v ? "Next: voxel grid ›" : "Next: mesh ›";
}
function renderMethod() {
  const el = $("#methodBox");
  if (!el) return;
  const p = S.proj, m = p.method || "mesh";
  applyMethod();
  const gi = (S.env && S.env.voxel) || {};
  const vx = p.voxel || {}, opencl = vx.backend === "opencl", gpuOK = !!gi.available, oi = openclInfo(), openclOK = oi.available === true;
  const usable = opencl ? openclOK : gpuOK;
  const selected = m === "mesh" ? "mesh" : opencl ? "voxel-opencl" : "voxel-gpu";
  el.innerHTML = `<div class="box"><h3>Method</h3>` +
    `<div class="seg wrap" id="methodSeg">${METHODS.map(([k, l]) => `<button data-m="${k}" class="${selected === k ? "on" : ""}">${l}</button>`).join("")}</div>` +
    `<p class="hint">${METHODS.find(([k]) => k === selected)[2]} Switching keeps every setting; only a new run is needed.</p>` +
    (m === "voxel" && opencl ? `<label>OpenCL device <select id="openclDevice"><option value="auto">Automatic (GPU, then CPU)</option>${(gi.opencl_devices || []).map(d => `<option value="${d.index}"${vx.opencl_device === d.index ? " selected" : ""}>${esc(d.type + ": " + d.name + " — " + d.platform)}</option>`).join("")}${vx.opencl_device != null && vx.opencl_device !== "auto" && !(gi.opencl_devices || []).some(d => d.index === vx.opencl_device) ? `<option value="${esc(vx.opencl_device)}" selected>Unavailable device ${esc(vx.opencl_device)}</option>` : ""}</select></label>` : "") +
    (m === "voxel" ? `<p class="hint" data-keep>${usable ? `Runs on <b>${esc(opencl ? oi.device || "OpenCL device" : gi.device || "GPU")}</b>. ` : ""}Cell sizes and a view of the grid: <a href="#" id="goGrid">Voxel grid ›</a></p>` : "") +
    (m === "voxel" && !usable ? `<p class="hint warnc">${opencl ? `OpenCL unavailable: ${esc(oi.why || "install the voxel-opencl extra and a CPU runtime or GPU OpenCL driver")}.` : `No usable GPU here: ${esc(gi.why || "")}.`}</p>` : "") + `</div>`;
  wireOffFix(el, renderStep1);
  if ($("#openclDevice")) $("#openclDevice").onchange = ev => {
    if (ev.target.value === "auto") delete p.voxel.opencl_device;
    else p.voxel.opencl_device = Number(ev.target.value);
    changed(); renderMethod(); renderEnvBox();
  };
  if ($("#goGrid")) $("#goGrid").onclick = (ev) => { ev.preventDefault(); setStep(5); };
  $$("#methodSeg button", el).forEach((b) => (b.onclick = () => {
    const choice = b.dataset.m;
    if (choice === "mesh") p.method = undefined;
    else {
      p.method = "voxel";
      p.voxel = { ...(p.voxel || {}) };
      if (choice === "voxel-opencl") p.voxel.backend = "opencl";
      else delete p.voxel.backend;
      if (!Object.keys(p.voxel).length) delete p.voxel;
    }
    changed(); renderMethod(); renderEnvBox();
  }));
}

// ------------------------------------------------------------------ board view (SVG)
function polyPts(flat) { let s = ""; for (let i = 0; i < flat.length; i += 2) s += `${flat[i]},${flat[i + 1]} `; return s; }
function pathD(flat) { let s = "M"; for (let i = 0; i < flat.length; i += 2) s += `${flat[i]} ${flat[i + 1]} `; return s + "Z"; }
// a part's outline on the board (flat x,y list): the heat source's body when it
// is one, else the measured or estimated body (fab outline / courtyard / pads)
function partBox(f) {
  const s = S.proj.sources.find((x) => x.ref === f.ref);
  const b = s ? s.body : bodyOf(f), pts = [];
  if (!(b && b.w > 0 && b.h > 0)) return f.box;
  for (const [lx, ly] of [[b.cx - b.w / 2, b.cy - b.h / 2], [b.cx + b.w / 2, b.cy - b.h / 2], [b.cx + b.w / 2, b.cy + b.h / 2], [b.cx - b.w / 2, b.cy + b.h / 2]]) {
    const [rx, ry] = rotL(lx, ly, f.angle); pts.push(f.x + rx, f.y + ry);
  }
  return pts;
}
function boxDims(flat) {
  const w = Math.hypot(flat[2] - flat[0], flat[3] - flat[1]), h = Math.hypot(flat[4] - flat[2], flat[5] - flat[3]);
  return [w, h, (flat[0] + flat[4]) / 2, (flat[1] + flat[5]) / 2];
}
// copper layer colours by index from the top (view3d.js LAYER_COLORS is the same list)
const LCOL = (i) => ["#d97706", "#7c3aed", "#16a34a", "#db2777", "#0891b2", "#ca8a04"][Math.max(0, i) % 6];
function boardView(el, opts) {
  const b = S.data.board;
  const cuNames = b.copper_layers;
  let side = opts.side || S.side;
  // which copper layers to draw: opts.layer = "all" | layer name; default = the outer layer of `side`
  let draw;
  if (opts.layer === "all") draw = cuNames.map((n, i) => [n, LCOL(i), 0.35]);
  else if (opts.layer) { draw = [[opts.layer, LCOL(cuNames.indexOf(opts.layer)), 0.8]]; side = opts.layer === "B.Cu" ? "bottom" : "top"; }
  else draw = [[side === "top" ? "F.Cu" : "B.Cu", side === "top" ? "var(--cu-top)" : "var(--cu-bot)", 0.55]];
  const outer = !opts.layer || opts.layer === "all" || opts.layer === "F.Cu" || opts.layer === "B.Cu";
  const [x0, y0, x1, y1] = b.bbox;
  const m = Math.max(x1 - x0, y1 - y0) * 0.04;
  const home = [x0 - m, y0 - m, x1 - x0 + 2 * m, y1 - y0 + 2 * m];
  if (!el._vb || el._board !== b.path) { el._vb = home.slice(); el._board = b.path; }
  el._home = home;
  const sel = new Set(S.proj.sources.map((s) => s.ref));
  let g = `<path class="outline" d="${b.outline.map(pathD).join(" ")}"/>`;
  // copper nets left out of the model (Materials & geometry > Copper nets): grey
  const keep = opts.nets ? netKeep() : null;
  const kept = (n) => !keep || keep.has(n);
  const hover = opts.nets ? S.netHover : null;
  let hi = "";
  for (const [layer, col, op] of draw) {
    const zn = (b.zone_nets && b.zone_nets[layer]) || [];
    const zs = (b.zones[layer] || []).map((p, i) => [p, zn[i]]);
    const tr = b.tracks[layer] || [];
    const pads = b.footprints.flatMap((f) => f.pads.filter((p) => p.layers.includes(layer)));
    for (const on of [true, false]) {
      if (!on && !keep) continue;
      const c = on ? col : "#9aa0a6", o = on ? op : 0.16;
      g += `<g fill="${c}" opacity="${o}">` + zs.filter(([, n]) => kept(n) === on).map(([p]) => `<polygon points="${polyPts(p)}"/>`).join("") + "</g>";
      g += `<g stroke="${c}" opacity="${o}" stroke-linecap="round">` + tr.filter((t) => kept(t[5]) === on).map((t) => `<line x1="${t[0]}" y1="${t[1]}" x2="${t[2]}" y2="${t[3]}" stroke-width="${t[4]}"/>`).join("") + "</g>";
      const pc = on ? (draw.length > 1 ? col : "var(--pad)") : c, po = on ? (draw.length > 1 ? op : 1) : o;
      g += `<g fill="${pc}" opacity="${po}">` + pads.filter((p) => kept(p.net) === on).map((p) => `<polygon points="${polyPts(p.pts)}"/>`).join("") + "</g>";
    }
    if (hover) {
      hi += zs.filter(([, n]) => n === hover).map(([p]) => `<polygon points="${polyPts(p)}"/>`).join("");
      hi += tr.filter((t) => t[5] === hover).map((t) => `<line x1="${t[0]}" y1="${t[1]}" x2="${t[2]}" y2="${t[3]}"/>`).join("");
      hi += pads.filter((p) => p.net === hover).map((p) => `<polygon points="${polyPts(p.pts)}"/>`).join("");
    }
  }
  g += `<g fill="var(--edge)" opacity=".7">` + b.vias.filter((v) => kept(v[6])).map((v) => `<circle cx="${v[0]}" cy="${v[1]}" r="${v[3] / 2}"/>`).join("") + "</g>";
  if (keep) g += `<g fill="#9aa0a6" opacity=".25">` + b.vias.filter((v) => !kept(v[6])).map((v) => `<circle cx="${v[0]}" cy="${v[1]}" r="${v[3] / 2}"/>`).join("") + "</g>";
  if (opts.maskOpen) g += `<g fill="#22d3ee" fill-opacity=".55" stroke="#0e7490" stroke-width="0.6" vector-effect="non-scaling-stroke">` +
    opts.maskOpen.map((p) => `<polygon points="${p.map((q) => q.join(",")).join(" ")}" vector-effect="non-scaling-stroke"/>`).join("") + "</g>";
  if (opts.viaHi && S.proj.geometry.include_vias !== false) {   // Vias step: every hole modelled, by kind
    const hs = [...b.vias.map((v) => [v[0], v[1], v[3], v[6], "#f97316"]), ...(b.holes || []).map((h) => [h[0], h[1], h[2], h[4], !h[4] ? "#38bdf8" : h[2] <= 0.5 ? "#facc15" : "#a78bfa"])];
    g += `<g stroke="#000" stroke-opacity=".5" vector-effect="non-scaling-stroke">` + hs.filter((h) => kept(h[3])).map((h) =>
      `<circle cx="${h[0]}" cy="${h[1]}" r="${Math.max(h[2] / 2, 0.18)}" fill="${h[4]}" vector-effect="non-scaling-stroke" stroke-width="0.6"/>`).join("") + "</g>";
  }
  if (hi) g += `<g class="nethi">${hi}</g>`;
  const fps = b.footprints.filter((f) => f.ref);
  g += fps.map((f) => {
    const cls = "fp" + (sel.has(f.ref) ? " sel" : "") + (f.side !== side || !outer || opts.layer === "all" && opts.mode !== "select" ? " other" : "");
    return `<polygon class="${cls}" data-ref="${esc(f.ref)}" points="${polyPts(partBox(f))}"><title>${esc(f.ref)} · ${esc(f.value)} · ${esc(f.lib)}</title></polygon>`;
  }).join("");
  g += fps.filter((f) => f.side === side && outer && !(opts.layer === "all")).map((f) => {
    const [w, h, cx, cy] = boxDims(partBox(f));
    const fs = Math.max(0.12, Math.min(w, h, 6) * 0.38);
    return `<text class="lbl" x="${cx}" y="${cy}" font-size="${fs}">${esc(f.ref)}</text>`;
  }).join("");
  const r = S.proj.geometry.region;
  if (r && opts.mode !== "select") g += `<rect class="region" x="${Math.min(r[0], r[2])}" y="${Math.min(r[1], r[3])}" width="${Math.abs(r[2] - r[0])}" height="${Math.abs(r[3] - r[1])}"/>`;
  el.innerHTML = `<svg viewBox="${el._vb.join(" ")}" preserveAspectRatio="xMidYMid meet">${g}</svg>`;
  const svg = $("svg", el);
  attachPanZoom(el, svg);
  if (r && opts.mode === "preview" && el.id === "bv3") regionHandles(el, svg);
  if (opts.mode === "select") {
    svg.addEventListener("click", (ev) => {
      if (el._dragged) return;
      const t = ev.target.closest(".fp");
      if (t && !t.classList.contains("other")) toggleSource(t.dataset.ref);
    });
  }
}
// drag handles on the simulation region (Materials & geometry > Region to simulate)
function regionHandles(el, svg) {
  const NS = "http://www.w3.org/2000/svg";
  const g = document.createElementNS(NS, "g"); g.setAttribute("class", "regHandles"); svg.appendChild(g);
  const rect = svg.querySelector("rect.region");
  const bb = S.data.board.bbox;
  const HS = [["nw", 0, 0], ["n", .5, 0], ["ne", 1, 0], ["e", 1, .5], ["se", 1, 1], ["s", .5, 1], ["sw", 0, 1], ["w", 0, .5]];
  const body = document.createElementNS(NS, "rect"); body.setAttribute("class", "regBody"); g.appendChild(body);
  const hs = HS.map(([k]) => { const h = document.createElementNS(NS, "rect"); h.setAttribute("class", "regHandle"); h.dataset.k = k; h.style.cursor = k + "-resize"; g.appendChild(h); return h; });
  const toMM = (ev) => { const pt = svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY; const q = pt.matrixTransform(svg.getScreenCTM().inverse()); return [q.x, q.y]; };
  const draw = () => {
    const Q = S.proj.geometry.region;
    const R = [Math.min(Q[0], Q[2]), Math.min(Q[1], Q[3]), Math.max(Q[0], Q[2]), Math.max(Q[1], Q[3])], w = R[2] - R[0], h = R[3] - R[1];
    const px = svg.getScreenCTM() ? 1 / svg.getScreenCTM().a : 0.05, sz = 10 * px;
    rect.setAttribute("x", R[0]); rect.setAttribute("y", R[1]); rect.setAttribute("width", w); rect.setAttribute("height", h);
    body.setAttribute("x", R[0]); body.setAttribute("y", R[1]); body.setAttribute("width", w); body.setAttribute("height", h);
    hs.forEach((e, i) => { const [, fx, fy] = HS[i]; e.setAttribute("x", R[0] + fx * w - sz / 2); e.setAttribute("y", R[1] + fy * h - sz / 2); e.setAttribute("width", sz); e.setAttribute("height", sz); });
    ["rx0", "ry0", "rx1", "ry1"].forEach((id, i) => { const inp = $("#" + id); if (inp) inp.value = R[i]; });
    regionNote(R);
  };
  draw();
  svg.addEventListener("wheel", () => requestAnimationFrame(draw));
  let drag = null;
  const down = (ev, k) => {
    ev.stopPropagation(); ev.preventDefault();
    const Q = S.proj.geometry.region;
    drag = { k, p0: toMM(ev), r0: [Math.min(Q[0], Q[2]), Math.min(Q[1], Q[3]), Math.max(Q[0], Q[2]), Math.max(Q[1], Q[3])] };
    ev.target.setPointerCapture(ev.pointerId);
  };
  body.addEventListener("pointerdown", (ev) => down(ev, "move"));
  hs.forEach((h) => h.addEventListener("pointerdown", (ev) => down(ev, h.dataset.k)));
  g.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    ev.stopPropagation();
    const st = ev.shiftKey ? 1 : 0.1, snap = (v) => Math.round(v / st) * st;
    const [x, y] = toMM(ev), dx = x - drag.p0[0], dy = y - drag.p0[1];
    let [a0, b0, a1, b1] = drag.r0;
    if (drag.k === "move") {
      const w = a1 - a0, h = b1 - b0;
      a0 = Math.min(Math.max(snap(a0 + dx), bb[0]), bb[2] - w); b0 = Math.min(Math.max(snap(b0 + dy), bb[1]), bb[3] - h);
      a1 = a0 + w; b1 = b0 + h;
    } else {
      if (drag.k.includes("w")) a0 = Math.min(Math.max(snap(a0 + dx), bb[0]), a1 - 1);
      if (drag.k.includes("e")) a1 = Math.max(Math.min(snap(a1 + dx), bb[2]), a0 + 1);
      if (drag.k.includes("n")) b0 = Math.min(Math.max(snap(b0 + dy), bb[1]), b1 - 1);
      if (drag.k.includes("s")) b1 = Math.max(Math.min(snap(b1 + dy), bb[3]), b0 + 1);
    }
    S.proj.geometry.region = [a0, b0, a1, b1].map((v) => +v.toFixed(3));
    draw();
  });
  const up = (ev) => { if (!drag) return; ev.stopPropagation(); drag = null; changed(); boardView(el, { mode: "preview", nets: true }); };
  g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
}
function attachPanZoom(el, svg) {
  const toSvg = (ev) => { const r = svg.getBoundingClientRect(); const vb = el._vb;
    const s = Math.max(vb[2] / r.width, vb[3] / r.height); const ox = vb[0] + (vb[2] - r.width * s) / 2, oy = vb[1] + (vb[3] - r.height * s) / 2;
    return [ox + (ev.clientX - r.left) * s, oy + (ev.clientY - r.top) * s, s]; };
  window.KT_ZOOM.decorate(el);
  svg.addEventListener("wheel", (ev) => {
    if (!window.KT_ZOOM.allowed(ev)) { window.KT_ZOOM.nudge(el); return; }   // the page scrolls
    ev.preventDefault();
    // follows the amount: a mouse notch (~100 px) about 1.2x, a trackpad pinch's many small events smoothly
    const d = ev.deltaY * (ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? 400 : 1);
    const pinch = ev.ctrlKey && ev.deltaMode === 0 && Math.abs(ev.deltaY) < 50;   // a trackpad pinch: small deltas, ctrlKey set
    const [px, py] = toSvg(ev); const k = Math.min(2, Math.max(0.5, Math.exp(d * (pinch ? 0.01 : 0.002)))); const vb = el._vb;
    el._vb = [px - (px - vb[0]) * k, py - (py - vb[1]) * k, vb[2] * k, vb[3] * k];
    svg.setAttribute("viewBox", el._vb.join(" "));
  }, { passive: false });
  let start = null;
  svg.addEventListener("pointerdown", (ev) => { start = [ev.clientX, ev.clientY, el._vb.slice(), toSvg(ev)[2]]; el._dragged = false; });
  svg.addEventListener("pointermove", (ev) => {
    if (!start) return;
    const dx = ev.clientX - start[0], dy = ev.clientY - start[1];
    if (Math.abs(dx) + Math.abs(dy) > 4) { el._dragged = true; svg.setPointerCapture(ev.pointerId); }
    if (el._dragged) { const s = start[3]; el._vb = [start[2][0] - dx * s, start[2][1] - dy * s, start[2][2], start[2][3]]; svg.setAttribute("viewBox", el._vb.join(" ")); }
  });
  svg.addEventListener("pointerup", () => { start = null; setTimeout(() => (el._dragged = false), 0); });
}

// ------------------------------------------------------------------ step 2
function fpByRef(ref) { return S.data.board.footprints.find((f) => f.ref === ref); }
// heat sources whose body lies wholly outside the region (model/frame.py leaves them
// out: not meshed, no heat), with the same 0.5 mm margin
function sourcesOutside(r = S.proj.geometry?.region) {
  if (!r) return [];
  const [x0, x1] = [Math.min(r[0], r[2]), Math.max(r[0], r[2])], [y0, y1] = [Math.min(r[1], r[3]), Math.max(r[1], r[3])], m = 0.5;
  return S.proj.sources.filter((s) => {
    const f = fpByRef(s.ref); if (!f) return false;
    const q = partBox(f), xs = q.filter((_, i) => i % 2 === 0), ys = q.filter((_, i) => i % 2 === 1);
    return Math.max(...xs) < x0 - m || Math.min(...xs) > x1 + m || Math.max(...ys) < y0 - m || Math.min(...ys) > y1 + m;
  });
}
// heat sources that cross the region's edge (only their part inside is modelled)
function sourcesCrossing(r = S.proj.geometry?.region) {
  if (!r) return [];
  const [x0, x1] = [Math.min(r[0], r[2]), Math.max(r[0], r[2])], [y0, y1] = [Math.min(r[1], r[3]), Math.max(r[1], r[3])];
  const out = new Set(sourcesOutside(r).map((s) => s.ref));
  return S.proj.sources.filter((s) => {
    const f = fpByRef(s.ref); if (!f || out.has(s.ref)) return false;
    const q = partBox(f), xs = q.filter((_, i) => i % 2 === 0), ys = q.filter((_, i) => i % 2 === 1);
    return Math.min(...xs) < x0 || Math.max(...xs) > x1 || Math.min(...ys) < y0 || Math.max(...ys) > y1;
  });
}
function regionNote(r) {
  const el = $("#regOut"); if (!el) return;
  const out = sourcesOutside(r), cross = sourcesCrossing(r);
  el.innerHTML = (out.length ? `<b>Outside the region:</b> ${out.map((s) => `${esc(s.ref)} (${fmt(+s.power || 0, 3)} W)`).join(", ")}. ` +
    `These heat sources are left out of the model (not meshed, their heat is not in it). ` : "") +
    (cross.length ? `<b>Across the region's edge:</b> ${cross.map((s) => esc(s.ref)).join(", ")}. Only the part inside is modelled; ` +
      `a part cut off from its pads cannot shed its heat and stops the mesh. ` : "") +
    (out.length || cross.length ? `Widen the region, or use <i>Fit around heat sources</i>, to take them in whole.` : "");
}
function newSource(f, preset = "smd_package") {
  const p = S.data.presets[preset];
  const b = bodyOf(f);
  const measured = b.kind !== "estimate";       // from a 3D model or edited: use its thickness too
  return { ref: f.ref, power: 1, preset, contact: p.contact,
    body: { w: +b.w.toFixed(4), h: +b.h.toFixed(4), cx: +b.cx.toFixed(4), cy: +b.cy.toFixed(4), t: measured ? +b.t.toFixed(4) : p.body.t, k: p.body.k },
    attach: { ...p.attach } };
}
// ---- component bodies: estimate, 3D model (parts.json) or user edit (parts_override)
async function loadParts() {
  try { S.parts = await api("parts", undefined, { project: S.path }); } catch (e) { S.parts = {}; }
}
function bodyOf(f) {
  // the project's body_outline: the package outline on the fab layer when
  // credible, else the courtyard (server: Footprint.body_box), or the courtyard
  const court = (S.proj?.body_outline || "fab") === "courtyard";
  const [x0, y0, x1, y1] = (court ? f.local_box : f.body_box) || f.local_box;
  const outline = { fab: "package outline (fab)", courtyard: "courtyard", pads: "pads" }[court ? f.local_from : f.body_from] || "courtyard";
  let b = { w: x1 - x0, h: y1 - y0, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, t: f.height, kind: "estimate", source: f.height_src === "model name" ? `estimate: ${outline}, the height in the 3D model's name` : `estimate (${outline} + typical height)` };
  const m = (S.parts?.parts || {})[f.ref];
  if (m && m.w !== undefined) b = { w: m.w, h: m.h, cx: m.cx, cy: m.cy, t: m.t, kind: "model", source: m.source };
  else if (m) b.note = m.source;
  const o = (S.proj.parts_override || {})[f.ref];
  if (o && o.t !== undefined && o.t !== null && o.t !== "") b = { ...b, t: +o.t, kind: "edited", source: "edited" + (b.kind === "model" ? " (model: " + b.source.replace("3D model: ", "") + ")" : "") };
  return b;
}
function withBodies(board) {               // board copy whose footprints carry body boxes for the 3D views
  return { ...board, footprints: board.footprints.map((f) => {
    const b = bodyOf(f), pts = [];
    for (const [lx, ly] of [[b.cx - b.w / 2, b.cy - b.h / 2], [b.cx + b.w / 2, b.cy - b.h / 2], [b.cx + b.w / 2, b.cy + b.h / 2], [b.cx - b.w / 2, b.cy + b.h / 2]]) {
      const [rx, ry] = rotL(lx, ly, f.angle); pts.push(f.x + rx, f.y + ry);
    }
    return { ...f, body_box: pts, body_h: b.t };
  }) };
}
function setOverride(ref, value) {
  const o = { ...(S.proj.parts_override || {}) };
  if (value === "") o[ref] = undefined; else o[ref] = { t: parseFloat(value) };
  S.proj.parts_override = Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));
}
function renderParts() {
  const b = S.data.board;
  const q = ($("#partFilter").value || "").toLowerCase();
  const key = S.partSort || "ref", dir = S.partDir || 1;
  const rows = b.footprints.filter((f) => f.ref).map((f) => ({ f, b: bodyOf(f) }))
    .filter(({ f }) => !q || (f.ref + " " + f.value + " " + f.lib).toLowerCase().includes(q));
  const val = (r) => ({ ref: r.f.ref, value: r.f.value, lib: r.f.lib, side: r.f.side, w: r.b.w, h: r.b.h, t: r.b.t, src: r.b.kind }[key]);
  rows.sort((a, c) => { const x = val(a), y = val(c); return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })) * dir; });
  // one row per part, its details stacked in each cell (the table sits in the left column, beside the board view)
  const cols = [["ref", "Ref"], ["value", "Value · footprint · side"], ["t", "W × L mm · H mm"], ["src", "Size from"]];
  const n = { model: 0, edited: 0, estimate: 0 };
  b.footprints.forEach((f) => f.ref && n[bodyOf(f).kind]++);
  $("#partCount").textContent = `${n.model} from 3D models · ${n.edited} edited · ${n.estimate} estimated`;
  $("#partTable").innerHTML = "<tr>" + cols.map(([k, l]) => `<th data-k="${k}" class="sort">${l}${k === key ? (dir > 0 ? " ▲" : " ▼") : ""}</th>`).join("") + "</tr>" +
    rows.map(({ f, b: bb }) => `<tr><td class="ref"><b>${esc(f.ref)}</b></td>` +
      `<td class="part"><div class="pv">${esc(f.value) || "–"}</div><div class="pl" title="${esc(f.lib)}">${esc(f.lib.split(":").pop())} · <span class="side side-${f.side}">${f.side}</span></div></td>` +
      `<td class="size"><div class="pwl">${fmt(bb.w, 2)} × ${fmt(bb.h, 2)}</div><label class="ph">H <input type="number" step="0.05" min="0" data-ref="${esc(f.ref)}" value="${+bb.t.toFixed(3)}" class="hin ${bb.kind}"></label></td>` +
      `<td class="src ${bb.kind}" title="${esc(bb.source + (bb.note ? " — " + bb.note : ""))}">${bb.kind === "model" ? "3D model" : bb.kind}${bb.note ? " ⓘ" : ""}</td></tr>`).join("");
  $$("#partTable th.sort").forEach((th) => (th.onclick = () => { if (S.partSort === th.dataset.k) S.partDir = -(S.partDir || 1); else { S.partSort = th.dataset.k; S.partDir = 1; } renderParts(); }));
  $$("#partTable input.hin").forEach((inp) => (inp.onchange = () => {
    setOverride(inp.dataset.ref, inp.value);
    changed(); setTimeout(() => { renderParts(); if (S.view1 === "3d") draw3d1(); }, 0);
  }));
  const hints = S.parts?.hints || [];
  $("#partSummary").textContent = (S.parts?.summary ? "Last read: " + S.parts.summary + ". " : "") + hints.join(" ");
}
function toggleSource(ref) {
  const i = S.proj.sources.findIndex((s) => s.ref === ref);
  if (i >= 0) S.proj.sources.splice(i, 1);
  else S.proj.sources.push(newSource(fpByRef(ref), /^(Q|U|IC|D)/i.test(ref) && /die/i.test(fpByRef(ref).lib) ? "bare_die" : "smd_package"));
  changed(); renderStep2();
}
function addMatching() {
  const pats = $("#refFilter").value.split(/[,\s]+/).filter(Boolean).map((p) => new RegExp("^" + p.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".") + "$", "i"));
  const have = new Set(S.proj.sources.map((s) => s.ref));
  let n = 0;
  for (const f of S.data.board.footprints) if (f.ref && !have.has(f.ref) && pats.some((r) => r.test(f.ref))) { S.proj.sources.push(newSource(f, /die/i.test(f.lib) ? "bare_die" : "smd_package")); n++; }
  if (!n) alert("No new footprints match.");
  changed(); renderStep2();
}
// material lists grouped like project.MATERIAL_GROUPS; names not in a group go under "Other"
function matGroups() {
  const all = S.data.materials, groups = S.data.material_groups || {};
  const seen = new Set(), out = [];
  for (const [g, names] of Object.entries(groups)) {
    const ok = names.filter((n) => n in all);
    ok.forEach((n) => seen.add(n));
    out.push([g, ok]);
  }
  const rest = Object.keys(all).filter((n) => !seen.has(n));
  if (rest.length) { const o = out.find(([g]) => g === "Other"); if (o) o[1].push(...rest); else out.push(["Other", rest]); }
  return out.filter(([, n]) => n.length);
}
// option (value, label, selected) -> grouped <option> html
function matOptionsHtml(opt) {
  return matGroups().map(([g, names]) => `<optgroup label="${esc(g)}">` + names.map((n) => opt(n, S.data.materials[n])).join("") + "</optgroup>").join("");
}
function matOptions(k) {
  return `<option value="">material…</option>` + matOptionsHtml((n, v) => `<option value="${v}" ${Math.abs(v - k) < 1e-9 ? "selected" : ""}>${esc(n)} (${v})</option>`);
}
// one line of a vertical form: label | control + unit
const fr = (l, c) => `<label><span class="vl">${l}</span><span class="vc">${c}</span></label>`;
// a heat source's box outline: which footprint outline its body matches
// (Footprint.body_box: the fab package outline; local_box: the courtyard), else its own size
function boxOf(box) { const [x0, y0, x1, y1] = box; return { w: x1 - x0, h: y1 - y0, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 }; }
function sourceOutline(s, f) {
  const same = (b) => ["w", "h", "cx", "cy"].every((k) => Math.abs((+s.body[k] || 0) - b[k]) < 1e-3);
  if (f.body_box && f.body_from === "fab" && same(boxOf(f.body_box))) return "fab";
  if (f.local_box && same(boxOf(f.local_box))) return "courtyard";
  return "custom";
}
function outlineSelect(s, f) {
  if (!f.local_box) return "a box.";
  const cur = sourceOutline(s, f), dim = (b) => `${fmt(b.w, 3)} × ${fmt(b.h, 3)} mm`;
  const fab = f.body_from === "fab" ? boxOf(f.body_box) : null, crt = boxOf(f.local_box);
  const crtName = { courtyard: "courtyard", fab: "fab outline (no courtyard)", pads: "pads (no courtyard)" }[f.local_from] || "courtyard";
  return `<select data-outline title="What this box is sized from: the package outline on the footprint's fab layer (F.Fab / B.Fab), or the courtyard, which adds the placement margin. Typing a width or length makes it its own size.">
    <option value="fab" ${cur === "fab" ? "selected" : ""} ${fab ? "" : "disabled"}>a box: package outline (fab)${fab ? ", " + dim(fab) : " — none on this footprint"}</option>
    <option value="courtyard" ${cur === "courtyard" ? "selected" : ""}>a box: ${crtName}, ${dim(crt)}</option>
    ${cur === "custom" ? `<option value="custom" selected>a box: own size, ${dim(s.body)}</option>` : ""}</select>`;
}
function renderStep2() {
  $$("#sideSeg button").forEach((b) => b.classList.toggle("on", b.dataset.side === S.side));
  draw3d2Soon();
  $("#bv2").classList.remove("cu");
  if (CU.tab !== "cu" || CU.path !== S.path) boardView($("#bv2"), { mode: "select" });
  renderCurrents();
  $("#bodyOutline").value = S.proj.body_outline || "fab";
  const list = $("#srcList");
  const P = S.proj.sources;
  $("#totalPower").textContent = `${fmt(P.reduce((a, s) => a + (+s.power || 0), 0), 3)} W`;
  if (!P.length) { list.innerHTML = `<p class="hint">No components selected yet.</p>`; return; }
  const outRefs = new Set(sourcesOutside().map((x) => x.ref));
  list.innerHTML = P.map((s, i) => {
    const f = fpByRef(s.ref) || { value: "?", lib: "", side: "?" };
    const typeCol = { bare_die: "#7c3aed", smd_package: "#ea580c", exposed_pad: "#dc2626", resistor: "#0891b2", custom: "#ca8a04" }[s.preset] || "#ca8a04";
    const short = { bare_die: "die", smd_package: "SMD", exposed_pad: "exposed pad", resistor: "resistor", custom: "custom" }[s.preset] || s.preset;
    const col = (S.collapsed || new Set()).has(s.ref);
    const bm = s.body_model && s.body_model.enabled !== false ? s.body_model : null;
    const head = `<div class="hd"><button class="tog" data-tog="${esc(s.ref)}" title="Show / hide the details">${col ? "▸" : "▾"}</button><b>${esc(s.ref)}</b>${bm ? `<span class="typ" style="background:#0f766e">3D model</span>` : `<span class="typ" style="background:${typeCol}">${short}</span>`}<span class="val">${esc(f.value)} · ${esc(f.lib)} · ${f.side}</span>${outRefs.has(s.ref) ? `<span class="typ" style="background:var(--warn)" title="Wholly outside the region simulated (step 4): left out of the model">outside region</span>` : ""}
        <label style="flex-direction:row;align-items:center;gap:4px;font-size:13px;color:var(--ink)"><input type="number" step="0.01" min="0" data-k="power" value="${s.power}" style="width:5.5em" ${bm ? `readonly title="the sum over the model's heat-making solids (step 3)"` : ""}> W</label>
        <button class="x" data-del="${i}" title="Remove">×</button></div>`;
    if (bm) {
      const kept = (bm.solids || []).filter((r) => r.role !== "ignore");
      return `<div class="src${col ? " collapsed" : ""}" data-i="${i}">${head}
      <div class="grid"><p class="hint" style="grid-column:1/-1">Body: the part's STEP model, ${kept.length} solid group${kept.length === 1 ? "" : "s"} (${kept.filter((r) => r.role === "source").map((r) => esc(r.name) + " " + fmt(r.power, 3) + " W").join(", ") || "none makes heat yet"}), on ${fmt(s.attach.t * 1000, 0)} µm solder under the pads.
        <button data-pm="${esc(s.ref)}">Edit in Part models ›</button></p></div></div>`;
    }
    return `<div class="src${col ? " collapsed" : ""}" data-i="${i}">${head}
      <div class="grid srcgroups">
        <p class="hint" style="grid-column:1/-1">Body: ${outlineSelect(s, f)} <button data-pm="${esc(s.ref)}" data-pmon="1" title="Build this part from its STEP model, solid by solid (step 3)">Use the 3D model…</button></p>
        <div class="srcgrp pkg"><div class="vcap">Package</div><div class="vform">
          ${fr("Type", `<select data-k="preset">${Object.entries(S.data.presets).map(([k, p]) => `<option value="${k}" ${k === s.preset ? "selected" : ""}>${esc(p.label)}</option>`).join("")}</select>`)}
          ${fr("Contact", `<select data-k="contact"><option value="full" ${s.contact === "full" ? "selected" : ""}>whole body</option><option value="pads" ${s.contact === "pads" ? "selected" : ""}>pads only</option></select>`)}
        </div></div>
        <div class="srcgrp body"><div class="vcap">Body</div><div class="vform">
          ${fr("Width", `<input type="number" step="0.01" data-k="body.w" value="${s.body.w}"> mm`)}
          ${fr("Length", `<input type="number" step="0.01" data-k="body.h" value="${s.body.h}"> mm`)}
          ${fr("Thickness", `<input type="number" step="0.01" data-k="body.t" value="${s.body.t}"> mm`)}
          <span class="meshonly">${fr("Element size", `<input type="number" step="0.01" min="0" data-k="mesh_size" value="${s.mesh_size ?? ""}" placeholder="auto"> mm`)}</span>
          ${fr("Material", `<select data-mat="body.k">${matOptions(s.body.k)}</select>`)}
          ${fr("k", `<input type="number" step="0.1" data-k="body.k" value="${s.body.k}"> W/mK`)}
        </div></div>
        <div class="srcgrp att"><div class="vcap">Attach (solder)</div><div class="vform">
          ${fr("Material", `<select data-mat="attach.k">${matOptions(s.attach.k)}</select>`)}
          ${fr("Thickness", `<input type="number" step="0.005" data-k="attach.t" value="${s.attach.t}"> mm`)}
          ${fr("k", `<input type="number" step="0.1" data-k="attach.k" value="${s.attach.k}"> W/mK`)}
        </div></div>
      </div></div>`;
  }).join("");
  $$("[data-del]", list).forEach((b) => b.addEventListener("click", () => { P.splice(+b.dataset.del, 1); changed(); renderStep2(); }));
  $$("[data-pm]", list).forEach((b) => b.addEventListener("click", async () => {
    S.pmRef = b.dataset.pm; S.pmSel = null;
    const s = P.find((x) => x.ref === b.dataset.pm);
    setStep(9);
    if (b.dataset.pmon && s) { await pmEnable(s); renderStep9(); }
  }));
  $$("[data-tog]", list).forEach((b) => b.addEventListener("click", () => {
    S.collapsed = S.collapsed || new Set();
    const r = b.dataset.tog;
    if (S.collapsed.has(r)) S.collapsed.delete(r); else S.collapsed.add(r);
    renderStep2();
  }));
  $("#collapseAll").textContent = P.length && P.every((s) => (S.collapsed || new Set()).has(s.ref)) ? "Expand all" : "Collapse all";
  $$(".src", list).forEach((card) => {
    const s = P[+card.dataset.i];
    $$("[data-k]", card).forEach((inp) => inp.addEventListener("change", () => {
      const k = inp.dataset.k;
      if (k === "preset") {
        const p = S.data.presets[inp.value];
        s.preset = inp.value; s.contact = p.contact; s.body.t = p.body.t; s.body.k = p.body.k; s.attach = { ...p.attach };
        renderStep2();
      } else if (k === "contact") s.contact = inp.value;
      else if (k === "mesh_size") { const v = parseFloat(inp.value); if (v > 0) s.mesh_size = v; else delete s.mesh_size; }
      else { const [a, c] = k.split("."); const v = parseFloat(inp.value); if (c) s[a][c] = v; else s[a] = v; }
      changed();
      if (k === "body.w" || k === "body.h") renderStep2();      // the outline select shows "own size"
      if (k === "power") $("#totalPower").textContent = `${fmt(P.reduce((a, x) => a + (+x.power || 0), 0), 3)} W`;
    }));
    $$("[data-outline]", card).forEach((sel) => sel.addEventListener("change", () => {
      const f = fpByRef(s.ref); if (!f || sel.value === "custom") return;
      const b = boxOf(sel.value === "fab" ? f.body_box : f.local_box);
      Object.assign(s.body, { w: +b.w.toFixed(4), h: +b.h.toFixed(4), cx: +b.cx.toFixed(4), cy: +b.cy.toFixed(4) });
      changed(); renderStep2();
    }));
    $$("[data-mat]", card).forEach((sel) => sel.addEventListener("change", () => {
      if (!sel.value) return;
      const [a, c] = sel.dataset.mat.split("."); s[a][c] = parseFloat(sel.value); changed(); renderStep2();
    }));
  });
}

// ------------------------------------------------------------------ step 3
// every hole the model builds as a via prism (model/construct.py: board vias, then the footprints' plated
// holes from F.Cu to B.Cu), filtered as the model is (vias on, nets modelled, region), grouped by
// drill, span and what it is; most common first. viaSizes.skipped: holes left out, and why.
function viaSizes() {
  const b = S.data.board, g = S.proj.geometry || {}, cu = b.copper_layers || [];
  const keep = netKeep(), reg = g.region;
  const inReg = (x, y) => !reg || !(x < Math.min(reg[0], reg[2]) - 0.5 || x > Math.max(reg[0], reg[2]) + 0.5 ||
    y < Math.min(reg[1], reg[3]) - 0.5 || y > Math.max(reg[1], reg[3]) + 0.5);
  const skipped = { off: 0, net: 0, region: 0 };
  const all = [];
  for (const v of b.vias || []) if (v[3] > 0) {
    let i0 = cu.indexOf(v[4] || "F.Cu"), i1 = cu.indexOf(v[5] || "B.Cu");
    if (i0 < 0 || i1 < 0) { i0 = 0; i1 = cu.length - 1; } if (i0 > i1) [i0, i1] = [i1, i0];
    all.push({ x: v[0], y: v[1], d: +v[3], net: v[6], i0, i1, cat: "via", ref: "" });
  }
  for (const h of b.holes || []) if (h[2] > 0)
    all.push({ x: h[0], y: h[1], d: +h[2], net: h[4], i0: 0, i1: cu.length - 1, ref: h[3], cat: !h[4] ? "mount" : h[2] <= 0.5 ? "fpvia" : "pin" });
  const groups = {};
  for (const h of all) {
    if (g.include_vias === false) { skipped.off++; continue; }
    if (keep && !keep.has(h.net)) { skipped.net++; continue; }
    if (!inReg(h.x, h.y)) { skipped.region++; continue; }
    const key = `${h.d.toFixed(3)}|${h.i0}|${h.i1}|${h.cat}`;
    (groups[key] = groups[key] || { n: 0, refs: new Set() }).n++;
    if (h.ref) groups[key].refs.add(h.ref);
  }
  const m = S.proj.materials, kf = +m.via_fill_k || 0;
  const out = Object.entries(groups).sort((x, y) => y[1].n - x[1].n).map(([key, gr]) => {
    const [ds, s0, s1, cat] = key.split("|"), d = +ds, i0 = +s0, i1 = +s1;
    const through = i0 === 0 && i1 === cu.length - 1;
    const kind = through ? "through" : (i1 - i0 === 1 && d <= 0.15) ? "micro" : (i0 === 0 || i1 === cu.length - 1) ? "blind" : "buried";
    const refs = [...gr.refs].sort((p, q) => p.localeCompare(q, undefined, { numeric: true })).join(", ");
    const label = { via: `${kind} via`, fpvia: `vias in ${refs}`, pin: `plated pins (${refs})`, mount: `mounting holes (${refs})` }[cat];
    const r = d / 2, t = Math.min(+m.via_plating || 0, r);   // a hole thinner than 2t is plated solid
    const ad = Math.PI * r * r, ab = Math.PI * (r * r - (r - t) ** 2), ac = ad - ab;
    return { drill: d, n: gr.n, plating: t, ad, ab, ac, share: ab / ad, k: (m.copper_k * ab + kf * ac) / ad,
      from: cu[i0], to: cu[i1], kind, cat, label, refs, fill: kf };
  });
  out.skipped = skipped;
  out.total = all.length;
  return out;
}
function viaInfo() { return viaSizes()[0] || null; }
function viaSkipText(vz) {
  const n = vz.reduce((a, z) => a + z.n, 0), k = vz.skipped || {};
  const why = [k.off && `${k.off} with vias turned off`, k.net && `${k.net} on nets not modelled`, k.region && `${k.region} outside the region simulated`].filter(Boolean);
  return `<b>${n}</b> of the ${vz.total} holes in the board are modelled${why.length ? ` (left out: ${why.join(", ")})` : ""}. `;
}
// the area formula with this board's numbers, for one via group
function areaHTML(v) {
  const m = S.proj.materials, mm2 = (a) => fmt(a * 1e3, 1);   // areas in 10⁻³ mm²
  return `<p>The ${isVoxel() ? "via's" : "prism's"} conductivity is set so it carries the same heat as the plated barrel plus the fill, conducting in parallel along the hole:</p>
<div class="viaeq">
<math display="block"><msub><mi>k</mi><mtext>eff</mtext></msub><mo>=</mo><mfrac><mrow><msub><mi>k</mi><mtext>Cu</mtext></msub><mo>&#x2062;</mo><msub><mi>A</mi><mtext>barrel</mtext></msub><mo>+</mo><msub><mi>k</mi><mtext>fill</mtext></msub><mo>&#x2062;</mo><msub><mi>A</mi><mtext>core</mtext></msub></mrow><msub><mi>A</mi><mtext>drill</mtext></msub></mfrac></math>
<math display="block"><msub><mi>A</mi><mtext>drill</mtext></msub><mo>=</mo><mfrac><mrow><mi>π</mi><msup><mi>D</mi><mn>2</mn></msup></mrow><mn>4</mn></mfrac><mo separator="true">,</mo><mspace width="1.2em"/><msub><mi>A</mi><mtext>barrel</mtext></msub><mo>=</mo><mi>π</mi><mo stretchy="false">(</mo><msup><mi>r</mi><mn>2</mn></msup><mo>−</mo><msup><mrow><mo stretchy="false">(</mo><mi>r</mi><mo>−</mo><mi>t</mi><mo stretchy="false">)</mo></mrow><mn>2</mn></msup><mo stretchy="false">)</mo><mo separator="true">,</mo><mspace width="1.2em"/><msub><mi>A</mi><mtext>core</mtext></msub><mo>=</mo><msub><mi>A</mi><mtext>drill</mtext></msub><mo>−</mo><msub><mi>A</mi><mtext>barrel</mtext></msub><mo separator="true">,</mo><mspace width="1.2em"/><mi>r</mi><mo>=</mo><mi>D</mi><mo>/</mo><mn>2</mn></math>
<div class="viain">With k<sub>Cu</sub> = ${fmt(m.copper_k, 0)} W/mK, plating t = ${fmt(m.via_plating * 1000, 1)} µm, k<sub>fill</sub> = ${fmt(+m.via_fill_k || 0, 2)} W/mK and the ${fmt(v.drill, 2)} mm drill (${esc(v.label)}) (areas in 10<sup>−3</sup> mm²):</div>
<math display="block"><msub><mi>k</mi><mtext>eff</mtext></msub><mo>=</mo><mfrac><mrow><mn>${fmt(m.copper_k, 0)}</mn><mo>×</mo><mn>${mm2(v.ab)}</mn><mo>+</mo><mn>${fmt(+m.via_fill_k || 0, 2)}</mn><mo>×</mo><mn>${mm2(v.ac)}</mn></mrow><mn>${mm2(v.ad)}</mn></mfrac><mo>=</mo><mrow><mn mathvariant="bold">${fmt(v.k, 0)}</mn><mspace width="0.3em"/><mtext>W/mK</mtext></mrow></math></div>
`;
}
// 2D via cells (kitherm/via_cell.py): the via model, block mode and per-type options
const VIA_OPTS = [["taper_bottom", "bottom Ø", "µm", 1000, (t) => t.kind !== "through"],
  ["solder_fill", "solder fill", "%", 100, () => true], ["plating_mid", "mid plating", "µm", 1000, () => true],
  ["backdrill", "back-drill", "mm", 1, (t) => t.kind === "through"]];
let _viaTimer = null;
const VIA_MODELS = [["auto", "Auto", "recommended", "The area formula for through vias; a 2D cell for blind, buried and micro vias and for any via type with an option set below."],
  ["area", "Area formula", "fastest", "Every hole from the closed-form formula below. Per-type options are not available."],
  ["2d", "2D cell", "most detailed", "Every via type calibrated on a detailed r–z cell of its own (about 5–15 s per type, cached)."]];
async function fetchViaTypes() {
  try { S.viaTypes = (await api("via_types", { project: S.proj, project_path: S.path })).types || []; }
  catch (e) { S.viaTypes = []; S.viaTypesErr = e.message; }
}
// the 2D-cell type a via group belongs to (via_cell groups by drill and span, not by what the hole is)
function viaTypeFor(z) {
  return (S.viaTypes || []).find((t) => Math.abs(t.drill - z.drill) < 1e-4 && t.kind === z.kind) || null;
}
// a schematic r–z cell (not to scale) from this board's stack-up
function cellSketch() {
  const st = S.data.board.stackup.filter((l) => l.type === "copper" || l.type === "dielectric");
  const W = 430, x0 = 46, rh = 26, rw = 5, rc = 300, top = 34, H = 150;
  const hs = st.map((l) => (l.type === "copper" ? 8 : 10 + 30 * Math.sqrt(l.thickness / Math.max(...st.map((q) => q.thickness)))));
  const sc = H / hs.reduce((a, b) => a + b, 0);
  let y = top, g = "";
  st.forEach((l, i) => {
    const h = hs[i] * sc, cu = l.type === "copper";
    g += `<rect x="${x0 + rh + rw}" y="${y}" width="${rc - rh - rw}" height="${h}" fill="${cu ? "#c8834a" : "#5f8f6b"}" opacity="${cu ? 1 : 0.55}"/>`;
    y += h;
  });
  const yb = y;
  g += `<rect x="${x0}" y="${top}" width="${rh}" height="${yb - top}" fill="var(--inset)" stroke="var(--line)"/>` +           // core (fill or air)
    `<rect x="${x0 + rh}" y="${top}" width="${rw}" height="${yb - top}" fill="#e2a35c"/>` +                                     // barrel
    `<rect x="${x0}" y="${top - 7}" width="${rh + rw + 60}" height="7" fill="#a3a3a3"/>` +                                       // solder pad
    `<line x1="${x0}" y1="${top - 22}" x2="${x0}" y2="${yb + 14}" stroke="var(--muted)" stroke-dasharray="5 4"/>` +              // axis
    `<line x1="${x0 + rc}" y1="${top}" x2="${x0 + rc}" y2="${yb}" stroke="var(--muted)" stroke-dasharray="3 3"/>` +             // adiabatic edge
    `<line x1="${x0}" y1="${yb + 2}" x2="${x0 + rc}" y2="${yb + 2}" stroke="#38bdf8" stroke-width="3"/>` +                      // fixed T
    `<path d="M${x0 + 30} ${top - 26} l0 15 m-4 -6 l4 6 4 -6" stroke="var(--accent)" stroke-width="2" fill="none"/>`;
  const t = (x, yy, s, a = "start") => `<text x="${x}" y="${yy}" text-anchor="${a}" font-size="11" fill="var(--ink)">${s}</text>`;
  g += t(x0 + 40, top - 14, "1 W into the solder pad (50 µm, k 58)") + t(x0 - 6, yb + 26, "axis", "start") +
    t(x0 + rc + 6, (top + yb) / 2, "r<tspan font-size='8' dy='3'>c</tspan><tspan dy='-3'> = p / √π</tspan>") + t(x0 + rc + 6, (top + yb) / 2 + 14, "adiabatic") +
    t(x0 + rc / 2, yb + 18, "far side at a fixed temperature", "middle") + t(x0 + 2, top + 14, "core") + t(x0 + rh + rw + 8, top + 30, "barrel and planes, cut at the hole");
  return `<svg class="cellsketch" viewBox="0 0 ${W} ${yb + 34}" role="img" aria-label="r–z via cell">${g}</svg>`;
}
function cellHTML(cellRows) {
  const done = cellRows.find((r) => r.t && r.t.k_cal && r.t.r_ref);
  const worked = done ? `<div class="viain">For the ${fmt(done.z.drill, 2)} mm ${esc(done.z.label)} (pitch ${fmt(done.t.pitch, 2)} mm):</div>
<math display="block"><msub><mi>R</mi><mtext>ref</mtext></msub><mo>=</mo><mn>${fmt(done.t.r_ref, 1)}</mn><mspace width="0.25em"/><mtext>K/W</mtext><mspace width="1.5em"/><msub><mi>k</mi><mtext>cal</mtext></msub><mo>=</mo><mn mathvariant="bold">${fmt(done.t.k_cal, 1)}</mn><mspace width="0.25em"/><mtext>W/mK</mtext><mspace width="1.5em"/><mtext>(${fmt(100 * (done.t.k_cal / done.t.k_area - 1), 1)} % vs the area formula, ${fmt(done.t.k_area, 1)})</mtext></math>`
    : `<p class="hint">No cell computed yet: they are solved before the first solve, or now with <i>Compute 2D cells</i>.</p>`;
  return `<p>Each via type is solved on its own as a detailed axisymmetric (r–z) cell in Elmer: the plated barrel and its core (air, resin, solder or copper), the board's planes and dielectrics over its span, a solder pad on the entry side, and resin out to the cell radius of its pitch.</p>
${cellSketch()}
<div class="viaeq">
<math display="block"><msub><mi>r</mi><mtext>c</mtext></msub><mo>=</mo><mfrac><mi>p</mi><msqrt><mi>π</mi></msqrt></mfrac><mspace width="2em"/><msub><mi>R</mi><mtext>ref</mtext></msub><mo>=</mo><mfrac><mrow><msub><mover><mi>T</mi><mo>‾</mo></mover><mtext>entry</mtext></msub><mo>−</mo><msub><mi>T</mi><mtext>far</mtext></msub></mrow><mrow><mn>1</mn><mspace width="0.2em"/><mtext>W</mtext></mrow></mfrac></math>
<math display="block"><msub><mi>R</mi><mtext>prism</mtext></msub><mo stretchy="false">(</mo><msub><mi>k</mi><mtext>cal</mtext></msub><mo stretchy="false">)</mo><mo>=</mo><msub><mi>R</mi><mtext>ref</mtext></msub><mspace width="1em"/><mtext>(the same cell with a solid via; secant on k)</mtext></math>
${worked}</div>
<p class="hint">The prisms of that via type get k<sub>cal</sub>. Within 1.7 % of a 3D detailed barrel on 36 via types (case_studies/via_validation). The cell assumes the planes inside a via's span connect to it, as for ground and power vias.</p>
<div class="row tight"><button id="viaCompute">Compute 2D cells</button><button id="viaComputeAll" title="also the via types that use the area formula, to compare">… for every type</button></div>`;
}
function refreshVias() {
  const m = S.proj.materials, mode = m.via_model || "auto";
  const vz = viaSizes(), types = S.viaTypes || [];
  const rows = vz.map((z) => { const t = viaTypeFor(z); return { z, t, cell: t ? !!t.cell : mode === "2d" }; });
  const seen = new Set(), showOpts = mode !== "area", ov = m.via_types || {};
  const trs = rows.map(({ z, t, cell }) => {
    const kTxt = cell
      ? (t && t.k_cal ? `<b>${fmt(t.k_cal, 1)}</b> <span class="hint">area ${fmt(z.k, 1)}</span>` : `<span class="hint">at solve · area ${fmt(z.k, 1)}</span>`)
      : `<b>${fmt(z.k, 1)}</b>${t && t.k_cal ? ` <span class="hint">2D ${fmt(t.k_cal, 1)}</span>` : ""}`;
    let opts = "";
    if (showOpts && t) {
      if (seen.has(t.key)) opts = `<tr class="optrow"><td></td><td colspan="4" class="hint">options: as the ${fmt(z.drill, 2)} mm row above (same drill and span)</td></tr>`;
      else {
        seen.add(t.key);
        const o = ov[t.key] || {};
        opts = `<tr class="optrow"><td></td><td colspan="4" class="vopts"><div class="vcap">2D-cell options</div><div class="vform">` + VIA_OPTS.filter(([, , , , ok]) => ok(t)).map(([k, l, unit, sc]) =>
          `<label><span class="vl">${l}</span><span class="vc"><input type="number" class="vopt" data-vk="${esc(t.key)}" data-vo="${k}" data-sc="${sc}" step="any" min="0" value="${o[k] ? +(o[k] * sc).toPrecision(4) : ""}" placeholder="–"> ${unit}</span></label>`).join("") + `</div></td></tr>`;
      }
    }
    return `<tr class="typerow"><td>${fmt(z.drill, 2)} mm</td><td>${esc(z.label)} · ${esc(z.from)}–${esc(z.to)}</td><td>${z.n}</td><td>${cell ? "<b>2D cell</b>" : "area formula"}</td><td>${kTxt}</td></tr>${opts}`;
  }).join("");
  $("#viaHoles").innerHTML = vz.length ? `<table class="viatable holes"><thead><tr><th>Drill</th><th>What · span</th><th>Count</th><th>Model</th><th>k W/mK</th></tr></thead><tbody>${trs}</tbody></table>
<p class="hint">${viaSkipText(vz)}Footprint plated holes (exposed-pad vias, pins, plated mounting holes) are modelled like through vias, from F.Cu to B.Cu.${showOpts ? " An option (bottom Ø of a tapered laser microvia, solder wicked into an open via, thinner plating over the middle, back-drilled stub) puts that via type on a 2D cell: the area formula can't express these." : ""}${S.viaTypesErr ? ` <span class="warnc">${esc(S.viaTypesErr)}</span>` : ""}</p>`
    : `<p class="hint">${vz.total ? viaSkipText(vz) : "This board has no vias or plated holes."}</p>`;
  const areaRows = rows.filter((r) => !r.cell), cellRows = rows.filter((r) => r.cell);
  $("#viaAreaBox").classList.toggle("hidden", !areaRows.length);
  $("#viaCellBox").classList.toggle("hidden", !cellRows.length && mode !== "2d");
  if (areaRows.length) {
    $("#viaAreaH").textContent = mode === "auto" ? `Area formula · ${areaRows.length === rows.length ? "every via type" : areaRows.map((r) => `${fmt(r.z.drill, 2)} mm ${r.z.label}`).join(", ")}` : "Area formula";
    $("#viaArea").innerHTML = areaHTML(areaRows[0].z) + (mode === "auto" && !cellRows.length
      ? `<p class="hint">No via type here needs a 2D cell under Auto (they are ordinary through holes, where the area formula is within a few %). Set an option on a type, or choose <i>2D cell</i>, to use one. <button id="viaComputeCmp" class="auto" title="solve every type's 2D cell to compare; the model keeps the area formula">compute 2D cells to compare</button></p>` : "");
  }
  if (cellRows.length || mode === "2d") {
    $("#viaCellH").textContent = mode === "auto" ? `2D cell calibration · ${cellRows.map((r) => `${fmt(r.z.drill, 2)} mm ${r.z.label}`).join(", ")}` : "2D cell calibration";
    $("#viaCell").innerHTML = cellHTML(cellRows);
  }
  const job = (stage) => () => startJob(stage);
  if ($("#viaCompute")) $("#viaCompute").onclick = job("vias");
  if ($("#viaComputeAll")) $("#viaComputeAll").onclick = job("vias-all");
  if ($("#viaComputeCmp")) $("#viaComputeCmp").onclick = job("vias-all");
  $$("#viaHoles input.vopt").forEach((i) => (i.onchange = () => {
    const vt = (m.via_types = m.via_types || {}), key = i.dataset.vk, k = i.dataset.vo, v = parseFloat(i.value) / +i.dataset.sc;
    vt[key] = vt[key] || {};
    if (v > 0) vt[key][k] = +v.toPrecision(6); else delete vt[key][k];
    if (!Object.keys(vt[key]).length) delete vt[key];
    changed(); clearTimeout(_viaTimer); _viaTimer = setTimeout(async () => { await fetchViaTypes(); refreshVias(); }, 400);
  }));
  if (S.viewV === "board") boardView($("#bvV"), { mode: "preview", nets: true, viaHi: true }); else drawV();
}
// stack-up thickness overrides (Materials & geometry)
function renderThickness() {
  const b = S.data.board;
  applyThickness();
  const tot = b.thickness;
  const ov = (S.proj.geometry.layer_thickness = S.proj.geometry.layer_thickness || {});
  const stats = Object.fromEntries((b.layer_stats || []).map((x) => [x.name, x]));
  const OZ = [[0.5, 0.0175], [1, 0.035], [2, 0.070], [3, 0.105]];
  // common prepreg (1080 / 2116 / 7628) and core thicknesses, mm
  const DIEL = [0.075, 0.1, 0.12, 0.2, 0.36, 0.71, 1.065, 1.2, 1.5];
  const ozOf = (t) => { const m = OZ.find(([, v]) => Math.abs(v - t) < 0.004); return m ? ` (${m[0]} oz)` : ""; };
  $("#thkTable").innerHTML = `<table class="data"><tr><th>Layer</th><th>Material</th><th>In the board file</th><th>Thickness used</th></tr>` +
    b.stackup.map((l) => {
      const st_ = stats[l.name];
      const sw = l.type === "copper" ? `<span class="sw" style="background:${LCOL(b.copper_layers.indexOf(l.name))};margin-right:6px"></span>` : "";
      const f = l.thickness_file ?? l.thickness, over = ov[l.name] != null;
      const quick = l.type === "copper"
        ? `<select class="ozsel" data-oz="${esc(l.name)}" title="copper weight"><option value="">oz…</option>${OZ.map(([o, v]) => `<option value="${v}">${o} oz (${fmt(v * 1000, 0)} µm)</option>`).join("")}</select>`
        : `<select class="ozsel" data-oz="${esc(l.name)}" title="common prepreg / core thicknesses"><option value="">typical…</option>${DIEL.map((v) => `<option value="${v}">${fmt(v * 1000, 0)} µm</option>`).join("")}</select>`;
      return `<tr${over ? ' class="over"' : ""}><td>${sw}${esc(l.name)}</td><td>${esc(l.material || (l.type === "copper" ? "copper" : "–"))}</td>` +
        `<td>${fmt(f * 1000, 0)} µm${l.type === "copper" ? ozOf(f) : ""}</td>` +
        `<td><input type="number" class="thk" data-l="${esc(l.name)}" step="1" min="1" value="${over ? +(ov[l.name] * 1000).toFixed(1) : ""}" placeholder="${fmt(f * 1000, 0)}" style="width:5.5em"> µm ${quick}</td>` +
        "</tr>";
    }).join("") +
    `<tr><td><b>Total</b></td><td></td><td>${fmt(b.stackup.reduce((a, l) => a + (l.thickness_file ?? l.thickness), 0), 3)} mm</td><td><b>${fmt(tot, 3)} mm</b></td></tr></table>` +
    `<div class="row tight"><label>All copper layers <select id="ozAll"><option value="">set…</option>${OZ.map(([o, v]) => `<option value="${v}">${o} oz (${fmt(v * 1000, 0)} µm)</option>`).join("")}<option value="file">as in the board file</option></select></label>` +
    `<button id="keepTotal" title="scale every dielectric layer by the same factor so the board is as thick as in the board file">Keep the board thickness (${fmt(b.stackup.reduce((a, l) => a + (l.thickness_file ?? l.thickness), 0), 3)} mm)</button>` +
    `<button id="thkReset">All as in the board file</button>` +
    `<span class="hint">Copper and dielectric thicknesses can be overridden for the model only (the board file is not touched); leave a box empty to use the file's value. Changing the copper alone changes the board thickness; <i>Keep the board thickness</i> then scales the dielectrics to make up the difference, as a fabricator would.</span></div>`;
  const setT = (name, mm) => {
    const l = b.stackup.find((x) => x.name === name);
    const f = l.thickness_file ?? l.thickness;
    if (!(mm > 0) || Math.abs(mm - f) < 1e-9) delete ov[name]; else ov[name] = +mm.toFixed(6);
    changed(); renderStep3();
  };
  $$("#thkTable input.thk").forEach((i) => (i.onchange = () => setT(i.dataset.l, parseFloat(i.value) / 1000)));
  $$("#thkTable select.ozsel").forEach((sl) => (sl.onchange = () => { if (sl.value) setT(sl.dataset.oz, parseFloat(sl.value)); }));
  $("#keepTotal").onclick = () => {
    const fileTot = b.stackup.reduce((a, l) => a + (l.thickness_file ?? l.thickness), 0);
    const cu = b.stackup.filter((l) => l.type === "copper").reduce((a, l) => a + l.thickness, 0);
    const di = b.stackup.filter((l) => l.type === "dielectric");
    const dNow = di.reduce((a, l) => a + l.thickness, 0);
    if (!(dNow > 0) || fileTot - cu <= 0) return;
    const f = (fileTot - cu) / dNow;
    for (const l of di) {
      const v = l.thickness * f, file = l.thickness_file ?? l.thickness;
      if (Math.abs(v - file) < 1e-9) delete ov[l.name]; else ov[l.name] = +v.toFixed(6);
    }
    changed(); renderStep3();
  };
  $("#thkReset").onclick = () => { for (const k of Object.keys(ov)) delete ov[k]; changed(); renderStep3(); };
  $("#ozAll").onchange = (e) => {
    const v = e.target.value;
    for (const l of b.stackup.filter((x) => x.type === "copper")) {
      const f = l.thickness_file ?? l.thickness;
      if (v === "file" || Math.abs(parseFloat(v) - f) < 1e-9) delete ov[l.name]; else if (v) ov[l.name] = parseFloat(v);
    }
    changed(); renderStep3();
  };
}
function renderStep3() {
  const m = S.proj.materials, g = S.proj.geometry;
  const st = S.data.board.stackup;
  const row = (label, key, val, unit, hint, mat, more = "") => `<tr><td>${label}</td><td><input type="number" step="any" data-m="${key}" value="${val}"> ${unit}</td><td>${mat ? `<select data-mm="${key}">${matOptions(val)}</select>${more}` : `<span class="hint">${hint || ""}</span>`}</td></tr>`;
  let h = row("Copper conductivity", "copper_k", m.copper_k, "W/mK", "pure copper 385–398 (also the via plating, Vias step)", false);
  for (const l of st.filter((x) => x.type === "dielectric"))
    h += row(`${esc(l.name)} <span class="hint">(${esc(l.material || "dielectric")}, ${fmt(l.thickness * 1000, 0)} µm)</span>`, "d:" + l.name, m.dielectric_k[l.name] ?? 0.3, "W/mK", "", true,
      ` <label class="inpl" title="The glass weave conducts better along the board than through it. Empty: the same as through it. It counts most for lone tracks: the default 0.3 W/mK runs them hot, 0.5 to 0.9 is typical of FR4 in-plane.">in-plane <input type="number" step="any" min="0" data-mi="${esc(l.name)}" value="${(m.dielectric_k_inplane || {})[l.name] ?? ""}" placeholder="${m.dielectric_k[l.name] ?? 0.3}"> W/mK</label>`);
  $("#matTable").innerHTML = h;
  renderThickness();
  const setM = (key, v) => { if (key.startsWith("d:")) m.dielectric_k[key.slice(2)] = v; else m[key] = v; changed(); draw3d3Soon(); };
  $$("#matTable [data-m]").forEach((i) => i.addEventListener("change", () => setM(i.dataset.m, parseFloat(i.value))));
  $$("#matTable [data-mi]").forEach((i) => i.addEventListener("change", () => {
    const v = parseFloat(i.value), all = Object.entries(m.dielectric_k_inplane || {}).filter(([n]) => n !== i.dataset.mi);
    if (v > 0) all.push([i.dataset.mi, v]); else i.value = "";
    m.dielectric_k_inplane = Object.fromEntries(all); changed();
  }));
  $$("#matTable [data-mm]").forEach((s) => s.addEventListener("change", () => { if (s.value) { setM(s.dataset.mm, parseFloat(s.value)); renderStep3(); } }));
  $("#cuSource").value = g.copper_source || "kicad";
  $("#cuSource").disabled = isVoxel();
  $("#cuSource").onchange = (e) => { g.copper_source = e.target.value; changed(); renderStep3(); };
  const kc = (S.env || {}).kicad_cli || {};
  $("#cuSourceInfo").textContent = (g.copper_source || "kicad") !== "kicad" ? "pads, tracks and zones read from the board file"
    : kc.found ? `kicad-cli ${kc.version}: KiCad's exact copper shapes` : `${kc.note || "kicad-cli not found"}: the built-in reader is used`;
  $("#cuSourceInfo").style.color = (g.copper_source || "kicad") === "kicad" && !kc.found ? "var(--warn)" : "";
  for (const [id, k] of [["incZones", "include_zones"], ["incTracks", "include_tracks"], ["incCustom", "custom_pads"]]) {
    $("#" + id).checked = g[k] !== false;
    $("#" + id).onchange = (e) => { g[k] = e.target.checked; changed(); };
  }
  const r = g.region;
  $("#regAll").checked = !r; $("#regCrop").checked = !!r;
  $("#regionBox").classList.toggle("hidden", !r);
  if (r) ["rx0", "ry0", "rx1", "ry1"].forEach((id, i) => ($("#" + id).value = r[i]));
  regionNote(r);
  if (!S.view3) S.view3 = r ? "board" : "stack";
  applyView3();
  boardView($("#bv3"), { mode: "preview", nets: true });
  draw3d3Soon();
  renderNets();
}
// ------------------------------------------------------------------ Vias step (internal 10)
async function renderStep10() {
  const m = S.proj.materials, g = S.proj.geometry;
  try { await loadNets(); } catch (e) { /* nets optional: all counted */ }
  const row = (label, key, val, unit, hint) => `<tr><td>${label}</td><td><input type="number" step="any" data-m="${key}" value="${val}"> ${unit}</td><td><span class="hint">${hint}</span></td></tr>`;
  $("#viaSet").innerHTML = row("Via plating thickness", "via_plating", m.via_plating, "mm", "typ. 0.018–0.025") +
    row("Via fill conductivity", "via_fill_k", m.via_fill_k, "W/mK", "0 = empty, ~0.3 epoxy, ~3–9 conductive fill") +
    row("Through-hole pad fill", "pth_fill_k", m.pth_fill_k ?? 0, "W/mK", "components' plated holes: the solder round the lead (58 SAC305, 50 SnPb; 0 = empty plating only)") +
    `<tr><td>Copper conductivity</td><td>${fmt(m.copper_k, 0)} W/mK</td><td><span class="hint">from Materials &amp; geometry</span></td></tr>`;
  const mode = m.via_model || "auto";
  $("#viaModelBox").innerHTML = `<div class="vmcards">` + VIA_MODELS.map(([v, l, tag, d]) =>
    `<label class="vmcard${v === mode ? " on" : ""}"><input type="radio" name="viaModel" value="${v}"${v === mode ? " checked" : ""}><span><b>${l}</b> <span class="pill muted">${tag}</span><br><span class="hint">${d}</span></span></label>`).join("") + `</div>`;
  $$("#viaModelBox input[name=viaModel]").forEach((r) => (r.onchange = async () => {
    m.via_model = r.value; changed();
    $$("#viaModelBox .vmcard").forEach((c) => c.classList.toggle("on", c.querySelector("input").checked));
    await fetchViaTypes(); refreshVias();
  }));
  $("#viaBlocks").checked = (g.via_mode || "prisms") === "blocks";
  $("#viaBlocksL").classList.toggle("hidden", !feat("via_blocks"));
  $("#viaOff").innerHTML = offNotice(["via_blocks"]);
  wireOffFix($("#viaOff"), () => renderStep10());
  $("#viaBlocks").onchange = (e) => { if (e.target.checked) g.via_mode = "blocks"; else delete g.via_mode; changed(); };
  $("#incVias").checked = g.include_vias !== false;
  $("#incVias").onchange = async (e) => { g.include_vias = e.target.checked; changed(); await fetchViaTypes(); refreshVias(); };
  // plating and fill change every via type's 2D cell: fetch the types again, or the
  // table keeps showing the old cell's k beside the new area-formula value
  const setV = async (key, v) => { m[key] = v; changed(); refreshVias(); await fetchViaTypes(); if (S.step === 10) refreshVias(); };
  $$("#viaSet [data-m]").forEach((i) => i.addEventListener("change", () => setV(i.dataset.m, parseFloat(i.value))));
  if (!S.viewV) S.viewV = "section";
  applyViewV();
  refreshVias();                      // counts and the area formula at once; the 2D-cell results follow
  await fetchViaTypes();
  if (S.step === 10) refreshVias();
}
function applyViewV() {
  const v = S.viewV || "section";
  $$("#vVSeg button").forEach((x) => x.classList.toggle("on", x.dataset.v === v));
  $("#vV_section").classList.toggle("hidden", v !== "section");
  $("#vV_board").classList.toggle("hidden", v !== "board");
  $("#vVscaleLbl").classList.toggle("hidden", v !== "section");
}
async function drawV() {
  if (S.step !== 10 || (S.viewV || "section") !== "section") return;
  const V = await v3();
  const vw = await viewer("v3dV");
  const m = S.proj.materials;
  const layers = S.data.board.stackup.map((l) => ({ ...l, k: l.type === "copper" ? m.copper_k : (m.dielectric_k[l.name] ?? 0.3) }));
  vw.show(V.stackScene(layers, null, { toScale: $("#vVscale").checked, vias: viaSizes().slice(0, 4) }),
    { refit: true, view: new (await import("./vendor/three.module.min.js")).Vector3(-0.3, 0.22, 1) });
}
// Materials & geometry: the preview shows the stack-up or the board (nets modelled, region)
function applyView3() {
  const v = S.view3 || "stack";
  $$("#v3Seg button").forEach((x) => x.classList.toggle("on", x.dataset.v === v));
  $("#v3_stack").classList.toggle("hidden", v !== "stack");
  $("#v3_board").classList.toggle("hidden", v !== "board");
  $("#v3scaleLbl").classList.toggle("hidden", v !== "stack");
}
// ---- copper nets to model (geometry.nets: all | sources | power | custom)
async function loadNets() {
  const key = [S.path, S.proj.sources.map((s) => s.ref).join(","), S.proj.geometry.custom_pads].join("|");
  if (S.nets && S.netsKey === key) return S.nets;
  S.nets = await api("nets", { project: S.proj, project_path: S.path });
  S.netsKey = key;
  return S.nets;
}
function netKeep() {          // Set of the nets modelled, or null = all
  const g = S.proj.geometry.nets || { mode: "all" };
  if (!S.nets || g.mode === "all") return null;
  if (g.mode === "custom") return new Set(g.list || []);
  return new Set(Object.keys(S.nets[g.mode] || {}));
}
async function renderNets() {
  const g = S.proj.geometry;
  g.nets = g.nets || { mode: "all" };
  const redraw = () => boardView($("#bv3"), { mode: "preview", nets: true });
  $("#netMode").value = g.nets.mode;
  $("#netMode").onchange = (e) => {
    const m = e.target.value;
    g.nets = m === "custom" ? { mode: "custom", list: [...(netKeep() || Object.keys((S.nets && S.nets.stats) || {}))] } : { mode: m };
    changed(); renderNets(); redraw();
  };
  let N;
  try { N = await loadNets(); } catch (e) { $("#netSummary").textContent = e.message; return; }
  redraw();
  const keep = netKeep(), st = N.stats;
  const names = Object.keys(st).sort((a, b) => st[b].zone_total_mm2 - st[a].zone_total_mm2 || st[b].track_mm - st[a].track_mm || a.localeCompare(b));
  const isKept = (n) => !keep || keep.has(n);
  const sum = (f, sel) => names.filter(sel).reduce((a, n) => a + f(st[n]), 0);
  const za = sum((x) => x.zone_total_mm2, () => true), zk = sum((x) => x.zone_total_mm2, isKept);
  const va = sum((x) => x.vias, () => true), vk = sum((x) => x.vias, isKept);
  $("#netSummary").textContent = keep
    ? `Modelling ${names.filter(isKept).length} of ${names.length} nets: ${za ? fmt(100 * zk / za, 0) : 0} % of the zone copper, ${vk} of ${va} vias.`
    : `Modelling all ${names.length} nets (${fmt(za, 0)} mm² of zones, ${va} vias).`;
  const layers = S.data.board.copper_layers;
  $("#netTable").innerHTML = `<tr><th></th><th>Net</th><th title="filled zone area; hover for the area per copper layer">Zones mm²</th><th>Tracks mm</th><th>Vias</th><th>Pads</th><th>Heat sources</th></tr>` +
    names.map((n) => {
      const x = st[n], src = N.sources[n] || [], pw = N.power[n];
      const per = layers.filter((l) => x.zone_mm2[l]).map((l) => `${l} ${fmt(x.zone_mm2[l], 0)}`).join(", ");
      return `<tr data-net="${esc(n)}" class="${isKept(n) ? "kept" : "dropped"}"><td><input type="checkbox" ${isKept(n) ? "checked" : ""}></td>` +
        `<td>${esc(n)}${pw ? ' <span class="pill" title="' + esc(pw.join("; ")) + '">power</span>' : ""}</td>` +
        `<td title="${esc(per)}">${x.zone_total_mm2 ? fmt(x.zone_total_mm2, 0) : "–"}</td><td>${x.track_mm ? fmt(x.track_mm, 1) : "–"}</td>` +
        `<td>${x.vias || "–"}</td><td>${x.pads || "–"}</td><td class="hint" title="${esc(src.join(", "))}">${esc([...new Set(src.map((y) => y.split(" ")[0]))].join(", "))}</td></tr>`;
    }).join("");
  $$("#netTable tr[data-net]").forEach((tr) => {
    const n = tr.dataset.net;
    tr.querySelector("input").onchange = (e) => {
      const cur = new Set(keep || names);
      if (e.target.checked) cur.add(n); else cur.delete(n);
      g.nets = { mode: "custom", list: [...cur] };
      changed(); renderNets(); redraw();
    };
    tr.onmouseenter = () => { S.netHover = n; redraw(); };
    tr.onmouseleave = () => { S.netHover = null; redraw(); };
  });
}
function fitRegion() {
  const mg = parseFloat($("#regMargin").value) || 0;
  const pts = S.proj.sources.flatMap((s) => { const f = fpByRef(s.ref); if (!f) return []; const q = partBox(f); return [[q[0], q[1]], [q[4], q[5]], [q[2], q[3]], [q[6], q[7]]]; });
  if (!pts.length) { alert("Add heat sources first."); return; }
  const [bx0, by0, bx1, by1] = S.data.board.bbox;
  const r = [Math.max(bx0, Math.min(...pts.map((p) => p[0])) - mg), Math.max(by0, Math.min(...pts.map((p) => p[1])) - mg),
    Math.min(bx1, Math.max(...pts.map((p) => p[0])) + mg), Math.min(by1, Math.max(...pts.map((p) => p[1])) + mg)];
  S.proj.geometry.region = r.map((v) => +v.toFixed(3));
  S.view3 = "board";
  changed(); renderStep3();
}

// ------------------------------------------------------------------ step 4
function surfaceList() {
  const out = Object.entries(S.data.surfaces).map(([k, d]) => ({ key: k, desc: d }));
  for (const s of S.proj.sources) {
    out.push({ key: `src_${safe(s.ref)}_top`, desc: `${s.ref}: far face of the body`, per: true });
    out.push({ key: `src_${safe(s.ref)}_sides`, desc: `${s.ref}: other exposed faces`, per: true });
  }
  return out;
}
function safe(n) { return n.replace(/[^A-Za-z0-9_]/g, "_"); }
function expand(names) {
  const refs = S.proj.sources.map((s) => safe(s.ref));
  return names.flatMap((n) => n === "top" ? ["top_cu", "top_bare"] : n === "sources_top" ? refs.map((r) => `src_${r}_top`) : n === "sources_sides" ? refs.map((r) => `src_${r}_sides`) : [n]);
}
function bcPreset(kind) {
  const T = +S.proj.ambient_C;
  const all = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges", "sources_top", "sources_sides"];
  if (S.proj.boundaries.length && !confirm("Replace the current boundary conditions?")) return;
  S.proj.boundaries = {
    coldplate: [{ name: "Cold plate under the board", type: "fixed", T, surfaces: ["bottom_cu", "bottom_bare"] }],
    air: [{ name: "Natural convection + radiation", type: "convection", h_mode: "natural", h: 10, emissivity: 0.9, surfaces: all }],
    heatsink: [{ name: "Heatsink on the components", type: "fixed", T: T + 20, surfaces: ["sources_top"], interface: [{ name: "thermal grease", t: 0.05, k: 3 }] },
      { name: "Still air elsewhere", type: "convection", h_mode: "natural", h: 10, emissivity: 0.9, surfaces: all.filter((s) => s !== "sources_top") }],
  }[kind];
  S.activeBc = 0; changed(); renderStep4();
}
// layers between a fixed-temperature boundary and the board (project.effective_bc: h = 1 / R'')
const IFC_PRESETS = [["solder mask", 0.02, 0.25], ["thermal grease", 0.05, 3], ["gap pad", 0.5, 3], ["phase-change pad", 0.1, 5],
  ["graphite sheet", 0.1, 5], ["Kapton film", 0.025, 0.12], ["air gap", 0.05, 0.026]];
function ifcR(b) {
  const r = (b.interface || []).reduce((a, l) => a + (l.t > 0 && l.k > 0 ? l.t * 1e-3 / l.k : 0), 0);
  return r + (b.contact_h > 0 ? 1 / b.contact_h : 0);
}
function ifcHTML(b) {
  const r = ifcR(b), L = b.interface || [];
  const rows = L.map((l, j) => `<tr><td><input data-il="${j}" data-f="name" value="${esc(l.name || "")}" class="ifcname" aria-label="layer name"></td>
    <td><input type="number" step="any" min="0" data-il="${j}" data-f="t" value="${+(l.t * 1000).toFixed(3)}" aria-label="thickness µm"></td>
    <td><input type="number" step="any" min="0" data-il="${j}" data-f="k" value="${l.k}" aria-label="k W/mK"></td>
    <td class="hint">${l.t > 0 && l.k > 0 ? fmt(l.t * 1e3 / l.k, 1) : ""}</td>
    <td><button class="x" data-ilrm="${j}" title="Remove this layer">×</button></td></tr>`).join("");
  return `<div class="ifc"><div class="ifchd"><b>Between the board and this temperature</b></div>
    <div class="vform">
      <label><span class="vl">Add layer</span><span class="vc"><select data-iladd><option value="">+ add a layer…</option>${IFC_PRESETS.map(([n, t, k], q) => `<option value="${q}">${n} (${fmt(t * 1000, 0)} µm, k ${k})</option>`).join("")}<option value="custom">custom layer</option></select></span></label>
      <label><span class="vl">Contact</span><span class="vc"><input type="number" step="any" min="0" data-p="contact_h" value="${b.contact_h || ""}" placeholder="–"> W/m²K</span></label></div>
    ${L.length ? `<table class="ifctab"><thead><tr><th>Layer</th><th>Thickness µm</th><th>k W/mK</th><th>R″ mm²K/W</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : ""}
    <div class="hint">${r > 0 ? `R″ = <b>${fmt(r * 1e6, 1)} mm²K/W</b>: solved as h = <b>${fmt(1 / r, 0)} W/m²K</b> to ${b.T ?? 25} °C (no layer is meshed)` : "No layer: the board is clamped at this temperature (an ideal contact). Real boards have solder mask and usually a TIM in between."}</div></div>`;
}
function maskedHTML(b) {
  if ((S.proj.geometry.solder_mask || "none") !== "board") return "";
  return `<div class="vform masked"><label><span class="vl">Masked areas</span><span class="vc"><select data-p="masked"><option value="mask"${b.masked !== "none" ? " selected" : ""}>touch it through the mask</option><option value="none"${b.masked === "none" ? " selected" : ""}>don't touch it (insulated)</option></select></span></label>
    <span class="hint full">Exposed copper touches it ${(b.interface || []).length ? "through the layers above" : "directly"}.</span></div>`;
}
// Solder mask and finish (kitherm/mask.py): read from the board, or none
async function renderMask() {
  const g = S.proj.geometry, m = S.proj.materials, box = $("#maskBox");
  if (!S.maskData || S.maskKey !== S.path) {
    try { S.maskData = await api("mask", { project: S.proj, project_path: S.path }); S.maskKey = S.path; }
    catch (e) { box.innerHTML = `<span class="hint">${esc(e.message)}</span>`; return; }
  }
  const d = S.maskData, on = (g.solder_mask || "none") === "board", fin = m.finish || "hasl";
  const t = (s) => d.t[s] ? `${fmt(d.t[s] * 1000, 0)} µm` : `${fmt(d.mask_t * 1000, 0)} µm (not in the stack-up)`;
  const eps = m.finish_emissivity ?? d.finishes[fin]?.emissivity ?? 0.1;
  box.innerHTML = `<label class="chk"><input type="radio" name="smask" value="board"${on ? " checked" : ""}> Read the solder mask from the board: masked and exposed areas each get their own settings</label>
    <label class="chk"><input type="radio" name="smask" value="none"${on ? "" : " checked"}> No mask: every board face as one surface (as before; for unmasked boards)</label>
    ${on ? `<table class="form">
      <tr><td>Openings</td><td colspan="2">top: ${d.count.F.pads} pads, ${d.count.F.shapes} shapes (${fmt(d.area_mm2.F, 0)} mm²) · bottom: ${d.count.B.pads} pads, ${d.count.B.shapes} shapes (${fmt(d.area_mm2.B, 0)} mm²)</td></tr>
      <tr><td>Mask</td><td><input type="number" step="any" min="0" id="maskK" value="${m.mask_k ?? d.mask_k}"> W/mK</td><td class="hint">thickness from the stack-up: top ${t("F")}, bottom ${t("B")}</td></tr>
      <tr><td>Exposed copper finish</td><td><select id="maskFin">${Object.entries(d.finishes).map(([k, f]) => `<option value="${k}"${k === fin ? " selected" : ""}>${esc(f.label)}${f.emissivity != null ? ` (ε ${f.emissivity})` : ""}</option>`).join("")}</select></td>
        <td><label>ε <input type="number" step="0.01" min="0" max="1" id="maskEps" value="${eps}"${fin === "custom" ? "" : " disabled"}></label></td></tr></table>
    <p class="hint">Every method takes the mask: still air, a cold plate or heatsink, and forced air (quick, airflow simulation, saved h, with or without buoyancy). Convection and radiation: masked faces keep the boundary's emissivity (mask ≈ 0.9) and add the mask's t/k in series; exposed copper radiates with the finish's ε. Cold plate or heatsink: exposed copper touches it, masked areas through the mask or not at all (set on the boundary). Openings: pads on the mask layers (with their margin) and shapes or zones drawn on F.Mask / B.Mask. Vias count as tented. The split follows the mesh: opening edges are as sharp as the elements there.</p>` : ""}`;
  $$("#maskBox input[name=smask]").forEach((r) => (r.onchange = () => { g.solder_mask = r.value; changed(); renderStep4(); }));
  if ($("#maskK")) $("#maskK").onchange = (e) => { m.mask_k = parseFloat(e.target.value); changed(); };
  if ($("#maskFin")) $("#maskFin").onchange = (e) => {
    m.finish = e.target.value;
    if (m.finish === "custom") m.finish_emissivity = m.finish_emissivity ?? 0.1; else m.finish_emissivity = undefined;
    changed(); renderMask();
  };
  if ($("#maskEps")) $("#maskEps").onchange = (e) => { m.finish_emissivity = parseFloat(e.target.value); changed(); };
  if (S.view4 === "F" || S.view4 === "B") drawMaskView();
}
function drawMaskView() {
  const d = S.maskData; if (!d) return;
  const s = S.view4;
  boardView($("#bvM"), { mode: "preview", side: s === "B" ? "bottom" : "top", maskOpen: d[s] });
  $("#maskInfo").textContent = `${s === "B" ? "Bottom" : "Top"}: ${d[s].length} openings, ${fmt(d.area_mm2[s], 0)} mm²` +
    ((S.proj.geometry.solder_mask || "none") === "board" ? "." : " (not used: the project models no mask).");
}
function applyView4() {
  const v = S.view4 || "sketch";
  $$("#v4Seg button").forEach((x) => x.classList.toggle("on", x.dataset.v === v));
  $("#v4_sketch").classList.toggle("hidden", v !== "sketch");
  $("#v4_mask").classList.toggle("hidden", v === "sketch");
  if (v !== "sketch") drawMaskView();
}
function renderStep4() {
  $("#ambient").value = S.proj.ambient_C;
  $("#orient").value = S.proj.geometry.orientation || "horizontal";
  $("#orient").onchange = (e) => { S.proj.geometry.orientation = e.target.value; changed(); };
  $("#orientRow").classList.toggle("hidden", !S.proj.boundaries.some((b) => b.type === "convection" && b.h_mode === "natural"));
  const B = S.proj.boundaries;
  const surfs = surfaceList();
  const owner = {};
  B.forEach((b, i) => expand(b.surfaces).forEach((s) => (owner[s] = i)));
  $("#bcList").innerHTML = B.map((b, i) => {
    const amb = +S.proj.ambient_C;
    const row = (l, c) => `<label><span class="vl">${l}</span><span class="vc">${c}</span></label>`;
    const air = `<div class="vl">air</div><div class="vc airt" title="Convection and radiation are to the Ambient air temperature (Presets row)"><b>${fmt(amb, 1)} °C</b> <span class="hint">(Ambient)</span></div>`;
    const p = b.type === "fixed" ? row("Temperature", `<input type="number" step="any" data-p="T" value="${b.T ?? amb}"> °C`)
      : b.type === "convection" ? row("h", `<select data-p="h_mode"><option value="fixed"${b.h_mode !== "natural" ? " selected" : ""}>fixed</option><option value="natural"${b.h_mode === "natural" ? " selected" : ""}>natural convection, from the solved temperature</option></select>`) +
        (b.h_mode === "natural"
          ? `<div class="vl"></div><div class="vc hint">each surface gets its own h from textbook correlations at its solved temperature (up-facing, down-facing, vertical). Fast; against 22 measured still-air boards it averaged +3 % (mean error 11 %; TI AN-1520 −11 %, LM1117 +1 %, Nexperia +11 %). For one board, the simulated still air (Airflow around the board › Still air) takes hours; on AN-1520 it read +7 / −0.5 % · <a href="/decks/natural-convection.pdf" target="_blank" rel="noopener">how it works (slides) ›</a></div>`
          : row("h value", `<input type="number" step="any" data-p="h" value="${b.h ?? 10}"> W/m²K`)) +
        air + row("emissivity", `<input type="number" step="0.05" min="0" max="1" data-p="emissivity" value="${b.emissivity ?? 0}">`)
      : row("q", `<input type="number" step="any" data-p="q" value="${b.q ?? 0}"> W/m² into the board`);
    const mine = new Set(expand(b.surfaces));
    const checks = surfs.map((s) => {
      const exp = expand([s.key]);
      const takenBy = exp.map((e) => owner[e]).find((o) => o !== undefined && o !== i);
      const checked = b.surfaces.includes(s.key) || (s.per && mine.has(s.key) && !b.surfaces.includes(s.key) ? "indet" : false);
      return `<label class="${takenBy !== undefined && !b.surfaces.includes(s.key) ? "taken" : ""}" title="${esc(s.desc)}${takenBy !== undefined ? " — used by '" + esc(B[takenBy].name) + "'" : ""}">
        <input type="checkbox" data-s="${s.key}" ${checked === true ? "checked" : ""} ${checked === "indet" ? "checked disabled" : ""} ${takenBy !== undefined && !b.surfaces.includes(s.key) ? "disabled" : ""}> ${esc(s.key)}</label>`;
    }).join("");
    return `<div class="bc ${i === S.activeBc ? "active" : ""}" data-i="${i}">
      <div class="hd"><span class="sw" style="background:${BC_COLORS[i % BC_COLORS.length]}"></span>
        <input data-p="name" value="${esc(b.name)}" class="grow">
        <select data-p="type"><option value="fixed" ${b.type === "fixed" ? "selected" : ""}>Fixed temperature</option><option value="convection" ${b.type === "convection" ? "selected" : ""}>Convection (+ radiation)</option><option value="flux" ${b.type === "flux" ? "selected" : ""}>Heat flux</option></select>
        <button class="x" data-del="${i}" title="Remove" style="border:0;background:none;font-size:18px">×</button></div>
      <div class="params vform">${p}</div>
      ${b.type === "fixed" ? ifcHTML(b) + maskedHTML(b) : ""}
      <div class="surfs">${checks}</div></div>`;
  }).join("") || `<p class="hint">No boundary conditions — choose a preset or add one.</p>`;
  $$(".bc").forEach((card) => {
    const i = +card.dataset.i, b = B[i];
    card.addEventListener("click", () => { if (S.activeBc !== i) { S.activeBc = i; $$(".bc").forEach((c) => c.classList.toggle("active", +c.dataset.i === i)); drawSketch(); } });
    $$("[data-p]", card).forEach((inp) => inp.addEventListener("change", () => {
      const k = inp.dataset.p;
      b[k] = k === "name" || k === "type" ? inp.value : parseFloat(inp.value);
      if (k === "contact_h" && !(b[k] > 0)) b[k] = undefined;
      if (k === "masked") b[k] = inp.value === "none" ? "none" : undefined;
      if (k === "h_mode") b[k] = inp.value === "natural" ? "natural" : undefined;
      if (k === "type" && b.type === "convection") b.T = undefined;                // convection is always to the Ambient air
      if (k === "type" && b.type === "fixed" && (b.T === undefined || b.T === null)) b.T = +S.proj.ambient_C;
      changed(); if (k === "type" || k === "contact_h" || k === "h_mode" || k === "T") setTimeout(renderStep4, 0);   // after the blur
    }));
    $$("[data-s]", card).forEach((cb) => cb.addEventListener("change", () => {
      const k = cb.dataset.s;
      if (cb.checked) {
        b.surfaces.push(k);
        if (k === "sources_top" || k === "sources_sides") { const suf = k.split("_")[1]; b.surfaces = b.surfaces.filter((x) => !(x.startsWith("src_") && x.endsWith("_" + suf))); }
      } else b.surfaces = b.surfaces.filter((x) => x !== k);
      changed(); renderStep4();
    }));
    $("[data-del]", card).addEventListener("click", (ev) => { ev.stopPropagation(); B.splice(i, 1); S.activeBc = 0; changed(); renderStep4(); });
    const add = $("[data-iladd]", card);
    if (add) add.addEventListener("change", () => {
      if (!add.value) return;
      const pr = IFC_PRESETS[+add.value];
      (b.interface = b.interface || []).push(pr ? { name: pr[0], t: pr[1], k: pr[2] } : { name: "layer", t: 0.1, k: 1 });
      changed(); renderStep4();
    });
    $$("[data-il]", card).forEach((inp) => inp.addEventListener("change", () => {
      const l = b.interface[+inp.dataset.il], f = inp.dataset.f;
      l[f] = f === "name" ? inp.value : f === "t" ? parseFloat(inp.value) / 1000 : parseFloat(inp.value);
      changed(); setTimeout(renderStep4, 0);
    }));
    $$("[data-ilrm]", card).forEach((bt) => bt.addEventListener("click", (ev) => {
      ev.stopPropagation(); b.interface.splice(+bt.dataset.ilrm, 1);
      if (!b.interface.length) b.interface = undefined;
      changed(); renderStep4();
    }));
  });
  drawSketch();
  renderMask();
  applyView4();
  renderAirCard();
}
// ---- forced air (a fan): project.airflow, the board <-> air loop (airbox.run_board_loop)
const AIR_INLETS = [["-x", "left", "→"], ["+x", "right", "←"], ["-y", "bottom", "↑"], ["+y", "top", "↓"]];
const AIR_DEF = { margins: { up: null, down: null, side: null, above: 20, below: 10 }, mesh: { near: 0.5, part: 0.4, wall: 0.2, far: 4 } };
const airOn = () => !!(S.proj && S.proj.airflow && S.proj.airflow.enabled);
const airMethod = () => (isVoxel() ? "simulation" : (airOn() && S.proj.airflow.method) || (feat("airflow_simulation") ? "simulation" : "quick"));
const AIR_METHODS = [["quick", "Quick: forced + natural", "the flat-plate h blended per surface with natural convection, (h_N³ + h_F³)^⅓: one solve plus the natural-h iteration (seconds); for flat boards with parts of similar, low height, and for slow fans"],
  ["simulation", "Airflow simulation", "the airflow around the parts, then board and air in turn (minutes); for boards with tall parts"],
  ["frozen", "Saved h", "the h a finished airflow simulation found, kept for quick re-solves while only powers or materials change"]];
// the card's mode, read from project.airflow (no field of its own): off;
// still air = the airflow simulation with buoyancy at 0 m/s; fan = the rest
function airMode(a = (S.proj && S.proj.airflow) || {}) {
  if (!a.enabled) return "off";
  const stillSpeed = !(+a.speed_m_s > 0) && !(+a.cfm > 0);
  return (a.method || "simulation") === "simulation" && a.buoyancy && stillSpeed ? "still" : "fan";
}
function setAirMode(mode) {
  const a = (S.proj.airflow = { ...(S.proj.airflow || {}) });
  if (mode === "off") a.enabled = false;
  else if (mode === "still") {
    if (+a.speed_m_s > 0) S.fanSpeed = +a.speed_m_s;      // back to it on Fan
    Object.assign(a, { enabled: true, method: "simulation", buoyancy: true, speed_m_s: 0, cfm: null });
    if (!a.inlet) a.inlet = "-x";
  } else {
    if (airMode(a) === "still") a.buoyancy = false;     // a fan at speed: no buoyancy unless ticked (it costs hours)
    a.enabled = true;
    if (!a.inlet) a.inlet = "-x";
    if (!a.method) a.method = isVoxel() || feat("airflow_simulation") ? "simulation" : "quick";
    if (!(+a.speed_m_s > 0) && !(+a.cfm > 0)) a.speed_m_s = S.fanSpeed || 2;
  }
  changed(); renderAirCard();
  if (S.step === 6) renderStudy();
}
function renderAirCard() {
  const a = S.proj.airflow || {};
  const mode = airMode(a);
  const canStill = isVoxel() || (feat("airflow_simulation") && feat("buoyancy"));
  $$("#airMode button").forEach((b) => {
    b.classList.toggle("on", b.dataset.mode === mode);
    b.setAttribute("aria-pressed", b.dataset.mode === mode ? "true" : "false");
    if (b.dataset.mode === "still") {
      b.disabled = !canStill && mode !== "still";
      b.title = canStill || mode === "still" ? "the still air around the board simulated: it rises as it warms (buoyancy), no fan"
        : "simulating still air needs the airflow simulation and buoyancy (experimental: Settings › Experimental features)";
    }
    b.onclick = () => { if (b.dataset.mode !== mode) setAirMode(b.dataset.mode); };
  });
  const el = $("#airCard");
  if (isVoxel()) {
    if (a.enabled) return renderAirCardVoxel(a, mode, el);
    el.innerHTML = `<p class="hint">Off: the convection boundaries above use their own h (fixed, or the natural-convection correlations). <i>Still air</i> and <i>Fan</i> put a box of air around the board on the voxel grid: board, parts and air solved together on the selected backend.</p>`;
    return;
  }
  if (!a.enabled) {
    el.innerHTML = `<p class="hint">Off: the convection boundaries above use their own h (fixed, or the natural-convection correlations). <i>Still air</i> simulates the air around the board instead, rising as it warms; <i>Fan</i> blows air across it at a speed you set · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">how it works (slides) ›</a></p>`;
    return;
  }
  const still = mode === "still";
  const m = { ...AIR_DEF.margins, ...(a.margins || {}) }, ms = { ...AIR_DEF.mesh, ...(a.mesh || {}) };
  const unit = a.cfm ? "cfm" : "ms";
  const row = (l, c, t) => `<label${t ? ` title="${esc(t)}"` : ""}><span class="vl">${l}</span><span class="vc">${c}</span></label>`;
  const num = (k, v, ph) => `<input type="number" step="any" min="0" data-a="${k}" value="${v ?? ""}" placeholder="${ph}" style="width:4.5em">`;
  const env = S.env || {};
  const warn = [];
  const fixed = S.proj.boundaries.filter((b) => b.type === "fixed");
  if (a.enabled && !a.method && S.env && !feat("airflow_simulation")) { a.method = "quick"; changed(); }   // no method saved: quick while the simulation is off
  const meth = a.method || (feat("airflow_simulation") ? "simulation" : "quick");
  const blocked = meth !== "quick" && !feat("airflow_simulation");      // the board uses the simulation while it is off: the notice only
  if (fixed.length && meth !== "quick") warn.push(`${fixed.map((b) => `'${esc(b.name)}'`).join(", ")}: fixed temperature, not combined with the airflow yet; ${fixed.length > 1 ? "those faces keep their" : "its faces keep their"} fixed temperature and only the convection faces get the air.`);
  if (!S.proj.boundaries.some((b) => b.type === "convection" && b.surfaces.length)) warn.push("The air replaces the convection boundaries, and there is none: add one (e.g. the still-air preset) on the faces the air reaches.");
  if (meth === "simulation" && env.own && !env.own.scipy) warn.push("The air's temperature is solved with our own finite-element code: it needs SciPy (<code>python3 -m pip install scipy</code>; SPARTA optional, faster).");
  const flowEng = a.flow_engine || (env.settings || {}).flow_engine || (env.defaults || {}).flow_engine || "sparta";
  if (meth === "simulation" && flowEng === "elmer" && env.elmer && !env.elmer.mode) warn.push("The airflow is solved with Elmer (FlowSolve), and Elmer was not found (Settings › Tool locations; or Settings › Experimental › Airflow solver: SPARTA).");
  if (meth === "simulation" && flowEng === "sparta" && env.own && !env.own.sparta) warn.push("The airflow solver is SPARTA (Settings), and SPARTA was not found: SciPy's direct solver stands in, much slower and with more memory on a real board.");
  el.innerHTML = (still
    ? `<p class="airlead">The air around the board is simulated: still air, rising as it warms (buoyancy), no fan. It replaces the convection faces' h with the heat the air carries away; radiation stays. Hours a run.</p>`
    : `<div class="row tight" style="margin-bottom:.5rem"><span class="hint">Method</span>
    <div class="seg" id="airMethod">${AIR_METHODS.filter(([k]) => k === "quick" || feat("airflow_simulation")).map(([k, l, t]) => `<button data-m="${k}" class="${meth === k ? "on" : ""}" title="${esc(t)}">${l}</button>`).join("")}</div>
    ${feat("airflow_simulation") ? "" : `<span class="hint">Airflow simulation and saved h: experimental, ${toSettings()}</span>`}</div>`) + `
  ${offNotice(["airflow_simulation", "buoyancy"])}
  <div class="vform">
    ${still ? "" : row("Air comes in from", `<select data-a="inlet">${AIR_INLETS.map(([k, l, g]) => `<option value="${k}"${(a.inlet || "-x") === k ? " selected" : ""}>${g} the ${l} (${k} side)</option>`).join("")}</select>`, "the side of the board, as seen from above in the board view, the air enters from")}
    ${still ? "" : row("Air speed", `<input type="number" step="any" min="0" id="airSpeed" value="${unit === "cfm" ? a.cfm : (a.speed_m_s ?? 2)}" style="width:5em"> <select id="airUnit"><option value="ms"${unit === "ms" ? " selected" : ""}>m/s</option><option value="cfm"${unit === "cfm" ? " selected" : ""}>CFM (fan flow over the inlet face)</option></select>`, "the speed of the air entering the box, or a fan's flow rate spread over the box's inlet face; 1 m/s = 197 LFPM")}
    <div class="vl">Air temperature</div><div class="vc airt" title="the air enters at the Ambient (Presets row)"><b>${fmt(+S.proj.ambient_C, 1)} °C</b> <span class="hint">(Ambient)</span></div>
    ${meth === "frozen" && !blocked ? row("Keep the h of", `<select id="airFrozen"><option value="">(looking for airflow-simulation results…)</option></select>`, "a finished airflow-simulation case of this project, with the same air box and speed") : ""}
    ${meth !== "simulation" || blocked ? "" : row("Box walls", `<select data-a="walls"><option value="slip"${(a.walls || "slip") === "slip" ? " selected" : ""}>open air (slip)</option><option value="wall"${a.walls === "wall" ? " selected" : ""}>a duct (walls hold the air back)</option></select>`, "the box's sides, top and bottom: open air, or the walls of a duct or enclosure")}
    ${still || meth !== "simulation" || blocked || !feat("buoyancy") ? "" : row("Buoyancy", `<label class="chk"><input type="checkbox" id="airBuoy" ${a.buoyancy ? "checked" : ""}> include buoyancy (slow fans, still air)</label>`,
      "the warm air rises: the flow is solved again every round with the air's temperature (Boussinesq); needed below about 0.5 m/s and for still air (0 m/s); slower")}
    ${meth === "simulation" && !blocked && flowEng === "sparta" ? row("Turbulence", `<select data-a="turbulence">${[["auto", "laminar (default)"], ["lvel", "LVEL: reads cool"], ["lvel-wake", "wake-only LVEL (experimental)"]].map(([k, l]) => `<option value="${k}"${(a.turbulence || "auto") === k ? " selected" : ""}>${l}</option>`).join("")}</select>`,
      "the SPARTA airflow: laminar unless set here. Tall parts that shed eddies have no laminar steady flow, and the run stops with a message. LVEL (an eddy viscosity from the wall distance, as electronics-cooling codes use) then settles it, but reads cool: about 5 % on TI AN-1520's measured θJA with a fan, and 4 K on the 4-layer buck DC-DC board without its obstacles. Wake-only keeps it out of the boundary layers (closer on flat boards; may not settle)") : ""}
  </div>
  <details class="airadv${meth === "simulation" && !blocked ? "" : " hidden"}"${S.airAdv ? " open" : ""}><summary>Advanced: box and air mesh</summary><div class="vform">
    ${row("Margins, mm", `upstream ${num("margins.up", m.up, "auto")} downstream ${num("margins.down", m.down, "auto")} sides ${num("margins.side", m.side, "auto")}`, "blank: 1 × the board's length upstream (at least 10 mm), 2 × downstream (20 mm), 0.5 × its width on each side (10 mm)")}
    ${row("", `above ${num("margins.above", m.above, "20")} below ${num("margins.below", m.below, "10")}`, "air above the board's top face (at least half this above the tallest part) and below its bottom")}
    ${row("Air mesh, mm", `near ${num("mesh.near", ms.near, "0.5")} parts ${num("mesh.part", ms.part, "0.4")} surface ${num("mesh.wall", ms.wall, "0.2")} far ${num("mesh.far", ms.far, "4")}`, "the air's own mesh (the board's mesh is unchanged): near the board, on the parts, the thin cells on the parts' faces (study check H) and far away")}
    ${row("Tile size, mm", num("tile_mm", a.tile_mm ?? 3, "3"), "the board's faces are split into tiles this size for the loop (study check D: 3 mm within 0.3 %)")}
  </div></details>
  ${meth === "simulation" && !blocked ? `<div class="airobs"><label class="chk" title="parts that make no heat but stand in the air's way (tall capacitors, connectors): solid boxes in the air, no heat"><input type="checkbox" id="airObsOn" ${(a.obstacles || {}).enabled === false ? "" : "checked"}> parts in the air's way, taller than <input type="number" id="airObsMin" step="0.25" min="0" value="${(a.obstacles || {}).min_height_mm ?? 2}" style="width:4em"> mm</label>
    <div id="airObsList" class="hint">…</div></div>` : ""}
  <p class="hint" id="airInfo">…</p>
  <div id="airAdvice"></div>
  ${blocked ? "" : `  <p class="hint">${{
    quick: "Every convection face gets the laminar flat-plate h over the board's length along the flow (h<sub>F</sub> = 0.664 Re<sup>½</sup>Pr<sup>⅓</sup>k/L), blended with that face's natural convection at its own temperature, h = (h<sub>N</sub>³ + h<sub>F</sub>³)<sup>⅓</sup>: the fan's h at a fast fan, natural convection as the fan stops (it equals it at 0 m/s); radiation stays. A normal solve, so every study and the adaptive mesh work. It reads cool behind tall parts.",
    simulation: a.buoyancy
      ? "Replaces the convection on every face the air reaches; radiation stays (to the ambient). The board and the air are solved in turn until they agree on every tile's temperature and heat; each round the air's flow and temperature are solved together (Elmer), the warm air rising. On the study's block within about 1 % of one coupled buoyant run, from still air to 0.5 m/s."
      : `Replaces the convection on every face the air reaches; radiation stays (to the ambient). The airflow is solved once (${flowEng === "sparta" ? "our own solver with SPARTA; Settings › Airflow solver" : "Elmer"}), then the board and the air are solved in turn until they agree on every tile's temperature and heat. On TI AN-1520 within 1.1 % of measured.`,
    frozen: "Each tile keeps the h the chosen airflow simulation found (its heat into the air over its temperature above the inlet air), with the air at the inlet temperature: one solve. Holds while powers and materials change moderately; the box and speed must stay the same.",
  }[meth]} ${meth === "quick" ? "Laminar flow." : meth === "simulation" && a.buoyancy
    ? `Laminar flow, with buoyancy: the warm air rises (gravity ${(S.proj.geometry || {}).orientation === "vertical" ? "along the board's height, as it stands vertical" : "down through the board, as it lies flat"}; the orientation is set in the Board step). The flow is solved again every round, so a run takes hours (1–4 h on the boards tried); at 0 m/s the box opens on every side and the warm air leaves through the top.`
    : "Laminar flow, no buoyancy: once buoyancy matters (Ri above about 0.2; about 0.5 m/s on the 4-layer buck DC-DC board) include buoyancy, or use the quick method, which blends in natural convection."} · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">how it works (slides) ›</a></p>`}
  ${warn.map((w) => `<div class="warn">⚠ ${w}</div>`).join("")}`;
  wireAirCard(el);
}
function wireAirCard(el) {
  wireOffFix(el, () => { renderAirCard(); saveStateShow(); });
  const af = () => (S.proj.airflow = S.proj.airflow || { enabled: true });
  $$("[data-a]", el).forEach((inp) => inp.addEventListener("change", () => {
    const k = inp.dataset.a, A = af();
    const v = inp.type === "number" ? (inp.value === "" ? null : parseFloat(inp.value)) : inp.value;
    // blank: auto for a margin; the default for a mesh size or the tile
    if (k.includes(".")) {
      const [g, f] = k.split(".");
      A[g] = { ...(A[g] || {}), [f]: v };
      if (v === null && g === "mesh") delete A[g][f];
    } else if (v === null) delete A[k]; else A[k] = v;
    changed(); loadAirInfo();
  }));
  const setSpeed = () => {
    const A = af(), v = parseFloat($("#airSpeed").value);
    if ($("#airUnit").value === "cfm") { A.cfm = v; } else { A.speed_m_s = v; A.cfm = null; }
    changed(); loadAirInfo();
  };
  if ($("#airSpeed")) { $("#airSpeed").onchange = setSpeed; $("#airUnit").onchange = setSpeed; }
  if ($(".airadv", el)) $(".airadv", el).ontoggle = (e) => (S.airAdv = e.target.open);
  $$("#airMethod button", el).forEach((b) => (b.onclick = () => { af().method = b.dataset.m; changed(); renderAirCard(); if (S.step === 6) renderStudy(); }));
  const obs = () => (af().obstacles = { enabled: true, min_height_mm: 2, exclude: [], ...(af().obstacles || {}) });
  if ($("#airObsOn")) $("#airObsOn").onchange = (e) => { obs().enabled = e.target.checked; changed(); loadAirInfo(); };
  if ($("#airObsMin")) $("#airObsMin").onchange = (e) => { const v = parseFloat(e.target.value); obs().min_height_mm = v >= 0 ? v : 2; changed(); loadAirInfo(); };
  if ($("#airFrozen")) $("#airFrozen").onchange = (e) => { af().frozen_case = e.target.value || null; changed(); };
  if ($("#airBuoy")) $("#airBuoy").onchange = (e) => { af().buoyancy = e.target.checked; changed(); renderAirCard(); if (S.step === 6) renderStudy(); };
  loadAirInfo();
}
// the Airflow card of a voxel project: board, parts and air on one grid
// (kitherm/voxel/air.py); no quick or saved-h method, no air mesh, no board <-> air loop
function renderAirCardVoxel(a, mode, el) {
  const still = mode === "still";
  const v = S.proj.voxel || {};
  const m = { ...AIR_DEF.margins, ...(a.margins || {}) };
  const unit = a.cfm ? "cfm" : "ms";
  const row = (l, c, t) => `<label${t ? ` title="${esc(t)}"` : ""}><span class="vl">${l}</span><span class="vc">${c}</span></label>`;
  const num = (k, val, ph) => `<input type="number" step="any" min="0" data-a="${k}" value="${val ?? ""}" placeholder="${ph}" style="width:4.5em">`;
  const vin = (k, ph, step) => `<input type="number" step="${step}" min="0" data-va="${k}" value="${v[k] ?? ""}" placeholder="${ph}" style="width:4.5em">`;
  const warn = [];
  const held = S.proj.boundaries.filter((b) => (b.type === "fixed" || b.type === "flux") && (b.surfaces || []).length);
  if (held.length) warn.push(`${held.map((b) => `'${esc(b.name)}'`).join(", ")}: ${held.length > 1 ? "fixed-temperature or heat-flux boundaries keep their" : held[0].type === "fixed" ? "a fixed temperature keeps its" : "a heat flux keeps its"} faces (through ${held.length > 1 ? "their" : "its"} interface layers and the mask); the air does not touch them, and only the convection faces get the air, as with the mesh method.`);
  if (!S.proj.boundaries.some((b) => b.type === "convection" && b.surfaces.length)) warn.push("The air replaces the convection boundaries, and there is none: add one (e.g. the still-air preset) on the faces the air reaches; they give the faces' emissivity and solder mask.");
  const turb = a.turbulence || "auto";
  el.innerHTML = (still
    ? `<p class="airlead">Still air around the board, rising as it warms (buoyancy), no fan: the box is open on every side and the warm air leaves through the top.</p>`
    : `<p class="airlead">A fan blows air across the board at the speed below.</p>`) + `
  <div class="vform">
    ${still ? "" : row("Air comes in from", `<select data-a="inlet">${AIR_INLETS.map(([k, l, g]) => `<option value="${k}"${(a.inlet || "-x") === k ? " selected" : ""}>${g} the ${l} (${k} side)</option>`).join("")}</select>`, "the side of the board, as seen from above in the board view, the air enters from")}
    ${still ? "" : row("Air speed", `<input type="number" step="any" min="0" id="airSpeed" value="${unit === "cfm" ? a.cfm : (a.speed_m_s ?? 2)}" style="width:5em"> <select id="airUnit"><option value="ms"${unit === "ms" ? " selected" : ""}>m/s</option><option value="cfm"${unit === "cfm" ? " selected" : ""}>CFM (fan flow over the inlet face)</option></select>`, "the speed of the air entering the box, or a fan's flow rate spread over the box's inlet face; 1 m/s = 197 LFPM")}
    <div class="vl">Air temperature</div><div class="vc airt" title="the air enters at the Ambient (Presets row)"><b>${fmt(+S.proj.ambient_C, 1)} °C</b> <span class="hint">(Ambient)</span></div>
    ${still ? "" : row("Box walls", `<select data-a="walls"><option value="slip"${(a.walls || "slip") === "slip" ? " selected" : ""}>open air (slip)</option><option value="wall"${a.walls === "wall" ? " selected" : ""}>a duct (walls hold the air back)</option></select>`, "the box's sides, top and bottom: open air, or the walls of a duct or enclosure")}
    ${still ? "" : row("Buoyancy", `<label class="chk"><input type="checkbox" id="airBuoy" ${a.buoyancy ? "checked" : ""}> include buoyancy (slow fans)</label>`,
      "the warm air rises (Boussinesq): the air's temperature drives the flow while it settles; needed below about 0.5 m/s. It also makes the box taller (KiTherm's rule)")}
    ${row("Turbulence", `<select data-a="turbulence">${[["auto", "laminar (default)"], ["lvel", "LVEL: reads cool"], ["lvel-wake", "wake-only LVEL"]].map(([k, l]) => `<option value="${k}"${turb === k ? " selected" : ""}>${l}</option>`).join("")}</select>`,
      "laminar unless set here. Past tall parts the laminar flow may not settle (the wake sheds): the run then gives the means with the range seen. LVEL (an eddy viscosity from the wall distance) settles it but reads cool: on the 4-layer buck DC-DC board at 2 m/s the hottest part read 3 K below laminar. Wake-only keeps it out of the boundary layers")}
  </div>
  <details class="airadv"${S.airAdv ? " open" : ""}><summary>Advanced: box and air cells</summary><div class="vform">
    ${row("Margins, mm", `upstream ${num("margins.up", m.up, "auto")} downstream ${num("margins.down", m.down, "auto")} sides ${num("margins.side", m.side, "auto")}`, "blank: 1 × the board's length upstream (at least 10 mm), 2 × downstream (20 mm), 0.5 × its width on each side (10 mm)")}
    ${row("", `above ${num("margins.above", m.above, "20")} below ${num("margins.below", m.below, "10")}`, "air above the board's top face (at least half this above the tallest part) and below its bottom; with buoyancy at least 0.8 × the board's length above and 0.4 × below")}
    ${row("Air cells, mm", `near the board ${vin("air_cell_mm", "0.8", "0.1")} in the parts ${vin("air_dz_part_mm", "0.5", "0.05")}`, "the grid's cell size in the board's plane, with the air (the Voxel grid step's cell size is for runs without air), and the cells' height in the parts; the air cells grow to 4 mm far from the board. 0.8 mm: the buck in about a minute on an M4; 0.4 mm moved its parts by at most 0.5 K")}
    ${row("Iterations", `at most ${vin("max_iterations", "1000", "100")}, temperatures every ${vin("check_every", "20", "5")}`, "the flow's iterations; every so many, the board and air temperatures are solved on the current flow. The run stops when the parts' temperatures settle (4 checks within 0.1 K), or sway around a mean; otherwise after the most iterations, with no result")}
  </div></details>
  <div class="airobs"><label class="chk" title="parts that make no heat but stand in the air's way (tall capacitors, connectors): solid boxes in the air, no heat"><input type="checkbox" id="airObsOn" ${(a.obstacles || {}).enabled === false ? "" : "checked"}> parts in the air's way, taller than <input type="number" id="airObsMin" step="0.25" min="0" value="${(a.obstacles || {}).min_height_mm ?? 2}" style="width:4em"> mm</label>
    <div id="airObsList" class="hint">…</div></div>
  <p class="hint" id="airInfo">…</p>
  <div id="airAdvice"></div>
  <p class="hint">Board, parts and air are solved together on one voxel grid: no air mesh and no board-air loop. The air takes the heat from the surface cells it touches, in place of the convection boundaries' h; radiation stays (to the ambient). Steady flow, ${still || a.buoyancy ? "laminar unless set, with buoyancy" : "laminar unless set"}. On the 4-layer buck DC-DC board, against the mesh method's airflow simulation, Q2 and U1 read within about 1.4 K either way, but Q1 and L4 read 1.0–2.9 K cooler (not explained yet). Minutes a run.</p>
  ${warn.map((w) => `<div class="warn">⚠ ${w}</div>`).join("")}`;
  $$("[data-va]", el).forEach((i) => (i.onchange = () => {
    const x = parseFloat(i.value);
    const nv = Object.assign({}, S.proj.voxel || {});
    nv[i.dataset.va] = x > 0 ? x : undefined;
    S.proj.voxel = Object.values(nv).some((y) => y !== undefined) ? nv : undefined;
    changed(); loadAirInfo();
  }));
  wireAirCard(el);
}
function airAdviceVoxel(r) {
  const a = S.proj.airflow || {}, U = r.speed_m_s, out = [];
  const obs = (r.obstacles || []).length, lam = (a.turbulence || "auto") === "auto";
  if (!(U > 0)) out.push(`<div class="hint okline">✓ Still air: the box is open on every side and the warm air leaves through the top (the 4-layer buck DC-DC board: about 75 s on an Apple M4).</div>`);
  else if (U < 0.5 && !a.buoyancy) out.push(`<div class="warn">⚠ At ${fmt(U, 2)} m/s buoyancy is about as strong as the fan; without it the board reads too hot. <button class="linkbtn" data-buoy="1">Include buoyancy</button></div>`);
  if (U > 0 && lam && (obs || (r.tall || []).length))
    out.push(`<div class="hint">Laminar flow past tall parts may not settle: the wake sheds eddies, and the run then gives the means with the range seen (the 4-layer buck DC-DC board at 2 m/s: hottest part ± 0.3 K). LVEL settles it but reads cool.</div>`);
  return out.join("");
}
// the buoyant airflow simulation's run time, from the air mesh when built:
// measured 0.9 M air tets -> 30-110 min (the 4-layer buck DC-DC board), 1.53 M -> 3.3 h (AN-1520)
function buoyEstimate() {
  const am = ((S.data || {}).mesh || {}).air || {};
  if (!am.needed || !am.exists || !(+am.tets > 0)) return null;
  const f = Math.pow(+am.tets / 1e6, 1.6);
  return { lo: 0.7 * f, hi: 2.1 * f, tets: +am.tets };
}
function fmtHours(h) { return h < 1 ? `${Math.max(10, Math.round(h * 6) * 10)} min` : `${fmt(h, 1)} h`; }
function buoyTimeText() {
  const e = buoyEstimate();
  return e ? `about ${fmtHours(e.lo)}–${fmtHours(e.hi)} for this air mesh (${(e.tets / 1e6).toFixed(2)} M tetrahedra)`
    : "about 1–2 h on a small board (the 4-layer buck DC-DC board, 0.9 M air tetrahedra), 3–4 h on a 67 × 86 mm board (TI AN-1520, 1.5 M); build the mesh for an estimate";
}
function airAdviceHTML(r, meth) {
  const tall = r.tall || [];
  // a standing board with a slow fan blowing down works against the rising
  // warm air (the 4-layer buck DC-DC board at 0.25 m/s, with buoyancy: 5.6 K hotter than without
  // and than still air; blowing up, 2.4 K cooler)
  const vertical = ((S.proj.geometry || {}).orientation || "horizontal") === "vertical";
  const down = vertical && ((S.proj.airflow || {}).inlet || "-x") === "+y" && r.speed_m_s > 0 && r.speed_m_s < 0.5;
  const downHTML = !down ? "" : `<div class="warn">⚠ The fan blows down the standing board at ${fmt(r.speed_m_s, 2)} m/s, against the warm air rising off it. ` +
    `At slow speeds the two partly cancel: on the 4-layer buck DC-DC board at 0.25 m/s, with buoyancy, the hottest part read 5.6 K above the run without it and above still air; blowing up, 2.4 K below. ` +
    (meth === "simulation" && (S.proj.airflow || {}).buoyancy ? "" : meth === "simulation" ? (feat("buoyancy") ? "Include buoyancy to see it. " : `Buoyancy shows it (experimental, ${toSettings()}). `) : "This method does not see the direction and reads cool here. ") +
    `<button class="linkbtn" data-inlet="-y">Blow up instead (air in at the bottom)</button></div>`;
  if (meth === "quick") {
    if (!tall.length) return downHTML + `<div class="hint okline">✓ All heat sources sit within the slow air near the board (lower than its thickness there), so one h should be close.</div>`;
    return tall.map((t) => `<div class="warn">⚠ ${esc(t.ref)} (${fmt(t.height_mm, 1)} mm tall) rises above the slow air near the board (≈ ${fmt(t.delta_mm, 1)} mm there)` +
      (t.wake.length ? `; ${t.wake.map(esc).join(", ")} ${t.wake.length > 1 ? "sit" : "sits"} in its wake` : "") +
      `. One h is likely to read cool (the 4-layer buck DC-DC board: parts 3–4 K, 8–13 % of the rise). ${feat("airflow_simulation") ? `<button class="linkbtn" data-to="simulation">Use the airflow simulation</button>` : `The airflow simulation follows the air around it (experimental, ${toSettings()}).`}</div>`).join("") +
      `<div class="hint">Heat sources and the parts in the air's way (taller than the obstacle height) are checked.</div>` + downHTML;
  }
  const buoy = !!(S.proj.airflow || {}).buoyancy;
  const slow = (meth === "simulation" || meth === "frozen") && !buoy && r.Ri_30K != null && r.Ri_30K > 0.2;
  const slowHTML = slow ? `<div class="warn">⚠ At ${fmt(r.speed_m_s, 2)} m/s buoyancy is about as strong as the fan (Ri ≈ ${fmt(r.Ri_30K, 2)} at a 30 K rise). Without it the airflow simulation reads too hot here (the 4-layer buck DC-DC board: hotter than with no fan below about 0.5 m/s). ` +
    (meth === "simulation" && feat("buoyancy") ? `<button class="linkbtn" data-buoy="1">Include buoyancy</button> or ` : "") + `<button class="linkbtn" data-to="quick">use the quick method (forced + natural)</button>` +
    (meth === "simulation" && !feat("buoyancy") ? ` (buoyancy: experimental, ${toSettings()})` : "") + `</div>` : "";
  if (meth === "simulation" && buoy) {
    const still = !(r.speed_m_s > 0);
    return downHTML + `<div class="hint okline">✓ Buoyancy included${still ? ": still air, the box open on every side" : r.Ri_30K != null ? ` (Ri ≈ ${fmt(r.Ri_30K, 2)} at a 30 K rise)` : ""}.</div>` +
      `<div class="warn">⏱ <b>Long run:</b> the air's flow is solved again every round, ${buoyTimeText()}, and about 4 GB of memory. Afterwards, <i>Saved h</i> reuses its result in one solve (under a minute) while the powers stay close.</div>` +
      (tall.length ? `<div class="hint okline">✓ The simulation follows the air around ${tall.map((t) => esc(t.ref)).join(", ")}.</div>` : "");
  }
  if (slow && !tall.length) return downHTML + slowHTML;
  if (meth === "simulation" && tall.length)
    return downHTML + slowHTML + `<div class="hint okline">✓ The simulation follows the air around ${tall.map((t) => esc(t.ref)).join(", ")} and the parts in ${tall.length > 1 ? "their wakes" : "its wake"}, where one textbook h would read cool.</div>`;
  return downHTML + slowHTML;
}
// the parts in the air's way (Forced-air card): from the built model, or before
// any mesh from the board alone (server airbox.obstacle_list)
function renderObsList(r) {
  const ol = $("#airObsList");
  if (ol) {
    const ob = S.proj.airflow.obstacles || {}, ex = new Set(ob.exclude || []), list = r.obstacles || [];
    const all = [...list.map((o) => o.ref), ...[...ex]].filter((v, i, x) => x.indexOf(v) === i);
    ol.innerHTML = ob.enabled === false ? "off: the air sees the heat sources only" : !all.length ? "none on this board" :
      all.map((ref) => { const o = list.find((x) => x.ref === ref);
        return `<label class="chk" title="${o ? esc(`${fmt(o.height_mm, 1)} mm tall (${o.source}), ${o.side}`) : "left out"}"><input type="checkbox" data-obs="${esc(ref)}" ${ex.has(ref) ? "" : "checked"}> ${esc(ref)}${o ? ` <span class="hint">${fmt(o.height_mm, 1)} mm${o.source === "3D model" ? "" : " (" + esc(o.source) + ")"}${o.side === "bottom" ? ", bottom" : ""}</span>` : ""}</label>`; }).join(" ") +
      (list.some((o) => o.source !== "3D model") ? `<div class="hint">Heights not from a 3D model are guesses: read the sizes from the 3D models (Board step) for the real ones.</div>` : "");
    $$("[data-obs]", ol).forEach((cb) => (cb.onchange = () => {
      const o = (S.proj.airflow.obstacles = { enabled: true, min_height_mm: 2, exclude: [], ...(S.proj.airflow.obstacles || {}) });
      const s_ = new Set(o.exclude || []);
      if (cb.checked) s_.delete(cb.dataset.obs); else s_.add(cb.dataset.obs);
      o.exclude = [...s_]; changed(); loadAirInfo();
    }));
  }
}
async function loadAirInfo() {
  const el = $("#airInfo");
  if (!el || !airOn()) return;
  const req = S.airReq = (S.airReq || 0) + 1;
  try {
    const r = await api("airbox", { project: S.proj, project_path: S.path });
    if (req !== S.airReq) return;
    S.airInfo = r;
    const meth = airMethod();
    if (!r.box) { el.textContent = r.errors.length ? r.errors.join(" ") : `The air box: ${r.note}.`; renderObsList(r); return; }
    const b = r.box, d = (i) => fmt(b[i + 3] - b[i], 0);
    const U = r.speed_m_s;
    const sp = U ? `${fmt(U, 2)} m/s (${fmt(U / 0.00508, 0)} LFPM)` : "";
    el.innerHTML = (meth === "quick" && r.textbook
      ? (r.textbook.h > 0 ? `h<sub>F</sub> = <b>${fmt(r.textbook.h, 1)} W/m²K</b> (laminar flat plate over the board's ${fmt(r.textbook.L_mm, 0)} mm along the flow at ${sp}), blended per surface with natural convection`
        : `No fan: each face gets natural convection from its own temperature`) +
        (r.Ri_30K != null ? ` · Ri ≈ ${fmt(r.Ri_30K, 2)} at a 30 K rise${r.Ri_30K > 0.2 ? " (natural convection matters)" : ""}` : "")
      : `Air box ${d(0)} × ${d(1)} × ${d(2)} mm${isVoxel() && !U ? "" : ` (board ${fmt(r.L, 0)} mm along the flow)`}` +
        (U ? ` · inlet ${sp}, ${fmt(r.volume_flow_m3_s / 0.0004719474, 1)} CFM through ${fmt(r.inlet_area_m2 * 1e4, 1)} cm²` : "") +
        (isVoxel() ? ` · air cells ${fmt(r.air_cell_mm, 2)} mm near the board, growing to 4 mm` : ` · drawn in the Mesh step's 3D view`)) +
      (r.errors.length ? ` · <span style="color:var(--err)">${esc(r.errors.join(" "))}</span>` : "");
    renderObsList(r);
    const adv = $("#airAdvice");
    if (adv) {
      adv.innerHTML = isVoxel() ? airAdviceVoxel(r) : meth !== "quick" && !feat("airflow_simulation") ? "" : airAdviceHTML(r, meth);
      $$("[data-to]", adv).forEach((x) => (x.onclick = () => { S.proj.airflow.method = x.dataset.to; changed(); renderAirCard(); }));
      $$("[data-buoy]", adv).forEach((x) => (x.onclick = () => { S.proj.airflow.buoyancy = true; changed(); renderAirCard(); }));
      $$("[data-inlet]", adv).forEach((x) => (x.onclick = () => { S.proj.airflow.inlet = x.dataset.inlet; changed(); renderAirCard(); }));
    }
    const fz = $("#airFrozen");
    if (fz) {
      const sv = r.saved || [], cur = S.proj.airflow.frozen_case;
      fz.innerHTML = (sv.length ? `<option value="">(choose a case)</option>` : `<option value="">none yet for this air box and speed: run the airflow simulation first</option>`) +
        sv.map((x) => `<option value="${esc(x.case)}"${x.case === cur ? " selected" : ""}>${esc(x.case)} · ${x.rounds} rounds${x.converged ? "" : ", not converged"}${x.buoyancy ? " · with buoyancy (for those powers)" : ""}</option>`).join("");
      if (cur && !sv.some((x) => x.case === cur)) fz.insertAdjacentHTML("beforeend", `<option value="${esc(cur)}" selected>${esc(cur)} (not found for this box and speed)</option>`);
    }
  } catch (e) { if (req === S.airReq) el.textContent = e.message; }
}
function drawSketch() {
  const B = S.proj.boundaries;
  const owner = {};
  B.forEach((b, i) => b.surfaces.forEach((s) => (owner[s] = i)));
  const colOf = (key) => { const exp = expand([key]); const i = owner[key] ?? exp.map((e) => { for (const [s, j] of Object.entries(owner)) if (expand([s]).includes(e)) return j; }).find((x) => x !== undefined); return i === undefined ? "var(--line)" : BC_COLORS[i % BC_COLORS.length]; };
  const hasBottom = S.proj.sources.some((s) => fpByRef(s.ref)?.side === "bottom");
  const W = 520, H = hasBottom ? 230 : 190, by = 95, bh = 44;
  const lw = (k) => (owner[k] !== undefined || expand([k]).some((e) => Object.keys(owner).some((s) => expand([s]).includes(e))) ? 5 : 2);
  const ln = (x1, y1, x2, y2, k) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${colOf(k)}" stroke-width="${lw(k)}" stroke-linecap="round"><title>${k}</title></line>`;
  let s = `<svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">`;
  s += `<rect x="60" y="${by}" width="400" height="${bh}" fill="var(--board)" stroke="var(--edge)" stroke-width=".6"/>`;
  s += [90, 170, 300, 380].map((x) => `<rect x="${x}" y="${by - 5}" width="50" height="5" fill="var(--cu-top)"/>`).join("");
  s += [70, 250, 400].map((x) => `<rect x="${x}" y="${by + bh}" width="${x === 250 ? 90 : 50}" height="5" fill="var(--cu-bot)"/>`).join("");
  s += `<rect x="215" y="${by - 45}" width="70" height="36" fill="var(--sel)" opacity=".85"/><rect x="210" y="${by - 9}" width="80" height="4" fill="var(--pad)"/>`;
  s += `<text x="250" y="${by - 24}" font-size="11" text-anchor="middle" fill="#fff">heat source</text>`;
  // surfaces
  s += ln(215, by - 47, 285, by - 47, "sources_top");
  s += ln(213, by - 45, 213, by - 9, "sources_sides") + ln(287, by - 45, 287, by - 9, "sources_sides");
  s += ln(90, by - 7, 140, by - 7, "top_cu") + ln(170, by - 7, 205, by - 7, "top_cu") + ln(300, by - 7, 350, by - 7, "top_cu") + ln(380, by - 7, 430, by - 7, "top_cu");
  s += ln(60, by - 2, 88, by - 2, "top_bare") + ln(142, by - 2, 168, by - 2, "top_bare") + ln(295, by - 2, 298, by - 2, "top_bare") + ln(352, by - 2, 378, by - 2, "top_bare") + ln(432, by - 2, 460, by - 2, "top_bare");
  s += ln(70, by + bh + 7, 120, by + bh + 7, "bottom_cu") + ln(250, by + bh + 7, 340, by + bh + 7, "bottom_cu") + ln(400, by + bh + 7, 450, by + bh + 7, "bottom_cu");
  s += ln(125, by + bh + 2, 245, by + bh + 2, "bottom_bare") + ln(345, by + bh + 2, 395, by + bh + 2, "bottom_bare");
  s += ln(56, by - 3, 56, by + bh + 5, "edges") + ln(464, by - 3, 464, by + bh + 5, "edges");
  if (hasBottom) {
    s += `<rect x="150" y="${by + bh + 9}" width="60" height="30" fill="var(--sel)" opacity=".85"/>`;
    s += ln(150, by + bh + 41, 210, by + bh + 41, "sources_top");
  }
  const lab = (x, y, t) => `<text x="${x}" y="${y}" font-size="11" fill="var(--muted)" text-anchor="middle">${t}</text>`;
  s += lab(250, by - 53, "sources_top") + lab(345, by - 30, "sources_sides") + lab(115, by - 12, "top_cu") + lab(405, by - 12, "top_bare") + lab(170, by + bh + 22, "bottom_bare") + lab(295, by + bh + 22, "bottom_cu") + lab(30, by + 25, "edges");
  s += `</svg>`;
  $("#surfSketch").innerHTML = s;
  $("#surfLegend").innerHTML = Object.entries(S.data.surfaces).map(([k, d]) => {
    const i = owner[k];
    return `<div><span class="sw" style="background:${colOf(k)}"></span><span><b>${k}</b> — ${esc(d)}<br><span class="hint">${i !== undefined ? "→ " + esc(B[i].name) : "insulated"}</span></span></div>`;
  }).join("");
}

// ------------------------------------------------------------------ steps 5, 6: mesh & solve
function showProblems() {
  const html = [...(S.errors || []), ...offInUse().map(offText)].map((e) => `<div>• ${esc(e)}</div>`).join("");
  $("#problems5").innerHTML = html; $("#problems6").innerHTML = html;
  const m = S.data.mesh || {};
  const am = m.air || {}, airMissing = am.needed && !am.exists;
  $("#meshState").textContent = !m.exists ? "no mesh yet" : !m.fresh ? "mesh out of date — rebuild"
    : `mesh up to date · ${(+m.elements).toLocaleString()} tetrahedra` +
      (am.needed ? (am.exists ? ` · air ${(+am.tets).toLocaleString()} tetrahedra` : " · the air box still needs its mesh — build") : "");
  $("#meshState").className = "pill " + (m.fresh && !airMissing ? "ok" : "muted");
  $("#meshBtn").textContent = am.needed ? "Build mesh (board + air box)" : "Build mesh";
}
async function loadMeshPreview() {
  const req = S.mpReq = (S.mpReq || 0) + 1;          // a newer request wins over slower older ones
  const m = S.data.mesh || {};
  const info = $("#mpInfo"), box = $("#mpImg");
  // a new air mesh (e.g. just built): shown at once, in the 3D view where the
  // air is drawn, unless the user has picked a view this session
  const am0 = m.exists && m.air && m.air.exists ? m.air : null;
  if (am0 && S.airMeshAutoKey !== am0.key) {
    S.airMeshAutoKey = am0.key;
    $("#m3AirMeshLbl input").checked = true;
    if (!S.mpUser) S.mp = "3d";
  }
  $("#mpSecCtl").classList.toggle("hidden", S.mp !== "section");
  $("#mp3dCtl").classList.toggle("hidden", S.mp !== "3d");
  const tabs = [["top", "Top"], ...S.data.board.copper_layers.map((n) => ["layer:" + n, n]), ["bottom", "Bottom"], ["section", "Section"], ["3d", "3D (painted)"]];
  $("#mpSeg").innerHTML = tabs.map(([k, l]) => `<button data-k="${esc(k)}" class="${k === (S.mp || "top") ? "on" : ""}">${esc(l)}</button>`).join("");
  $$("#mpSeg button").forEach((b) => (b.onclick = () => { S.mp = b.dataset.k; S.mpUser = true; loadMeshPreview(); }));
  if (!m.exists) { info.textContent = "Build the mesh to see it here."; box.innerHTML = ""; return; }
  const srcs = S.proj.sources.map((s) => s.ref);
  const sel = $("#mpSrc");
  if (sel.options.length !== srcs.length) sel.innerHTML = srcs.map((r) => `<option>${esc(r)}</option>`).join("");
  const kind = S.mp || "top";
  const vias = $("#mpVias").checked ? "1" : "0";
  const q = { project: S.path, kind, v: m.elements, vias };
  if (kind.startsWith("layer:")) { q.kind = "layer"; q.name = kind.slice(6); }
  if (kind === "section") {
    const f = fpByRef(sel.value || srcs[0]);
    if (!f) { info.textContent = "Add a heat source to cut through it."; return; }
    const [, , cx, cy] = boxDims(f.box);
    q.axis = S.mpAx || "x"; q.pos = (q.axis === "x" ? cy : cx).toFixed(3);
  }
  const is3d = kind === "3d";
  box.classList.toggle("hidden", is3d); $("#v3d5").classList.toggle("hidden", !is3d);
  info.textContent = `${(+m.elements).toLocaleString()} tetrahedra${m.fresh ? "" : " (out of date — rebuild)"} · painting…`;
  const t0 = performance.now();
  if (is3d) {
    const V = await v3();
    info.textContent = `${(+m.elements).toLocaleString()} tetrahedra · loading the 3D mesh (the first time takes a few seconds)…`;
    let buf;
    try {
      const r = await fetch("/api/mesh3d?" + new URLSearchParams({ project: S.path, v: m.elements }));
      if (!r.ok) throw new Error((await r.json()).error || r.statusText);
      buf = await r.arrayBuffer();
    } catch (e) { if (req === S.mpReq) info.textContent = e.message; return; }
    if (req !== S.mpReq) return;
    const vw = await viewer("v3d5", { onHover: (hit) => {
      if (hit && !hit.object.userData.body && !hit.object.userData.obstacle) return;
      const b = hit?.object.userData.body, ob = hit?.object.userData.obstacle;
      const hv = $("#m3Hover");
      hv.textContent = b ? `${b.kind === "part" ? b.ref + " · " : ""}${b.label} (${b.name})`
        : ob ? `${ob.ref} · in the air's way, ${fmt(ob.height_mm, 2)} mm tall (${ob.source}), no heat` : "";
      hv.classList.toggle("on", !!(b || ob));
    } });
    const boxOn = airOn() && airMethod() !== "quick";
    $("#m3AirLbl").classList.toggle("hidden", !boxOn);
    if (boxOn) { try { S.airInfo = await api("airbox", { project: S.proj, project_path: S.path }); } catch (e) { S.airInfo = null; } }
    if (req !== S.mpReq) return;
    const airM = (S.data.mesh || {}).air || {};
    $("#m3AirMeshLbl").classList.toggle("hidden", !airM.needed && !airM.exists);
    const amCb = $("#m3AirMeshLbl input");
    amCb.disabled = !airM.exists;
    $("#m3AirMeshLbl").title = airM.exists ? `the forced-air box's own mesh (${(+airM.tets).toLocaleString()} tets): its walls, the faces it shares with the board and the parts, and a cut through the volume (follows the section control)` : "build the mesh to see the air mesh";
    if (!airM.exists) amCb.checked = false;
    S.airMeshLoaded = null;
    const g = V.meshScene(buf, { ...m3State(), air: boxOn && S.airInfo && S.airInfo.box ? S.airInfo : null });
    vw.show(g, { refit: !vw._shown3 }); vw._shown3 = true;
    if (amCb.checked && !amCb.disabled) loadAirMesh();       // ticked: draw it now, not only on a control change
    const h = g.userData.head;
    info.textContent = `${(+m.elements).toLocaleString()} tetrahedra · ${h.bodies.length} bodies, ${h.triangles.toLocaleString()} shell triangles (outer faces and the faces between bodies)` +
      (h.note ? ` · ${h.note}` : "") + " · true scale at thickness ×1 (raise it to see thin layers; parts keep their real height)" +
      (boxOn && S.airInfo && S.airInfo.box ? ` · dashed blue: the forced-air box (air in through the shaded face, ${S.airInfo.inlet} side)` : "");
    return;
  }
  const url = "/api/mesh_png?" + new URLSearchParams(q);
  const img = new Image();
  img.onload = async () => {
    if (req !== S.mpReq) return;
    box.innerHTML = ""; box.appendChild(img);
    let extra = "";
    try {
      const meta = await api("mesh_png", undefined, { ...q, meta: 1 });
      if (meta.kind === "section") extra = ` · section cuts ${meta.cells.toLocaleString()} elements, height ×${(+meta.zscale).toFixed(1)}`;
      if (meta.kind === "layer") extra = ` · ${meta.layer} cut at z = ${(+meta.z).toFixed(3)} mm through ${meta.cells.toLocaleString()} elements`;
      if (vias === "1") extra += ` · ${meta.vias} vias marked`;
    } catch (e) { /* meta optional */ }
    info.textContent = `${(+m.elements).toLocaleString()} tetrahedra · ${kind}${extra} · ${((performance.now() - t0) / 1000).toFixed(1)} s`;
  };
  img.onerror = async () => { try { await api("mesh_png", undefined, q); } catch (e) { info.textContent = e.message; } };
  img.onclick = () => img.classList.toggle("full");
  img.src = url;
}
function renderStep5() {
  if (isVoxel()) { renderGrid(); save(); showProblems(); return; }
  const m = S.proj.mesh;
  $("#mFine").value = m.fine; $("#mCu").value = m.copper; $("#mMax").value = m.max;
  $("#mSrc").value = m.source ?? "";
  $("#mSrc").placeholder = "as near";
  $("#mCuFar").value = m.copper_far ?? ""; $("#mCuFar").placeholder = "as copper";
  $("#mPerPart").value = m.per_part ? "1" : "0";
  const perPartView = () => { $$(".mone").forEach((tr) => tr.classList.toggle("hidden", !!m.per_part)); refreshPartSizes(); };
  $("#mPerPart").onchange = (e) => { m.per_part = e.target.value === "1"; if (!m.per_part) delete m.per_part; changed(); perPartView(); };
  perPartView();
  const gr = m.grade_mm || [3, 15];
  $("#mGrN").value = gr[0]; $("#mGrF").value = gr[1];
  $("#mCuFar").onchange = (e) => { const v = parseFloat(e.target.value); if (v > 0) m.copper_far = v; else delete m.copper_far; $("#mAutoWhy").textContent = ""; changed(); };
  const setGrade = () => { const a = parseFloat($("#mGrN").value), b = parseFloat($("#mGrF").value); if (a >= 0 && b > a) m.grade_mm = [a, b]; $("#mAutoWhy").textContent = ""; changed(); };
  $("#mGrN").onchange = setGrade; $("#mGrF").onchange = setGrade;
  setTimeout(loadMeshPreview, 0);
  [["mFine", "fine"], ["mCu", "copper"], ["mMax", "max"], ["mSrc", "source"]].forEach(([id, k]) => ($("#" + id).onchange = (e) => {
    const v = parseFloat(e.target.value);
    if (v > 0) m[k] = v; else if (k === "source") delete m.source;      // empty: like near heat sources
    $("#mAutoWhy").textContent = ""; changed();
    if (k === "copper" || k === "max") refreshPartSizes();
  }));
  const ids = { source: "mSrc", fine: "mFine", copper: "mCu", max: "mMax", copper_far: "mCuFar" };
  const names = { source: "in heat sources", fine: "near heat sources", copper: "in copper", max: "elsewhere", copper_far: "copper far from sources", grade_mm: "copper grading" };
  const applyAuto = async (keys) => {
    let r;
    try { r = await api("mesh_auto", { project: S.proj, project_path: S.path }); } catch (e) { alert(e.message); return; }
    if (keys.includes("source") && keys.includes("fine") && r.per_part?.value) { m.per_part = true; $("#mPerPart").value = "1"; }
    for (const k of keys) {
      m[k] = r[k].value;
      if (k === "grade_mm") { $("#mGrN").value = r[k].value[0]; $("#mGrF").value = r[k].value[1]; } else $("#" + ids[k]).value = r[k].value;
    }
    $("#mAutoWhy").innerHTML = (m.per_part ? `<b>heat sources</b>: per part, see the table<br>` : "") +
      keys.filter((k) => !(m.per_part && (k === "source" || k === "fine")))
        .map((k) => `<b>${names[k]}</b> ${[].concat(r[k].value).join("–")} mm: ${esc(r[k].why)}`).join("<br>");
    changed(); perPartView();
  };
  $$("button.auto[data-auto]").forEach((b) => (b.onclick = () => applyAuto([b.dataset.auto])));
  $("#mAutoAll").onclick = () => applyAuto(["source", "fine", "copper", "max", "copper_far", "grade_mm"]);
  save(); showProblems();
}
// "auto, per part": each heat source's sizes (project.part_sizes, via mesh_auto)
let _ppSeq = 0;
async function refreshPartSizes() {
  const el = $("#mParts"), m = S.proj.mesh;
  if (!el) return;
  if (!m.per_part || !S.proj.sources.length) { el.innerHTML = ""; return; }
  const seq = ++_ppSeq;
  let r;
  try { r = await api("mesh_auto", { project: S.proj, project_path: S.path }); } catch (e) { el.innerHTML = `<p class="hint warnc">${esc(e.message)}</p>`; return; }
  if (seq !== _ppSeq) return;
  const pp = r.parts?.value || {};
  const rows = Object.entries(pp).map(([ref, v]) => `<tr><td><b>${esc(ref)}</b></td><td>${v.step ? "3D model" : "box"}</td><td>${fmt(v.near, 3)}</td>` +
    `<td>${v.inside ? fmt(v.inside, 3) : v.user ? fmt(v.user, 3) : `per solid, ≥ ${fmt(v.near / 2, 3)}`}</td><td class="hint why">${esc(v.why)}</td></tr>`).join("");
  el.innerHTML = `<table class="data mpartstab"><thead><tr><th>Part</th><th>Body</th><th>Near, mm</th><th>Inside, mm</th><th class="why">Why</th></tr></thead><tbody>${rows}</tbody></table>
<p class="hint">Near: on the board next to the part (the copper there keeps its own size); its solder / attach layer takes it too, no coarser than the copper. Inside: a box body's size, or a 3D model's solids' own sizes (each solid's part size / 40 or its thickness, no finer than half the part's near size). Set a part's own size on its card in step 2 (box) or in Part models (3D model).</p>`;
}
const gb = (b) => (b === null || b === undefined ? "?" : b >= 0.95 * 2 ** 30 ? (b / 2 ** 30).toFixed(1) + " GB" : Math.round(b / 2 ** 20) + " MB");
function renderSolverEngine() {
  const set = ((S.proj.solver || {}).engine) || ((S.env && S.env.settings) || {}).solver_engine;
  const eng = set || ((S.env && S.env.defaults) || {}).solver || "own";      // SPARTA unless SciPy is missing and Elmer found
  $("#solverEngine").value = eng;
  const o = (S.env && S.env.own) || {};
  const el = S.env && S.env.elmer && S.env.elmer.mode;
  let msg = "", bad = false;
  if (eng === "own") {
    if (!o.scipy) { msg = "needs SciPy: pip install scipy sparta-solver"; bad = true; }
    else if (!o.sparta) msg = "SPARTA not installed: SciPy's slower direct solver is used (pip install sparta-solver)";
    else msg = `SPARTA ${o.sparta}; Elmer is not used (via cells included)`;
  } else {
    msg = el ? (set ? "" : "the default here: SciPy is not installed (pip install scipy sparta-solver for the built-in solver)") : "Elmer not found (Settings › Tool locations)";
    bad = !el;
  }
  $("#spartaRow").classList.toggle("hidden", eng !== "own");
  const be = ((S.proj.solver || {}).sparta_backend) || "auto";
  $("#spartaBackend").value = be;
  $("#spartaInfo").textContent = !o.sparta ? "" : o.gpu_available
    ? `GPU: ${o.gpu_status}` + (be === "cpu" ? " (not used)" : "")
    : `no GPU usable here${o.gpu_status ? " (" + String(o.gpu_status).replace(/^unavailable: /, "").slice(0, 90) + "…)" : ""}: the CPU is used`;
  $("#spartaBackend").onchange = (e) => {
    S.proj.solver = { ...(S.proj.solver || {}), sparta_backend: e.target.value };
    changed(); renderSolverEngine();
  };
  $("#solverInfo").textContent = (!set && eng === "own" && !bad ? "default · " : "") + msg;
  $("#solverInfo").style.color = bad ? "var(--err)" : "";
  $("#solverEngine").onchange = (e) => {
    S.proj.solver = { ...(S.proj.solver || {}), engine: e.target.value };
    changed(); renderSolverEngine();
  };
}
function renderStep6() {
  $("#caseName").value = S.proj.case || "baseline";
  const gi = (S.env && S.env.voxel) || {};
  const opencl = (S.proj.voxel || {}).backend === "opencl", oi = openclInfo();
  $("#voxSolver").innerHTML = opencl ? (oi.available ? `Voxel grid on <b>OpenCL ${esc(oi.type || "device")}: ${esc(oi.device || "")}</b>` : `<span class="warnc">OpenCL unavailable: ${esc(oi.why || "install the voxel-opencl extra and a CPU runtime or GPU OpenCL driver")}</span>`)
    : gi.available ? `Voxel grid on the GPU: <b>${esc(gi.device || "Metal")}</b>`
      : `<span class="warnc">No usable GPU here (${esc(gi.why || "unknown")}). Choose OpenCL in Board › Method if an OpenCL CPU or GPU is available.</span>`;
  renderSolverEngine();
  const tol = (S.proj.solver || {}).linear_tolerance;
  $("#linTol").value = ["1e-8", "1e-7", "1e-9", "1e-10"].find((v) => tol !== undefined && tol !== null && tol !== "auto" && Number(v) === Number(tol)) || "auto";
  $("#linTol").onchange = (e) => { const v = e.target.value; S.proj.solver = { ...(S.proj.solver || {}), linear_tolerance: v === "auto" ? "auto" : Number(v) }; changed(); };
  const ad = (S.proj.solver || {}).adapt || {};
  $("#adaptOn").checked = !!ad.enabled; $("#adaptPasses").value = ad.passes || 3;
  const setAdapt = () => {
    S.proj.solver = { ...(S.proj.solver || {}) };
    S.proj.solver.adapt = { ...(S.proj.solver.adapt || {}), enabled: $("#adaptOn").checked, passes: Math.max(1, Math.min(6, parseInt($("#adaptPasses").value) || 3)) };
    changed();
  };
  $("#adaptOn").onchange = setAdapt; $("#adaptPasses").onchange = setAdapt;
  // the voxel method's grid check: the same solver.adapt settings (kitherm/voxel/refine.py)
  $("#gridChkOn").checked = !!ad.enabled; $("#gridChkPasses").value = ad.passes || 3;
  const setGrid = () => {
    S.proj.solver = { ...(S.proj.solver || {}) };
    S.proj.solver.adapt = { ...(S.proj.solver.adapt || {}), enabled: $("#gridChkOn").checked, passes: Math.max(1, Math.min(4, parseInt($("#gridChkPasses").value) || 3)) };
    changed(); renderStudy();
  };
  $("#gridChkOn").onchange = setGrid; $("#gridChkPasses").onchange = setGrid;
  const am = S.data && S.data.mesh && S.data.mesh.adapted;
  $("#adaptState").textContent = am
    ? `Adapted mesh on disk (${am.steps.map((n) => (n / 1e3).toFixed(0) + "k").join(" → ")} tets, ${am.passes} refinement pass(es), ` +
      `${am.converged ? "converged" : "not converged"}, adapted for case '${am.case}'): Solve reuses it.`
    : "";
  $("#readaptBtn").disabled = !ad.enabled;
  $("#readaptBtn").onclick = () => startJob("readapt");
  renderStudy();
  save(); showProblems();
}
// ---- what to run (solver.study): a general solve, or a study that solves again
const STUDY_HINT = {
  general: "Solves the case with every heat source at its power.",
  coupling: "Solves the case, then once more per heat source at 1 W with the others off: each source's self heating and how much it heats the others (K/W), and instant what-if powers in Results.",
  network: "Solves the case, then once per heat source at 1 W: a junction → case → solder → PCB → ambient resistance ladder for each source (the same solves also give the coupling matrix).",
  sweep: "Solves the case, then once per value of one setting: every source's Tmax against it.",
};
const STUDY_HINT_VOXEL = {
  coupling: "Solves the case, then the case made linear at its temperatures (natural h and radiation frozen there) once with no power and once per heat source at 1 W, on the same grid and backend set-up: each source's self heating and how much it heats the others (K/W), and instant what-if powers in Results.",
  network: "Solves the case, then once per heat source at 1 W on the same grid: a junction → case → solder → PCB → ambient resistance ladder for each source, from the exact heat across each cell face (the same solves also give the coupling matrix).",
  sweep: "Solves the case, then once per value of one setting, each a full solve on the selected backend: every source's Tmax against it.",
};
async function renderSweepRows(st) {
  let pars = [];
  try { pars = (await api("sweep_params", { project: S.proj })).params; } catch (e) { pars = []; }
  st.sweep = st.sweep || {};
  if (pars.length && !pars.some((p) => p.id === st.sweep.param)) st.sweep.param = pars[0].id;   // keep it if the list failed to load
  const p = pars.find((x) => x.id === st.sweep.param);
  $("#swPar6").innerHTML = pars.map((x) => `<option value="${esc(x.id)}" ${x.id === st.sweep.param ? "selected" : ""}>${esc(x.label)} (now ${+x.value.toPrecision(4)} ${esc(x.unit)})</option>`).join("");
  if (!st.sweep.values || !st.sweep.values.length) st.sweep.values = [0.5, 0.75, 1, 1.5, 2].map((f) => +(((p && p.value) || 1) * f || f).toPrecision(3));
  $("#swVals6").value = st.sweep.values.join(", ");
  $("#swPar6").onchange = (e) => { st.sweep.param = e.target.value; st.sweep.values = []; changed(); renderStudy(); };
  $("#swVals6").onchange = (e) => {
    st.sweep.values = e.target.value.split(/[,;\s]+/).filter(Boolean).map(Number).filter((v) => isFinite(v));
    changed(); renderStudy();
  };
  $("#swInfo6").textContent = `${st.sweep.values.length} value(s)` + (p ? ` · now ${+p.value.toPrecision(4)} ${p.unit}` : "") + (st.sweep.values.length > 40 ? " · at most 40" : "");
}
async function renderStudy() {
  S.proj.solver = S.proj.solver || {};
  const st = (S.proj.solver.study = S.proj.solver.study || { type: "general" });
  const n = S.proj.sources.length;
  const vx = isVoxel();
  $$("#studySeg button").forEach((b) => {
    b.classList.toggle("on", b.dataset.t === st.type);
    b.disabled = false;
    b.title = "";
    b.onclick = () => { st.type = b.dataset.t; changed(); renderStudy(); };
  });
  if (vx) {           // the voxel method: every study on the chosen backend; with air, the general solve only
    const air_ = airOn();
    $$("#studySeg button").forEach((b) => {
      b.disabled = air_ && b.dataset.t !== "general";
      b.title = b.disabled ? "with the air simulated the voxel method runs the general study only" : "";
    });
    $$("section[data-step='6'] tr.st").forEach((r) => r.classList.toggle("hidden", !r.classList.contains("st-" + st.type)));
    const gc = st.type === "general" && !air_ && S.proj.solver.adapt && S.proj.solver.adapt.enabled;
    $("#studyHint").innerHTML = air_ && st.type !== "general"
      ? `<span class="warnc">With the air simulated (Boundary conditions › Airflow) the voxel method runs the general study only: board, parts and air together are not linear in the powers.</span>`
      : esc(STUDY_HINT_VOXEL[st.type] || STUDY_HINT[st.type] || "");
    // the grid check stays on show with the air: it can't run with it yet, but a tick left from
    // before must stay removable (the run is refused while it is on)
    if ($("#gridChkRow")) {
      const on_ = !!(S.proj.solver.adapt && S.proj.solver.adapt.enabled);
      $("#gridChkRow").classList.toggle("hidden", st.type !== "general");
      $("#gridChkOn").disabled = air_ && !on_;
      $("#gridChkPasses").disabled = air_;
      $("#gridChkAir").classList.toggle("hidden", !air_);
      $("#gridChkAir").textContent = !air_ ? "" : on_
        ? "Not with the air simulated yet (Boundary conditions › Airflow): untick it to run with the air."
        : "Not with the air simulated yet (Boundary conditions › Airflow).";
    }
    const still_ = air_ && airMode() === "still", device_ = (S.proj.voxel || {}).backend === "opencl" ? `OpenCL ${openclInfo().type || "device"}` : "GPU";
    $("#solveBtn").textContent = !air_ ? (gc ? `Run with the grid check on the ${device_}` : `Run on the ${device_}`) : still_ ? `Run in still air on the ${device_}` : `Run with the fan on the ${device_}`;
    if (!S.polling) $("#solveBtn").disabled = voxNoGpu();
    $("#solveBtn").title = voxNoGpu() ? "The selected compute device is unavailable. See Solver above for installation details." : "";
    if (st.type === "sweep" && !air_) await renderSweepRows(st);
    const extra = { general: 0, coupling: n, network: n, sweep: ((st.sweep && st.sweep.values) || []).length }[st.type] || 0;
    $("#runPlan").textContent = air_
      ? `makes the grid with a box of air around the board, then iterates the air's flow on the ${device_}, solving board and air temperatures every ${(S.proj.voxel || {}).check_every || 20} iterations until the parts' temperatures settle (minutes)`
      : gc ? `solves on the project's grid, then on finer grids (cell sizes × 0.71 a pass, about 2.8 × the cells) until every source's Tmax settles, up to ${S.proj.solver.adapt.passes || 3} refinement passes`
      : `makes the grid, then solves on the ${device_}, again for natural convection and radiation until they settle (seconds to a minute)` +
        (st.type === "coupling" || st.type === "network" ? `; then the case linearised at its temperatures, one ${device_} solve with no power and one per heat source at 1 W (${extra}), on the same grid`
          : st.type === "sweep" ? `; then one full solve per value (${extra})` : "");
    return;
  }
  $$("section[data-step='6'] tr.st").forEach((r) => r.classList.toggle("hidden", !r.classList.contains("st-" + st.type)
    || (r.id === "adaptRow" && !feat("adaptive_mesh"))));       // experimental: hidden while off
  $("#adaptOff").innerHTML = offNotice(["adaptive_mesh"]);
  wireOffFix($("#adaptOff"), () => { renderStep6(); saveStateShow(); });
  $("#studyHint").textContent = STUDY_HINT[st.type] || "";
  if (st.type === "sweep") await renderSweepRows(st);
  const extra = { general: 0, coupling: n, network: n > 1 ? n : 0, sweep: ((st.sweep && st.sweep.values) || []).length }[st.type];
  const am = airMethod();
  const buoyOn = airOn() && am === "simulation" && !!S.proj.airflow.buoyancy;
  const be_ = buoyOn ? buoyEstimate() : null;
  $("#solveBtn").textContent = !airOn() ? "Run" : buoyOn ? `Run airflow simulation with buoyancy (long: ${be_ ? "up to " + fmtHours(be_.hi) : "hours"})`
    : { quick: "Run (forced air, quick h)", simulation: "Run with airflow simulation", frozen: "Run with saved h" }[am];
  if (!S.polling) $("#solveBtn").disabled = false;
  $("#solveBtn").title = "";
  if (airOn() && am === "frozen") {
    $("#runPlan").textContent = (S.data && S.data.mesh && S.data.mesh.fresh ? "" : "mesh, then ") +
      `forced air with the h kept from case '${S.proj.airflow.frozen_case || "?"}': 1 board solve, then 1 with the saved h` +
      (st.type !== "general" ? " · saved h runs the general study only" : "");
    return;
  }
  if (airOn() && am === "simulation") {
    const ms_ = (S.data && S.data.mesh) || {}, ma_ = ms_.air || {};
    const pre = (ms_.fresh ? "" : "board mesh, then ") + (ms_.fresh && ma_.exists ? "" : "air mesh, then ");
    const only = st.type !== "general" ? " · forced air runs the general study only" : "";
    // a short line; the rest behind its ⓘ (or shown with Show explanations)
    const [short, more] = buoyOn
      ? [`${pre}board and air in turn with buoyancy, about 4–6 rounds` + (be_ ? ` (${fmtHours(be_.lo)}–${fmtHours(be_.hi)})` : ""),
        "1 board solve, then board and air in turn, the air's flow and temperature solved again each round; " + buoyTimeText()]
      : [`${pre}forced air: board and air in turn, about 4 rounds`,
        "the airflow is solved once per box and speed (cached), then 1 board solve, then board and air in turn"];
    $("#runPlan").innerHTML = esc(short + only) + `<span class="more"> · ${esc(more)}</span>`;
    return;
  }
  $("#runPlan").textContent = (S.data && S.data.mesh && S.data.mesh.fresh ? "" : "mesh, then ") + "1 solve" + (extra ? ` + ${extra} more` : "") +
    (st.type === "general" && S.proj.solver.adapt && S.proj.solver.adapt.enabled ? " (adaptive: several mesh + solve passes)" : "") +
    (airOn() && am === "quick" ? " · forced air, quick: one textbook h on every convection face" : "");
}
async function startJob(stage, more = {}) {      // -> true once it runs
  const off = offInUse();
  if (off.length && stage !== "parts" && stage !== "current") {
    alert(off.map(offText).join("\n\n"));
    return;
  }
  clearTimeout(S.saveTimer);
  try {
    await api("run", { project: S.proj, project_path: S.path, stage, case: S.proj.case, ...more });
  } catch (e) { alert(e.message); return; }
  $("#log5").textContent = ""; $("#log6").textContent = ""; $("#log1").textContent = "";
  for (const id of ["#jobErr5", "#jobErr6"]) { const e = $(id); if (e) { e.classList.add("hidden"); e.textContent = ""; } }
  if ($("#logV")) { $("#logV").textContent = ""; $("#logV").classList.toggle("hidden", !stage.startsWith("vias")); }
  if ($("#logG")) { $("#logG").textContent = ""; $("#logG").classList.toggle("hidden", stage !== "gridcheck"); }
  if (stage === "parts") $("#log1").classList.remove("hidden");
  S.jobSince = 0;
  if (!S.polling) S.polling = setInterval(pollJob, 700);
  setRunning(true);
  return true;
}
// a voxel project on a computer whose GPU the voxel method can't use: the run is refused, so Run is off
const voxNoGpu = () => {
  if (!isVoxel() || !S.env || !S.env.voxel) return false;
  return (S.proj.voxel || {}).backend === "opencl" ? openclInfo().available !== true : S.env.voxel.available === false;
};
function setRunning(on) {
  ["#meshBtn", "#solveBtn", "#allBtn", "#readModels", "#gvCheckBtn", "#cuCheck"].forEach((s) => { if ($(s)) $(s).disabled = on; });
  if ($("#solveBtn") && voxNoGpu()) $("#solveBtn").disabled = true;
  if ($("#gvCheckBtn") && voxNoGpu()) $("#gvCheckBtn").disabled = true;
  ["#stopMeshBtn", "#stopBtn"].forEach((s) => { if ($(s)) $(s).disabled = !on; });
}
async function pollJob() {
  let r;
  try { r = await api("job", undefined, { since: S.jobSince }); } catch (e) { return; }
  S.jobSince = r.next;
  const mm = r.mem || {};
  const live = r.running && mm.total ? `Memory: this job ${gb(mm.rss)} now, peak ${gb(mm.peak)} · computer ${Math.round(mm.used_pct)} % in use of ${gb(mm.total)}` +
    (mm.limit_pct <= 0 ? " (memory guard off)" : mm.action === "warn"
      ? (mm.over ? ` — above the ${Math.round(mm.limit_pct)} % limit, keeping going as set` : ` (warns above ${Math.round(mm.limit_pct)} %)`)
      : ` (the run is stopped above ${Math.round(mm.limit_pct)} %)`) :
    (!r.running && mm.peak ? `Last job peak memory ${gb(mm.peak)}` : "");
  for (const id of ["#jobMem5", "#jobMem6"]) {
    const el = $(id); if (!el) continue;
    el.textContent = live; el.style.color = r.running && mm.over ? "var(--err)" : "";
  }
  if (r.lines.length) {
    for (const id of ["#log5", "#log6", "#log1", "#logB", "#logA", "#logV", "#logG"]) { const el = $(id); if (!el) continue; el.textContent += r.lines.join("\n") + "\n"; el.scrollTop = el.scrollHeight; }
  }
  if (r.running) cuJob(r);
  if (!r.running) {
    clearInterval(S.polling); S.polling = null; setRunning(false);
    if (typeof anaJobDone === "function") anaJobDone(r);
    await save();
    cuJob(r);
    if (S.step === 5) loadMeshPreview();
    const lb = $("#logB").textContent;
    if (lb.includes("=== blender-export ===")) {
      const m = lb.match(/written (\/.*\/view\.npz)/);
      const m2 = lb.match(/written for the Coil EM viewer (.*coilsim_view\.npz)/);
      $("#blendInfo").innerHTML = m ? `Exported to <code>${esc(m[1])}</code>.<br>In Blender 5: install <code>kitherm/blender</code> as an add-on (zip the folder; Preferences › Add-ons › Install from Disk) or run <code>blender --python kitherm/blender/__init__.py -- ${esc(m[1])}</code>. The panel is in the 3D view sidebar (N), tab “Thermal”.` + (m2 ? `<br><br>Also written for the Coil EM add-on (format coilsim-view/1): <code>${esc(m2[1])}</code>` : "") : "Export failed — see the log.";
    }
    if ($("#logV") && $("#logV").textContent.includes("=== vias") && S.step === 10) fetchViaTypes().then(refreshVias);
    if ($("#log1").textContent.includes("=== parts ===")) { await loadParts(); renderParts(); if (S.view1 === "3d") draw3d1(); }
    if (r.returncode !== 0) {
      // a stage that stopped with a message for the user (the CLI's "ERROR: ..." line,
      // e.g. an airflow that did not settle): shown above the log, and no results
      const errs = ($("#log6").textContent.match(/^ERROR: .*$/gm) || []);
      if (errs.length) for (const id of ["#jobErr5", "#jobErr6"]) {
        const e = $(id); if (!e) continue;
        const m = errs[errs.length - 1].slice(7);
        e.innerHTML = `<b>The run stopped.</b> ${esc(m.charAt(0).toUpperCase() + m.slice(1))}`;
        e.classList.remove("hidden");
      }
    }
    if ($("#logG") && $("#logG").textContent.includes("=== gridcheck ===")) {
      if (typeof gvCheckShow === "function") gvCheckShow();     // the Voxel grid step shows the check; no jump
    } else if (r.returncode === 0) {
      const txt = $("#log6").textContent;
      const study = ["network", "coupling", "sweep"].find((k) => txt.includes(`=== ${k} ===`));
      if (study || txt.includes("=== report ===")) {
        S.wantCase = S.proj.case;
        if (study && typeof AN !== "undefined") AN.open = study;      // open that study's results
        setStep(7);
      }
    }
  }
}

// the air mesh in the mesh preview: the shell once, the cut per section position
async function loadAirMesh() {
  const vw = viewers.v3d5, g = vw && vw.content;
  const cb = $("#m3AirMeshLbl input");
  if (!g || !g.userData.setAirMesh || !cb || !cb.checked || cb.disabled) return;
  const st = m3State(), bb = g.userData.bbox;
  const c = st.clip && bb ? (st.clip.axis === "x" ? ["x", bb.x0 + st.clip.t * (bb.x1 - bb.x0)] : ["y", bb.y0 + st.clip.t * (bb.y1 - bb.y0)]) : ["along", ""];
  const want = { project: S.path, plane: c[0], pos: c[1] === "" ? "" : (+c[1]).toFixed(3), v: (S.data.mesh.air || {}).key };
  const k = JSON.stringify(want);
  if (S.airMeshLoaded === k) return;
  try {
    const get = async (q) => { const r = await fetch("/api/air3d?" + new URLSearchParams(q)); if (!r.ok) throw new Error((await r.json()).error); return r.arrayBuffer(); };
    const am = {};
    if (!S.airShell || S.airShell.key !== want.v || S.airShell.path !== S.path) S.airShell = { key: want.v, path: S.path, buf: await get({ project: S.path, field: "shell", v: want.v }) };
    am.shell = S.airShell.buf;
    am.cut = await get({ ...want, field: "mesh" });
    if (viewers.v3d5.content !== g) return;
    g.userData.setAirMesh(am);
    S.airMeshLoaded = k;
    const V = await v3(), h = V.parseAir(am.cut).head;
    $("#mpInfo").textContent = $("#mpInfo").textContent.replace(/ · air mesh:.*$/, "") +
      ` · air mesh: ${(+(S.data.mesh.air || {}).tets).toLocaleString()} tets (grey: the box's walls, teal: the board's faces, orange: the parts'), cut ${h.label} through ${h.cells.toLocaleString()} cells`;
    viewers.v3d5.refresh();
  } catch (e) { $("#mpInfo").textContent += ` · air mesh: ${e.message}`; }
}

// ------------------------------------------------------------------ step 7: results
async function renderStep7() {
  let r;
  try { r = await api("cases", undefined, { project: S.path }); } catch (e) { $("#resEmpty").textContent = e.message; return; }
  const solved = r.cases.filter((c) => c.solved);
  $("#resEmpty").classList.toggle("hidden", solved.length > 0);
  $("#resBody").classList.toggle("hidden", !solved.length);
  const sel = $("#caseSel");
  const want = S.wantCase || sel.value || S.proj.case;
  sel.innerHTML = solved.map((c) => `<option ${c.case === want ? "selected" : ""}>${esc(c.case)}</option>`).join("");
  S.wantCase = null;
  if (solved.length) loadResult(sel.value);
}
// the flow's line in Results › Airflow: who solved it, steady or time-averaged
function flowText(fl) {
  const who = fl.engine === "sparta" ? "SPARTA" : "Elmer";
  if (fl.method === "time-averaged") return `${who}, time-averaged over ${fmt(1e3 * fl.unsteady.window_s, 0)} ms (unsteady wake)`;
  if ((fl.method || "").includes("wake-only")) return `${who}, steady with wake-only LVEL turbulence`;
  if ((fl.method || "").includes("LVEL")) return `${who}, steady with the LVEL turbulence model`;
  return `${who}, steady${fl.iterations ? ` (${fl.iterations} steps)` : ""}`;
}
function renderAirResult(r) {
  const a = r.airflow;
  $("#airRes").classList.toggle("hidden", !a);
  if (!a) return;
  const card = (k, v) => `<div class="card"><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`;
  if (a.method === "quick") {
    const qi = AIR_INLETS.find((x) => x[0] === a.inlet) || ["", a.inlet, ""];
    const tall = a.tall || [];
    $("#airResBody").innerHTML = `<div class="cards">` + [
      ["Method", "quick: forced + natural"], ["h", a.h_range ? `${fmt(a.h_range[0], 1)}–${fmt(a.h_range[1], 1)} W/m²K` : `${fmt(a.h, 1)} W/m²K`],
      ["Natural share", a.natural_share == null ? "–" : `${fmt(100 * a.natural_share, 0)} %`], ["Air", `${fmt(a.U, 2)} m/s from the ${qi[1]} ${qi[2]}`],
      ["Into the air", `${fmt(a.conv_W, 3)} W of ${fmt(r.power_in_W, 3)} W`], ["Radiation", `${fmt(a.rad_W, 3)} W`],
    ].map(([k, v]) => card(k, v)).join("") + `</div>` +
      (tall.length ? tall.map((t) => `<div class="warn">⚠ ${esc(t.ref)} (${fmt(t.height_mm, 1)} mm) rises above the slow air near the board (≈ ${fmt(t.delta_mm, 1)} mm)` +
        (t.wake.length ? `; ${t.wake.map(esc).join(", ")} in its wake` : "") + `: these temperatures are likely low (the 4-layer buck DC-DC board: parts 3–4 K cool). The airflow simulation follows the wake.</div>`).join("")
        : `<div class="hint okline">✓ No heat source rises above the slow air near the board: one h should be close (TI AN-1520: within 1.4 % of measured).</div>`) +
      `<p class="hint">Each convection face had h = (h<sub>N</sub>³ + h<sub>F</sub>³)<sup>⅓</sup>: the flat plate's h<sub>F</sub> = ${fmt(a.h, 1)} W/m²K over the board's ${fmt(a.L_mm, 0)} mm along the flow ` +
      `blended with that face's natural convection h<sub>N</sub> at its solved temperature (natural share: h<sub>N</sub>³/h³ by area${a.Ri != null ? `; Ri ${fmt(a.Ri, 2)} at the board's rise` : ""}), to the air at ${fmt(a.T_in_C, 1)} °C; radiation as set · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">quick h against the simulation and measurement ›</a></p>`;
    return;
  }
  const st = a.settings || {};
  const inl = AIR_INLETS.find((x) => x[0] === st.inlet) || ["", st.inlet, ""];
  const conv = (a.faces || []).reduce((t, f) => t + f.conv_W, 0), rad = (a.faces || []).reduce((t, f) => t + f.rad_W, 0);
  if (a.method === "voxel") return renderAirResultVoxel(r, a, st, inl, conv, rad, card);
  if (a.method === "frozen") {
    $("#airResBody").innerHTML = `<div class="cards">` + [
      ["Method", `saved h from '${a.source_case}'`], ["Air", `${fmt(st.speed_m_s, 2)} m/s from the ${inl[1]} ${inl[2]}`],
      ["Into the air", `${fmt(conv, 3)} W of ${fmt(r.power_in_W, 3)} W`], ["Radiation", `${fmt(rad, 3)} W`],
      ...(a.mask ? [["Solder mask", `in series on ${a.mask.tiles} tiles (${fmt(a.mask.R_mm2K_W, 0)} mm²K/W)`]] : []),
    ].map(([k, v]) => card(k, v)).join("") + `</div>` +
      `<table class="data"><tr><th>Face</th><th>Into the air W</th><th>h W/m²K</th><th>Mean T °C</th></tr>` +
      (a.faces || []).map((f) => `<tr><td>${esc(f.name)}</td><td>${fmt(f.conv_W, 3)}</td><td>${f.h_W_m2K == null ? "–" : fmt(f.h_W_m2K, 1)}</td><td>${fmt(f.T_mean_C, 1)}</td></tr>`).join("") + `</table>` +
      `<p class="hint">Each tile kept the h the airflow simulation '${esc(a.source_case)}' found (${a.source_rounds} rounds${a.source_converged ? "" : ", not converged"}), to the air at ${fmt(a.T_in_C, 1)} °C: one board solve. ` +
      `Good while powers and materials change moderately; run the simulation again when the layout, the box or the speed changes · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">how it works ›</a></p>`;
    return;
  }
  const tb = a.times || {}, tbo = tb.board || [], tai = tb.air || [];
  const avg = (x) => (x.length ? x.reduce((p, q) => p + q, 0) / x.length : null);
  const fl = a.flow || {};
  const hist = a.history || [];
  const buoyR = !!(st.buoyancy || fl.buoyancy);
  const riWarn = !buoyR && a.Ri != null && a.Ri > 0.2 ? `<div class="warn">⚠ Ri ${fmt(a.Ri, 2)} at this board's rise: buoyancy is about as strong as the fan, and this run left it out, so these temperatures read high. Run it again with buoyancy (Boundary conditions › Airflow), or compare with the quick method (forced + natural).</div>` : "";
  const flRounds = fl.rounds || [];
  $("#airResBody").innerHTML = riWarn + `<div class="cards">` + [
    ["Air", buoyR && !(st.speed_m_s > 0) ? "still air, with buoyancy" : `${fmt(st.speed_m_s, 2)} m/s from the ${inl[1]} ${inl[2]}${buoyR ? ", with buoyancy" : ""}`],
    ["Loop", `${a.rounds} round${a.rounds === 1 ? "" : "s"}, ${a.converged ? "converged" : "NOT converged"}`],
    ["Into the air", `${fmt(conv, 3)} W of ${fmt(r.power_in_W, 3)} W`],
    ["Radiation", `${fmt(rad, 3)} W`],
    ["Outlet air rise", a.outlet_rise_K == null ? "–" : `${fmt(a.outlet_rise_K, 2)} K (mean)`],
    ...(a.mask ? [["Solder mask", `in series on ${a.mask.tiles} tiles (${fmt(a.mask.R_mm2K_W, 0)} mm²K/W)`]] : []),
    ...(!buoyR ? [["Flow", flowText(fl)]] : []),
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("") + `</div>` +
  ((fl.method || "").includes("LVEL") ? `<p class="hint">` + (fl.laminar_attempt ? `The laminar flow did not settle: the air sheds eddies behind the tall parts. It was solved again, steady, ` : `The flow was solved `) +
    `with the LVEL turbulence model (as electronics-cooling codes do): an eddy viscosity from each point's distance to the nearest wall and its speed` +
    `${fl.turbulence ? `, up to ${fmt(fl.turbulence.nut_over_nu_max, 0)}× the air's` : ""}, which damps the eddies; the air's heat conduction rises with it (turbulent Prandtl number 0.9). ` +
    ((fl.method || "").includes("wake-only")
      ? `<b>Wake-only (experimental):</b> none close to the walls, so the boundary layers on the board stay mostly laminar. It reads 2–3 % cool on TI AN-1520's measured θ<sub>JA</sub> with a fan and 3 K cool on the 4-layer buck DC-DC board without obstacles.`
      : `<b>LVEL reads cool:</b> about 5 % on TI AN-1520's measured θ<sub>JA</sub> with a fan, and 4 K on the 4-layer buck DC-DC board without obstacles; it mixes the laminar boundary layers too.`) + `</p>` : "") +
  (fl.method === "time-averaged" ? `<p class="hint">The steady flow did not settle: the air sheds eddies behind the tall parts. ` +
    `It was solved in time (steps of ${fmt(1e3 * fl.unsteady.dt, 2)} ms) and averaged over ${fmt(1e3 * fl.unsteady.window_s, 0)} ms` +
    `${fl.unsteady.frequency_hz ? ` (about ${fmt(fl.unsteady.window_s * fl.unsteady.frequency_hz, 0)} shedding periods at ${fmt(fl.unsteady.frequency_hz, 0)} Hz)` : ""}; ` +
    `the board sees that mean flow. The eddies' own heat transport is left out, so these temperatures may read slightly high.</p>` : "") +
  `<table class="data"><tr><th>Round</th><th>T max °C</th><th>Heat mismatch</th><th>Into the air W</th><th>Time s</th></tr>` +
    hist.map((h) => `<tr><td>${h.round}</td><td>${fmt(h.Tmax, 2)}</td><td>${fmt(100 * h.mismatch, 2)} %</td><td>${fmt(h.q_air_W, 3)}</td><td>${fmt(h.seconds, 1)}</td></tr>`).join("") + `</table>` +
  `<table class="data"><tr><th>Face</th><th>Into the air W</th><th>h W/m²K</th><th>Mean T °C</th></tr>` +
    (a.faces || []).map((f) => `<tr><td>${esc(f.name)}</td><td>${fmt(f.conv_W, 3)}</td><td>${f.h_W_m2K == null ? "–" : fmt(f.h_W_m2K, 1)}</td><td>${fmt(f.T_mean_C, 1)}</td></tr>`).join("") + `</table>` +
  `<p class="hint">The board and the air were solved in turn until they agreed on every tile's heat (mismatch &lt; 0.5 %) and T max stopped moving (&lt; 0.5 % of its rise). ` +
    `h per face: the heat into the air over its area and its mean temperature above the inlet air (${fmt(a.T_in_C, 1)} °C). ` +
    (buoyR
      ? `The air with buoyancy: ${fl.nodes ? fl.nodes.toLocaleString() + " air nodes; " : ""}its flow and temperature solved together every round (Elmer: ${flRounds.map((x) => fmt(x.seconds, 0) + " s").join(", ") || "–"}), restarting from the last round; ` +
        `the tile heats from the energy-conserving air solve on that flow (${esc(a.air_solver || "own air solve")}); each round ${avg(tbo) == null ? "–" : fmt(avg(tbo), 0) + " s"} for the board. ` +
        `Laminar, with buoyancy (gravity ${(fl.gravity || [0, 0, -1])[2] < 0 ? "down through the board" : "along the board"})${fl.U > 0 ? "" : "; still air, the box open on every side"}`
      : `The airflow: ${fl.nodes ? fl.nodes.toLocaleString() + " air nodes, " : ""}${fl.seconds != null ? fmt(fl.seconds, 0) + ` s (${fl.engine === "sparta" ? "own flow solver, SPARTA" : "Elmer"}, once; cached for the next run with the same box and speed)` : "cached"}; ` +
        `each round ${avg(tbo) == null ? "–" : fmt(avg(tbo), 0) + " s"} for the board and ${avg(tai) == null ? "–" : fmt(avg(tai), 1) + " s"} for the air (${esc(a.air_solver || "own air solve")}). ` +
        `Laminar, no buoyancy`) + ` · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">how it works ›</a>` +
    (r.air_view ? ` · <a href="#" id="airShow3d">show the air in 3D ›</a>` : "") + `</p>`;
  if ($("#airShow3d")) $("#airShow3d").onclick = (e) => { e.preventDefault(); $("#airPlane").value = "along"; const b = $('#viewSeg button[data-view="3d"]'); if (b) b.click(); else renderAirCtl(false); $("#r3dWrap").scrollIntoView({ block: "center" }); };
}
// the voxel method's air (kitherm/voxel/air.py): board, parts and air solved together on the grid
function renderAirResultVoxel(r, a, st, inl, conv, rad, card) {
  const fl = a.flow || {}, tm = a.times || {}, hist = a.history || [];
  const still = !(st.speed_m_s > 0), buoy = !!st.buoyancy;
  const sway = a.status === "swaying";
  const turb = { laminar: "laminar", lvel: "LVEL", "lvel-wake": "wake-only LVEL" }[fl.turbulence] || fl.turbulence || "laminar";
  const refs = hist.length ? Object.keys(hist[0]).filter((k) => k.startsWith("T_")).map((k) => k.slice(2)) : [];
  const show = refs.slice(0, 4);
  $("#airResBody").innerHTML = (sway ? `<div class="warn">⚠ The flow did not settle to one steady state: the air sheds eddies behind the tall parts. The part temperatures are the means over the last checks, ± half the range seen (in the sources table). LVEL turbulence (Boundary conditions › Airflow) settles it, but reads cool.</div>` : "") +
    `<div class="cards">` + [
    ["Air", still ? "still air, with buoyancy" : `${fmt(st.speed_m_s, 2)} m/s from the ${inl[1]} ${inl[2]}${buoy ? ", with buoyancy" : ""}`],
    ["Flow", `${turb}, ${a.status}${fl.iterations ? ` after ${fl.iterations} iterations` : ""}`],
    ["Into the air", `${fmt(a.conv_W ?? conv, 3)} W of ${fmt(r.power_in_W, 3)} W`],
    ["Radiation", `${fmt(a.rad_W ?? rad, 3)} W`],
    ...(still && a.outlet_rise_K == null ? [] : [["Outlet air rise", a.outlet_rise_K == null ? "–" : `${fmt(a.outlet_rise_K, 2)} K (mean)`]]),
    ["Grid", `${((fl.cells || 0) / 1e6).toFixed(2)} M cells, ${((fl.air_cells || 0) / 1e6).toFixed(2)} M of them air`],
    ["Time", `${fmt(tm.total, 0)} s (flow ${fmt(tm.flow, 0)} s, temperatures ${fmt(tm.energy, 0)} s)`],
  ].map(([k, v]) => card(k, v)).join("") + `</div>` +
  (fl.turbulence && fl.turbulence !== "laminar" ? `<p class="hint">${turb}: an eddy viscosity from each cell's distance to the nearest wall and its speed (Spalding's wall law), up to ${fmt(fl.nut_over_nu_max, 0)}× the air's; the air's heat conduction rises with it (turbulent Prandtl number 0.9). It damps the eddies, and reads cool: on the 4-layer buck DC-DC board at 2 m/s the hottest part read 3 K below laminar${fl.turbulence === "lvel-wake" ? "; wake-only keeps it out of the boundary layers" : ""}.</p>` : "") +
  // how it settled: the parts' temperatures per check as a chart, the numbers folded below it
  (hist.length ? `<h3 style="margin:.8em 0 .3em">How it settled</h3><div id="airHistChart"></div>` +
    `<details class="airhist"><summary class="hint">${hist.length} checks, last flow residual ${hist[hist.length - 1].res == null ? "–" : Number(hist[hist.length - 1].res).toExponential(1)}: the numbers</summary>` +
    `<table class="data"><tr><th>Iteration</th><th>Flow residual</th>${show.map((k) => `<th>${esc(k)} °C</th>`).join("")}</tr>` +
    hist.map((h) => `<tr><td>${h.it}</td><td>${h.res == null ? "–" : Number(h.res).toExponential(1)}</td>${show.map((k) => `<td>${fmt(h["T_" + k], 2)}</td>`).join("")}</tr>`).join("") + `</table></details>` : "") +
  `<table class="data"><tr><th>Face</th><th>Into the air W</th><th>Radiation W</th><th>h W/m²K</th><th>Mean T °C</th></tr>` +
    (a.faces || []).map((f) => `<tr><td>${esc(f.name)}</td><td>${fmt(f.conv_W, 3)}</td><td>${fmt(f.rad_W, 3)}</td><td>${f.h_W_m2K == null ? "–" : fmt(f.h_W_m2K, 1)}</td><td>${fmt(f.T_mean_C, 1)}</td></tr>`).join("") + `</table>` +
  `<p class="hint">Board, parts and air were solved together on one voxel grid: the steady flow iterated, and every ${(r.voxel || {}).check_every || 20} iterations the board's and the air's temperatures solved on it${buoy ? " (with buoyancy, the air's temperature fed back into the flow, relaxed)" : ""}, until the parts' temperatures ${sway ? "swayed around a mean" : "settled (4 checks within 0.1 K)"}. ` +
    `h per face: the heat into the air over its area and its mean temperature above the inlet air (${fmt(a.T_in_C, 1)} °C); the h view (3D) shows it per cell face. ` +
    `On the 4-layer buck DC-DC board, against the mesh method's airflow simulation, Q2 and U1 read within about 1.4 K either way, but Q1 and L4 read 1.0–2.9 K cooler (not explained yet).` +
    (r.air_view ? ` · <a href="#" id="airShow3d">show the air in 3D ›</a>` : "") + `</p>`;
  if (hist.length && $("#airHistChart") && typeof Charts !== "undefined")
    Charts.line($("#airHistChart"), refs.map((k) => ({ name: k, x: hist.map((h) => h.it), y: hist.map((h) => h["T_" + k]) })),
      { xlabel: "flow iteration", ylabel: "°C", yunit: "°C" });
  if ($("#airShow3d")) $("#airShow3d").onclick = (e) => { e.preventDefault(); $("#airPlane").value = "along"; const b = $('#viewSeg button[data-view="3d"]'); if (b) b.click(); else renderAirCtl(false); $("#r3dWrap").scrollIntoView({ block: "center" }); };
}
// ---- the air around the board (Results › 3D): a section of the airflow simulation's air
async function renderAirCtl(isH) {
  const r = S.result || {}, ctl = $("#airCtl"), note = $("#airNote");
  const can = !!r.air_view && !isH;
  ctl.classList.toggle("hidden", !can);
  if (!can) colorBar("air", null);
  note.textContent = !isH && r.airflow && r.airflow.method === "quick" ? "Airflow, quick method: the air itself is not solved; run the airflow simulation (Boundary conditions) to see it around the board." : "";
  if (!can) return;
  const akey = S.path + "|" + (r.stamp || "");            // per solve: its obstacles are the ones it was solved with
  if (!S.airParts || S.airParts.key !== akey) {
    if (r.air_parts) {                                     // the voxel method: parts and obstacles of that solve
      const obs = r.air_obstacles || [];
      S.airParts = { key: akey, path: S.path, parts: [...(r.air_parts.parts || []), ...obs.map((o) => ({ ...o, ref: o.ref }))], obstacles: obs, frame: r.air_parts.frame, axis: r.air_parts.axis };
    } else try {
      const a = await api("airbox", undefined, { project: S.path }), obs = r.air_obstacles || a.obstacles || [];
      S.airParts = { key: akey, path: S.path, parts: [...(a.parts || []), ...obs.map((o) => ({ ...o, ref: o.ref }))], obstacles: obs, frame: a.frame, axis: a.axis, board: a.board, thickness: a.thickness };
    } catch (e) { S.airParts = { key: akey, path: S.path, parts: [] }; }
  }
  const sel = $("#airThrough"), hot = (r.sources || []).reduce((a, s) => (!a || s.T_max_C > a.T_max_C ? s : a), null);
  if (sel.dataset.p !== akey) {
    sel.innerHTML = `<option value="">the board's centre</option>` + S.airParts.parts.map((p) => `<option value="${esc(p.ref)}">${esc(p.ref)}</option>`).join("");
    sel.value = hot && S.airParts.parts.some((p) => p.ref === hot.ref) ? hot.ref : "";
    sel.dataset.p = akey;
  }
  const pl = $("#airPlane").value;
  $("#airThroughL").classList.toggle("hidden", pl === "level" || pl === "off");
  $("#airLevelL").classList.toggle("hidden", pl !== "level");
  $("#airOwnL").classList.toggle("hidden", $("#airField").value !== "T");
  ["#airPlane", "#airThrough", "#airLevel", "#airField", "#airArrows", "#airOwn"].forEach((id) => ($(id).onchange = () => renderAirCtl(false)));
  airObstacles();
  applyAirSlice();
}
// the parts in the air's way are not in the board model: grey boxes, with the
// sections
async function airObstacles() {
  const vw = viewers.v3d7, g = vw && vw._group, P = S.airParts || {};
  if (!g || g.children.some((c) => c.userData.airObst) || !P.frame || !(P.obstacles || []).length) return;
  const V = await v3(), THREE = V.THREE, zs = g.userData.zScale || 1, fx = P.frame.cx, fy = P.frame.cy;
  const og = new THREE.Group();
  og.userData = { airObst: true, noFit: true };
  for (const o of P.obstacles) {
    const [x0, y0, z0, x1, y1, z1] = o.box;              // model mm; board x = x + cx, board y = cy - y
    const bx0 = x0 + fx, bx1 = x1 + fx, by0 = fy - y1, by1 = fy - y0;
    const geo = new THREE.BoxGeometry(bx1 - bx0, (z1 - z0) * zs, by1 - by0);
    const mats = V.obstacleMaterials(0.7);
    const m = new THREE.Mesh(geo, mats.fill);
    m.position.set((bx0 + bx1) / 2 - g.userData.cx, ((z0 + z1) / 2) * zs, (by0 + by1) / 2 - g.userData.cy);
    m.userData = { noFit: true, obstacleFill: 0.7 };
    og.add(m);
    const e = new THREE.LineSegments(new THREE.EdgesGeometry(geo), mats.edge);
    e.position.copy(m.position); e.userData = { noFit: true, obstacleEdge: true };
    og.add(e);
  }
  if (viewers.v3d7._group !== g || g.children.some((c) => c.userData.airObst)) return;
  g.add(og);
  vw.render();
}
async function applyAirSlice() {
  const vw = viewers.v3d7, g = vw && vw._group;
  if (!g) return;
  g.children.filter((c) => c.userData.airSlice).forEach((c) => { g.remove(c); c.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); }); });
  colorBar("air", null);
  const pl = $("#airPlane").value, note = $("#airNote");
  if (pl === "off" || !S.result || !S.result.air_view) { if (S.result && S.result.air_view) note.textContent = "Air: choose a section to see the airflow and the warm air around the parts."; vw.render(); return; }
  const P = S.airParts || {}, part = (P.parts || []).find((p) => p.ref === $("#airThrough").value);
  let pos = "";
  if (pl === "level") pos = String(parseFloat($("#airLevel").value) || 1);
  else if (part) { const ax = P.axis ?? 0, k = pl === "along" ? 1 - ax : ax; pos = (0.5 * (part.box[k] + part.box[k + 3])).toFixed(3); }
  const field = $("#airField").value;
  const q = { project: S.path, case: $("#caseSel").value, plane: pl, pos, field, frame: "board", s: S.result.stamp || "" };
  const req = S.airReq3 = (S.airReq3 || 0) + 1;
  note.textContent = "loading the air section…";
  let buf;
  try { const r = await fetch("/api/air3d?" + new URLSearchParams(q)); if (!r.ok) throw new Error((await r.json()).error); buf = await r.arrayBuffer(); }
  catch (e) { if (req === S.airReq3) note.textContent = e.message; return; }
  if (req !== S.airReq3 || viewers.v3d7._group !== g) return;
  const V = await v3(), h = V.parseAir(buf).head;
  const own = field === "speed" || $("#airOwn").checked;
  const lo = own ? (field === "speed" ? 0 : h.T_min) : g.userData.lo, hi = own ? h.T_max : g.userData.hi;
  const sg = V.airSliceGroup(buf, { cx: g.userData.cx, cy: g.userData.cy, zScale: g.userData.zScale || 1, lo, hi, arrows: $("#airArrows").checked, palette: S.tempPalette });
  sg.userData.airSlice = true;
  g.add(sg);
  vw.render();
  sg.userData.own = own;
  if (own) {
    const vir = (t) => `rgb(${V.viridis(t).map(Math.round).join(",")})`;
    colorBar("air", { lo, hi, n: 5, paint: field === "speed" ? vir : (t) => `rgb(${V.temperatureColor(t, S.tempPalette).map(Math.round).join(",")})`, title: field === "speed" ? "air m/s" : "air °C",
      tip: field === "speed" ? "air speed, its own scale" : "air temperature, its own scale" });
  }
  const un = h.undershoot || {};
  note.innerHTML = `Air ${esc(h.label)}${part && pl !== "level" ? " through " + esc(part.ref) : ""}: ` +
    airScaleText(h, field, own, lo, hi) +
    `; arrows: the air's direction in the section. From ${S.result.airflow && S.result.airflow.method === "frozen" ? "one air solve with the saved h" : S.result.airflow && S.result.airflow.method === "voxel" ? "the voxel grid's air cells, as solved" : "the loop's last round"}, inlet ${fmt(h.T_in_C, 1)} °C; hover for values.` +
    (field === "T" && un.below_K > 0.2 ? ` Colours start at the inlet: the solve dips up to ${fmt(un.below_K, 1)} K below it in thin layers (${fmt(un.below_half_K_pct, 1)} % of the air by more than 0.5 K), a discretisation wiggle; the heat balance is exact.` : "");
}
// what the air section's colours mean: its data range, and the scale it is
// painted on (the board's, which follows Results' colour range, or its own)
function airScaleText(h, field, own, lo, hi) {
  if (field === "speed") return `<span class="airScale">speed 0–${fmt(h.T_max, 2)} m/s (viridis, own scale)</span>`;
  return `<span class="airScale">air ${fmt(h.T_min, 1)}–${fmt(h.T_max, 1)} °C, coloured ` +
    (own ? "on its own scale" : `on the board's scale (${fmt(lo, 1)}–${fmt(hi, 1)} °C)`) + "</span>";
}
async function loadResult(name) {
  const r = await api("result", undefined, { project: S.path, case: name });
  S.result = r;
  $("#resBlend").classList.remove("hidden");      // mesh or voxel grid (kitherm/voxel/blender.py: the grid as tetrahedra)
  const hasH = Object.values(r.surfaces || {}).some((v) => v.h_W_m2K !== undefined && v.h_W_m2K !== null);
  $("#viewH").classList.toggle("hidden", !hasH);
  if (!hasH && S.view === "h") { S.view = "3d"; $$("#viewSeg button").forEach((x) => x.classList.toggle("on", x.dataset.view === "3d")); }
  // an airflow simulation: the air section is on (along the flow, through the
  // hottest part) for each new result, and Results opens in 3D, where the air
  // is drawn, unless the user has picked a view this session
  const airKey = S.path + "|" + name + "|" + (r.stamp || "");
  if (r.air_view && S.airResult !== airKey) {
    S.airResult = airKey;
    $("#airPlane").value = "along";
    if (!S.viewUser && S.view !== "3d") { S.view = "3d"; $$("#viewSeg button").forEach((x) => x.classList.toggle("on", x.dataset.view === "3d")); }
  }
  const hot = r.sources.reduce((a, s) => (!a || s.T_max_C > a.T_max_C ? s : a), null);
  $("#resCards").innerHTML = [
    ["Hottest source", hot ? `${hot.ref} · ${fmt(hot.T_max_C, 1)} °C` : "–"],
    ["Max rise", hot ? `${fmt(hot.rise_K, 2)} K` : "–"],
    ["Reference", `${fmt(r.T_ref_C, 1)} °C`],
    ["Power in", `${fmt(r.power_in_W, 3)} W`],
    ["Energy balance", r.energy_error_pct === null ? "–" : `${r.energy_error_pct >= 0 ? "+" : ""}${fmt(r.energy_error_pct, r.energy_from === "elmer" ? 2 : 1)} %`],
    r.method === "voxel" ? ["Grid", r.airflow ? `${(r.cells / 1e6).toFixed(2)} M cells with the air` : `${(r.active_cells / 1e3).toFixed(0)}k cells`] : ["Mesh", `${(r.elements / 1e3).toFixed(0)}k tets`],
    ["Solver", r.method === "voxel" ? r.gpu === "opencl" ? "Voxel (OpenCL)" : `Voxel (${r.gpu === "cpu" ? "CPU" : "GPU"}${r.gpu && r.gpu !== "cpu" ? ", " + (r.gpu === "metal" ? "Metal" : r.gpu) : ""})`
      : r.engine === "own" ? `SPARTA${r.own_backend ? " (" + r.own_backend + ")" : ""}` : "Elmer"],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("");
  $("#srcTable").innerHTML = `<tr><th>Source</th><th>Power W</th><th>T max °C</th><th>Rise K</th><th>Rth K/W</th></tr>` +
    r.sources.map((s) => `<tr><td>${esc(s.ref)}</td><td>${fmt(s.power_W, 3)}</td><td>${fmt(s.T_max_C, 2)}${s.band_K > 0.005 ? ` <span class="hint" title="the flow swayed: the mean, ± half the range seen">± ${fmt(s.band_K, 2)}</span>` : ""}</td><td>${fmt(s.rise_K, 2)}</td><td>${s.rth_K_per_W === null ? "–" : fmt(s.rth_K_per_W, 2)}</td></tr>` +
      (s.solids || []).map((o) => `<tr class="solid"><td title="${esc(o.role === "source" ? "makes heat" : "carries heat")}">↳ ${esc(o.name)}</td><td>${o.role === "source" ? fmt(o.power_W, 3) : "–"}</td><td>${fmt(o.T_max_C, 2)}</td><td colspan="2" class="hint">mean ${fmt(o.T_mean_C, 1)} °C · k ${fmt(o.k, 3)}</td></tr>`).join("")).join("");
  cuResult(r, name);
  const anyRad = r.boundaries.some((b) => b.conv_W != null);
  const surf = r.surfaces || {};
  $("#bcTable").innerHTML = `<tr><th>Boundary</th><th>Heat out W</th><th>Share</th>${anyRad ? "<th>Convection W</th><th>Radiation W</th>" : ""}</tr>` +
    r.boundaries.map((b, i) => {
      const conv = b.conv_W != null;
      // forced air: hundreds of tiles, shown per face (board top / bottom / edges, each part)
      const rows = conv && b.faces ? b.faces.map((f) =>
        `<tr class="solid bcsurf" data-b="${i}"><td title="${f.tiles} tile(s)">↳ ${esc(f.name)}</td><td>${fmt(f.heat_out_W, 3)}</td><td class="hint">${fmt(f.area_mm2, 0)} mm² · ${fmt(f.T_mean_C, 1)} °C</td><td>${fmt(f.conv_W, 3)} <span class="hint">h ${f.h_W_m2K == null ? "–" : fmt(f.h_W_m2K, 1)}</span></td><td>${fmt(f.rad_W, 3)}</td></tr>`).join("")
        : conv ? [...new Set(b.groups)].filter((g) => surf[g] && surf[g].conv_W != null).map((g) => { const s = surf[g];
        return `<tr class="solid bcsurf" data-b="${i}"><td>↳ ${esc(g)}</td><td>${fmt(s.heat_out_W, 3)}</td><td class="hint">${fmt(s.area_mm2, 0)} mm² · ${fmt(s.T_mean_C, 1)} °C</td><td>${fmt(s.conv_W, 3)} <span class="hint">h ${fmt(s.h_W_m2K, 1)}</span></td><td>${fmt(s.rad_W, 3)} <span class="hint">ε ${fmt(s.emissivity, 2)}</span></td></tr>`; }).join("") : "";
      return `<tr${rows ? ` class="bcrow" data-b="${i}" title="click for each ${b.faces ? "face" : "surface"}"` : ""}><td>${rows ? "▸ " : ""}${esc(b.name)}${b.h_mode === "natural" ? ' <span class="hint">(natural h)</span>' : b.h_mode === "forced" ? ' <span class="hint">(forced air)</span>' : ""}</td><td>${fmt(b.heat_out_W, 3)}</td><td>${fmt(100 * b.heat_out_W / (r.power_in_W || 1), 1)} %</td>` +
        (anyRad ? (conv ? `<td>${fmt(b.conv_W, 3)}</td><td>${fmt(b.rad_W, 3)} <span class="hint">${fmt(100 * b.rad_W / ((b.conv_W + b.rad_W) || 1), 0)} %</span></td>` : "<td>–</td><td>–</td>") : "") + `</tr>` + rows;
    }).join("");
  renderAirResult(r);
  $$("#bcTable tr.bcsurf").forEach((tr) => tr.classList.add("hidden"));
  $$("#bcTable tr.bcrow").forEach((tr) => (tr.onclick = () => {
    const open = tr.classList.toggle("open");
    tr.cells[0].innerHTML = tr.cells[0].innerHTML.replace(open ? "▸" : "▾", open ? "▾" : "▸");
    $$(`#bcTable tr.bcsurf[data-b="${tr.dataset.b}"]`).forEach((x) => x.classList.toggle("hidden", !open));
  }));
  const how = r.energy_from === "elmer"
    ? ` · fixed-temperature boundaries: ${r.engine === "own" ? "SPARTA's" : "Elmer's"} reaction heat (exact)` +
      (r.energy_error_grad_pct != null ? `; the element-gradient estimate would say ${r.energy_error_grad_pct >= 0 ? "+" : ""}${fmt(r.energy_error_grad_pct, 1)} %, which is only discretisation error` : "")
    : r.energy_from === "boundary law" ? " · from the convection / flux boundary laws"
    : r.energy_from === "air outflow + radiation" ? " · out: the heat the air carries out of the box, plus radiation"
    : " · fixed-temperature heat estimated from element gradients (Elmer's reaction heat was not saved): rough on coarse meshes";
  $("#balance").textContent = (r.copper ? `Heat in ${fmt(r.power_in_W, 3)} W: parts ${fmt(r.power_in_W - r.copper.loss_W, 3)} W, copper ${fmt(r.copper.loss_W, 3)} W. Heat out ${fmt(r.heat_out_W, 3)} W`
    : `Heat out ${fmt(r.heat_out_W, 3)} W vs ${fmt(r.power_in_W, 3)} W in`) + how +
    (r.notes || []).map((n) => ". Note: " + n.replace(/\.$/, "")).join("") +
    (r.adapt && r.adapt.kind === "grid" && r.adapt.history && r.adapt.history.length ? (() => {
      const h = r.adapt.history, last = h[h.length - 1];
      return `. Grid check: ${h.length - 1} refinement pass(es), ${h.map((p) => (p.active / 1e3).toFixed(0) + "k").join(" → ")} cells` +
        (last.change_K !== undefined ? `, Tmax changed ${fmt(last.change_K, 3)} K in the last pass` : "") +
        (last.remaining_K !== undefined ? ` (about ${fmt(last.remaining_K, 3)} K more predicted from further passes)` : "") +
        (r.adapt.converged ? "" : r.adapt.stopped ? ` (stopped: ${esc(r.adapt.stopped)})` : " (not settled)") +
        (last.sizes ? `; this case: cells ${fmt(last.sizes.cell_mm, 3)} mm in-plane, ${fmt(last.sizes.dz_dielectric_mm, 3)} mm in the dielectric, ${fmt(last.sizes.dz_part_mm, 3)} mm in the parts` : "");
    })() : r.adapt && r.adapt.history && r.adapt.history.length ? (() => {
      const h = r.adapt.history, last = h[h.length - 1];
      return `. Adaptive mesh: ${h.length - 1} refinement pass(es), ${h.map((p) => (p.elements / 1e3).toFixed(0) + "k").join(" → ")} tets` +
        (last.change_K !== undefined ? `, Tmax changed ${fmt(last.change_K, 3)} K in the last pass` : "") +
        (last.remaining_K !== undefined ? ` (about ${fmt(last.remaining_K, 3)} K more predicted from further passes)` : "") +
        (r.adapt.reused ? `; this run reused that mesh (adapted for case '${esc(r.adapt.reused.case)}') and only solved` : "");
    })() : "") +
    (r.grid_check && r.grid_check.sources ? (() => {
      const c = r.grid_check, w = c.sources.reduce((a, b) => (Math.abs(b.error_pct) > Math.abs(a.error_pct) ? b : a), c.sources[0]);
      return `. Grid check of this cell size (× ${c.factors[0]}, × 1, × ${c.factors[1]}): ${c.ok ? "fine" : "too coarse"}` +
        (w ? `: the finer grid moves ${esc(w.ref)}'s Tmax most, by ${fmt(Math.abs(w.error_K), 2)} K (${fmt(Math.abs(w.error_pct), 1)} % of its rise)` : "");
    })() : "") +
    `. Temperatures are reported in °C; rises are above the reference ${fmt(r.T_ref_C, 1)} °C (coolest fixed boundary, else ambient).`;
  $("#vtuPath").textContent = "ParaView file: " + r.vtu;
  $("#sliceSrc").innerHTML = r.sources.map((s) => `<option ${hot && s.ref === hot.ref ? "selected" : ""}>${esc(s.ref)}</option>`).join("");
  loadView();
  if (typeof anaLoad === "function") anaLoad();
}
// ---- colour range: automatic (data min/max) or manual, remembered per case in the project
function rangeOf(name) { return ((S.proj.view_range || {})[name || $("#caseSel").value]) || { auto: true }; }
function colourRange(dataLo, dataHi) {
  const r = rangeOf();
  S.dataRange = [dataLo, dataHi];
  let lo = dataLo, hi = dataHi;
  if (!r.auto && r.hi > r.lo) { lo = r.lo; hi = r.hi; }
  $("#rgAuto").checked = !!r.auto; $("#rgMin").disabled = $("#rgMax").disabled = !!r.auto;
  if (r.auto || document.activeElement !== $("#rgMin")) $("#rgMin").value = +lo.toFixed(3);
  if (r.auto || document.activeElement !== $("#rgMax")) $("#rgMax").value = +hi.toFixed(3);
  const clampLo = dataLo < lo - 1e-9, clampHi = dataHi > hi + 1e-9;
  S.rangeClamp = { lo: clampLo, hi: clampHi };
  $("#lgMin").textContent = (clampLo ? "◂ " : "") + fmt(lo, 2); $("#lgMax").textContent = fmt(hi, 2) + (clampHi ? " ▸" : "");
  $("#rgInfo").textContent = r.auto ? "" : `data ${fmt(dataLo, 2)} … ${fmt(dataHi, 2)} °C` + (clampLo || clampHi ? " (values outside are clamped)" : "");
  return [lo, hi];
}
function setRange(update) {
  const name = $("#caseSel").value;
  S.proj.view_range = { ...(S.proj.view_range || {}), [name]: { ...rangeOf(name), ...update } };
  changed();
  if (S.view === "3d" && viewers.v3d7?._group) {
    const g = viewers.v3d7._group, h0 = g.userData.head;
    const [l, h] = colourRange(h0.T_min, h0.T_max); g.userData.recolor(l, h, S.tempPalette);
    mainBar3d();
    // the air section follows the board's scale, unless it has its own
    g.children.filter((c) => c.userData.airSlice && !c.userData.own && c.userData.recolor &&
      c.userData.head && c.userData.head.field !== "speed").forEach((c) => {
      c.userData.recolor(l, h);
      const span = $("#airNote .airScale");
      if (span) span.outerHTML = airScaleText(c.userData.head, "T", false, l, h);
    });
    viewers.v3d7.render();
  } else drawMap();
}
// ---- full 3D mesh view settings
function m3State() {
  const show = {};
  $$("#mp3dCtl [data-kind]").forEach((c) => c.dataset.kind.split(",").forEach((k) => (show[k] = c.checked)));
  return { zScale: parseFloat($("#m3Z").value) || 1, explode: parseFloat($("#m3Explode").value) || 0, edges: $("#m3Edges").checked,
    show, clip: $("#m3Ax").value ? { axis: $("#m3Ax").value, t: parseFloat($("#m3Cut").value) } : null };
}
// ---- clean-up dialog
const mb = (n) => (n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : (n / 1e6).toFixed(1) + " MB");
async function openClean() {
  await save();
  const r = await api("disk", undefined, { project: S.path });
  $("#cleanModal").classList.remove("hidden");
  $("#cleanList").innerHTML = r.items.length ? r.items.map((it) =>
    `<label><input type="checkbox" data-id="${esc(it.id)}" ${it.safe ? "checked" : ""}><span>${esc(it.label)}<br><span class="need">needed for: ${esc(it.needed_for)}</span></span><span class="sz">${mb(it.size)}</span></label>`).join("")
    : `<p class="hint">Nothing to clean.</p>`;
  const upd = () => { const sel = r.items.filter((it) => $(`#cleanList input[data-id="${CSS.escape(it.id)}"]`)?.checked); $("#cleanTotal").textContent = `Selected ${mb(sel.reduce((a, it) => a + it.size, 0))} of ${mb(r.total)} in ${r.output}`; };
  $$("#cleanList input").forEach((i) => (i.onchange = upd)); upd();
}
async function doClean(everything) {
  const ids = $$("#cleanList input").filter((i) => i.checked).map((i) => i.dataset.id);
  try {
    const r = await api("clean", { project_path: S.path, ids, everything });
    S.data.mesh = r.mesh; S.res3d = null;
    $("#cleanTotal").textContent = `Freed ${mb(r.freed)}.`;
    showProblems(); if (S.step === 5) loadMeshPreview();
    setTimeout(() => { if (!everything) openClean(); else $("#cleanModal").classList.add("hidden"); }, 600);
    if (S.step === 7) renderStep7();
  } catch (e) { alert(e.message); }
}
// ---- Blender export
async function exportBlender() {
  $("#blendModal").classList.remove("hidden");
  $("#blendInfo").textContent = "Exporting the mesh" + (S.step === 7 ? ` and the temperatures of case '${$("#caseSel").value}'` : "") + "…";
  $("#logB").textContent = "";
  const case_ = S.step === 7 ? $("#caseSel").value : S.proj.case;
  clearTimeout(S.saveTimer);
  try { await api("run", { project: S.proj, project_path: S.path, stage: "blender", case: case_ }); } catch (e) { $("#blendInfo").textContent = e.message; return; }
  S.jobSince = 0;
  if (!S.polling) S.polling = setInterval(pollJob, 700);
}
// ---- the 3D view's vertical colour bar, on the right of the view (it stays
// in the expanded view and in screenshots). A second, narrower one beside it
// for an air section on its own scale. The horizontal legend under the
// viewer stays for the 2D maps and the range controls.
function niceTicks(lo, hi, n = 6) {
  const span = hi - lo;
  if (!(span > 0)) return { ticks: [lo], step: 1 };
  const raw = span / (n - 1), p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p;
  const step = (m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10) * p;
  const ticks = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9 * span; v += step) ticks.push(+v.toPrecision(12));
  return { ticks, step };
}
function colorBar(key, o) {
  const host = $("#v3d7");
  if (!host) return;
  let box = host.querySelector(".v3d-cbars");
  if (!box && !o) return;
  if (!box) { box = document.createElement("div"); box.className = "v3d-cbars"; host.appendChild(box); }
  let el = box.querySelector(`.v3d-cbar[data-k="${key}"]`);
  if (!o) {
    el?.remove();
    const main = box.querySelector('.v3d-cbar[data-k="main"]');
    if (main && main.dataset.title) main.querySelector(".cb-title").textContent = main.dataset.title;
    return;
  }
  if (!el) {
    el = document.createElement("div"); el.className = "v3d-cbar" + (key === "main" ? "" : " sub"); el.dataset.k = key;
    if (key === "main") box.appendChild(el); else box.insertBefore(el, box.firstChild);
  }
  const lo = o.lo, hi = o.hi > o.lo ? o.hi : o.lo + 1e-9, span = hi - lo;
  const { ticks, step } = niceTicks(lo, hi, o.n || 6);
  const dec = Math.max(0, Math.min(3, -Math.floor(Math.log10(step) + 1e-9)));
  const endDec = Math.min(3, dec + 1);              // the exact ends: one more decimal than the ticks
  const top = (v) => (100 * (hi - v) / span).toFixed(2);
  const inner = ticks.filter((v) => (v - lo) / span > 0.07 && (hi - v) / span > 0.07);
  const stops = Array.from({ length: 11 }, (_, i) => `${o.paint(i / 10)} ${i * 10}%`).join(",");
  el.dataset.lo = lo; el.dataset.hi = hi;
  el.innerHTML = `<div class="cb-title">${esc(o.title)}</div>` +
    `<div class="cb-body"><div class="cb-labels">` +
    `<span class="end" style="top:0%">${o.clampHi ? "▲ " : ""}${fmt(hi, endDec)}</span>` +
    inner.map((v) => `<span style="top:${top(v)}%">${fmt(v, dec)}</span>`).join("") +
    `<span class="end" style="top:100%">${o.clampLo ? "▼ " : ""}${fmt(lo, endDec)}</span></div>` +
    `<div class="cb-strip" style="background:linear-gradient(to top, ${stops})">` +
    inner.map((v) => `<i class="cb-tick" style="top:${top(v)}%"></i>`).join("") +
    `<b class="cb-mark hidden"></b></div></div>`;
  el.title = o.tip || "";
  el.dataset.title = o.title;
  // beside an air bar, the main one says what it is
  const main = box.querySelector('.v3d-cbar[data-k="main"] .cb-title'), air = box.querySelector('.v3d-cbar[data-k="air"]');
  if (main) main.textContent = (air ? "board " : "") + main.parentElement.dataset.title;
}
// the pointer at the hovered value (null: hide it)
function colorBarMark(key, v) {
  const box = $("#v3d7")?.querySelector(".v3d-cbars");
  if (!box) return;
  box.querySelectorAll(".cb-mark").forEach((m) => m.classList.add("hidden"));
  const el = v == null || !Number.isFinite(v) ? null : box.querySelector(`.v3d-cbar[data-k="${key}"]`);
  if (!el) return;
  const lo = +el.dataset.lo, hi = +el.dataset.hi, m = el.querySelector(".cb-mark");
  m.style.top = (100 * Math.max(0, Math.min(1, (hi - v) / (hi - lo)))).toFixed(2) + "%";
  m.classList.remove("hidden");
}
// Side bar in the 3D canvas is the Results legend; the bottom legend is for 2D views.
function mainBar3d() {
  const g = viewers.v3d7?._group;
  if (!g || !S.V3) return;
  const h = g.userData.head;
  if (h.field === "h") {
    const vir = (t) => `rgb(${S.V3.viridis(t).map(Math.round).join(",")})`;
    colorBar("main", { lo: 0, hi: h.T_max, paint: vir, title: "h W/m²K", tip: "the heat-transfer coefficient h; grey: no convection" });
  } else {
    const c = S.rangeClamp || {};
    const paint = (t) => `rgb(${S.V3.temperatureColor(t, S.tempPalette).map(Math.round).join(",")})`;
    colorBar("main", { lo: g.userData.lo, hi: g.userData.hi, paint, title: "°C", clampLo: c.lo, clampHi: c.hi,
      tip: c.lo || c.hi ? "manual colour range: ▲ / ▼ the data goes beyond it (clamped)" : "temperature" });
  }
}
async function load3dResult(refit = false) {
  const name = $("#caseSel").value;
  const V = await v3();
  S.V3 = V;
  const field = S.view === "h" ? "h" : "T";
  const stamp = S.result ? S.result.stamp : null;     // results of a re-run under the same case name
  if (!S.res3d || S.res3d.case !== name || S.res3d.path !== S.path || S.res3d.stamp !== stamp || S.res3d.field !== field) {
    $("#r3dNote").textContent = "loading the surface…";
    const r = await fetch("/api/view3d?" + new URLSearchParams({ project: S.path, case: name, field }));
    if (!r.ok) { $("#r3dNote").textContent = (await r.json()).error; return; }
    const keepView = S.res3d && S.res3d.case === name && S.res3d.path === S.path && S.res3d.stamp === stamp;
    S.res3d = { case: name, path: S.path, stamp, field, buffer: await r.arrayBuffer() };
    refit = !keepView;               // T <-> h on the same case: keep the camera
  }
  const g = V.resultsScene(S.res3d.buffer, { zScale: parseFloat($("#r3dZ").value) || 1, palette: S.tempPalette });
  const probeList = window.pointProbesFor3D?.() || [];
  if (probeList.length) {
    g.children[0]?.geometry?.computeBoundingSphere();
    const radius = g.children[0]?.geometry?.boundingSphere?.radius / 180 || 0.5;
    probeList.forEach((probe, i) => {
      const marker = new V.THREE.Mesh(new V.THREE.SphereGeometry(radius, 12, 8),
        new V.THREE.MeshBasicMaterial({ color: Charts.cat(i), depthTest: false }));
      marker.position.set(probe.x - g.userData.cx, probe.z * g.userData.zScale, probe.y - g.userData.cy);
      marker.renderOrder = 20; marker.userData.probeMarker = true; g.add(marker);
    });
  }
  const isH = g.userData.head.field === "h";
  $("#r3dPaletteControl").classList.toggle("hidden", isH);
  if (!isH) { const h0 = g.userData.head; const [l, h] = colourRange(h0.T_min, h0.T_max); g.userData.recolor(l, h, S.tempPalette); }
  const vw = await viewer("v3d7", { opacity: 1, onPointPick: (point) => {
    const group = viewers.v3d7?._group;
    if (!group || !window.placeProbeFrom3D) return;
    window.placeProbeFrom3D(point.x + group.userData.cx, point.z + group.userData.cy,
      point.y / (group.userData.zScale || 1));
  }, onHover: (hit, x, y) => {
    const tip = $("#r3dTip");
    if (!hit) { tip.classList.add("hidden"); colorBarMark("main", null); return; }
    tip.classList.remove("hidden");
    if (hit.object.userData.air) {
      const av = V.hitAirValue(hit);
      tip.textContent = hit.object.userData.field === "speed" ? `air ${fmt(av, 2)} m/s` : `air ${fmt(av, 2)} °C`;
      colorBarMark($("#v3d7 .v3d-cbar[data-k='air']") ? "air" : "main", av);
    } else {
      const v = V.hitTemperature(viewers.v3d7._group, hit), hh = viewers.v3d7._group.userData.head.field === "h";
      const hd = viewers.v3d7._group.userData.head;
      tip.textContent = hh ? (Number.isFinite(v) ? `h ${fmt(v, 1)} W/m²K`
        : (hd.fixed || []).length ? "no h: touches the plate directly (held at its temperature), or no boundary (insulated)"
        : "no convection boundary here") : `${fmt(v, 2)} °C`;
      colorBarMark("main", v);
    }
    tip.style.left = x + 14 + "px"; tip.style.top = y + 14 + "px";
  } });
  vw._group = g;
  vw.show(g, { refit: refit || !vw._shown }); vw._shown = true;
  mainBar3d();
  renderAirCtl(isH);
  const h = g.userData.head;
  $$(".rangectl").forEach((e) => e.classList.toggle("hidden", isH));
  if (isH) {
    const vir = (t) => `rgb(${V.viridis(t).map(Math.round).join(",")})`;
    $("#lgBar").style.background = `linear-gradient(90deg, ${[0, .25, .5, .75, 1].map(vir).join(",")})`;
    $("#lgMin").textContent = "0"; $("#lgMax").textContent = fmt(h.T_max, 1); $("#lgUnit").textContent = "W/m²K";
    const gs = Object.entries(h.groups || {}).sort((a, b) => b[1] - a[1]);
    if (S.result?.airflow?.method === "quick") {
      $("#r3dNote").innerHTML = `Airflow, quick method: each face's h is the flat plate's ${fmt(S.result.airflow.h, 1)} W/m²K blended with its natural convection, (h<sub>N</sub>³ + h<sub>F</sub>³)<sup>⅓</sup>. The airflow simulation would show the wakes · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">quick h against the simulation ›</a>`;
    } else if (h.forced) {
      const fs = Object.entries(h.faces || {}).sort((a, b) => b[1] - a[1]);
      const af_ = S.result?.airflow || {};
      $("#r3dNote").innerHTML = (h.voxel_air
        ? `Airflow on the voxel grid: each cell face's heat into the air cell next to it over its area and its temperature above the inlet air; grey: no air (under the parts, between the parts' cells). `
        : af_.method === "frozen"
        ? `Airflow, saved h: each tile kept the h the airflow simulation '${esc(af_.source_case)}' found (${af_.source_rounds} rounds); shown as its heat into the air over its area and its temperature above the inlet air; grey: no air. `
        : `Airflow: the h each tile got from the airflow (the board ↔ air loop, ${h.rounds} rounds): its heat into the air over its area and its temperature above the inlet air; grey: no air. `) +
        (h.h_max > h.T_max * 1.01 ? `Scale to ${fmt(h.T_max, 0)} (95 % of the surface); the leading edge reaches ${fmt(h.h_max, 0)}. ` : "") +
        `Per face: ${fs.map(([k, v]) => `${esc(k)} ${fmt(v, 1)}`).join(", ")} W/m²K · hover for h · <a href="/decks/airflow-loop.pdf" target="_blank" rel="noopener">how it works ›</a>`;
    } else {
    const ct = Object.entries(h.contact || {}), fx = h.fixed || [];
    const hr = ([lo, hi]) => Math.abs(hi - lo) <= 0.01 * hi ? fmt(hi, 0) : `${fmt(lo, 0)}–${fmt(hi, 0)}`;
    const contactNote = ct.length
      ? `<b>${ct.map(([k]) => esc(k)).join(", ")}</b>: h there (${ct.map(([, r]) => hr(r)).join(", ")} W/m²K) is the contact conductance k/t of the layers between the board and the plate (solder mask, TIM), not convection to air (air: about 5–15 W/m²K still, 20–100 with a fan). ` +
        (fx.length ? `Grey on that side: copper in the mask openings, touching the plate directly and held at its temperature, so it has no h. ` : "")
      : "";
    $("#r3dNote").innerHTML = contactNote + `The heat-transfer coefficient h each surface got${S.result?.boundaries?.some((b) => b.h_mode === "natural") ? " (natural convection: from its own temperature)" : ""}; grey: no convection boundary. ` +
      `Highest: ${gs.slice(0, 3).map(([k, v]) => `${esc(k)} ${fmt(v, 1)}`).join(", ")}; lowest: ${gs.slice(-2).map(([k, v]) => `${esc(k)} ${fmt(v, 1)}`).join(", ")} W/m²K · hover for h · <a href="/decks/natural-convection.pdf" target="_blank" rel="noopener">how h is worked out ›</a>`;
    }
  } else {
    $("#lgUnit").textContent = "°C";
    const paint = (t) => `rgb(${V.temperatureColor(t, S.tempPalette).map(Math.round).join(",")})`;
    $("#lgBar").style.background = `linear-gradient(90deg, ${[0, .14, .29, .43, .57, .71, .86, 1].map(paint).join(",")})`;
    $("#r3dNote").textContent = `${h.triangles.toLocaleString()} surface triangles, ${(S.res3d.buffer.byteLength / 1e6).toFixed(1)} MB · drag to rotate, Ctrl + scroll (or pinch) to zoom, hover for the temperature${h.note ? " · " + h.note : ""}`;
  }
}
async function loadView() {
  const request = ++S.viewRequest;
  const name = $("#caseSel").value;
  if (cuLoadView()) return;             // Current density, Voltage (currents.js)
  const is3d = S.view === "3d" || S.view === "h";
  if (!is3d) $$(".rangectl").forEach((e) => e.classList.toggle("hidden", e.id === "cuRange"));
  $("#mapWrap").classList.toggle("hidden", is3d); $("#r3dWrap").classList.toggle("hidden", !is3d);
  $("#lgLegend").classList.toggle("hidden", is3d);
  $("#r3dCtl").classList.toggle("hidden", !is3d);
  const diff = S.diffMaps && S.view !== "slice" && S.view !== "3d" && S.diffMaps[S.view];
  $("#r3dPaletteControl").classList.toggle("hidden", S.view === "h" || !!diff);
  if (is3d) { $("#sliceCtl").classList.add("hidden"); return load3dResult(); }
  const q = { project: S.path, case: name, kind: S.view };
  if (S.view === "slice") {
    const f = fpByRef($("#sliceSrc").value);
    if (!f) return;
    const [, , cx, cy] = boxDims(f.box);
    const off = parseFloat($("#sliceOffset").value) || 0;
    q.kind = "slice"; q.axis = S.sliceAx;
    q.pos = (S.sliceAx === "x" ? cy : cx) + off;
  }
  $("#sliceCtl").classList.toggle("hidden", S.view !== "slice");
  $("#sliceZScaleCtl").classList.toggle("hidden", S.view !== "slice");
  let data;
  try { data = await api("view", undefined, q); } catch (e) { if (request === S.viewRequest) alert(e.message); return; }
  if (request !== S.viewRequest || S.view === "3d" || S.view === "h") return;
  S.viewData = data;
  // The result panel may just have become visible. Wait until the browser has
  // applied its new dimensions before sizing and painting the canvas.
  requestAnimationFrame(() => { if (request === S.viewRequest) drawMap(); });
}

function cmap(t) { return `rgb(${S.V3.temperatureColor(t, S.tempPalette).map(Math.round).join(",")})`; }
function drawMap() {
  if (cuView()) return cuDrawMap();
  // Analysis > Compare cases: the difference map replaces the temperatures (top / bottom)
  const diff = S.diffMaps && S.view !== "slice" && S.view !== "3d" ? S.diffMaps[S.view] : null;
  const v = diff || S.viewData; if (!v) return;
  if ((S.view === "slice") !== !!v.polys) return;      // the view was switched and its data is still on the way
  const cv = $("#map"), wrap = cv.parentElement;
  const dpr = window.devicePixelRatio || 1;
  cv.width = wrap.clientWidth * dpr; cv.height = wrap.clientHeight * dpr;
  const ctx = cv.getContext("2d");
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, cv.width, cv.height);
  // value range: from the data shown
  const T = v.T.flat ? v.T.flat() : v.T;
  let lo = Infinity, hi = -Infinity;
  for (const t of T) { if (t === null) continue; if (t < lo) lo = t; if (t > hi) hi = t; }
  // Empty slices have no samples; use the finite case limits in their legend.
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) {
    lo = Number.isFinite(+v.T_min) ? +v.T_min : 0;
    hi = Number.isFinite(+v.T_max) ? +v.T_max : lo + 1;
  }
  if (hi - lo < 1e-9) hi = lo + 1e-9;
  let cmapUsed = cmap;
  if (diff) {                    // diverging, centred on 0
    const m = Math.max(Math.abs(lo), Math.abs(hi), 1e-6);
    lo = -m; hi = m;
    cmapUsed = (t) => Charts.div(2 * t - 1);
    $("#lgMin").textContent = fmt(lo, 2); $("#lgMax").textContent = "+" + fmt(hi, 2);
  } else [lo, hi] = colourRange(lo, hi);
  $("#lgUnit").textContent = diff ? `K (${AN.compare.other} − ${AN.compare.case})` : "°C";
  $("#lgBar").style.background = `linear-gradient(90deg, ${[0, .14, .29, .43, .57, .71, .86, 1].map(cmapUsed).join(",")})`;
  if (S.view === "slice" && !v.polys.length) {
    S.mapXf = null;
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--muted");
    ctx.font = `${0.95 * remPx() * dpr}px system-ui`;
    ctx.textAlign = "center";
    ctx.fillText("No solved material intersects this plane", cv.width / 2, cv.height / 2);
    ctx.textAlign = "start";
    return;
  }
  // geometry bounds
  let xs = [], ys = [];
  let polys;
  let zs = 1;
  if (S.view === "slice") {
    let zmin = Infinity, zmax = -Infinity, hmin = Infinity, hmax = -Infinity;
    for (const p of v.polys) for (let i = 0; i < p.length; i += 2) { hmin = Math.min(hmin, p[i]); hmax = Math.max(hmax, p[i]); zmin = Math.min(zmin, p[i + 1]); zmax = Math.max(zmax, p[i + 1]); }
    const zIn = parseFloat($("#zScale").value);
    zs = zIn > 0 ? zIn : Math.max(1, ((hmax - hmin) * 0.3) / Math.max(zmax - zmin, 1e-6));
    polys = v.polys.map((p, k) => ({ pts: p.map((c, i) => (i % 2 ? -c * zs : c)), T: v.T[k] }));
    xs = [hmin, hmax]; ys = [-zmax * zs, -zmin * zs];
  } else {
    const b = S.data.board.bbox; xs = [b[0], b[2]]; ys = [b[1], b[3]];
    polys = [];
    for (let i = 0, j = 0; i < v.xy.length; i += 6, j += 3) polys.push({ pts: v.xy.slice(i, i + 6), T: v.T.slice(j, j + 3) });
  }
  const pad = 20 * dpr;
  const sx = (cv.width - 2 * pad) / (xs[1] - xs[0] || 1), sy = (cv.height - 2 * pad) / (ys[1] - ys[0] || 1);
  const s = Math.min(sx, sy);
  const ox = pad + (cv.width - 2 * pad - (xs[1] - xs[0]) * s) / 2 - xs[0] * s;
  const oy = pad + (cv.height - 2 * pad - (ys[1] - ys[0]) * s) / 2 - ys[0] * s;
  S.mapXf = { s, ox, oy, dpr, zs, polys, lo, hi, diff: !!diff };
  for (const p of polys) {
    let tm = 0, nt = 0; for (const t of p.T) if (t !== null) { tm += t; nt++; }
    if (!nt) continue;
    tm /= nt;
    ctx.fillStyle = cmapUsed((tm - lo) / (hi - lo));
    ctx.strokeStyle = ctx.fillStyle;
    ctx.lineWidth = 0.6;
    ctx.beginPath();
    for (let i = 0; i < p.pts.length; i += 2) { const X = ox + p.pts[i] * s, Y = oy + p.pts[i + 1] * s; i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); }
    ctx.closePath(); ctx.fill(); ctx.stroke();
  }
  if (S.view !== "slice") {
    const side = S.view;
    ctx.lineWidth = 1 * dpr; ctx.strokeStyle = "rgba(255,255,255,.55)";
    for (const f of S.data.board.footprints.filter((f) => f.side === side && f.ref)) {
      const q = partBox(f);
      ctx.beginPath(); for (let i = 0; i < 8; i += 2) { const X = ox + q[i] * s, Y = oy + q[i + 1] * s; i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); } ctx.closePath(); ctx.stroke();
    }
    ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--edge");
    for (const l of S.data.board.outline) { ctx.beginPath(); for (let i = 0; i < l.length; i += 2) { const X = ox + l[i] * s, Y = oy + l[i + 1] * s; i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); } ctx.closePath(); ctx.stroke(); }
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--muted");
    ctx.font = `${0.8 * remPx() * dpr}px system-ui`; ctx.fillText(side === "top" ? "seen from above" : "bottom faces, drawn in board (top-view) coordinates", pad, cv.height - 6 * dpr);
  } else {
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--muted");
    ctx.font = `${0.8 * remPx() * dpr}px system-ui`;
    ctx.fillText(`section ${S.sliceAx === "x" ? "along x at y" : "along y at x"} = ${fmt(v.pos, 2)} mm · vertical scale ×${fmt(zs, 1)}`,
      pad, cv.height - 6 * dpr);
  }
  if (typeof anaOverlay === "function") anaOverlay(ctx, S.mapXf);
}
function mapHover(ev) {
  if (cuView()) return cuHover(ev);
  const X = S.mapXf; if (!X) return;
  const r = $("#map").getBoundingClientRect();
  const px = ((ev.clientX - r.left) * X.dpr - X.ox) / X.s, py = ((ev.clientY - r.top) * X.dpr - X.oy) / X.s;
  let found = null;
  for (let k = X.polys.length - 1; k >= 0 && !found; k--) {
    const p = X.polys[k];
    for (let j = 2; j + 3 < p.pts.length; j += 2) {        // fan triangulation
      const ax = p.pts[0], ay = p.pts[1], bx = p.pts[j], by = p.pts[j + 1], cx = p.pts[j + 2], cy = p.pts[j + 3];
      const d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy); if (Math.abs(d) < 1e-15) continue;
      const l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d, l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d, l3 = 1 - l1 - l2;
      if (l1 >= -1e-6 && l2 >= -1e-6 && l3 >= -1e-6) { found = { T: l1 * p.T[0] + l2 * p.T[j / 2] + l3 * p.T[j / 2 + 1] }; break; }
    }
  }
  const tip = $("#mapTip");
  if (!found) { tip.classList.add("hidden"); return; }
  tip.classList.remove("hidden");
  const pos = S.view === "slice" ? `h ${fmt(px, 2)} mm, z ${fmt(-py / X.zs, 3)} mm` : `x ${fmt(px, 2)}, y ${fmt(py, 2)} mm`;
  tip.textContent = X.diff ? `${found.T >= 0 ? "+" : ""}${fmt(found.T, 2)} K difference · ${pos}` : `${fmt(found.T, 2)} °C · ${pos}`;
  tip.style.left = ev.clientX - r.left + 12 + "px"; tip.style.top = ev.clientY - r.top + 12 + "px";
}

// ------------------------------------------------------------------ 3D views
let V3 = null;
async function v3() { if (!V3) V3 = await import("./view3d.js"); return V3; }
const viewers = {};
async function viewer(id, opts) {
  const V = await v3();
  if (!viewers[id] || viewers[id]._board !== S.data.board.path) {
    viewers[id]?.dispose();
    viewers[id] = V.createViewer($("#" + id), opts);
    viewers[id]._board = S.data.board.path;
  }
  return viewers[id];
}
function rotL(x, y, deg) { const a = (deg * Math.PI) / 180, c = Math.cos(a), s_ = Math.sin(a); return [x * c + y * s_, -x * s_ + y * c]; }
function sourceMap(V) {
  const m = new Map();
  for (const s of S.proj.sources) {
    const f = fpByRef(s.ref);
    if (!f) continue;
    const b = s.body, pts = [];
    for (const [lx, ly] of [[b.cx - b.w / 2, b.cy - b.h / 2], [b.cx + b.w / 2, b.cy - b.h / 2], [b.cx + b.w / 2, b.cy + b.h / 2], [b.cx - b.w / 2, b.cy + b.h / 2]]) {
      const [rx, ry] = rotL(lx, ly, f.angle); pts.push(f.x + rx, f.y + ry);
    }
    const preset = s.preset in V.TYPE_COLORS ? s.preset : "custom";
    const short = { bare_die: "die", smd_package: "SMD", exposed_pad: "exposed pad", resistor: "resistor", custom: "custom" }[preset];
    const bm = s.body_model && s.body_model.enabled !== false && (s.body_model.solids || []).length;
    m.set(s.ref, { ...s, outline: pts, color: V.TYPE_COLORS[preset], label: `${bm ? "3D model" : short} · ${+(+s.power).toFixed(4)} W` });
  }
  return m;
}
async function draw3d1(refit = false) {
  const V = await v3();
  const vw = await viewer("v3d1");
  const g = V.boardScene(withBodies(S.data.board), { netKeep: netKeep(),
    zScale: parseFloat($("#v1zs").value) || 1, explode: parseFloat($("#v1explode").value) || 0,
    showParts: $("#v1parts").checked, layers: S.layer1 === "all" ? null : new Set([S.layer1]), layerColors: true,
    sources: sourceMap(V), dimOthers: false, stepParts: pmBoardParts(),
  });
  const filt = $("#v1filter");
  if (S.layer1 && S.layer1 !== "all") {
    filt.innerHTML = `Copper shown: <b>${esc(S.layer1)}</b> only (the layer buttons above the 2D view filter the 3D copper too). <button id="v1all">Show all layers</button>`;
    filt.classList.remove("hidden");
    $("#v1all").onclick = () => { S.layer1 = "all"; renderStep1(); draw3d1(); };
  } else filt.classList.add("hidden");
  vw.show(g, { refit: refit || !vw._shown }); vw._shown = true;
  pmEnsureBoardParts(() => draw3d1());
}
let t3d2 = null;
function draw3d2Soon() { clearTimeout(t3d2); t3d2 = setTimeout(draw3d2, 250); }
async function draw3d2(refit = false) {
  if (S.step !== 2 || S.view2 !== "3d") return;
  const V = await v3();
  const vw = await viewer("v3d2", { onPick: (ref) => { const f = fpByRef(ref); if (f) toggleSource(ref); } });
  const g = V.boardScene(withBodies(S.data.board), { netKeep: netKeep(), zScale: 1, explode: 0, showParts: $("#v2others").checked, sources: sourceMap(V), dimOthers: true,
    sourceLabels: true, stepParts: pmBoardParts() });
  pmEnsureBoardParts(() => draw3d2());
  vw.show(g, { refit: refit || !vw._shown, view: new (await import("./vendor/three.module.min.js")).Vector3(0.35, 1.5, 1.0) }); vw._shown = true;
  const used = new Set(S.proj.sources.map((s) => s.preset in V.TYPE_COLORS ? s.preset : "custom"));
  $("#typeLegend").innerHTML = Object.entries(V.TYPE_COLORS).map(([k, c]) =>
    `<span class="${used.has(k) ? "" : "dim"}"><span class="sw" style="background:${c}"></span>${esc(S.data.presets[k]?.label || k)}</span>`).join("") +
    `<span><span class="sw" style="background:#a3a3a3"></span>attach layer</span><span><span class="sw" style="background:#9aa3b2;opacity:.5"></span>other parts (approx. boxes)</span>`;
}
let t3d3 = null;
function draw3d3Soon() { clearTimeout(t3d3); t3d3 = setTimeout(draw3d3, 200); }
async function draw3d3() {
  if (S.step !== 3 || (S.view3 || "stack") !== "stack") return;
  const V = await v3();
  const vw = await viewer("v3d3");
  const m = S.proj.materials;
  const layers = S.data.board.stackup.map((l) => ({ ...l, k: l.type === "copper" ? m.copper_k : (m.dielectric_k[l.name] ?? 0.3) }));
  const s = S.proj.sources[0];
  let extra = null;
  if (s) { const preset = s.preset in V.TYPE_COLORS ? s.preset : "custom"; extra = { ref: s.ref, body: s.body, attach: s.attach, power: s.power, color: V.TYPE_COLORS[preset] }; }
  const vi = viaInfo();
  vw.show(V.stackScene(layers, extra, { toScale: $("#v3scale").checked, vias: viaSizes().slice(0, 4) }), { refit: true, view: new (await import("./vendor/three.module.min.js")).Vector3(-0.3, 0.22, 1) });
}

// ------------------------------------------------------------------ wiring
function wire() {
  $$("#steps button").forEach((b) => b.addEventListener("click", () => setStep(+b.dataset.step)));
  $$("[data-go]").forEach((b) => b.addEventListener("click", () => setStep(+b.dataset.go)));
  $("#browseBtn").onclick = () => browse($("#pathInput").value.trim() || null);
  $("#fbShort").onclick = (e) => { const b = e.target.closest("button[data-p]"); if (b) browse(b.dataset.p); };
  $("#fbUp").onclick = () => browse($("#fbUp").dataset.p);
  $("#fbGo").onclick = () => browse($("#fbPath").value.trim() || null);
  $("#fbPath").onkeydown = (e) => { if (e.key === "Enter") browse($("#fbPath").value.trim() || null); };
  $("#fbClose").onclick = closeBrowse;
  $("#fbCancel").onclick = closeBrowse;
  $("#browseModal").onclick = (e) => { if (e.target.id === "browseModal") closeBrowse(); };   // a click outside the box
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#browseModal").classList.contains("hidden")) closeBrowse(); });
  $("#openBtn").onclick = () => $("#pathInput").value.trim() && openPath($("#pathInput").value.trim());
  $("#pathInput").addEventListener("keydown", (e) => e.key === "Enter" && $("#openBtn").click());
  $$("#sideSeg button").forEach((b) => (b.onclick = () => { S.side = b.dataset.side; renderStep2(); }));
  $("#addMatching").onclick = addMatching;
  $("#mpVias").onchange = loadMeshPreview;
  $$(".cleanBtn").forEach((b) => (b.onclick = openClean));
  $("#cleanCancel").onclick = () => $("#cleanModal").classList.add("hidden");
  $("#cleanGo").onclick = () => doClean(false);
  $("#cleanAll").onclick = () => { if (confirm("Delete the whole thermal_sim folder of this project (mesh, all cases and results)?")) doClean(true); };
  $$(".blendBtn").forEach((b) => (b.onclick = exportBlender));
  $("#blendClose").onclick = () => $("#blendModal").classList.add("hidden");
  $("#rgAuto").onchange = (e) => {
    const [dl, dh] = S.dataRange || [0, 1];
    setRange(e.target.checked ? { auto: true } : { auto: false, lo: parseFloat($("#rgMin").value) || dl, hi: parseFloat($("#rgMax").value) || dh });
  };
  ["#rgMin", "#rgMax"].forEach((id) => $(id).addEventListener("change", () => {
    const lo = parseFloat($("#rgMin").value), hi = parseFloat($("#rgMax").value);
    if (hi > lo) setRange({ auto: false, lo, hi });
  }));
  const m3Update = () => {
    const vw = viewers.v3d5;
    if (vw?.content?.userData.set) { vw.content.userData.set(m3State()); vw.refresh(); }
    clearTimeout(S.airCutTimer); S.airCutTimer = setTimeout(loadAirMesh, 250);
  };
  ["#m3Z", "#m3Explode", "#m3Edges", "#m3Ax", "#m3Cut"].forEach((id) => $(id).addEventListener("input", m3Update));
  $$("#mp3dCtl [data-kind]").forEach((c) => c.addEventListener("change", m3Update));
  $$("#mpAx button").forEach((b) => (b.onclick = () => { S.mpAx = b.dataset.ax; $$("#mpAx button").forEach((x) => x.classList.toggle("on", x === b)); loadMeshPreview(); }));
  $("#mpSrc").onchange = loadMeshPreview;
  $("#r3dZ").addEventListener("change", () => load3dResult());
  try {
    const savedPalette = localStorage.getItem("kt_results_temp_palette");
    if (["inferno", "viridis", "plasma", "turbo", "blue-white-red"].includes(savedPalette)) S.tempPalette = savedPalette;
  } catch (e) { /* storage blocked */ }
  $("#r3dPalette").value = S.tempPalette;
  $("#r3dPalette").addEventListener("change", (e) => {
    S.tempPalette = e.target.value;
    try { localStorage.setItem("kt_results_temp_palette", S.tempPalette); } catch (err) { /* storage blocked */ }
    if (!["3d", "h"].includes(S.view)) { drawMap(); return; }
    const g = viewers.v3d7?._group;
    if (g && g.userData.head.field !== "h") {
      g.userData.recolor(g.userData.lo, g.userData.hi, S.tempPalette);
      g.children.filter((c) => c.userData.airSlice).forEach((c) => c.userData.recolor(g.userData.lo, g.userData.hi, S.tempPalette));
      const airBar = document.querySelector('.v3d-cbar[data-k="air"]');
      if (airBar && airBar.dataset.title === "air °C") {
        const lo = +airBar.dataset.lo, hi = +airBar.dataset.hi;
        colorBar("air", { lo, hi, n: 5, paint: (t) => `rgb(${S.V3.temperatureColor(t, S.tempPalette).map(Math.round).join(",")})`, title: "air °C", tip: "air temperature, its own scale" });
      }
      mainBar3d();
      $("#lgBar").style.background = `linear-gradient(90deg, ${[0, .14, .29, .43, .57, .71, .86, 1].map((t) => `rgb(${S.V3.temperatureColor(t, S.tempPalette).map(Math.round).join(",")})`).join(",")})`;
      viewers.v3d7.render();
    }
  });
  $("#r3dTop").onclick = () => viewers.v3d7?.top();
  $("#r3dBottom").onclick = () => viewers.v3d7?.bottom();
  $("#r3dIso").onclick = () => load3dResult(true);
  $("#readModels").onclick = () => startJob("parts");
  $("#collapseAll").onclick = () => {
    const all = S.proj.sources.map((s) => s.ref);
    const allCollapsed = all.length && all.every((r) => (S.collapsed || new Set()).has(r));
    S.collapsed = allCollapsed ? new Set() : new Set(all);
    renderStep2();
  };
  $("#partFilter").addEventListener("input", renderParts);
  $("#bodyOutline").onchange = (e) => {
    // heat sources still at the previous outline's size (not typed in, not from a 3D model):
    // offer to resize them too
    const same = (s, b) => ["w", "h", "cx", "cy"].every((k) => Math.abs((+s.body[k] || 0) - b[k]) < 1e-3);
    const before = S.proj.sources.filter((s) => { const f = fpByRef(s.ref); const b = f && bodyOf(f); return b && b.kind === "estimate" && same(s, b); });
    S.proj.body_outline = e.target.value;
    const est = before;
    if (est.length && confirm(`Resize the ${est.length} heat source(s) already added to the ${e.target.value === "fab" ? "package outline (fab)" : "courtyard"}?\n\nOK: resize them. Cancel: only new heat sources use it.`)) {
      for (const s of est) {
        const b = bodyOf(fpByRef(s.ref));
        Object.assign(s.body, { w: +b.w.toFixed(4), h: +b.h.toFixed(4), cx: +b.cx.toFixed(4), cy: +b.cy.toFixed(4) });
      }
    }
    changed(); renderStep2();
  };
  $("#useModelSizes").onclick = () => {
    let n = 0;
    for (const s of S.proj.sources) {
      const f = fpByRef(s.ref); if (!f) continue;
      const b = bodyOf(f); if (b.kind === "estimate") continue;
      Object.assign(s.body, { w: +b.w.toFixed(4), h: +b.h.toFixed(4), cx: +b.cx.toFixed(4), cy: +b.cy.toFixed(4), t: +b.t.toFixed(4) }); n++;
    }
    alert(n ? `Updated ${n} heat source(s) from 3D-model or edited sizes.` : "No heat source has a 3D-model or edited size yet. Use Step 1 › Components › Read sizes from 3D models.");
    changed(); renderStep2();
  };
  $$("#v1Seg button").forEach((bt) => (bt.onclick = () => {
    S.view1 = bt.dataset.v; $$("#v1Seg button").forEach((x) => x.classList.toggle("on", x === bt));
    $("#v1_2d").classList.toggle("hidden", S.view1 !== "2d"); $("#v1_3d").classList.toggle("hidden", S.view1 !== "3d");
    if (S.view1 === "3d") draw3d1(true);
  }));
  ["#v1parts", "#v1explode", "#v1zs"].forEach((id) => $(id).addEventListener("input", () => draw3d1()));
  $("#v1top").onclick = () => viewers.v3d1?.top();
  $("#v1bottom").onclick = () => viewers.v3d1?.bottom();
  $("#v1iso").onclick = () => draw3d1(true);
  $("#v2others").onchange = () => draw3d2();
  $$("#v2Seg button").forEach((bt) => (bt.onclick = () => {
    S.view2 = bt.dataset.v; $$("#v2Seg button").forEach((x) => x.classList.toggle("on", x === bt));
    $("#v2_2d").classList.toggle("hidden", S.view2 === "3d"); $("#v2_3d").classList.toggle("hidden", S.view2 !== "3d");
    if (S.view2 === "3d") draw3d2(true);
  }));
  $$("#vVSeg button").forEach((bt) => (bt.onclick = () => { S.viewV = bt.dataset.v; applyViewV(); refreshVias(); }));
  $("#vVscale").onchange = () => drawV();
  $$("#v3Seg button").forEach((bt) => (bt.onclick = () => {
    S.view3 = bt.dataset.v; applyView3();
    if (S.view3 === "stack") draw3d3(); else boardView($("#bv3"), { mode: "preview", nets: true });
  }));
  $("#v3scale").onchange = () => draw3d3();
  $("#refFilter").addEventListener("keydown", (e) => e.key === "Enter" && addMatching());
  $("#fitBtn").onclick = () => { const el = $("#bv2"); el._vb = el._home.slice(); renderStep2(); };
  $("#regAll").onchange = () => { S.proj.geometry.region = null; changed(); renderStep3(); };
  $("#regCrop").onchange = () => { S.view3 = "board"; S.proj.geometry.region = S.data.board.bbox.map((v) => +v.toFixed(3)); changed(); renderStep3(); };
  ["rx0", "ry0", "rx1", "ry1"].forEach((id, i) => ($("#" + id).onchange = (e) => { S.proj.geometry.region[i] = parseFloat(e.target.value); changed(); regionNote(S.proj.geometry.region); S.view3 = "board"; applyView3(); boardView($("#bv3"), { mode: "preview", nets: true }); }));
  $("#regFit").onclick = fitRegion;
  $$("[data-preset]").forEach((b) => (b.onclick = () => bcPreset(b.dataset.preset)));
  $("#ambient").onchange = (e) => { S.proj.ambient_C = parseFloat(e.target.value); changed(); renderStep4(); };
  $$("#v4Seg button").forEach((bt) => (bt.onclick = () => { S.view4 = bt.dataset.v; applyView4(); }));
  $("#addBc").onclick = () => { S.proj.boundaries.push({ name: `Boundary ${S.proj.boundaries.length + 1}`, type: "convection", h: 10, emissivity: 0, surfaces: [] }); S.activeBc = S.proj.boundaries.length - 1; changed(); renderStep4(); };
  $("#meshBtn").onclick = () => startJob("mesh");
  $("#solveBtn").onclick = () => startJob("all");      // mesh only if out of date, then what to run
  const stopJob = async (b) => { b.disabled = true; b.textContent = "Stopping…"; try { await api("stop", {}); } catch (e) { alert(e.message); }
    setTimeout(() => (b.textContent = b.id === "stopMeshBtn" ? "Stop meshing" : "Stop"), 1500); };
  $("#stopBtn").onclick = (e) => stopJob(e.currentTarget);
  $("#stopMeshBtn").onclick = (e) => stopJob(e.currentTarget);
  $("#caseName").onchange = (e) => { S.proj.case = e.target.value.trim().replace(/[^A-Za-z0-9_]/g, "_") || "baseline"; e.target.value = S.proj.case; changed(); };
  $("#spartaFetch").onclick = async () => {
    const b = $("#spartaFetch"), m = $("#spartaFetchMsg");
    b.disabled = true; m.textContent = "Fetching SPARTA from PyPI…";
    try {
      const r = await api("fetch", { kind: "sparta" });
      if (r.error) { m.textContent = r.error; m.style.color = "var(--err)"; }
      else { S.env = r; loadEnv(); }
    } finally { b.disabled = false; }
  };
  // the memory and meshing choices save as soon as they change (no Save button):
  // the memory guard reads them every second, a mesh or solve from its start
  for (const [id, key] of [["#memLimit", "memory_limit_pct"], ["#memAction", "memory_guard_action"],
                           ["#solverMemory", "solver_memory"], ["#algo3d", "mesh_algo3d"], ["#gmshThreads", "gmsh_threads"]]) {
    const el = $(id);
    if (!el) continue;
    el.onchange = async () => {
      try {
        S.env = await api("settings", { [key]: key === "gmsh_threads" ? (el.value || 0) : el.value });
        const s = $("#memSaved");
        if (s) { s.textContent = "saved"; clearTimeout(s._t); s._t = setTimeout(() => (s.textContent = ""), 2500); }
      } catch (e) { alert("Saving the setting failed: " + e.message); }
    };
  }
  $("#updNow").onclick = () => checkUpdate(true);
  $("#updCheck").onchange = async (e) => { S.env = await api("settings", { update_check: e.target.checked }); checkUpdate(e.target.checked); };
  $("#elmerSave").onclick = async () => { S.env = await api("settings", { python: $("#pyPath").value, elmer_bin: $("#elmerBin").value, elmer_cmd: $("#elmerCmd").value, gmsh_python: $("#gmshPy").value, kicad_cli: $("#kicadCli").value, sparta_path: $("#spartaPath").value, model_dirs: $("#modelDirs").value }); loadEnv(); };
  $("#caseSel").onchange = (e) => loadResult(e.target.value);
  $("#refreshCases").onclick = renderStep7;
  $$("#viewSeg button").forEach((b) => (b.onclick = () => { S.view = b.dataset.view; S.viewUser = true; $$("#viewSeg button").forEach((x) => x.classList.toggle("on", x === b)); loadView(); }));
  $$("#sliceAx button").forEach((b) => (b.onclick = () => { S.sliceAx = b.dataset.ax; $$("#sliceAx button").forEach((x) => x.classList.toggle("on", x === b)); loadView(); }));
  $("#sliceSrc").onchange = loadView;
  $("#sliceOffset").onchange = loadView;
  $("#zScale").onchange = (e) => {
    const n = parseFloat(e.target.value);
    if (e.target.value.trim() && (!Number.isFinite(n) || n <= 0)) e.target.value = "";
    drawMap();
  };
  $("#map").addEventListener("mousemove", mapHover);
  $("#map").addEventListener("mouseleave", () => $("#mapTip").classList.add("hidden"));
  window.addEventListener("resize", () => { if (S.step === 7) drawMap(); });
  let mapSize = "";
  new ResizeObserver(() => {
    const wrap = $("#mapWrap"), size = `${wrap.clientWidth}x${wrap.clientHeight}`;
    if (S.step === 7 && wrap.clientWidth && wrap.clientHeight && size !== mapSize) {
      mapSize = size;
      requestAnimationFrame(drawMap);
    }
  }).observe($("#mapWrap"));
}

wire();
loadEnv().then(() => checkUpdate(false));
// a job may already be running (page reloaded): show it and allow stopping it
api("job", undefined, { since: 0 }).then((r) => { if (r.running) { setRunning(true); S.jobSince = 0; if (!S.polling) S.polling = setInterval(pollJob, 700); } }).catch(() => {});
setStep(1);
updateNav();
renderDeckGroups();
const openParam = new URLSearchParams(location.search).get("open");
if (openParam) openPath(openParam);
