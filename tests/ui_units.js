// The numbers of a food follow when its unit changes: logged before, being edited, from the food
// database. And where the search results are while you type.
require('./browser')(async ({ BASE, page, check, api, isoDaysAgo, shot, text, settle }) => {
  const day = isoDaysAgo(0);
  const post = e => api('POST', '/api/entries', { day, ...e });
  await post({ name: 'Butter, salted', amount: 20, unit: 'g', per: { kcal: 717, protein: 0.9, fat: 81.1, carbs: 0.1 } });
  await post({ name: 'Grandma\'s jam', amount: 30, unit: 'g', per: { kcal: 250, carbs: 60 } });
  await post({ name: 'Flatbread', amount: 2, unit: 'pc', per: { kcal: 180, protein: 6, fat: 3, carbs: 33 } });
  await post({ name: 'Egg, whole, cooked, fried', amount: 2, unit: 'pc', per: { kcal: 90, protein: 6.3, fat: 6.8, carbs: 0.4 } });
  const val = id => page.inputValue(id);
  const values = async () => (await Promise.all(['#f-kcal', '#f-protein', '#f-fat', '#f-carbs'].map(val))).join(' ');
  const unit = async u => { await page.selectOption('#f-unit', u); await settle(); };
  const weight = async () => (await page.locator('#f-weight-row').isVisible()) ? `${await text('#f-weight-label')} ${await val('#f-weight')}`.trim() : null;
  const relog = async name => {
    await page.goto(BASE); await settle();
    await page.click('.fab'); await settle();
    await page.click(`#suggest-list button:has-text("${name}")`); await settle();
  };

  // logged in grams, now in tablespoons: the food database knows what one weighs
  await relog('Butter');
  check((await values()) === '717 0.9 81.1 0.1' && (await weight()) === null, 'logged before: per 100 g, no weight asked');
  await unit('tbsp'); await page.fill('#f-amount', '1');
  check((await weight()) === '1 tbsp weighs 14.2' && (await val('#f-kcal')) === '101.8', 'in tbsp: 14.2 g each, 101.8 kcal');
  check((await text('#f-preview')).startsWith('1 tbsp (14.2 g) = 102 kcal'), 'preview: 1 tbsp = 102 kcal, not 717');
  await shot('40-tbsp');
  await unit('g');
  check((await values()) === '717 0.9 81.1 0.1', 'back in grams: the same values');
  await page.fill('#f-amount', '20'); await page.click('#f-basis [data-v=total]');
  check((await values()) === '143.4 0.2 16.2 0', 'whole portion: the values of 20 g');
  await page.click('#f-basis [data-v=per]');
  check((await values()) === '717 0.9 81.1 0.1', 'and per 100 g again');

  // a food of your own: the form asks for the weight, and never shows another unit's numbers
  await relog('jam');
  await unit('tbsp'); await page.fill('#f-amount', '2');
  check((await values()).trim() === '' && (await weight()) === '1 tbsp weighs', 'unknown weight: no numbers, the weight is asked');
  await page.click('#f-save'); await settle();
  check((await text('#form-error')) === 'Enter what 1 tbsp weighs, or type the values for one.', 'nothing is added without it');
  await page.fill('#f-weight', '20');
  check((await val('#f-kcal')) === '50' && (await text('#f-preview')).startsWith('2 tbsp (40 g) = 100 kcal'), '20 g each: 50 kcal, 100 for two');
  await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("jam") .ekcal').last().innerText()).startsWith('100'), 'added with 100 kcal');

  // logged in pieces, now in grams
  await relog('Flatbread');
  check((await values()) === '180 6 3 33' && (await weight()) === null, 'logged in pieces: values for one');
  await unit('g'); await page.fill('#f-amount', '100');
  check((await values()).trim() === '' && (await weight()) === '1 piece weighs', 'in grams: asks what a piece weighs');
  await page.fill('#f-weight', '60');
  check((await values()) === '300 10 5 55', '60 g each: 300 kcal per 100 g');
  await unit('pc');
  check((await values()) === '180 6 3 33', 'back in pieces: the same values');
  await unit('slice');
  check((await val('#f-kcal')) === '' && (await weight()) === '1 slice weighs', 'in slices: asks what a slice weighs');
  await unit('pc'); await page.fill('#f-kcal', '200'); await unit('g');
  check((await val('#f-kcal')) === '333.3', 'a value you correct goes along');
  await relog('Egg, whole');
  await unit('g'); await page.fill('#f-amount', '100');
  check((await weight()) === '1 piece weighs 46' && (await val('#f-kcal')) === '195.7', 'an egg weighs 46 g: 195.7 kcal per 100 g');

  // editing an entry
  await page.goto(BASE); await settle();
  await page.locator('.entry:has-text("Butter")').first().click(); await settle();
  await unit('tbsp'); await page.fill('#f-amount', '1');
  check((await val('#f-kcal')) === '101.8', 'edit: 1 tbsp of butter is 101.8 kcal');
  await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("Butter") .ekcal').first().innerText()).startsWith('102'), 'saved as 102 kcal');

  // the numbers you type yourself keep their place when you pick another unit
  await page.click('.fab'); await settle();
  await page.click('#f-basis [data-v=per]'); await page.fill('#f-name', 'Homemade bar'); await page.fill('#f-kcal', '210'); await unit('pc');
  check((await val('#f-kcal')) === '210' && (await weight()) === null, 'a new food: typed numbers stay');
  await page.goBack(); await settle();

  // the results are next to the Food field while you type, above where a keyboard would be
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'chicken breast'); await page.waitForTimeout(500);
  const box = s => page.locator(s).first().boundingBox();
  const [first, name, amount] = [await box('#db-list button'), await box('#f-name'), await box('#f-amount')];
  check(first.y > name.y && first.y + 60 < 400 && first.y < amount.y, 'typing: the first result is right under the Food field');
  const cut = await page.$$eval('#db-list .sname', els => els.filter(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).length);
  check(cut === 0, 'long names are shown in full');
  await shot('41-results');
  await page.click('#f-save'); await settle();
  check((await text('#form-error')) === 'Tap a food in the list below, or type its calories.', 'Add without picking one says what to do');
  check((await box('#db-list button')).y > (await box('#f-save')).y, 'in another field: the results are under the form');
  await page.fill('#f-name', 'banana'); await page.waitForTimeout(500);
  await page.click('#db-list button:has-text("Bananas, raw")'); await settle();
  check((await page.evaluate(() => document.activeElement.id)) === 'f-amount', 'after picking a food the cursor is in Amount');
  check((await box('#db-list button')).y > (await box('#f-save')).y, 'and the form is whole again');
  await page.keyboard.type('120'); await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("Bananas") .ekcal').innerText()).startsWith('107'), 'banana: 107 kcal');
});
