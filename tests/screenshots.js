// Makes the README's pictures, docs/<day|add|history|meal>-<light|dark>.webp: four pages at phone
// size, from an empty database and a month of made-up food and weights. "Claude" is fake_claude.py.
//   cd tests && npm run screenshots        (once before: npm ci && npx playwright install chromium)
// The clock in the page stands still on a Thursday afternoon, so the pictures only change when the
// app does. They use the font Roboto, as Android does, if this computer has it. Look at each one
// afterwards: the checks here only find cut-off names and messages in the way.
const fs = require('fs'), path = require('path');
const { fillLog, stopClock, useFont, cutOff, frame } = require('./demo');
const DOCS = path.join(__dirname, '..', 'docs');

require('./browser')(async ({ BASE, browser, page, check, api, settle }) => {
  await page.setViewportSize({ width: 412, height: 892 });
  const framer = await browser.newPage();
  await framer.evaluate(`window.frame = ${frame}`);
  await fillLog(api);
  await stopClock(page);
  await page.route('**/api/photo', async route => { // a name that fits in the field
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), name: 'Spaghetti bolognese' } });
  });
  const open = async (hash, ready) => {
    await page.goto('about:blank'); // so that a new hash loads the page again
    await page.goto(BASE + hash);
    await useFont(page);
    await page.waitForSelector(ready);
    await settle();
  };
  const PICTURES = {
    day: () => open('#/day', '.entry'),
    history: () => open('#/history', '.wchart svg'),
    add: async () => { // a food from the list, then another amount
      await open('#/day', '.entry');
      await page.click('.fab'); await settle();
      await page.fill('#f-name', 'yog'); await settle();
      await page.click('#suggest-list button:has-text("Greek yogurt")'); await settle();
      await page.fill('#f-amount', '180'); await settle();
      await page.evaluate(() => document.activeElement.blur());
    },
    meal: async () => {
      await open('#/day', '.entry');
      await page.click('.fab'); await settle();
      await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]');
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.click('#f-meal-shoot')]);
      await chooser.setFiles(path.join(__dirname, '..', 'app', 'static', 'icon-512.png')); // any picture will do
      await page.waitForSelector('#f-food-more:visible');
      await settle();
    },
  };
  for (const colorScheme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme });
    for (const [name, prepare] of Object.entries(PICTURES)) {
      await prepare();
      const cut = await cutOff(page);
      check(!cut.length && await page.locator('#toast').isHidden() && await page.locator('.form-error:visible').count() === 0,
        `${name}-${colorScheme}: nothing cut off or in the way ${cut.join(' | ')}`);
      const webp = await framer.evaluate(async png => (await window.frame(png, 2)).toDataURL('image/webp', 0.9).split(',')[1],
        (await page.screenshot()).toString('base64'));
      fs.writeFileSync(path.join(DOCS, `${name}-${colorScheme}.webp`), Buffer.from(webp, 'base64'));
    }
  }
});
