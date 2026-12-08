// Heat sources, the die and 3D part models: the take for the second video, with a visible cursor.
// The same recorder as record_quickstart.js (its helpers are copied here): Chrome's screencast frames, and every
// move, click and keystroke logged with its target's box for make_quickstart.py's zooms and captions.
//
//   node docs/videos/tools/record_heatsources.js <server url> <out dir> [--until N] [--theme dark] [--dry]
//
// Q2's model is KiCad's library TDSON-8-1: start the app with KICAD10_3DMODEL_DIR set if KiCad isn't installed there.
// Serve the app from a copy of KiTherm whose examples/buck_dcdc has the quick start's finished setup as
// buck_dcdc.thermal.json (the 4 sources, Q2 at 2 W, the cold plate) and no thermal_sim/: the board opens with it.
// --until N stops after a section (1 board, 2 card, 3 Q2 and its die, 4 L4, 5 mesh, 6 solve, 7 results).
// --dry saves a screenshot at each view instead of the screencast frames (to check the path, using little disk).
// Writes out/frames/*.jpg, out/frames.json ([t, file]) and out/events.json.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [url, out] = process.argv.slice(2);
const opt = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const UNTIL = +opt("--until", "99"), THEME = opt("--theme", "dark"), DRY = process.argv.includes("--dry");
const W = 1920, H = 1080;
if (!url || !out) { console.error("usage: record_heatsources.js <url> <out dir>"); process.exit(2); }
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
  const card = (r) => `#srcList .src:has(.hd b:text-is("${r}"))`;
  const pmLoaded = (ms = 180e3) => page.waitForFunction(() => {
    const t = document.querySelector("#pmTable"); const busy = document.querySelector("#pmNote .spin");
    return t && t.querySelectorAll("tr").length > 1 && !busy; }, null, { timeout: ms, polling: 500 });

  // ---- 1 Board, with the quick start's setup
  beat("board");
  await click("#browseBtn", "Browse…");
  await pause(900);
  await click('#fbShort button:has-text("KiTherm examples")', "KiTherm examples"); await pause(1200);
  await click('#fbList a[data-d$="buck_dcdc"]', "buck_dcdc", { dx: 0.2 }); await pause(1200);
  await click('#fbList a.f[data-f$="buck_dcdc.kicad_pcb"]', "buck_dcdc.kicad_pcb", { dx: 0.25 });
  await page.waitForSelector("#boardInfo:not(.hidden)", { timeout: 60e3 }); await pause(1500);
  await idle(10 * 60e3); await pause(1000);
  await view(2500, "board_info");
  if (UNTIL <= 1) return finish();

  // ---- 2 The heat source card, on Q2
  beat("card"); await step(2, "Heat sources");
  await view(2000, "sources");
  await point(`${card("Q2")} .hd b`, "Q2", { hold: 900 });
  const bodySel = `${card("Q2")} p.hint select`;
  await smoothTo(bodySel); await click(bodySel, "Body", { zoom: false });
  await showList(bodySel, 2600, "body options");
  const typeSel = `${card("Q2")} select[data-k="preset"]`;
  await smoothTo(typeSel); await click(typeSel, "Type", { zoom: false });
  await showList(typeSel, 4200, "type options");
  console.log("Q2 type:", await page.inputValue(typeSel));
  await point(`${card("Q2")} select[data-k="contact"]`, "Contact", { hold: 1400 });
  await point(`${card("Q2")} input[data-k="body.w"]`, "Body size", { hold: 1400 });
  await point(`${card("Q2")} input[data-k="body.k"]`, "Body k", { hold: 1400 });
  await point(`${card("Q2")} select[data-mat="attach.k"]`, "Solder", { hold: 1400 });
  if (UNTIL <= 2) return finish();

  // ---- 3 Q2, the MOSFET, from its STEP model, with a die inside
  beat("q2");
  const use = `${card("Q2")} button[data-pmon]`;
  await smoothTo(use); await click(use, "Use the 3D model…");
  await pause(1500); await pmLoaded(); await pause(2500);
  await view(2500, "q2_model");
  console.log("Q2 solids:", (await page.evaluate(() => document.querySelector("#pmTable").innerText)).replace(/\s+/g, " ").slice(0, 300));
  // holds sized to the spoken lines (a line needs about 1.25x its length of recording)
  // where the model came from, then the split by colour (one fused solid: the silver leads and pad cut out)
  await point("#pmNote", "STEP file", { dx: 0.3, hold: 5500 });
  await point("#pmSplit", "Split by colour", { dx: 0.3, hold: 12000 });
  // the roles come suggested (from the solid names, colours, sizes and contacts); a row's reason on a click
  await point("#pmTable tr:nth-child(2) select", "Role: Q2 body", { hold: 4500 });
  await point("#pmTable tr:nth-child(3) select", "Role: Q2 lead frame", { hold: 4500 });
  await smoothTo("#pmTable tr:nth-child(3) td.nm"); await click("#pmTable tr:nth-child(3) td.nm", "lead frame row");
  await pause(800);
  await point("#pmWhy", "why", { dx: -0.03, dy: 0.2, hold: 3500 });
  await smoothTo("#pmDieOn"); await click("#pmDieOn", "add a die inside the package");
  await pause(1500); await pmLoaded(); await page.waitForSelector('#pmDie [data-die="host"]', { timeout: 120e3 }); await pause(2000);
  await view(2500, "die_on");
  await point('#pmDie [data-die="host"]', "Inside", { hold: 1300 });
  await point('#pmDie [data-die="w"]', "Die size", { hold: 1300 });
  await point('#pmDie [data-die="on"]', "Sits on", { hold: 1300 });
  await point("#pmDieAttMat", "Die attach", { hold: 1300 });
  // open the part up: explode it, see through the moulding, then a slow turn
  await slide("#pmExplode", 0, 0.45, "explode");
  await slide("#v3dPart .v3d-opacity input", 0.78, 0.15, "opacity");
  await turn("#v3dPart", -160, 40, 3500); await view(2500, "die_exploded");
  await point("#pmTable", "die rows", { dx: 0.5, dy: 0.5, hold: 2000 });
  console.log("Q2 with die:", (await page.evaluate(() => document.querySelector("#pmTable").innerText)).replace(/\s+/g, " ").slice(0, 400));
  if (UNTIL <= 3) return finish();

  // ---- 4 L4, the inductor, from its STEP model (the moulding back to its usual opacity first)
  await page.locator("#v3dPart .v3d-opacity input").evaluate((e) => { e.value = 0.8; e.dispatchEvent(new Event("input", { bubbles: true })); });
  beat("l4");
  await click('#pmList .pmitem[data-ref="L4"]', "L4"); await pause(2000);
  await click('#pmMode button[data-m="step"]', "3D model"); await pause(1500); await pmLoaded(); await pause(2500);
  await view(2500, "l4_model");
  await point("#pmNote", "L4 STEP file", { dx: 0.3, hold: 5800 });
  // the body makes the heat, the terminals carry it
  await point("#pmTable tr:nth-child(2) select", "Role: makes heat", { hold: 2000 });
  await point("#pmTable tr:nth-child(3) select", "Role: carries heat", { hold: 1800 });
  await point("#pmPads", "Pads", { dx: 0.3, hold: 1800 });
  await click('#pmView button[data-v="board"]', "On the board"); await pause(3500);
  await turn("#v3dPart", -200, 30, 3500); await view(1500, "l4_board");
  if (UNTIL <= 4) return finish();

  // ---- back on the cards: Q2 and L4 are now 3D models
  await step(2, "Heat sources"); await pause(1500);
  await point(`${card("Q2")} .hd b`, "Q2", { hold: 1300 });
  await point(`${card("L4")} .hd b`, "L4", { hold: 1300 });

  // ---- 5 Mesh
  beat("mesh"); await step(5, "Mesh");
  await smoothTo("#mAutoAll"); await click("#mAutoAll", "Auto all sizes"); await pause(2000);
  await view(1200, "auto_sizes");
  await smoothTo("#meshBtn"); await click("#meshBtn", "Build mesh");
  ev("wait", { name: "mesh" }); const m0 = now();
  await pause(2000); await idle(90 * 60e3); ev("waited", { name: "mesh", s: now() - m0 });
  await pause(1500); await view(2000, "meshed");
  if (UNTIL <= 5) return finish();

  // ---- 6 Solve
  beat("solve"); await step(6, "Solve");
  await click("#solveBtn", "Run");
  ev("wait", { name: "solve" }); const s0 = now();
  await pause(2000); await idle(60 * 60e3); ev("waited", { name: "solve", s: now() - s0 });
  await pause(1500); await view(1500, "solved");
  if (UNTIL <= 6) return finish();

  // ---- 7 Results: the per-solid rows, then a section through Q2
  beat("results"); await step(7, "Results");
  await page.waitForSelector("#resBody:not(.hidden)", { timeout: 120e3 }); await pause(20000);
  await view(2500, "results_top");
  await point('#srcTable tr:has-text("die (added)")', "die row", { dx: 0.3, hold: 3500 });
  await point('#srcTable tr:has(td:text-is("L4"))', "L4 rows", { dx: 0.3, hold: 3500 });
  await click('#viewSeg button[data-view="slice"]', "Cross-section");
  await page.waitForSelector("#sliceCtl:not(.hidden)", { timeout: 120e3 }); await pause(20000);   // through the hottest part: Q2
  console.log("slice through:", await page.inputValue("#sliceSrc"));
  await view(3500, "results_slice_q2");
  await click('#viewSeg button[data-view="3d"]', "3D"); await pause(40000);
  await turn("#v3d7", -300, 30, 6000); await view(2000, "results_3d");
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
