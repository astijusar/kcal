// With no photo reading set up, the page doesn't offer it. Run it against a throwaway kcal that has
// no ANTHROPIC_API_KEY, LOCAL_VISION_URL or VISION_URL (it writes nothing):
//   DB_PATH=/tmp/kcal-ui.db PORT=8099 python3 app/server.py &
//   node tests/ui_no_photos.js [folder for a screenshot]
const { chromium } = require('playwright');
const OUT = process.argv[2], BASE = process.env.KCAL_URL || 'http://127.0.0.1:8099/';
let failures = 0;
const check = (ok, what) => { console.log(ok ? 'PASS' : 'FAIL', what); if (!ok) failures++; };
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const errors = [];
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text()); });
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(BASE);
  await page.click('.fab');
  await page.waitForSelector('#sheet.open');
  await page.waitForTimeout(350);
  check(await page.locator('#f-scan').isVisible(), 'the add sheet still scans barcodes');
  check(!(await page.locator('#f-photo-btn').isVisible()), 'no photo button');
  check(!(await page.locator('#photo-menu').isVisible()), 'no photo menu');
  if (OUT) await page.screenshot({ path: `${OUT}/no-photos.png` });
  check(!errors.length, `no page errors ${errors.join(' | ')}`);
  const res = await page.request.post(new URL('/api/photo', BASE).href, { data: { kind: 'label', image: 'eA==' } });
  check(res.status() === 503 && (await res.json()).error.includes('ANTHROPIC_API_KEY'), 'the API says what is missing');
  await browser.close();
  process.exit(failures ? 1 : 0);
})();
