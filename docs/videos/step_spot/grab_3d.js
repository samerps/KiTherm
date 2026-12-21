// Orbit captures of the app's 3D views, one JPEG per video frame at 30 fps (the box at 2x), for stage.html.
//   node grab_3d.js <server url with ?open=...> <assets dir> [--n 120]
// board3d/: the Board step's 3D view, a slow orbit with the layers exploding in the middle;
// res3d/: the Results step's 3D temperature view, a slow orbit.
const { chromium } = require("playwright");
const fs = require("fs"), path = require("path");
const [url, out] = process.argv.slice(2);
const N = +(process.argv.includes("--n") ? process.argv[process.argv.indexOf("--n") + 1] : 120);
(async () => {
  const b = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 2 });
  await ctx.addInitScript(() => localStorage.setItem("kt_theme", "light"));
  const p = await ctx.newPage(); await p.goto(url); await p.waitForTimeout(4000);
  const ONLY = process.argv.includes("--only") ? process.argv[process.argv.indexOf("--only") + 1] : "";
  for (const [n, sel, name, explode] of [["1", '#v1Seg button[data-v="3d"]', "board3d", true], ["7", '#viewSeg button[data-view="3d"]', "res3d", false]]) {
    if (ONLY && ONLY !== name) continue;
    fs.mkdirSync(path.join(out, name), { recursive: true });
    await p.click(`#steps button[data-step="${n}"]`); await p.waitForTimeout(n === "7" ? 8000 : 2500);
    await p.click(sel); await p.waitForTimeout(8000);
    const box = (await (await p.$(sel)).evaluateHandle((el) => el.closest(".box"))).asElement();
    let cb = null;
    for (const c of await box.$$("canvas")) { const bb = await c.boundingBox(); if (bb && bb.width > 200) { cb = bb; break; } }
    const cx = cb.x + cb.width * .5, cy = cb.y + cb.height * .5;
    await p.mouse.move(cx, cy); await p.mouse.down();
    for (let i = 0; i < N; i++) {
      const u = i / (N - 1);
      await p.mouse.move(cx + 260 * u, cy - 30 * Math.sin(Math.PI * u), { steps: 1 });   // about a quarter turn, a slight nod
      if (explode) await p.evaluate((v) => { const r = document.getElementById("v1explode"); r.value = v; r.dispatchEvent(new Event("input", { bubbles: true })); },
        (1.6 * Math.max(0, Math.min(1, (u - .25) / .45))).toFixed(2));
      await p.waitForTimeout(60);
      await box.screenshot({ path: path.join(out, name, `f_${String(i).padStart(4, "0")}.jpg`), type: "jpeg", quality: 92 });
    }
    await p.mouse.up();
  }
  await b.close();
})();
