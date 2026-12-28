// Imperial units: the switch on the Goal page, body weight in lb on every page, food in oz and fl oz,
// and that switching back and forth changes no number. Starts with a week of weigh-ins in kg.
const path = require('path');
require('./browser')(async ({ BASE, browser, page, check, api, isoDaysAgo, ean, shot, text, svgText, field, settle }) => {
  const today = isoDaysAgo(0);
  const stored = async () => (await (await fetch(`${BASE}api/weights`)).json()).weights.at(-1).kg;
  const goalKg = async () => (await (await fetch(`${BASE}api/goal?day=${today}`)).json()).goal.weight;
  const tab = async name => { await page.click(`.tabs a[data-tab=${name}]`); await settle(); };
  const units = async name => { await tab('goal'); await page.click(`.units [data-v=${name}]`); await settle(); };
  const chosen = () => page.getAttribute('.units [aria-checked=true]', 'data-v');
  const offered = () => page.$$eval('#f-unit option', os => os.map(o => o.value).join(','));
  const add = async () => { await tab('day'); await page.click('.fab'); await settle(); };
  const pick = async (search, name) => {
    await page.fill('#f-name', search); await page.waitForTimeout(400); await settle();
    await page.click(`#suggest button:has-text("${name}")`); await settle();
  };
  await api('PUT', '/api/goal', { from: isoDaysAgo(12), kcal: 2200 });
  for (const [n, kg] of [[12, 82.6], [9, 82.3], [5, 82.1], [1, 82.1]]) await api('PUT', `/api/weight/${isoDaysAgo(n)}`, { kg });
  await api('POST', '/api/entries', { day: today, name: 'Oats', amount: 100, unit: 'g', per: { kcal: 372, protein: 13.5, fat: 7, carbs: 60 } });

  // ---- metric until you choose ----
  await page.goto(BASE); await settle();
  await page.click('.fab'); await settle();
  check((await offered()) === 'g,ml,pc,tsp,tbsp,cup,slice,serving', 'metric: no ounces in the unit list');
  await page.goBack(); await settle();
  await tab('goal');
  check((await chosen()) === 'metric' && (await text('.goal .field:has(#g-weight) .unit')) === 'kg', 'the Goal page starts in metric');

  // ---- the switch keeps what is typed in the goal form ----
  await page.fill('#g-kcal', '2100'); await page.fill('#g-weight', '75');
  await page.click('.units [data-v=imperial]'); await settle();
  check((await chosen()) === 'imperial' && (await text('.goal .field:has(#g-weight) .unit')) === 'lb', 'switched: the goal weight is in lb');
  check((await field('#g-weight')) === '165.3' && (await field('#g-kcal')) === '2100', 'the typed goal weight is converted, the rest of the form stays');
  await page.locator('.units').scrollIntoViewIfNeeded(); await shot('50-units');
  await page.click('.units [data-v=metric]'); await settle();
  check((await field('#g-weight')) === '75', 'and back: 75 kg, not 74.98');
  await page.fill('#g-weight', '75.25'); await page.click('.units [data-v=imperial]'); await settle();
  check((await field('#g-weight')) === '165.9', '75.25 kg is 165.9 lb: one decimal in lb');
  await page.click('.units [data-v=metric]'); await settle();
  check((await field('#g-weight')) === '75.25', 'and back: 75.25 kg');
  await page.click('.units [data-v=imperial]'); await settle();
  await page.fill('#g-weight', '900'); await page.click('.goal .primary'); await settle();
  check((await text('.goal .form-error')) === 'Enter a goal weight in lb (45 to 880), or leave it empty.', 'the limits are in lb too');
  await page.fill('#g-weight', '175'); await page.click('.goal .primary'); await settle();
  check((await text('#toast')).includes('Goal saved') && (await goalKg()) === 79.38, 'a goal of 175 lb is stored as 79.38 kg');

  // ---- the server keeps the choice, so it is the same after a reload and on another device ----
  const other = await browser.newPage();
  await other.goto(`${BASE}#/goal`); await other.waitForSelector('.units');
  check((await other.getAttribute('.units [aria-checked=true]', 'data-v')) === 'imperial' && (await other.inputValue('#g-weight')) === '175', 'another browser shows imperial and 175 lb');
  await other.close();

  // ---- body weight ----
  await page.goto(BASE); await settle();
  await page.click('.weight-row');
  check((await page.getAttribute('#w-weight', 'placeholder')) === '181.0' && (await text('.weight-form .unit')) === 'lb', 'the last weigh-in is the placeholder: 181.0 lb');
  await page.fill('#w-weight', '40'); await page.click('.wsave'); await settle();
  check((await text('.weight-form .form-error')) === 'Enter your weight in lb (45 to 880).', '40 lb is refused');
  await page.fill('#w-weight', '180.3'); await page.click('.wsave'); await settle();
  check((await stored()) === 81.78 && (await text('.weight-row .wval')) === '180.3 lb', '180.3 lb stays 180.3, though the 81.78 kg stored are 180.29 lb');
  await page.click('.weight-row');
  check((await field('#w-weight')) === '180.3', 'in its field too');
  await page.fill('#w-weight', '180.4'); await page.click('.wsave'); await settle();
  check((await text('.weight-row .wval')) === '180.4 lb' && (await text('.weight-row .wchange')) === '−0.6 lb since yesterday', 'today: 180.4 lb, −0.6 lb since yesterday');
  check((await stored()) === 81.83, 'stored as 81.83 kg');
  await shot('51-weight');

  // ---- history ----
  await tab('history');
  check((await text('.wc-now')).startsWith('180.4 lb'), 'history: the latest weight in lb');
  check(/^Trend 18\d\.\d lb · −\d\.\d lb a week over the last 13 days$/.test(await text('.wc-readout')), 'trend: ' + await text('.wc-readout'));
  check(/^Goal 175 lb · \d\.\d lb to go · /.test(await text('.wc-goal')), 'goal outlook: ' + await text('.wc-goal'));
  const ticks = await page.$$eval('.wchart text[text-anchor=end]', ts => ts.map(t => Number(t.textContent)).filter(n => n));
  check(ticks.length > 2 && ticks.every(n => n >= 170 && n <= 190), 'the scale is in lb: ' + ticks.join(', '));
  check(await page.$$eval('.wchart text', ts => ts.every(t => t.getBoundingClientRect().left >= t.closest('svg').getBoundingClientRect().left)), 'and its labels fit');
  const box = await page.locator('.wchart svg').boundingBox();
  await page.mouse.move(box.x + 40, box.y + box.height / 2);
  check((await text('.wc-readout')).endsWith(': 182.1 lb · trend 182.1 lb'), 'pointing at the chart reads out lb: ' + await text('.wc-readout'));
  await page.mouse.move(2, 2);
  check(!/\bkg\b/.test(await text('#view')) && !/\bkg\b/.test(await svgText('.wchart svg')) && !/\bkg\b/.test(await page.getAttribute('.wchart svg', 'aria-label')), 'no kg anywhere in History');
  await shot('52-history');

  // ---- food from the database, per ounce ----
  await add();
  check((await offered()) === 'g,ml,oz,fl oz,pc,tsp,tbsp,cup,slice,serving' && (await field('#f-unit')) === 'oz', 'ounces are offered, and oz comes first');
  await page.fill('#f-name', 'chicken breast roasted'); await page.waitForTimeout(400); await settle();
  const CHICKEN = 'Chicken, broilers or fryers, breast, meat only, cooked, roasted';
  check((await text(`#db-list button:has-text("${CHICKEN}")`)).replace(/\s+/g, ' ').endsWith('47 kcal USDA · per oz · P 8.8 · F 1 · C 0'), 'search results are per oz');
  await pick('chicken breast roasted', CHICKEN);
  check((await text('#f-basis [data-v=per]')) === 'Per oz' && (await field('#f-kcal')) === '46.8' && !(await page.locator('#f-weight-row').isVisible()), 'picked: 46.8 kcal per oz, and no question what an oz weighs');
  await page.fill('#f-amount', '4');
  check((await text('#f-preview')) === '4 oz (113.4 g) = 187 kcal · P 35.2 · F 4 · C 0', 'preview: ' + await text('#f-preview'));
  await shot('53-oz');
  await page.selectOption('#f-unit', 'g'); await settle();
  check((await field('#f-kcal')) === '165' && (await field('#f-protein')) === '31', 'in g: the label values, unrounded by the trip through oz');
  await page.selectOption('#f-unit', 'pc'); await settle();
  check((await field('#f-weight')) === '52', 'in pieces: the weight the database has');
  await page.selectOption('#f-unit', 'oz'); await settle();
  check((await field('#f-kcal')) === '46.8', 'and in oz again');
  await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("Chicken") .emacros').innerText()).startsWith('4 oz · P 35.2'), 'the entry says 4 oz');

  // ---- a value you correct in oz goes along to other units ----
  await add(); await pick('chicken', CHICKEN);
  check((await field('#f-amount')) === '4' && (await field('#f-unit')) === 'oz' && (await field('#f-kcal')) === '46.8', 'logged before: comes back in oz');
  await page.fill('#f-kcal', '50'); await page.selectOption('#f-unit', 'g'); await settle();
  check((await field('#f-kcal')) === '176.4', '50 kcal per oz is 176.4 per 100 g');
  await page.goBack(); await settle();

  // ---- pieces of unknown weight, in oz ----
  await add(); await page.selectOption('#f-unit', 'pc'); await page.click('#f-basis [data-v=per]');
  await page.fill('#f-name', 'Flatbread'); await page.fill('#f-kcal', '180'); await page.fill('#f-amount', '1'); await page.click('#f-save'); await settle();
  await add(); await pick('flatb', 'Flatbread'); await page.selectOption('#f-unit', 'oz'); await settle();
  check((await text('#f-weight-label')) === '1 piece weighs' && (await field('#f-kcal')) === '', 'logged in pieces, now in oz: asks what a piece weighs');
  await page.click('#f-save'); await settle();
  check((await text('#form-error')) === 'Enter what 1 piece weighs, or type the values per oz.', 'and says so when you add it');
  await page.fill('#f-weight', '60');
  check((await field('#f-kcal')) === '85', '60 g a piece: 85 kcal per oz');
  await page.goBack(); await settle();

  // ---- scanned products: a drink is per fl oz; the product changes only when you correct it ----
  const scan = async code => { await add(); await page.click('#f-scan'); await page.fill('#scan-code', code); await page.press('#scan-code', 'Enter'); await settle(); };
  const product = async code => (await (await fetch(`${BASE}api/barcode/${code}`, { headers: { 'X-Kcal': '1' } })).json()).food;
  const GIRA = ean('477000000001'), UNKNOWN = ean('477000000005');
  await scan(GIRA);
  check((await field('#f-unit')) === 'fl oz' && (await field('#f-kcal')) === '10.6', 'a scanned drink: per fl oz');
  await page.fill('#f-amount', '12');
  check((await text('#f-preview')).startsWith('12 fl oz (354.9 ml) = 127 kcal'), 'preview: ' + await text('#f-preview'));
  await page.click('#f-save'); await settle();
  check((await product(GIRA)).source === 'off', 'adding it as it is leaves the product alone');
  await scan(GIRA); await page.fill('#f-kcal', '12'); await page.fill('#f-amount', '12'); await page.click('#f-save'); await settle();
  const mine = await product(GIRA);
  check(mine.source === 'mine' && mine.unit === 'ml' && mine.per.kcal === 40.6, `corrected to 12 kcal per fl oz: saved as ${mine.per.kcal} per 100 ${mine.unit}`);
  await scan(UNKNOWN);
  check((await field('#f-unit')) === 'g' && (await text('#f-food-text')).includes('per 100 g'), 'a new product: per 100 g, as its note says');
  await page.goBack(); await settle();

  // ---- a meal photo ----
  await add();
  await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]');
  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.click('#f-meal-shoot')]);
  await chooser.setFiles(path.join(__dirname, '..', 'app', 'static', 'icon-512.png'));
  await page.waitForSelector('#f-food-more:visible'); await settle();
  check((await field('#f-unit')) === 'oz' && / \d+(\.\d)? oz[,.]/.test(await text('#f-food-text')) && !/\d g\b/.test(await text('#f-food-text')), 'a meal photo: weights in oz: ' + await text('#f-food-text'));
  await page.goBack(); await settle();

  // ---- back to metric ----
  await units('metric');
  check((await field('#g-weight')) === '79.38', 'the goal weight in kg: 79.38');
  await page.click('.goal .primary'); await settle();
  check((await goalKg()) === 79.38, 'saving the goal without touching the weight keeps it exactly');
  await tab('day');
  check((await text('.weight-row .wval')) === '81.83 kg', 'the weight is in kg again');
  await page.click('.weight-row'); await page.click('.wsave'); await settle();
  check((await stored()) === 81.83, 'saving it unchanged keeps it exactly too');
  check((await page.locator('.entry:has-text("Chicken") .emacros').innerText()).startsWith('4 oz'), 'an entry logged in oz still says 4 oz');
  await page.click('.entry:has-text("Chicken")'); await settle();
  check((await field('#f-unit')) === 'oz' && (await field('#f-amount')) === '4' && (await field('#f-kcal')) === '46.8', 'and opens in oz');
  await page.goBack(); await settle();
  await page.click('.fab'); await settle();
  check(!(await offered()).includes('oz') && (await field('#f-unit')) === 'g', 'a new entry: g, and no ounces in the list');
  await page.goBack(); await settle();

  // ---- a page left open picks up a change made on another device when you come back to it ----
  await api('PUT', '/api/settings', { units: 'imperial' });
  check((await text('.weight-row .wval')) === '81.83 kg', 'changed elsewhere: the open page still shows kg');
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await settle();
  check((await text('.weight-row .wval')) === '180.4 lb', 'back on the page: lb');
  await units('metric');

  // ---- layout on a small phone ----
  await page.setViewportSize({ width: 340, height: 700 });
  await units('imperial');
  for (const name of ['goal', 'day', 'history']) {
    await tab(name);
    const w = await page.evaluate(() => document.documentElement.scrollWidth);
    check(w <= 340, `no horizontal scroll on ${name} at 340px (${w}px)`);
  }
  await tab('goal'); await page.emulateMedia({ colorScheme: 'dark' });
  await page.waitForSelector('#toast', { state: 'hidden' }); // it covers the switch
  await page.locator('.units .note').scrollIntoViewIfNeeded(); await shot('54-units-dark-narrow');
});
