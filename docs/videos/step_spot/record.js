// node record.js <stage.html> <out dir> [--fmt 169|45] [--fps 30] [--stills t1,t2,...]
// Writes out/f_00000.jpg ... (or still_<t>.png) and out/cues.json (the sound cues, for make_bed.py).
const { chromium } = require("playwright");
const fs = require("fs"), path = require("path");
const [stage, out] = process.argv.slice(2);
const opt = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const FPS = +opt("--fps", "30"), STILLS = opt("--stills", ""), FMT = opt("--fmt", "169");
(async () => {
  fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch();
  const [w, h] = FMT === "45" ? [1080, 1350] : [1920, 1080];
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  await p.goto("file://" + path.resolve(stage) + "?fmt=" + FMT);
  await p.waitForFunction(() => window.CUES && window.seek);
  await p.evaluate(async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); });
  fs.writeFileSync(path.join(out, "cues.json"), JSON.stringify(await p.evaluate(() => window.CUES), null, 1));
  const shot = async (t, f) => {
    await p.evaluate(async (t) => { window.seek(t); await Promise.all([...document.images].map(i => i.decode().catch(() => {}))); }, t);
    await p.screenshot({ path: f, type: f.endsWith("png") ? "png" : "jpeg", quality: f.endsWith("png") ? undefined : 93 });
  };
  if (STILLS) { for (const t of STILLS.split(",")) await shot(+t, path.join(out, `still_${(+t).toFixed(2)}.png`)); }
  else { const END = await p.evaluate(() => window.END), n = Math.round(END * FPS);
    for (let i = 0; i < n; i++) await shot(i / FPS, path.join(out, `f_${String(i).padStart(5, "0")}.jpg`)); console.log("frames", n); }
  await b.close();
})();
