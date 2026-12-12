// Grab the app cards the spot uses, from a running KiTherm UI (light theme, 2x), into assets/.
//   node grab_cards.js <server url with ?open=...thermal.json> <assets dir>
// The project must be solved (python -m kitherm run ...) so the mesh preview and the results exist.
// Then crop.py cuts the vias and surfaces crops. Dark copies of the results cards go to *_dark.png (styleframe C).
const { chromium } = require("playwright");
const path = require("path");
const [url, out] = process.argv.slice(2);
const WANT = { "1": { Board: "board" }, "2": { Board: "pick" }, "10": { Vias: "vias" }, "4": { Surfaces: "surfaces_full" },
  "5": { "Mesh preview": "mesh" }, "7": { Temperature: "temp", "Heat sources": "table" } };
(async () => {
  const b = await chromium.launch();
  for (const theme of ["light", "dark"]) {
    const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 2 });
    await ctx.addInitScript((t) => localStorage.setItem("kt_theme", t), theme);
    const p = await ctx.newPage(); await p.goto(url); await p.waitForTimeout(4000);
    for (const [n, names] of Object.entries(WANT)) {
      if (theme === "dark" && n !== "7") continue;
      await p.click(`#steps button[data-step="${n}"]`); await p.waitForTimeout(n === "5" || n === "7" ? 12000 : 3000);
      for (const bx of await p.$$("section.step.on .box")) {
        const head = ((await bx.innerText()) || "").split("\n")[0].replace("ⓘ", "").trim();
        const name = names[head]; if (!name) continue;
        await bx.screenshot({ path: path.join(out, theme === "dark" ? `${name}_dark.png` : `${name}.png`) });
      }
    }
    await ctx.close();
  }
  await b.close();
})();
