// Quick start take: the minimum click path on a fresh copy of a board, with a visible cursor.
// Frames come from Chrome's screencast (sharp JPEGs, timestamped), not the WebM recorder, so small UI text
// stays readable; every move, click and keystroke is logged with its target's box, so the compositor
// (make_quickstart.py) can zoom in on what is being clicked.
//
//   node docs/videos/tools/record_quickstart.js <server url> <out dir> [--until N] [--theme dark]
//
// The board is opened through Browse… › "KiTherm examples" › buck_dcdc. Serve the app from a copy of KiTherm
// whose examples/buck_dcdc has no buck_dcdc.thermal.json (and no thermal_sim/), so it starts a new project.
// --until N stops after step N (1 board, 2 sources, 4 boundary, 5 mesh, 6 solve, 7 results) for a test take.
// Writes out/frames/*.jpg, out/frames.json ([t, file]) and out/events.json.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [url, out] = process.argv.slice(2);
const opt = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const UNTIL = +opt("--until", "99"), THEME = opt("--theme", "dark");
const W = 1920, H = 1080;
if (!url || !out) { console.error("usage: record_quickstart.js <url> <out dir>"); process.exit(2); }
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
  const view = async (ms, name) => { ev("view", { name, ms }); await pause(ms); };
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
    ev("view", { name: "point " + label, ms: hold }); await pause(hold);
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
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: W, maxHeight: H, everyNthFrame: 1 });
  const T0 = now(); ev("start");
  await pause(1500);

  // ---- 1 Board
  beat("board");
  await click("#browseBtn", "Browse…");
  await pause(900);
  await click('#fbShort button:has-text("KiTherm examples")', "KiTherm examples"); await pause(1200);
  await click('#fbList a[data-d$="buck_dcdc"]', "buck_dcdc", { dx: 0.2 }); await pause(1200);
  await click('#fbList a.f[data-f$="buck_dcdc.kicad_pcb"]', "buck_dcdc.kicad_pcb", { dx: 0.25 });
  await page.waitForSelector("#boardInfo:not(.hidden)", { timeout: 60e3 }); await pause(1500);
  await view(2500, "board_info");
  await click("#readModels", "Read sizes from 3D models");
  await pause(1500); await idle(10 * 60e3); await pause(1500);
  await view(2000, "models_read");
  await click('#v1Seg button[data-v="3d"]', "3D"); await pause(5000);
  await turn("#v3d1", -260, 40, 4000); await view(1500, "board_3d");
  if (UNTIL <= 1) return finish();

  // ---- 2 Heat sources
  beat("sources"); await step(2, "Heat sources");
  await type("#refFilter", "Q1,U1", "references", { cps: 6 });
  await pause(400); ev("key", { key: "Enter" }); await page.keyboard.press("Enter"); await pause(2500);
  await view(1500, "typed_added");
  await click('#v2Seg button[data-v="3d"]', "3D"); await pause(6000);
  await view(1200, "parts_3d");
  await clickPart("#v3d2", "Q2");
  await clickPart("#v3d2", "L4");
  await view(1500, "sources_added");
  const refs = await page.evaluate(() => [...document.querySelectorAll("#srcList .hd b")].map((b) => b.textContent));
  console.log("sources:", refs.join(","));
  // look over the cards, changing nothing: the first card's options, then a slow scroll through the rest
  const card = (r) => `#srcList .src:has(.hd b:text-is("${r}"))`;
  await point(`${card(refs[0])} select[data-k="preset"]`, "Type");
  await point(`${card(refs[0])} input[data-k="body.w"]`, "Body size");
  await point(`${card(refs[0])} select[data-mat="attach.k"]`, "Solder");
  for (const r of refs.slice(1)) await point(`${card(r)} .hd b`, r, { hold: 700 });
  const pw = '#srcList .hd:has(b:text-is("Q2")) input[data-k="power"]';
  await smoothTo(pw);
  await type(pw, "2", "Q2 power", { cps: 4 });
  await page.keyboard.press("Tab"); await pause(1500);
  await view(1500, "total_power");
  await turn("#v3d2", -240, 30, 4000); await view(1500, "sources_3d");
  if (UNTIL <= 2) return finish();

  // ---- 3–5 defaults: a look at each viewer
  beat("defaults");
  await step(9, "Part models");
  await click('#pmList .pmitem[data-ref="Q2"]', "Q2 model"); await pause(3500); await view(2500, "part_model");
  await step(3, "Materials & geometry"); await pause(2000);
  await smoothTo("#thkReset"); await click("#thkReset", "All as in the board file"); await pause(2000);
  await turn("#v3d3", -160, 20, 3000); await view(1000, "stack");
  // the rest of the page, all left as they are
  await point("#matTable", "Board materials", { dx: 0.3, hold: 1400 });
  await point("#incZones", "Copper features", { hold: 900 });
  await point("#cuSource", "Copper from KiCad", { hold: 900 });
  await smoothTo("#netMode"); await click("#netMode", "Model: all nets", { zoom: false });
  // the native drop-down doesn't reach the screencast: show the same options as an in-page list, then put it back
  await page.evaluate(() => { const s = document.querySelector("#netMode"); s.size = s.options.length; s.style.position = "relative"; s.style.zIndex = 5; });
  ev("view", { name: "net options", ms: 2800 }); await pause(2800);
  await page.keyboard.press("Escape");
  await page.evaluate(() => { const s = document.querySelector("#netMode"); s.size = 0; s.style.position = ""; s.style.zIndex = ""; });
  console.log("net mode:", await page.inputValue("#netMode"));
  await pause(600);
  await point("#netTable", "nets", { dx: 0.3, hold: 900 });
  await point('label:has(#regAll)', "Whole board", { dx: 0.15, hold: 1400 });
  await step(10, "Vias"); await pause(3000);
  await point("#viaModelBox", "Via model: auto", { dx: 0.3, hold: 1500 });
  await point("#viaSet", "Plating and fill", { dx: 0.3, hold: 1300 });
  await point("#viaHoles", "Holes modelled", { dx: 0.3, hold: 1300 });
  await smoothTo("#viaModelBox"); await view(1500, "vias");
  if (UNTIL <= 3) return finish();

  // ---- 6 Boundary conditions
  beat("boundary"); await step(4, "Boundary conditions");
  // a fixed temperature under the whole board (cold plate / heatsink): the usual first simulation
  await view(1500, "boundary_default");
  await click('button[data-preset="coldplate"]', "Cold plate under the board"); await pause(2500);
  await view(2500, "cold_plate");
  await point('#maskBox label:has(input[value="board"])', "Read the solder mask from the board", { dx: 0.2, hold: 2500 });
  if (UNTIL <= 4) return finish();

  // ---- 7 Mesh
  beat("mesh"); await step(5, "Mesh");
  await smoothTo("#mAutoAll"); await click("#mAutoAll", "Auto all sizes"); await pause(2000);
  await view(1200, "auto_sizes");
  await smoothTo("#meshBtn"); await click("#meshBtn", "Build mesh");
  ev("wait", { name: "mesh" }); const m0 = now();
  await pause(2000); await idle(60 * 60e3); ev("waited", { name: "mesh", s: now() - m0 });
  await pause(1500);
  await click('#mpSeg button[data-k="3d"]', "3D (painted)"); await pause(45000);   // the first 3D mesh takes a while
  await turn("#v3d5", -240, 30, 5000); await view(1500, "mesh_3d");
  if (UNTIL <= 5) return finish();

  // ---- 8 Solve
  beat("solve"); await step(6, "Solve");
  await click("#solveBtn", "Run");
  ev("wait", { name: "solve" }); const s0 = now();
  await pause(2000); await idle(60 * 60e3); ev("waited", { name: "solve", s: now() - s0 });
  await pause(1500); await view(1500, "solved");
  if (UNTIL <= 6) return finish();

  // ---- 9 Results
  beat("results"); await step(7, "Results");
  await page.waitForSelector("#resBody:not(.hidden)", { timeout: 120e3 }); await pause(20000);
  await view(3000, "results_top");
  await click('#viewSeg button[data-view="bottom"]', "Bottom"); await pause(15000); await view(3000, "results_bottom");
  await click('#viewSeg button[data-view="slice"]', "Cross-section"); await pause(20000); await view(2500, "results_slice");
  await click('#viewSeg button[data-view="3d"]', "3D"); await pause(40000);
  await turn("#v3d7", -300, 30, 6000); await view(2000, "results_3d");
  if (await page.locator("#viewH:not(.hidden)").count()) {
    await click("#viewH", "h map"); await pause(15000);
    await click("#r3dBottom", "Bottom view"); await pause(8000); await view(1500, "h_bottom");
    await turn("#v3d7", -200, -40, 5000); await view(2000, "h_map");
  } else console.log("no h map for this case");
  return finish();

  async function finish() {
    ev("end"); await pause(500);
    await cdp.send("Page.stopScreencast").catch(() => {});
    await pause(500);
    const table = await page.evaluate(() => document.querySelector("#srcTable")?.innerText || "");
    fs.writeFileSync(path.join(out, "frames.json"), JSON.stringify(frames));
    fs.writeFileSync(path.join(out, "events.json"), JSON.stringify({ t0: T0, size: [W, H], events, table, errors: errs }, null, 1));
    console.log("frames:", frames.length, "errors:", JSON.stringify(errs));
    await browser.close();
    process.exit(0);
  }
})().catch((e) => { console.error(e); process.exit(1); });
