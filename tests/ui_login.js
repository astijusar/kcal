// Click-through test of the sign-in screen in headless Chromium at phone size (390x844, then 340 px).
// Never point it at the live app: it writes entries. Run a throwaway instance with a password:
//   KCAL_PASSWORD=test-password DB_PATH=/tmp/kcal-login.db PORT=8099 python3 app/server.py &
//   mkdir -p /tmp/kcal-login && node tests/ui_login.js /tmp/kcal-login     # screenshots land there
//   kill %1; rm -f /tmp/kcal-login.db*
// Assumes an empty database, and a server started for this run (wrong passwords are counted).
const { chromium } = require('playwright');
const OUT = process.argv[2], BASE = process.env.KCAL_URL || 'http://127.0.0.1:8099/';
const PASSWORD = process.env.KCAL_PASSWORD || 'test-password';
const log = (...a) => console.log(...a);
let failures = 0;
const check = (ok, what) => { log(ok ? 'PASS' : 'FAIL', what); if (!ok) failures++; };
(async () => {
  const browser = await chromium.launch();
  const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'light' };
  const ctx = await browser.newContext(phone);
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', m => { // Chromium logs every 401 itself; those are what this test is about
    if ((m.type() === 'error' || m.type() === 'warning') && !/status of 401|ERR_FAILED/.test(m.text())) errors.push(m.text());
  });
  page.on('pageerror', e => errors.push(String(e)));
  const shot = name => page.screenshot({ path: `${OUT}/${name}.png` });
  const text = sel => page.locator(sel).first().innerText();
  const settle = () => page.waitForTimeout(350);
  const asked = () => page.locator('#signin form').isVisible();
  const signIn = async (password = PASSWORD) => { await page.fill('#si-password', password); await page.click('#signin .primary'); await settle(); };
  const posts = []; // entries sent
  page.on('request', r => { if (r.url().endsWith('/api/entries') && r.method() === 'POST') posts.push(r.url()); });

  // the first visit, to a page other than the first one
  await page.goto(`${BASE}#/history`); await settle();
  check(await asked(), 'sign-in screen on the first visit');
  check((await page.locator('#view').innerHTML()) === '', 'nothing loaded behind it');
  check(await page.evaluate(() => document.activeElement.id === 'si-password'), 'password field focused');
  const attrs = await page.evaluate(() => {
    const p = document.querySelector('#si-password'), u = p.form.querySelector('[autocomplete=username]');
    return [p.type, p.autocomplete, p.name, u.value].join(' ');
  });
  check(attrs === 'password current-password password kcal', 'fields a password manager understands: ' + attrs);
  check(await page.evaluate(() => document.querySelector('.tabs').inert && document.querySelector('#view').inert), 'the page behind is out of reach');
  await shot('01-sign-in');
  await page.click('#signin .primary'); await settle();
  check((await text('#signin .form-error')) === 'Enter the password.', 'empty password message');
  await signIn('wrong');
  check((await text('#signin .form-error')) === 'Wrong password.' && await asked(), 'wrong password message');
  await shot('02-wrong');
  await page.route('**/api/login', r => r.abort());
  await signIn();
  check((await text('#signin .form-error')).startsWith("Can't reach the kcal server"), 'server away: says so, stays');
  await page.unroute('**/api/login');
  await page.route('**/api/config', r => r.fulfill({ json: { login: true, signed_in: false } }));
  await signIn();
  check((await text('#signin .form-error')).startsWith("Your browser didn't keep the sign-in"), 'cookies blocked: says so, no loop');
  await page.unroute('**/api/config');
  await page.fill('#si-password', PASSWORD); await page.press('#si-password', 'Enter'); await settle();
  check(!(await asked()) && (await text('.pagehead h1')) === 'History' && page.url().endsWith('#/history'), 'Enter signs in, to the page that was asked for');
  check(!(await page.locator('#si-password').count()) && !(await page.evaluate(() => document.querySelector('.tabs').inert)), 'the form is gone and the page works again');
  const [cookie] = await ctx.cookies();
  check(cookie.httpOnly && cookie.sameSite === 'Lax' && cookie.expires * 1000 > Date.now() + 89 * 86400000, 'cookie: HttpOnly, Lax, about 90 days');
  await page.reload(); await settle();
  check(!(await asked()) && (await text('.pagehead h1')) === 'History', 'still signed in after a reload');

  // the session ends while an entry is being typed
  await page.click('.tabs a[data-tab=day]'); await settle();
  await page.click('.fab'); await settle();
  await page.fill('#f-amount', '150'); await page.fill('#f-kcal', '95'); await page.fill('#f-protein', '16,5');
  await ctx.clearCookies();
  await page.fill('#f-name', 'Skyr'); await page.waitForTimeout(500); // the search is the first call to notice
  check(await asked(), 'an ended session asks again');
  await shot('03-mid-entry');
  await page.keyboard.press('Escape'); await settle();
  await page.evaluate(() => document.activeElement.blur());
  await page.keyboard.press('Escape'); await settle();
  check(await asked() && (await page.locator('#sheet.open').count()) === 1, "Escape doesn't close it, or the sheet behind it");
  await signIn();
  const typed = await Promise.all(['#f-name', '#f-amount', '#f-kcal', '#f-protein'].map(s => page.inputValue(s)));
  check(!(await asked()) && typed.join('|') === 'Skyr|150|95|16,5', 'the typed entry is still there: ' + typed.join('|'));
  check((await page.locator('#suggest-title').textContent()) === 'No matches', 'the search that got the 401 went through after all');
  await ctx.clearCookies();
  await page.click('#f-save'); await settle();
  check(await asked(), 'saving with an ended session asks again');
  await signIn();
  check(!(await page.locator('#sheet.open').count()) && (await page.locator('.entry').allInnerTexts()).length === 1 && (await text('.entry .ename')) === 'Skyr', 'the entry is saved after signing in, once');
  check(posts.length === 2, 'sent twice: refused, then saved');

  // several calls at once share one screen; coming back to the page asks too
  await ctx.clearCookies();
  await page.click('.tabs a[data-tab=history]'); await settle();
  check((await page.locator('#signin form').count()) === 1, 'three calls, one sign-in screen');
  await signIn();
  check((await page.locator('.hrow').count()) === 1, 'history loads after signing in');
  await ctx.clearCookies();
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await settle();
  check(await asked(), 'coming back to the page with an ended session asks');
  await signIn();

  // About and signing out
  await page.click('.tabs a[data-tab=goal]'); await settle();
  const about = (await text('.about')).replace(/\s+/g, ' ');
  check(/kcal \d+\.\d+\.\d+ · Source code/.test(about) && about.includes('Product data © Open Food Facts contributors, under the Open Database License.') && about.includes('Generic foods from USDA FoodData Central.'), 'About: ' + about);
  const links = await page.locator('.about a').evaluateAll(l => l.map(a => a.href).join(' '));
  check(/^https:\S+ https:\/\/world\.openfoodfacts\.org\/$/.test(links), 'About links: ' + links);
  // the session ends before an export
  await ctx.clearCookies();
  await page.click('.download'); await settle();
  check(await asked(), 'exporting with an ended session asks again');
  await page.fill('#si-password', PASSWORD);
  const [file] = await Promise.all([page.waitForEvent('download'), page.press('#si-password', 'Enter')]);
  check(file.suggestedFilename() === 'kcal-export.csv', 'and the file comes after signing in');
  await settle();
  await page.locator('.signout').scrollIntoViewIfNeeded();
  await shot('04-about');
  await page.click('.signout'); await page.waitForTimeout(700);
  check(await asked() && !(await ctx.cookies()).length, 'signing out drops the cookie and asks again');
  await page.reload(); await settle();
  check(await asked(), 'still signed out after a reload');
  await signIn();
  check((await text('.pagehead h1')) === 'Goal', 'signing in goes back to the Goal page');

  // a lost phone: signing out everywhere ends its session too, and a copy of its cookie
  const phoneLost = await browser.newContext(phone);
  const lost = await phoneLost.newPage();
  await lost.goto(BASE); await lost.fill('#si-password', PASSWORD); await lost.press('#si-password', 'Enter'); await lost.waitForTimeout(350);
  check(!(await lost.locator('#signin form').count()), 'two phones signed in at once');
  const copied = await phoneLost.cookies();
  await page.locator('.signout-all').scrollIntoViewIfNeeded();
  const [one, all] = await Promise.all(['.signout', '.signout-all'].map(s => page.locator(s).boundingBox()));
  check((await text('.signout-all')) === 'Sign out everywhere' && one.y === all.y && all.x >= one.x + one.width && all.height >= 40, '"Sign out everywhere" sits next to "Sign out"');
  await page.setViewportSize({ width: 340, height: 700 }); await page.evaluate(() => scrollTo(0, document.body.scrollHeight)); await settle();
  await shot('06-sign-out-340');
  check(await page.evaluate(() => document.documentElement.scrollWidth) <= 340, 'both fit at 340px');
  await page.setViewportSize(phone.viewport);
  await page.click('.signout-all'); await page.waitForTimeout(700);
  check(await asked() && !(await ctx.cookies()).length, 'signing out everywhere asks again here');
  await lost.click('.tabs a[data-tab=history]'); await lost.waitForTimeout(350);
  check(await lost.locator('#signin form').isVisible(), 'and on the other phone');
  await phoneLost.clearCookies(); await phoneLost.addCookies(copied); await lost.reload(); await lost.waitForTimeout(350);
  check(await lost.locator('#signin form').isVisible(), 'a copied cookie is no use any more');
  await phoneLost.close();
  await signIn();
  check((await text('.pagehead h1')) === 'Goal', 'signing in again works');

  // someone guessing; the forwarded address counts them apart from the rest of this test
  const other = await browser.newContext({ ...phone, colorScheme: 'dark', viewport: { width: 340, height: 700 }, extraHTTPHeaders: { 'X-Forwarded-For': '203.0.113.9' } });
  const guess = await other.newPage();
  await guess.goto(BASE);
  for (let i = 0; i < 6; i++) { await guess.fill('#si-password', `guess ${i}`); await guess.click('#signin .primary'); await guess.waitForTimeout(150); }
  const wait = await guess.locator('#signin .form-error').innerText();
  check(/^Too many wrong passwords, try again in \d+ seconds\.$/.test(wait), 'guessing: ' + wait);
  await guess.screenshot({ path: `${OUT}/05-dark-narrow.png` });
  const w = await guess.evaluate(() => { const s = document.querySelector('#signin'); return Math.max(s.scrollWidth, document.documentElement.scrollWidth); });
  check(w <= 340, `no horizontal scroll at 340px (${w}px)`);
  await page.reload(); await settle();
  check(!(await asked()), 'a signed-in phone never notices');

  check(errors.length === 0, 'no console errors' + (errors.length ? ': ' + errors.join(' | ') : ''));
  await browser.close();
  log(failures ? `${failures} FAILED` : 'ALL PASSED');
})().catch(e => { console.error(e); process.exit(1); });
