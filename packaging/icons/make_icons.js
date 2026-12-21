// Renders the app icon (kitherm/web/kitherm-icon.svg on a white rounded
// square, macOS proportions) to icon-1024.png. Needs Node + Playwright:
//   node packaging/icons/make_icons.js && python packaging/icons/make_icons.py
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
(async () => {
  const svg = fs.readFileSync(path.join(__dirname, '../../kitherm/web/kitherm-icon.svg'), 'utf8');
  const html = `<html><body style="margin:0;background:transparent">
  <div style="position:absolute;left:100px;top:100px;width:824px;height:824px;border-radius:185px;
   background:linear-gradient(#ffffff,#f1f2f4);box-shadow:0 10px 24px rgba(0,0,0,.25);display:flex;align-items:center;justify-content:center">
   <div style="height:640px;width:640px;display:flex;align-items:center;justify-content:center">${svg.replace('<svg ', '<svg style="height:640px;width:auto" ')}</div></div></body></html>`;
  const b = await chromium.launch();
  const pg = await b.newPage({ viewport: { width: 1024, height: 1024 } });
  await pg.setContent(html);
  await pg.screenshot({ path: path.join(__dirname, 'icon-1024.png'), omitBackground: true });
  await b.close();
})();
