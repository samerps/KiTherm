// PNG versions of KiTherm's logo, and favicon.ico, from the SVGs that
// make_logo.py writes:  node docs/logo/render_png.js   (needs Playwright)
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const dir = __dirname, repo = path.resolve(dir, '..', '..');
// [svg, png, width in px]
const jobs = [
  ['kitherm-logo.svg', 'kitherm-logo.png', 1024], ['kitherm-logo-dark.svg', 'kitherm-logo-dark.png', 1024],
  ['kitherm-logo-horizontal.svg', 'kitherm-logo-horizontal.png', 1600],
  ['kitherm-logo-horizontal-dark.svg', 'kitherm-logo-horizontal-dark.png', 1600],
  ['kitherm-icon.svg', 'kitherm-icon-512.png', 512], ['kitherm-icon-dark.svg', 'kitherm-icon-dark-512.png', 512],
  ['favicon-light.svg', 'favicon-16.png', 16], ['favicon-light.svg', 'favicon-32.png', 32],
  ['favicon-light.svg', 'favicon-48.png', 48], ['kitherm-icon.svg', 'apple-touch-icon.png', 180, '#ffffff'],
];
(async () => {
  const b = await chromium.launch(); const p = await b.newPage();
  const png = {};
  for (const [svg, out, w, bg] of jobs) {
    const src = fs.readFileSync(path.join(dir, svg), 'utf8');
    const [, , , vw, vh] = src.match(/viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"/).map(Number);
    const sq = out.startsWith('favicon') || out.startsWith('apple');
    const W = w, H = sq ? w : Math.round(w * vh / vw);
    await p.setViewportSize({ width: W, height: H });
    const pad = out.startsWith('apple') ? 0.1 * W : 0;
    await p.setContent(`<html><body style="margin:0;background:${bg || 'transparent'}"><img src="data:image/svg+xml;base64,${Buffer.from(src).toString('base64')}"
      style="display:block;width:${W - 2 * pad}px;height:${H - 2 * pad}px;object-fit:contain;margin:${pad}px"></body></html>`);
    await p.waitForTimeout(100);
    png[out] = await p.screenshot({ omitBackground: !bg });
    if (!out.startsWith('favicon-')) fs.writeFileSync(path.join(dir, out), png[out]);
  }
  await b.close();
  // favicon.ico: 16, 32 and 48 px PNGs in one ICO
  const imgs = ['favicon-16.png', 'favicon-32.png', 'favicon-48.png'].map((f) => png[f]);
  const head = Buffer.alloc(6 + 16 * imgs.length); head.writeUInt16LE(0, 0); head.writeUInt16LE(1, 2); head.writeUInt16LE(imgs.length, 4);
  let off = head.length;
  imgs.forEach((d, i) => { const s = [16, 32, 48][i], e = 6 + 16 * i;
    head.writeUInt8(s, e); head.writeUInt8(s, e + 1); head.writeUInt16LE(1, e + 4); head.writeUInt16LE(32, e + 6);
    head.writeUInt32LE(d.length, e + 8); head.writeUInt32LE(off, e + 12); off += d.length; });
  const ico = Buffer.concat([head, ...imgs]);
  for (const f of [path.join(dir, 'favicon.ico'), path.join(repo, 'kitherm/web/favicon.ico')]) fs.writeFileSync(f, ico);
  fs.copyFileSync(path.join(dir, 'apple-touch-icon.png'), path.join(repo, 'kitherm/web/apple-touch-icon.png'));
  console.log('wrote PNGs and favicon.ico');
})();
