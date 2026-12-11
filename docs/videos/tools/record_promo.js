// Clean full-screen 3D shots for the promo trailer (make_promo.py): no cursor, no
// panels, just the app's 3D viewers filling a square window while they turn.
// Writes the video (WebM) and marks.json into OUT.
//
//   node docs/videos/tools/record_promo.js <server url> <project.thermal.json> <out dir>
//        [--case still_air] [--part L4] [--size 1080] [--scenes stack,part,results]
//        [--air-case air_1] [--theme light|dark] [--tilt 0] [--spin -40] [--air-through L4] [--air-own]
//
// Shots: "stack" (the stack-up thickened and exploded), "part" (a part's 3D model
// alone, exploded), "onboard" (the parts on the board), "results" (the solved
// case in 3D), and for airflow projects "mesh_air" (the board's mesh with the
// air's), "wake_T" and "wake_speed" (a section along the flow of --air-case,
// coloured by air temperature or speed). The project is only read; nothing is saved.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [url, project, out] = process.argv.slice(2);
const opt = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const CASE = opt("--case", "still_air"), PART = opt("--part", "L4"), N = +opt("--size", "1080");
const SCENES = opt("--scenes", "stack,part,results").split(","), AIRCASE = opt("--air-case", "air_1");
const want = (s) => SCENES.includes(s);
const THEME = opt("--theme", "light"), TILT = +opt("--tilt", "0");   // tilt: px of vertical drag before the air takes
const SPIN = +opt("--spin", "-40");                                    // px of horizontal drag before the air takes
const THROUGH = opt("--air-through", "");                              // the air section through this part
const AIROWN = process.argv.includes("--air-own");                     // air temperature on its own colour scale
const BG = THEME === "dark" ? "#0f172a" : "#fff";
if (!url || !project || !out) { console.error("usage: record_promo.js <url> <project> <out> [...]"); process.exit(2); }
fs.mkdirSync(out, { recursive: true });

(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
  const ctx = await browser.newContext({ viewport: { width: N, height: N }, deviceScaleFactor: 1, colorScheme: THEME,
    recordVideo: { dir: out, size: { width: N, height: N } } });
  const page = await ctx.newPage();
  page.on("dialog", (d) => d.dismiss());
  const errs = [];
  page.on("pageerror", (e) => errs.push(e.message));
  const t0 = Date.now(), now = () => (Date.now() - t0) / 1000;
  const marks = [];
  const scene = (name) => { if (marks.length) marks[marks.length - 1].end = now(); marks.push({ name, start: now() }); console.log(`${now().toFixed(1)}s  ${name}`); };
  const cut = () => { if (marks.length && !marks[marks.length - 1].end) marks[marks.length - 1].end = now(); };
  const pause = (ms) => page.waitForTimeout(ms);
  // a slow, even turn: many small mouse steps (the viewers rotate with left-drag)
  async function turn(dx, dy, ms) {
    const c = N / 2, steps = Math.max(10, Math.round(ms / 33));
    await page.mouse.move(c, c); await page.mouse.down();
    for (let i = 1; i <= steps; i++) { await page.mouse.move(c + (dx * i) / steps, c + (dy * i) / steps); await pause(ms / steps); }
    await page.mouse.up();
  }
  async function zoom(n, dy = -120) { await page.mouse.move(N / 2, N / 2); for (let i = 0; i < n; i++) { await page.mouse.wheel(0, dy); await pause(120); } }
  async function full(sel, on) {
    await page.evaluate(([sel, on, bg]) => {
      const el = document.querySelector(sel);
      if (on) { el.dataset.oldStyle = el.getAttribute("style") || ""; el.style.cssText += `;position:fixed;inset:0;width:100vw;height:100vh;z-index:9000;background:${bg};border-radius:0`; }
      else el.setAttribute("style", el.dataset.oldStyle || "");
    }, [sel, on, BG]);
    await pause(1200);
  }
  // hide the viewer's own overlays (opacity sliders, labels) while full screen
  await ctx.addInitScript((t) => { try { localStorage.setItem("kt_theme", t); } catch (e) {} }, THEME);
  await ctx.addInitScript(() => addEventListener("DOMContentLoaded", () => {
    const s = document.createElement("style");
    s.textContent = ".v3d .opac, .v3d input[type=range], .v3d .legend, .v3d .hint, .v3d .lbl { opacity: 0 !important; }";
    document.head.appendChild(s);
  }));
  // set a slider that the full-screen viewer covers
  const setv = (sel, v, ev = "input") => page.evaluate(([sel, v, ev]) => {
    const e = document.querySelector(sel); if (e) { e.value = v; e.dispatchEvent(new Event(ev, { bubbles: true })); }
  }, [sel, String(v), ev]);
  const step = async (n) => { await page.click(`#steps button[data-step="${n}"]`); await pause(1500); };

  await page.goto(`${url}/?open=${encodeURIComponent(project)}`);
  await page.waitForSelector("#boardInfo:not(.hidden)", { timeout: 60e3 });
  await page.evaluate(() => { document.title = "KiTherm"; });

  // ---- stack-up: the 3D board, layers thickened, then exploded while it turns
  if (want("stack")) {
  await page.click('#v1Seg button[data-v="3d"]'); await pause(2500);
  await setv("#v1zs", "8", "change"); await pause(1500);
  await full("#v3d1", true);
  await turn(-90, 25, 600); await pause(800);
  scene("stack");
  await turn(-120, 0, 2000);
  for (let k = 1; k <= 24; k++) { await setv("#v1explode", String((2.5 * k) / 24), "input"); await pause(70); }
  await turn(-160, -10, 2600);
  await pause(400);
  cut();
  await full("#v3d1", false);
  await setv("#v1explode", "0", "input");
  await setv("#v1zs", "1", "change");
  }

  // ---- the part on its own, then all the parts on the board
  if (want("part")) {
  await step(9);
  const item = page.locator(`#pmList .pmitem[data-ref="${PART}"]`);
  if (await item.count()) {
    await item.click(); await pause(1500);
    await page.click('#pmView button[data-v="part"]').catch(() => {}); await pause(1500);
    await page.click('#pmColour button[data-c="model"]').catch(() => {}); await pause(1500);
    await full("#v3dPart", true);
    await turn(-60, 20, 500); await pause(800);
    scene("part");
    await turn(-140, 0, 1800);
    for (let k = 1; k <= 16; k++) { await setv("#pmExplode", String((1.2 * k) / 16), "input"); await pause(70); }
    await turn(-160, -10, 2200);
    cut();
    await full("#v3dPart", false);
    await setv("#pmExplode", "0", "input");
    const onb = page.locator('#pmView button[data-v="board"]');
    if (await onb.isVisible()) {                   // not offered for every part
      await onb.click(); await pause(3000);
      await full("#v3dPart", true);
      await zoom(2); await pause(600);
      scene("onboard");
      await turn(-220, 10, 4000);
      cut();
      await full("#v3dPart", false);
    }
  }
  }

  // ---- the mesh, with the air's mesh around the board
  if (want("mesh_air")) {
    await step(5);
    await page.click('#mpSeg button[data-k="3d"]').catch(() => {}); await pause(6000);
    await page.locator("#m3AirMeshLbl input").check({ timeout: 3000 }).catch(() => {});
    await page.locator("#m3Edges").check({ timeout: 3000 }).catch(() => {});
    await pause(4000);
    await full("#v3d5", true);
    await turn(SPIN - 20, 25 + TILT, 600); await pause(1500);
    scene("mesh_air");
    await turn(-200, -10, 4500);
    cut();
    await full("#v3d5", false);
  }

  // ---- the airflow: a section along the flow, by air temperature then by speed
  if (want("wake_T") || want("wake_speed")) {
    await step(7);
    await page.waitForSelector("#resBody:not(.hidden)", { timeout: 60e3 });
    await page.locator("#caseSel").selectOption(AIRCASE); await pause(4000);
    await page.click('#viewSeg button[data-view="3d"]'); await pause(5000);
    await page.locator("#airPlane").selectOption("along").catch(() => {}); await pause(3000);
    if (THROUGH) {                               // the section through a part (e.g. the inductor), not the middle
      await page.evaluate((ref) => {
        const s = document.querySelector("#airThrough"); if (!s) return;
        const o = [...s.options].find((x) => x.value === ref || x.textContent.trim().startsWith(ref));
        if (o) { s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); }
      }, THROUGH);
      await pause(4000);
    }
    for (const [name, field] of [["wake_T", "T"], ["wake_speed", "speed"]]) {
      if (!want(name)) continue;
      await page.locator("#airField").selectOption(field).catch(() => {}); await pause(4000);
      if (field === "T" && AIROWN) {               // the warm wake on its own scale: brighter than on the board's
        await page.evaluate(() => {
          const c = document.querySelector("#airOwn");
          if (c && !c.checked) { c.checked = true; c.dispatchEvent(new Event("change", { bubbles: true })); }
        });
        await pause(3000);
      }
      await page.evaluate(() => { const b = document.querySelector("#r3dIso"); if (b) b.click(); });   // start each take from the 3D preset
      await pause(1500);
      await full("#v3d7", true);
      await turn(SPIN, 15 + TILT, 600); await pause(1500);
      scene(name);
      await turn(-160, -5, 4500);
      cut();
      await full("#v3d7", false);
    }
  }

  // ---- results in 3D
  if (want("results")) {
  await step(7);
  await page.waitForSelector("#resBody:not(.hidden)", { timeout: 60e3 });
  const sel = page.locator("#caseSel");
  if ((await sel.inputValue()) !== CASE) { await sel.selectOption(CASE); await pause(2500); }
  await page.click('#viewSeg button[data-view="3d"]'); await pause(4000);
  await page.locator("#airShow, #airOn").first().uncheck({ timeout: 2000 }).catch(() => {});
  await full("#v3d7", true);
  await turn(-80, 30, 600); await pause(1000);
  scene("results");
  await turn(-260, -15, 5000);
  cut();
  await full("#v3d7", false);
  }

  const video = page.video();
  await ctx.close();
  const vpath = video ? await video.path() : null;
  fs.writeFileSync(path.join(out, "marks.json"), JSON.stringify({ video: vpath, scenes: marks, errors: errs }, null, 1));
  console.log("errors:", JSON.stringify(errs));
  console.log("video:", vpath);
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
