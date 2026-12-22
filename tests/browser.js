// What the browser tests share: Chromium with a page at phone size, PASS and FAIL lines, and a few
// helpers. A suite is require('./browser')(async ({ page, check, ... }) => { ... }); run_ui.js
// starts its server. Never point one at the live app: it writes entries.
const { chromium } = require('playwright');
const OUT = process.argv[2], BASE = process.env.KCAL_URL;
if (!OUT || !BASE) throw new Error('run this through run_ui.js: cd tests && npm test');

let failures = 0;
const check = (ok, what) => { console.log(ok ? 'PASS' : 'FAIL', what); if (!ok) failures++; };

// Starting data goes in through the API.
const api = async (method, path, body) => {
  const res = await fetch(new URL(path, BASE), { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status} ${await res.text()}`);
  return res.json();
};
const isoDaysAgo = n => {
  const d = new Date(); d.setDate(d.getDate() - n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
// first12 plus its EAN-13 check digit, as in fake_off.py
const ean = s => s + (10 - [...s].reduce((a, d, i) => a + d * (i % 2 ? 3 : 1), 0) % 10) % 10;

// In the page: quiet() resolves once nothing is under way, seen over five frames in a row: no
// request, no transition, no timer of 300 ms or less (closing a sheet, the pause before a search).
// Unlike a fixed wait it takes as long as a busy machine needs, up to 5 s.
const watchPage = () => {
  let requests = 0;
  const timers = new Set(), { fetch, setTimeout, clearTimeout } = window;
  window.fetch = (...a) => { requests++; return fetch(...a).finally(() => requests--); };
  window.clearTimeout = id => { timers.delete(id); clearTimeout(id); };
  window.setTimeout = (f, ms, ...a) => {
    const id = setTimeout(() => { timers.delete(id); f(...a); }, ms);
    if (ms <= 300) timers.add(id);
    return id;
  };
  window.quiet = async () => {
    for (let still = 0, end = performance.now() + 5000; still < 5 && performance.now() < end;) {
      await new Promise(r => requestAnimationFrame(() => setTimeout(r, 10)));
      const moving = document.getAnimations().some(a => a instanceof CSSTransition && a.playState !== 'finished');
      still = requests || timers.size || moving ? 0 : still + 1;
    }
  };
};

module.exports = async test => {
  // A fake camera, for the scanner (Chromium's BarcodeDetector is stubbed there).
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
  try {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'light' });
    await ctx.addInitScript(watchPage);
    const page = await ctx.newPage();
    const errors = [];
    const watchErrors = p => {
      p.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text()); });
      p.on('pageerror', e => errors.push(String(e)));
    };
    watchErrors(page);
    await test({
      BASE, OUT, browser, page, errors, watchErrors, check, api, isoDaysAgo, ean,
      shot: name => page.screenshot({ path: `${OUT}/${name}.png` }),
      text: sel => page.locator(sel).first().innerText(),
      svgText: sel => page.locator(sel).first().textContent(), // SVG has no innerText
      field: sel => page.inputValue(sel),
      settle: () => page.evaluate(() => window.quiet()),
    });
    check(errors.length === 0, 'no console errors' + (errors.length ? ': ' + errors.join(' | ') : ''));
  } catch (e) {
    check(false, `stopped early: ${e.stack}`);
  } finally {
    await browser.close();
  }
  console.log(failures ? `${failures} FAILED` : 'ALL PASSED');
  process.exitCode = failures ? 1 : 0;
};
