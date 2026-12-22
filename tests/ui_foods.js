// Filling the form from somewhere else: barcodes, Open Food Facts, the food database, photos read
// by Claude (fakes of both), the scanner with a fake camera. Starts from nothing.
require('./browser')(async ({ BASE, OUT, browser, page, errors, watchErrors, check, ean, shot, text, field, settle }) => {
  // ---- food database ----
  const JELLIES = ean('477000000008'), NAME_ONLY = ean('477000000002'), BANANA = ean('477000000006');
  await page.goto(BASE); await settle();

  // a barcode typed by hand (headless Chromium has no BarcodeDetector)
  await page.click('.fab'); await settle();
  check(await page.locator('#f-scan').isVisible(), 'scan button on a new entry');
  await page.click('#f-scan'); await settle();
  check(await page.locator('#scanner').isVisible(), 'scanner opens');
  check((await text('#scan-status')).includes("can't read barcodes") && (await page.getAttribute('#scan-code', 'placeholder')) === 'Barcode number', 'no BarcodeDetector: type the number');
  await shot('20-scanner-typed');
  await page.goBack(); await settle();
  check(!(await page.locator('#scanner').isVisible()) && await page.locator('#sheet.open').isVisible(), 'Back closes the scanner, not the sheet');
  await page.click('#f-scan'); await settle();
  await page.fill('#scan-code', '4770000000085'); await page.press('#scan-code', 'Enter'); await settle();
  check((await text('#scan-status')).includes("last digit doesn't fit"), 'wrong check digit explained');
  await page.fill('#scan-code', JELLIES); await page.click('#scan-form button'); await settle();
  check(!(await page.locator('#scanner').isVisible()) && await page.locator('#sheet.open').isVisible(), 'scanner closes on a hit, sheet stays');
  check((await field('#f-name')) === 'Fruit jellies', 'name from Open Food Facts');
  check((await text('#f-food-text')) === `Testini · Open Food Facts · ${JELLIES}`, 'chip: brand, source, barcode');
  check((await field('#f-kcal')) === '310' && (await field('#f-fat')) === '0.3' && (await field('#f-carbs')) === '76.5', 'label values per 100 g');
  check((await text('#f-basis [aria-checked=true]')).includes('100 g'), 'values per 100 g');
  await page.fill('#f-amount', '30'); await settle();
  check((await text('#f-preview')).includes('93 kcal'), 'preview: 30 g = 93 kcal');
  await shot('21-scanned');
  // in pieces: the weight field appears and per-piece values follow it
  await page.selectOption('#f-unit', 'pc'); await page.fill('#f-amount', '3'); await settle();
  check(await page.locator('#f-weight-row').isVisible() && (await text('#f-weight-label')) === '1 piece weighs', 'weight field for pieces');
  check((await field('#f-kcal')) === '', 'unknown weight: no per-piece values yet');
  await page.click('#f-save'); await settle();
  check((await text('#form-error')) === 'Enter what 1 piece weighs, or type the values for one.', 'asks for the piece weight');
  await page.fill('#f-weight', '9'); await settle();
  check((await field('#f-kcal')) === '27.9', 'per piece: 9 g worth');
  check((await text('#f-preview')).startsWith('3 pcs (27 g) = 84 kcal'), 'preview shows the grams');
  await shot('22-pieces');
  await page.click('#f-save'); await settle();
  check((await text('#toast')) === 'Added Fruit jellies', 'added from the scan');
  check((await page.locator('.entry:has-text("Fruit jellies") .emacros').innerText()).startsWith('3 pcs'), 'logged as 3 pieces');
  const jellies = await page.evaluate(code => fetch(`/api/barcode/${code}`, { headers: { 'X-Kcal': '1' } }).then(r => r.json()), JELLIES);
  check(jellies.food.source === 'mine' && jellies.food.portions.pc === 9 && jellies.food.per.kcal === 310, 'piece weight saved with the product');

  // OFF has a name but no values: type them once, the next scan knows them
  await page.click('.fab'); await settle();
  await page.click('#f-scan'); await page.fill('#scan-code', NAME_ONLY); await page.press('#scan-code', 'Enter'); await settle();
  check((await field('#f-name')) === 'Riešutų batonėlis', 'name hint from Open Food Facts');
  check((await text('#f-food-text')).includes('is new to kcal'), 'new product explained');
  await shot('23-new-product');
  await page.fill('#f-amount', '50'); await page.fill('#f-kcal', '512'); await page.fill('#f-protein', '7'); await page.fill('#f-fat', '28'); await page.fill('#f-carbs', '57');
  await page.click('#f-save'); await settle();
  check((await text('#toast')) === 'Added Riešutų batonėlis; product saved', 'new product saved');
  await page.click('.fab'); await settle();
  await page.click('#f-scan'); await page.fill('#scan-code', NAME_ONLY); await page.press('#scan-code', 'Enter'); await settle();
  check((await field('#f-kcal')) === '512' && (await field('#f-fat')) === '28', 'second scan: your values');
  check((await text('#f-food-text')).startsWith('Testini Bars · Your saved product'), 'chip: your saved product');
  await page.goBack(); await settle();

  // a database search result, with portion weights
  await page.evaluate(code => fetch(`/api/barcode/${code}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'Bananas, raw', unit: 'g', per: { kcal: 89, protein: 1.1, fat: 0.3, carbs: 22.8 }, portions: { pc: 118, cup: 225 } }) }), BANANA);
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'banan'); await settle();
  check(await page.locator('#suggest-db').isVisible() && !(await page.locator('#suggest-logged').isVisible()), 'only the database group when nothing was logged');
  await shot('24-db-search');
  await page.click('#db-list button:has-text("Bananas, raw")'); await settle();
  check((await field('#f-kcal')) === '89' && (await field('#f-name')) === 'Bananas, raw', 'database food per 100 g');
  check((await field('#f-amount')) === '' && (await page.getAttribute('#f-amount', 'placeholder')) === 'Required', 'a picked food needs an amount, and the empty field says so');
  await page.selectOption('#f-unit', 'pc'); await settle();
  check((await field('#f-weight')) === '118' && (await field('#f-kcal')) === '105', 'known weight: one banana = 105 kcal');
  await page.fill('#f-amount', '2'); await settle();
  check((await text('#f-preview')).startsWith('2 pcs (236 g) = 210 kcal'), 'two bananas');
  await page.selectOption('#f-unit', 'g'); await page.fill('#f-kcal', '90'); await page.selectOption('#f-unit', 'pc'); await settle();
  check((await field('#f-kcal')) === '106.2', 'an edited label value carries over to pieces');
  await page.selectOption('#f-unit', 'g'); await settle();
  check((await field('#f-kcal')) === '90', '... and back');
  await page.click('#f-food-clear'); await settle();
  check(!(await page.locator('#f-food').isVisible()) && (await field('#f-kcal')) === '90', 'clearing the food keeps the values');
  await page.selectOption('#f-unit', 'pc'); await settle();
  check(!(await page.locator('#f-weight-row').isVisible()), 'no weight field without a food');
  await page.goBack(); await settle();

  // ---- photos read by Claude (a fake one): a label, a label for an unknown barcode, a meal ----
  const PHOTO = require('path').join(__dirname, '..', 'app', 'static', 'icon-512.png');
  const photoDone = async () => {
    await page.waitForFunction(() => !document.querySelector('#f-photo-btn').disabled, null, { timeout: 5000 });
    await settle();
  };
  // A meal goes through the details panel (details typed when given), then Take photo.
  const takePhoto = async (kind, details) => {
    await page.click('#f-photo-btn');
    let trigger = `#photo-menu [data-kind=${kind}]`;
    if (kind === 'meal') {
      await page.click(trigger);
      if (details !== undefined) await page.fill('#f-details', details);
      trigger = '#f-meal-shoot';
    }
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.click(trigger)]);
    await chooser.setFiles(PHOTO);
    await photoDone();
  };
  await page.click('.fab'); await settle();
  await page.click('#f-photo-btn');
  check(await page.locator('#photo-menu').isVisible(), 'photo menu: label or meal');
  check((await text('#photo-menu')).startsWith('Photos are sent to Anthropic'), 'the menu first says where photos go');
  await shot('26-photo-menu');
  await page.click('#f-photo-btn'); // closes it again
  check(!(await page.locator('#photo-menu').isVisible()), 'photo button toggles the menu');
  await takePhoto('label');
  check((await field('#f-name')) === 'Frozen pizza' && (await field('#f-kcal')) === '250' && (await field('#f-protein')) === '10.4', 'label photo fills name and values per 100 g');
  check((await text('#f-food-text')).startsWith('Read from the label photo'), 'chip says it came from the photo');
  await page.selectOption('#f-unit', 'serving'); await page.fill('#f-amount', '1'); await settle();
  check((await field('#f-weight')) === '300' && (await text('#f-preview')).startsWith('1 serving (300 g) = 750 kcal'), 'serving size from the label');
  await shot('27-label-photo');
  await page.goBack(); await settle();

  // scan an unknown barcode, photograph its label, add: the values are saved for that barcode
  const UNKNOWN = ean('477000000005');
  await page.click('.fab'); await settle();
  await page.click('#f-scan'); await page.fill('#scan-code', UNKNOWN); await page.press('#scan-code', 'Enter'); await settle();
  await page.fill('#f-name', 'Šaldyta pica');
  await takePhoto('label');
  check((await field('#f-name')) === 'Šaldyta pica', 'a typed name wins over the label name');
  check((await text('#f-food-text')).includes(`Adding saves them for ${UNKNOWN}`), 'label + scanned barcode: will be saved');
  await page.fill('#f-amount', '160'); await page.click('#f-save'); await settle();
  check((await text('#toast')) === 'Added Šaldyta pica; product saved', 'added, product saved');
  const pizza = await page.evaluate(code => fetch(`/api/barcode/${code}`, { headers: { 'X-Kcal': '1' } }).then(r => r.json()), UNKNOWN);
  check(pizza.food && pizza.food.per.kcal === 250 && pizza.food.portions.serving === 300, 'barcode now has the label values and serving');

  // a meal: whole-portion totals from the estimate, the breakdown in the chip; the typed name is the hint
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'Spaghetti');
  await takePhoto('meal');
  check((await field('#f-name')) === 'Spaghetti' && (await field('#f-amount')) === '430' && (await field('#f-kcal')) === '703', 'meal estimate: 430 g, 703 kcal (the items summed)');
  check((await text('#f-basis [aria-checked=true]')) === 'Whole portion', 'meal values are for the whole portion');
  check((await text('#f-food-text')).startsWith('Estimate (medium confidence): Spaghetti, cooked 250 g'), 'chip shows the breakdown');
  check((await text('#f-food-text')).includes('(name: Spaghetti; details: -)'), 'the typed name went to Claude, no details');
  await shot('28-meal-photo');
  await page.click('#f-save'); await settle();
  check((await text('#toast')) === 'Added Spaghetti', 'meal added');

  // details for Claude: typed before the photo, then "Tell Claude more" re-estimates the same photo
  await page.click('.fab'); await settle();
  await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]');
  check(await page.locator('#meal-panel').isVisible() && !(await page.locator('#photo-menu').isVisible()), 'Meal opens the details panel');
  check((await text('#f-meal-shoot')) === 'Take photo' && !(await page.locator('#f-meal-again').isVisible()), 'no photo yet: only Take photo');
  check(await page.evaluate(() => (document.activeElement.id === 'f-details') === matchMedia('(pointer: fine)').matches),
    'details box focused only with a mouse (no keyboard popping up on a phone)');
  await page.fill('#f-details', '2 eggs  fried in butter\nI ate half');
  await shot('29-meal-details');
  await page.click('#f-photo-btn');
  check(!(await page.locator('#meal-panel').isVisible()), 'photo button closes the details panel');
  await takePhoto('meal');  // the details typed earlier are still there
  check(!(await page.locator('#meal-panel').isVisible()), 'details panel closes once the photo is taken');
  check((await field('#f-name')) === 'Spaghetti bolognese with parmesan', 'no typed name: the estimate names it');
  check((await text('#f-food-text')).includes('(name: -; details: 2 eggs fried in butter; I ate half)'), 'details went to Claude, lines joined');
  check(await page.locator('#f-food-more').isVisible(), 'chip offers Tell Claude more');
  await page.click('#f-food-more'); await settle();
  check(await page.locator('#meal-panel').isVisible() && (await field('#f-details')).startsWith('2 eggs'), 'Tell Claude more: details kept');
  check(await page.locator('#f-meal-again').isVisible() && (await text('#f-meal-shoot')) === 'New photo', 'Estimate again offered, Take photo becomes New photo');
  await shot('30-tell-more');
  await page.fill('#f-details', 'only 100 g of pasta');
  await page.click('#f-meal-again'); await photoDone();
  check((await text('#f-food-text')).includes('(name: -; details: only 100 g of pasta)'), "re-estimate: new details, the estimate's own name not sent back");
  await page.fill('#f-name', 'Carbonara');
  await page.click('#f-food-more'); await page.click('#f-meal-again'); await photoDone();
  check((await field('#f-name')) === 'Carbonara' && (await text('#f-food-text')).includes('(name: Carbonara;'), 'a name typed later goes to Claude and stays');
  await page.click('#f-food-clear'); await settle();
  await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]');
  check(!(await page.locator('#f-meal-again').isVisible()), 'clearing the chip forgets the photo');
  await page.goBack(); await settle();
  await page.click('.fab'); await settle();
  await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]');
  check((await field('#f-details')) === '' && !(await page.locator('#f-meal-again').isVisible()), 'a new entry starts with no details and no photo');
  await page.goBack(); await settle();
  // a failure shows up as a form error
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'fail');
  const errorsBefore = errors.length;
  await takePhoto('meal');
  const httpErrors = errors.splice(errorsBefore).filter(e => !/status of 502/.test(e)); // the 502 is the point here
  errors.push(...httpErrors);
  check(/^Couldn't read the photo: .*something went wrong\.$/.test(await text('#form-error')), 'why a photo failed is shown');
  check(!(await page.locator('#f-food').isVisible()), 'no chip left after a failed photo');
  await page.fill('#f-name', '');
  await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]');
  await page.click('#f-meal-again'); await photoDone();
  check((await field('#f-kcal')) === '703' && (await page.locator('#form-error').isHidden()), 'after a failure, Estimate again retries the same photo');
  await page.goBack(); await settle();
  await page.locator('.entry').first().click(); await settle();
  check(!(await page.locator('#f-photo-btn').isVisible()) && !(await page.locator('#f-scan').isVisible()), 'no scan or photo buttons when editing');
  await page.goBack(); await settle();

  // the camera path, with a stubbed BarcodeDetector that "sees" a code once window.seeCode is set
  const camCtx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await camCtx.addInitScript(code => {
    let frames = 0;
    window.BarcodeDetector = class {
      static async getSupportedFormats() { return ['ean_13', 'qr_code']; }
      async detect() { frames += 1; return window.seeCode && frames >= 3 ? [{ rawValue: code, format: 'ean_13' }] : []; }
    };
  }, JELLIES);
  const cam = await camCtx.newPage();
  watchErrors(cam);
  await cam.goto(BASE); await cam.waitForTimeout(350);
  await cam.click('.fab'); await cam.waitForTimeout(350);
  await cam.click('#f-scan'); await cam.waitForTimeout(800);
  check((await cam.innerText('#scan-status')) === 'Point the camera at the barcode.', 'camera running');
  await cam.screenshot({ path: `${OUT}/25-scanner-camera.png` });
  await cam.evaluate(() => { window.seeCode = true; });
  await cam.waitForFunction(() => document.querySelector('#scanner').hidden, null, { timeout: 5000 }).catch(() => {});
  check((await cam.inputValue('#f-name')) === 'Fruit jellies' && (await cam.inputValue('#f-kcal')) === '310', 'camera scan fills the form');
  check(await cam.evaluate(() => document.querySelector('#scan-video').srcObject === null), 'camera released after the scan');
  await camCtx.close();
});
