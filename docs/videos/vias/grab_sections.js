// The two cross-sections through Q2 for the closing slide (slide_cases.png), without a cursor.
//
//   node docs/videos/vias/grab_sections.js <server url> <out dir> [--range 25,61]
//
// Serve the app from the copy of KiTherm a take left (examples/buck_dcdc with the plated and no_vias cases solved).
// Writes <out>/section_plated.png and <out>/section_no_vias.png: the map, z x 6, on the shared colour range.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [url, out] = process.argv.slice(2);
const opt = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const [LO, HI] = opt("--range", "25,61").split(",");
if (!url || !out) { console.error("usage: grab_sections.js <url> <out dir>"); process.exit(2); }
fs.mkdirSync(out, { recursive: true });

(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
  const page = await (await browser.newContext({ viewport: { width: 1920, height: 1080 }, colorScheme: "dark" })).newPage();
  page.on("dialog", (d) => d.accept());
  await page.addInitScript(() => { try { localStorage.setItem("kt_theme", "dark"); } catch (e) {} });
  await page.goto(url);
  await page.waitForSelector("#browseBtn");
  await page.click("#browseBtn"); await page.waitForTimeout(800);
  await page.click('#fbShort button:has-text("KiTherm examples")'); await page.waitForTimeout(1000);
  await page.click('#fbList a[data-d$="buck_dcdc"]'); await page.waitForTimeout(1000);
  await page.click('#fbList a.f[data-f$="buck_dcdc.kicad_pcb"]');
  await page.waitForSelector("#boardInfo:not(.hidden)", { timeout: 60e3 }); await page.waitForTimeout(3000);
  await page.click('#steps button[data-step="7"]'); await page.waitForTimeout(3000);
  for (const c of ["plated", "no_vias"]) {
    await page.selectOption("#caseSel", c); await page.waitForTimeout(3000);
    await page.waitForSelector("#resBody:not(.hidden)", { timeout: 120e3 });
    if (await page.locator("#sliceCtl.hidden").count()) await page.click('#viewSeg button[data-view="slice"]');
    await page.waitForSelector("#sliceCtl:not(.hidden)", { timeout: 120e3 }); await page.waitForTimeout(15000);
    await page.fill("#zScale", "6"); await page.keyboard.press("Tab"); await page.waitForTimeout(2500);
    if (await page.isChecked("#rgAuto")) { await page.click("#rgAuto"); await page.waitForTimeout(500); }
    await page.fill("#rgMin", LO); await page.keyboard.press("Tab");
    await page.fill("#rgMax", HI); await page.keyboard.press("Tab"); await page.waitForTimeout(2500);
    await page.mouse.move(5, 5);
    await page.locator("#mapWrap").screenshot({ path: path.join(out, `section_${c}.png`) });
    console.log(c, await page.inputValue("#sliceSrc"));
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
