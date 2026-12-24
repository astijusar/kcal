// The CSV export on the Goal page: the days it starts with, what the file holds, the messages, and
// the share sheet in place of a download in an iPhone's home-screen app.
const fs = require('fs');
require('./browser')(async ({ BASE, browser, page, errors, check, api, isoDaysAgo, shot, text, settle, watchErrors }) => {
  const [today, first, before] = [0, 29, 30].map(isoDaysAgo);
  await api('POST', '/api/entries', { day: before, name: 'Too early', kcal: 1 });
  await api('POST', '/api/entries', { day: first, name: 'Varškė', amount: 33.3, unit: 'g', per: { kcal: 47.7 } });
  await api('POST', '/api/entries', { day: today, name: '=1+1', kcal: 300 });

  const error = p => p.locator('.export .form-error');
  const download = async () => {
    const [file] = await Promise.all([page.waitForEvent('download'), page.click('.download')]);
    return { name: file.suggestedFilename(), csv: fs.readFileSync(await file.path(), 'utf8') };
  };
  await page.goto(`${BASE}#/goal`); await settle();
  await page.fill('#g-kcal', '2345'); // typed, not saved
  check((await page.inputValue('#x-from')) === first && (await page.inputValue('#x-to')) === today, 'starts with the last 30 days');
  await page.locator('.export').scrollIntoViewIfNeeded(); await shot('60-export');
  const { name, csv } = await download();
  const lines = csv.slice(1).trim().split('\n');
  check(name === 'kcal-export.csv', `the file is called ${name}`);
  check(csv[0] === '\ufeff' && lines[0] === 'day,name,kcal,protein,fat,carbs,amount,unit,created_at', 'the columns, after the mark that Excel needs: ' + lines[0]);
  check(lines.length === 3 && lines[1].startsWith(`${first},Varškė,15.8841,0.0,0.0,0.0,33.3,g,`) && lines[2].startsWith(`${today},'=1+1,300,`), 'both ends of the 30 days, and nothing before: ' + lines.slice(1).join(' | '));
  check(page.url().endsWith('#/goal') && (await page.inputValue('#g-kcal')) === '2345' && await error(page).isHidden(), 'the page stays as it was');

  await page.fill('#x-from', before); await page.fill('#x-to', before);
  check((await download()).csv.includes('Too early'), 'other days: a single one');
  await page.fill('#x-from', today); await page.click('.download'); await settle();
  check((await text('.export .form-error')) === 'The first day must not be after the last.', 'days the wrong way round are refused');
  await shot('61-export-error');
  await page.fill('#x-from', ''); await page.fill('#x-to', today);
  check(await error(page).isHidden(), 'picking a day clears the message');
  await page.click('.download'); await settle();
  check((await text('.export .form-error')) === 'Pick the first and the last day.', 'a missing day is asked for');
  await page.fill('#x-from', isoDaysAgo(9)); await page.fill('#x-to', isoDaysAgo(8)); await page.click('.download'); await settle();
  check((await text('.export .form-error')) === 'Nothing is logged on those days.', 'no file without entries');
  await page.route('**/api/export.csv*', r => r.abort());
  const errorsBefore = errors.length;
  await page.click('.download'); await settle();
  errors.push(...errors.splice(errorsBefore).filter(e => !/ERR_FAILED/.test(e))); // that one is the point here
  check((await text('.export .form-error')).startsWith("Can't reach the kcal server"), 'server away: says so');
  check(await page.locator('.download').isEnabled(), 'and the button works again');
  await page.unroute('**/api/export.csv*');

  // an iPhone's home-screen app: a download would leave no way back
  const phone = await browser.newContext({ viewport: { width: 340, height: 700 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark' });
  await phone.addInitScript(() => {
    window.shared = [];
    navigator.standalone = true;
    const stub = (key, value) => Object.defineProperty(navigator, key, { value, configurable: true });
    stub('canShare', data => window.https !== false && data.files.length === 1);
    stub('share', async ({ files: [f] }) => {
      if (window.refuse) throw new DOMException('no', window.refuse);
      window.shared.push([f.name, f.type, (await f.text()).split('\n').length]);
    });
  });
  const app = await phone.newPage(); watchErrors(app);
  let downloads = 0; app.on('download', () => downloads++);
  const tap = async set => { await app.evaluate(s => Object.assign(window, s), set); await app.click('.download'); await app.waitForFunction(() => !document.querySelector('.download').disabled); };
  await app.goto(`${BASE}#/goal`); await app.waitForSelector('.export');
  await tap({});
  check(JSON.stringify(await app.evaluate(() => window.shared)) === '[["kcal-export.csv","text/csv",4]]', 'the share sheet gets the file');
  await tap({ refuse: 'AbortError' });
  check(await error(app).isHidden(), 'closing the share sheet is not an error');
  await tap({ refuse: 'NotAllowedError' });
  check((await error(app).innerText()) === 'That took too long. Tap Download CSV again.', 'a tap too long ago: asks for another');
  await tap({ https: false });
  check((await error(app).innerText()).startsWith("The home-screen app can't save files without https."), 'no share sheet without https: says so');
  check(downloads === 0, 'and never a download');
  await app.locator('.export .note').scrollIntoViewIfNeeded();
  await app.screenshot({ path: `${process.argv[2]}/62-export-dark-narrow.png` });
  const [from, to] = await Promise.all(['#x-from', '#x-to'].map(s => app.locator(s).boundingBox()));
  check(to.y > from.y && from.width >= 150, 'on a narrow phone the days are below each other, so that a whole date fits');
  const w = await app.evaluate(() => document.documentElement.scrollWidth);
  check(w <= 340, `no horizontal scroll at 340px (${w}px)`);
  await phone.close();
});
