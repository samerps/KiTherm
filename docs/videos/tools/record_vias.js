// Vias and thermal vias: the take for the third video, with a visible cursor.
// The same recorder as record_quickstart.js (its helpers are copied here): Chrome's screencast frames, and every
// move, click and keystroke logged with its target's box for make_quickstart.py's zooms and captions.
//
//   node docs/videos/tools/record_vias.js <server url> <out dir> [--until N] [--theme dark] [--dry] [--range lo,hi | auto]
//
// Serve the app from a copy of KiTherm whose examples/buck_dcdc has docs/videos/vias/start.thermal.json (the quick
// start's finished setup: the 4 sources as boxes, Q2 at 2 W, the cold plate) copied in as buck_dcdc.thermal.json,
// and no thermal_sim/.
// Three cases: plated (the vias as on the board: 25 µm plating, an empty hole), no_vias (vias turned off) and filled (filled solid with copper, 398 W/mK).
// --until N stops after a section (1 board, 2 vias step, 3 plated, 4 no_vias, 5 filled, 6 results).
// --dry saves a screenshot at each view instead of the screencast frames (to check the path, using little disk).
// Writes out/frames/*.jpg, out/frames.json ([t, file]) and out/events.json.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [url, out] = process.argv.slice(2);
const opt = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const UNTIL = +opt("--until", "99"), THEME = opt("--theme", "dark"), DRY = process.argv.includes("--dry");
const W = 1920, H = 1080;
if (!url || !out) { console.error("usage: record_vias.js <url> <out dir>"); process.exit(2); }
fs.mkdirSync(path.join(out, "frames"), { recursive: true });

// the cursor: a large white arrow with a dark outline and an orange halo; a ripple on each click
const CURSOR = () => {
  addEventListener("DOMContentLoaded", () => {
    const st = document.createElement("style");
    st.textContent = `
      #qsCur{position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none;transition:transform .08s}
      #qsCur .halo{position:absolute;left:-33px;top:-33px;width:66px;height:66px;border-radius:50%;
        background:radial-gradient(circle,rgba(249,115,22,.55) 0,rgba(249,115,22,.30) 50%,rgba(249,115,22,0) 72%)}
      #qsCur svg{position:absolute;left:-4px;top:-4px;width:48px;height:57px;filter:drop-shadow(0 3px 5px rgba(0,0,0,.7))}
      #qsCur.down svg{transform:scale(.86);transform-origin:4px 3px}
      .qsRip{position:fixed;z-index:2147483646;pointer-events:none;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;
        border:5px solid #f97316;animation:qsRip .6s ease-out forwards}
      @keyframes qsRip{from{transform:scale(.4);opacity:1}to{transform:scale(5);opacity:0}}`;
    document.head.appendChild(st);
    const c = document.createElement("div"); c.id = "qsCur";
    c.innerHTML = `<div class="halo"></div><svg viewBox="0 0 22 26"><path d="M2 1.5 L2 21 L7.2 16.3 L10.6 24 L14.2 22.4 L10.9 14.9 L18 14.6 Z"
      fill="#fff" stroke="#0b1020" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
    document.body.appendChild(c);
    const at = (e) => { c.style.transform = `translate(${e.clientX}px,${e.clientY}px)`; };
    addEventListener("mousemove", at, true);
    addEventListener("mousedown", (e) => { c.classList.add("down");
      const r = document.createElement("div"); r.className = "qsRip"; r.style.left = e.clientX + "px"; r.style.top = e.clientY + "px";
      document.body.appendChild(r); setTimeout(() => r.remove(), 700); }, true);
    addEventListener("mouseup", () => c.classList.remove("down"), true);
  });
};

(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, colorScheme: THEME });
  await ctx.addInitScript((t) => { try { localStorage.setItem("kt_theme", t); } catch (e) {} }, THEME);
  await ctx.addInitScript(CURSOR);
  await ctx.route("**/view3d.js", async (route) => {
    const r = await route.fetch(); let js = await r.text();
    js = js.replace("const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 5000);",
      "const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 5000); el.__qs = { camera, THREE, scene: () => content };");
    await route.fulfill({ response: r, body: js, headers: { ...r.headers(), "content-type": "text/javascript" } });
  });
  const page = await ctx.newPage();
  page.on("dialog", (d) => d.accept());               // the boundary preset asks to replace the defaults
  const errs = []; page.on("pageerror", (e) => errs.push(e.message));
  const now = () => Date.now() / 1000;
  const events = [];
  const ev = (type, extra = {}) => { events.push({ t: now(), type, ...extra }); };
  const pause = (ms) => page.waitForTimeout(ms);

  // frames
  const frames = []; let fi = 0;
  const cdp = await ctx.newCDPSession(page);
  cdp.on("Page.screencastFrame", async (f) => {
    const name = `f_${String(fi++).padStart(6, "0")}.jpg`;
    fs.writeFileSync(path.join(out, "frames", name), Buffer.from(f.data, "base64"));
    frames.push([f.metadata.timestamp, name]);
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });

  // the cursor's own position, so moves glide from where it is
  let cx = W * 0.55, cy = H * 0.55;
  const ease = (u) => (u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2);
  async function glide(x, y, ms = 650) {
    const n = Math.max(12, Math.round(ms / 16)), x0 = cx, y0 = cy;
    for (let i = 1; i <= n; i++) { const u = ease(i / n); await page.mouse.move(x0 + (x - x0) * u, y0 + (y - y0) * u); await pause(ms / n); }
    cx = x; cy = y;
  }
  async function box(sel) { const l = page.locator(sel).first(); await l.scrollIntoViewIfNeeded(); await pause(250); return l.boundingBox(); }
  // move to an element and click it; logs the click with the element's box (for the zoom)
  async function click(sel, label, { dx = 0.5, dy = 0.5, hold = 350, zoom = true } = {}) {
    const b = await box(sel);
    const x = b.x + b.width * dx, y = b.y + b.height * dy;
    ev("move", { x, y, label }); await glide(x, y);
    await pause(hold);
    ev("click", { x, y, box: [b.x, b.y, b.width, b.height], label, zoom });
    await page.mouse.down(); await pause(90); await page.mouse.up();
  }
  async function type(sel, text, label, { cps = 9 } = {}) {
    await click(sel, label);
    await page.keyboard.press("Control+A");
    const b = await box(sel);
    ev("type", { text, box: [b.x, b.y, b.width, b.height], label, start: now() });
    for (const ch of text) { await page.keyboard.type(ch); await pause(1000 / cps + Math.random() * 40); }
    ev("typed", { label });
  }
  const beat = (name) => { ev("beat", { name }); console.log(`${(now() - T0).toFixed(1)}s  beat ${name}`); };
  let shotN = 0;
  const shot = async (name) => { if (DRY) await page.screenshot({ path: path.join(out, `s${String(shotN++).padStart(2, "0")}_${name.replace(/[^\w-]+/g, "_")}.png`) }); };
  const view = async (ms, name) => { ev("view", { name, ms }); await shot(name); await pause(ms); };
  // drag a range slider's thumb from fraction a to fraction b of its width
  async function slide(sel, a, b, label) {
    const r = await box(sel), y = r.y + r.height / 2, x0 = r.x + 6 + (r.width - 12) * a, x1 = r.x + 6 + (r.width - 12) * b;
    ev("move", { x: x0, y, label }); await glide(x0, y);
    ev("drag", { box: [r.x, r.y, r.width, r.height], ms: 1800 });
    await page.mouse.down(); for (let i = 1; i <= 40; i++) { await page.mouse.move(x0 + (x1 - x0) * i / 40, y); await pause(45); }
    await page.mouse.up(); cx = x1; cy = y; await pause(1500);
  }
  // a native drop-down doesn't reach the screencast: show its options as an in-page list for a while, then put it back
  async function showList(sel, ms, name) {
    const l = page.locator(sel).first();
    await l.evaluate((e) => { e.size = e.options.length; e.style.position = "relative"; e.style.zIndex = 5; });
    await view(ms, name);
    await page.keyboard.press("Escape");
    await l.evaluate((e) => { e.size = 0; e.style.position = ""; e.style.zIndex = ""; });
    await pause(500);
  }
  const step = async (n, label) => { await click(`#steps button[data-step="${n}"]`, label, { zoom: false }); await pause(1500); };
  const idle = (ms) => page.waitForFunction(() => { const b = document.querySelector("#meshBtn"); return b && !b.disabled; }, null, { timeout: ms, polling: 1000 });
  // where a part sits on screen in a 3D viewer: its body's box centre, projected
  async function partAt(viewerSel, ref) {
    return page.evaluate(([sel, ref]) => {
      const el = document.querySelector(sel), k = el && el.__qs; if (!k || !k.scene()) return null;
      let hit = null; k.scene().traverse((o) => { if (!hit && o.isMesh && o.userData.ref === ref) hit = o; });
      if (!hit) return null;
      const bb = new k.THREE.Box3().setFromObject(hit), cv = el.querySelector("canvas").getBoundingClientRect();
      const pr = (x, y, z) => { const v = new k.THREE.Vector3(x, y, z).project(k.camera); return [cv.left + (v.x + 1) / 2 * cv.width, cv.top + (1 - v.y) / 2 * cv.height]; };
      const c = pr((bb.min.x + bb.max.x) / 2, (bb.min.y + bb.max.y) / 2, (bb.min.z + bb.max.z) / 2);
      const pts = []; for (const x of [bb.min.x, bb.max.x]) for (const y of [bb.min.y, bb.max.y]) for (const z of [bb.min.z, bb.max.z]) pts.push(pr(x, y, z));
      const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
      return { x: c[0], y: c[1], box: [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)] };
    }, [viewerSel, ref]);
  }
  async function clickPart(viewerSel, ref) {
    const p = await partAt(viewerSel, ref);
    if (!p) throw new Error(`part ${ref} not found in ${viewerSel}`);
    ev("move", { x: p.x, y: p.y, label: ref }); await glide(p.x, p.y, 750);
    await pause(450);
    ev("click", { x: p.x, y: p.y, box: p.box, label: ref, zoom: true, z: 1.8 });
    await page.mouse.down(); await pause(90); await page.mouse.up();
    await pause(1300);
  }
  // scroll with the mouse wheel, in small steps, until sel's centre sits in the middle band of the screen
  async function smoothTo(sel, { band = [0.3, 0.7], step = 60 } = {}) {
    const l = page.locator(sel).first(); const t = now(); let n = 0;
    const b0 = await l.boundingBox();
    if (b0 && (b0.y + b0.height / 2 < H * band[0] || b0.y + b0.height / 2 > H * band[1]) && Math.abs(cx - (b0.x + b0.width / 2)) > 300) {
      const x = b0.x + Math.min(b0.width / 2, 200); ev("move", { x, y: H * 0.5, label: "scroll" }); await glide(x, H * 0.5, 600);   // over the pane that scrolls
    }
    for (; n < 80; n++) {
      const b = await l.boundingBox(); if (!b) break;
      const yc = b.y + b.height / 2;
      if (yc > H * band[0] && yc < H * band[1]) break;
      await page.mouse.wheel(0, yc > H * band[1] ? step : -step); await pause(45);
    }
    if (n) { await pause(300); events.push({ t, type: "view", name: "scroll", ms: (now() - t) * 1000 }); }
  }
  // point at a control without clicking it
  async function point(sel, label, { dx = 0.5, dy = 0.5, hold = 900 } = {}) {
    await smoothTo(sel);
    const b = await page.locator(sel).first().boundingBox();
    const x = b.x + b.width * dx, y = b.y + b.height * dy;
    ev("move", { x, y, label }); await glide(x, y, 700);
    ev("view", { name: "point " + label, ms: hold }); await pause(hold); await shot("point " + label);
  }
  // turn a 3D viewer slowly by dragging (the viewers rotate with left-drag)
  async function turn(sel, dx, dy, ms) {
    const b = await box(sel); const x = b.x + b.width / 2, y = b.y + b.height / 2;
    ev("move", { x, y, label: "viewer" }); await glide(x, y, 500);
    ev("drag", { box: [b.x, b.y, b.width, b.height], ms });
    await page.mouse.down();
    const n = Math.round(ms / 33);
    for (let i = 1; i <= n; i++) { await page.mouse.move(x + (dx * i) / n, y + (dy * i) / n); await pause(ms / n); }
    await page.mouse.up(); cx = x + dx; cy = y + dy;
  }

  await page.goto(url);
  await page.waitForSelector("#browseBtn"); await pause(1500);
  await page.mouse.move(cx, cy);
  if (!DRY) await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: W, maxHeight: H, everyNthFrame: 1 });
  const T0 = now(); ev("start");
  await pause(1500);

  const rate = async (n) => { if (DRY) return; await cdp.send("Page.stopScreencast").catch(() => {});
    await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: W, maxHeight: H, everyNthFrame: n }); };
  const holesText = () => page.evaluate(() => document.querySelector("#viaHoles")?.innerText.replace(/\s+/g, " ") || "");
  const tables = {};
  // mesh, then solve under a case name (the mesh is rebuilt for each case: the vias are part of the geometry)
  async function meshSolve(caseName, { auto = false } = {}) {
    beat("mesh_" + caseName); await step(5, "Mesh");
    if (auto) { await smoothTo("#mAutoAll"); await click("#mAutoAll", "Auto all sizes"); await pause(2000); await view(1200, "auto_sizes"); }
    await smoothTo("#meshBtn"); await click("#meshBtn", "Build mesh");
    ev("wait", { name: "mesh" }); const m0 = now();
    // fewer frames while it meshes (sped up in the cut anyway): three meshes would otherwise fill the disk
    await pause(2000); await rate(5); await idle(90 * 60e3); await rate(1); ev("waited", { name: "mesh", s: now() - m0 });
    await pause(1500); await view(1500, "meshed_" + caseName);
    beat("solve_" + caseName); await step(6, "Solve");
    await type("#caseName", caseName, "Case name"); await page.keyboard.press("Tab"); await pause(600);
    await click("#solveBtn", "Run");
    ev("wait", { name: "solve" }); const s0 = now();
    await pause(2000); await idle(60 * 60e3); ev("waited", { name: "solve", s: now() - s0 });
    await pause(1500); await view(1500, "solved_" + caseName);
    tables[caseName] = (await page.evaluate(() => document.querySelector("#log6")?.innerText || "")).split("\n").slice(-40).join("\n");
  }

  // ---- 1 Board, with the quick start's setup
  beat("board");
  await click("#browseBtn", "Browse…");
  await pause(900);
  await click('#fbShort button:has-text("KiTherm examples")', "KiTherm examples"); await pause(1200);
  await click('#fbList a[data-d$="buck_dcdc"]', "buck_dcdc", { dx: 0.2 }); await pause(1200);
  await click('#fbList a.f[data-f$="buck_dcdc.kicad_pcb"]', "buck_dcdc.kicad_pcb", { dx: 0.25 });
  await page.waitForSelector("#boardInfo:not(.hidden)", { timeout: 60e3 }); await pause(1500);
  await idle(10 * 60e3); await pause(1000);
  await view(8000, "board_info");
  if (UNTIL <= 1) return finish();

  // ---- 2 The Vias step: what is modelled, how it looks, the three via models, plating and fill
  beat("vias"); await step(10, "Vias");
  await pause(2500); await view(2500, "vias_step");
  console.log("holes:", await holesText());
  await point("#viaHoles table", "Holes modelled", { dx: 0.5, dy: 0.5, hold: 3000 });
  await point("#viaHoles tbody tr:nth-child(1) td:nth-child(2)", "Board vias", { dx: 0.3, hold: 4800 });
  await point('#viaHoles tbody tr:has-text("vias in")', "Vias in U1", { dx: 0.3, hold: 3000 });
  await point('#viaHoles tbody tr:has-text("plated pins")', "Pins", { dx: 0.3, hold: 4200 });
  // the cross-section of each via type, then the vias on the board
  beat("via_views");
  await turn("#v3dV", -70, 15, 3000); await view(2500, "via_section");
  await click('#vVSeg button[data-v="board"]', "On the board"); await pause(2500);
  await view(3500, "via_board");
  await click('#vVSeg button[data-v="section"]', "Cross-section"); await pause(1500);
  // the three via models
  beat("models");
  await point('#viaModelBox .vmcard:has(input[value="area"])', "Area formula card", { dx: 0.3, hold: 2500 });
  await point("#viaArea .viaeq", "k_eff", { dx: 0.5, dy: 0.85, hold: 4500 });
  // the 2D cell: choose it, see the r–z cell, compute the cells, then k_cal next to the area formula's k
  await smoothTo('#viaModelBox .vmcard:has(input[value="2d"])');
  await click('#viaModelBox .vmcard:has(input[value="2d"])', "2D cell", { dx: 0.3 }); await pause(2500);
  await point("#viaCell .cellsketch", "r-z cell", { dx: 0.5, hold: 4000 });
  await smoothTo("#viaCompute"); await click("#viaCompute", "Compute 2D cells");
  await page.waitForFunction(() => { const t = document.querySelector("#viaHoles")?.innerText || ""; return t && !/at solve/.test(t); }, null, { timeout: 300e3, polling: 1000 });
  await pause(1500);
  tables.holes_2d = await holesText(); console.log("holes with 2D:", tables.holes_2d);
  await point("#viaCell .viaeq", "k_cal", { dx: 0.5, dy: 0.9, hold: 4000 });
  await point("#viaHoles tbody tr:nth-child(1) td:nth-child(5)", "k: 2D vs area", { dx: 0.5, hold: 3000 });
  // Auto, the recommended one: back to the area formula for these through vias (the 2D values stay alongside)
  await smoothTo('#viaModelBox .vmcard:has(input[value="auto"])');
  await click('#viaModelBox .vmcard:has(input[value="auto"])', "Auto", { dx: 0.3 }); await pause(2500);
  await point('#viaModelBox .vmcard:has(input[value="auto"])', "Auto card", { dx: 0.3, hold: 4000 });
  await point("#viaHoles tbody tr:nth-child(1) td:nth-child(5)", "k: area, 2D alongside", { dx: 0.5, hold: 2500 });
  // plating and fill
  await point('#viaSet input[data-m="via_plating"]', "Plating", { hold: 2500 });
  await point('#viaSet input[data-m="via_fill_k"]', "Fill", { hold: 2500 });
  if (UNTIL <= 2) return finish();

  // ---- 3 Case 1: plated vias, empty, as on the board
  await meshSolve("plated", { auto: true });
  if (UNTIL <= 3) return finish();

  // ---- 4 Case 2: no vias
  beat("no_vias"); await step(10, "Vias"); await pause(1500);
  await smoothTo("#incVias"); await click("#incVias", "Model vias"); await pause(1500);
  console.log("holes off:", await holesText());
  await point("#viaHoles", "none modelled", { dx: 0.3, hold: 2500 });
  await meshSolve("no_vias");
  if (UNTIL <= 4) return finish();

  // ---- 5 Case 3: vias filled solid with copper, 398 W/mK
  beat("filled"); await step(10, "Vias"); await pause(1500);
  await smoothTo("#incVias"); await click("#incVias", "Model vias"); await pause(1500);
  await type('#viaSet input[data-m="via_fill_k"]', "398", "Fill copper 398 W/mK"); await page.keyboard.press("Tab"); await pause(1500);
  tables.holes_filled = await holesText(); console.log("holes filled:", tables.holes_filled);
  await point("#viaArea .viaeq", "k_eff filled", { dx: 0.5, dy: 0.85, hold: 6500 });
  await meshSolve("filled");
  if (UNTIL <= 5) return finish();

  // ---- 6 Results: plated against no_vias, then against filled
  beat("results"); await step(7, "Results");
  await page.waitForSelector("#resBody:not(.hidden)", { timeout: 120e3 }); await pause(3000);
  await page.selectOption("#caseSel", "plated"); await page.waitForSelector("#resBody:not(.hidden)", { timeout: 120e3 }); await pause(15000);
  await view(2500, "results_plated");
  tables.plated_src = await page.evaluate(() => document.querySelector("#srcTable")?.innerText || "");
  await smoothTo('#anaBtns button[data-k="compare"]'); await click('#anaBtns button[data-k="compare"]', "Compare cases"); await pause(1500);
  for (const other of ["no_vias", "filled"]) {
    beat("compare_" + other);
    await page.selectOption("#coOther", other); await pause(500);
    await click(".anaRun", "Compare");
    await page.waitForFunction((o) => (document.querySelector("#coTable tr")?.innerText || "").includes(o), other, { timeout: 300e3, polling: 500 });
    await pause(2500);
    tables["compare_" + other] = await page.evaluate(() => document.querySelector("#coTable")?.innerText || "");
    console.log("compare", other, tables["compare_" + other].replace(/\s+/g, " "));
    await point("#coTable", "compare " + other, { hold: 4000 });
    await point("#coChart", "chart " + other, { hold: 3000 });
    await smoothTo("#res7view, #bv7, #viewSeg"); await view(4000, "diffmap_" + other);
  }
  // one colour scale for both sections (the range is kept per case, so set it for each); --range lo,hi
  const RANGE = opt("--range", "25,61").split(",");
  if (RANGE[0] !== "auto") tables.range = RANGE.map(Number);
  async function sharedRange(label) {
    if (RANGE[0] === "auto") return;
    await smoothTo("#rgAuto");
    if (await page.isChecked("#rgAuto")) { await click("#rgAuto", label || "colour range"); await pause(600); }
    await type("#rgMin", RANGE[0], "min " + RANGE[0]); await page.keyboard.press("Tab"); await pause(400);
    await type("#rgMax", RANGE[1], "max " + RANGE[1]); await page.keyboard.press("Tab"); await pause(1500);
  }
  // a cross-section through the hottest part (Q2), plated; then the same section with no vias
  const hot = async () => page.evaluate(() => { const r = [...document.querySelectorAll("#srcTable tr")].find((x) => x.cells[0]?.innerText.trim() === "Q2"); return r ? +r.cells[2].innerText : null; });
  tables.hot = { plated: await hot() };
  await smoothTo("#coMap"); await click("#coMap", "temperature again"); await pause(1500);
  await smoothTo("#viewSeg"); await click('#viewSeg button[data-view="slice"]', "Cross-section");
  await page.waitForSelector("#sliceCtl:not(.hidden)", { timeout: 120e3 }); await pause(20000);
  console.log("slice through:", await page.inputValue("#sliceSrc"));
  // the board drawn 6x thicker, so the vias under Q2 show; the map up the screen, clear of the captions
  await type("#zScale", "6", "z x 6"); await page.keyboard.press("Tab"); await pause(2500);
  await sharedRange("one colour scale");
  await smoothTo("#mapWrap", { band: [0.36, 0.5] });
  await view(9000, "slice_plated");
  beat("slice_no_vias");
  await page.selectOption("#caseSel", "no_vias"); await pause(3000);
  await page.waitForSelector("#resBody:not(.hidden)", { timeout: 120e3 });
  if (await page.locator("#sliceCtl.hidden").count()) await click('#viewSeg button[data-view="slice"]', "Cross-section no vias");
  await pause(20000);
  if ((await page.inputValue("#zScale")) !== "6") { await type("#zScale", "6", "z x 6"); await page.keyboard.press("Tab"); await pause(2500); }
  await sharedRange("same scale");
  await smoothTo("#mapWrap", { band: [0.36, 0.5] });
  tables.hot.no_vias = await hot();
  console.log("hot:", JSON.stringify(tables.hot));
  await view(8000, "slice_no_vias");
  return finish();

  async function finish() {
    ev("end"); await pause(500);
    await cdp.send("Page.stopScreencast").catch(() => {});
    await pause(500);
    const table = await page.evaluate(() => document.querySelector("#srcTable")?.innerText || "");
    fs.writeFileSync(path.join(out, "frames.json"), JSON.stringify(frames));
    fs.writeFileSync(path.join(out, "events.json"), JSON.stringify({ t0: T0, size: [W, H], events, table, tables, errors: errs }, null, 1));
    console.log("frames:", frames.length, "errors:", JSON.stringify(errs));
    await browser.close();
    process.exit(0);
  }
})().catch((e) => { console.error(e); process.exit(1); });
