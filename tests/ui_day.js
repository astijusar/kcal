// The day view and the plain entry form: setting a goal, logging, searching, editing, deleting and
// undoing, other days, the list in History. Starts from nothing.
require('./browser')(async ({ BASE, page, check, shot, text, field, settle }) => {
  await page.goto(BASE); await settle();
  check((await text('.date-title')) === 'Today', 'day view opens on Today');
  check(await page.locator('.set-goal').isVisible(), 'no goal yet: "Set a goal" link shown');
  await shot('01-empty');

  // goal
  await page.click('.tabs a[data-tab=goal]'); await settle();
  const labels = await page.locator('.goal .field > span:first-child').allInnerTexts();
  check(labels.map(l => l.replace(/\s+/g, ' ')).join(', ') === 'Calories, Protein (optional), Fat (optional), Carbs (optional), Goal weight (optional)', 'goal page: all but the calories are optional');
  await page.fill('#g-kcal', '2000'); await page.click('.goal .primary'); await settle();
  check((await text('#toast')).includes('Goal saved') && (await field('#g-protein')) === '', 'a goal with only calories is saved');
  await page.fill('#g-kcal', '2200'); await page.fill('#g-protein', '160'); await page.fill('#g-fat', '70'); await page.fill('#g-carbs', '230');
  check((await text('.macro-sum')).includes('2,190') && (await text('.macro-sum')).includes('matches'), 'macro sum: 2,190 kcal matches');
  await page.fill('#g-carbs', '300');
  check((await text('.macro-sum')).includes('over'), 'macro sum flags mismatch');
  await page.fill('#g-carbs', '230');
  await shot('02-goal');
  await page.click('.goal .primary'); await settle();
  check((await text('#toast')).includes('Goal saved'), 'goal saved toast');
  check((await text('.pagehead p')).startsWith('Current goal since'), 'goal page shows since-date');
  check(/^About\s+kcal \d+\.\d+\.\d+ · Source code/i.test(await text('.about')) && !(await page.locator('.signout').count()), 'About block; no "Sign out" without a login');

  // add first entry by typing, decimal comma
  await page.click('.tabs a[data-tab=day]'); await settle();
  check((await text('.kcal-row')).includes('/ 2,200'), 'day shows goal 2,200');
  await page.click('.fab'); await settle();
  check(await page.locator('#sheet.open').isVisible(), 'add sheet opens');
  check((await text('#suggest')).includes('Foods you log show up here'), 'empty recent hint');
  check(!(await page.locator('#f-delete').isVisible()), 'no Delete button on a new entry');
  await shot('03-add-empty');
  await page.fill('#f-name', 'Greek yogurt'); await page.fill('#f-kcal', '180'); await page.fill('#f-protein', '12,5'); await page.fill('#f-fat', '5'); await page.fill('#f-carbs', '12');
  await page.click('#f-save'); await settle();
  check(!(await page.locator('#sheet.open').count()), 'sheet closes after add');
  check((await page.locator('.entry').count()) === 1, 'one entry listed');
  check((await text('.entry .emacros')) === 'P 12.5 · F 5 · C 12', 'entry macros shown with decimal');

  // second entry with Enter key navigation
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'Chicken wrap'); await page.press('#f-name', 'Enter');
  check(await page.evaluate(() => document.activeElement.id === 'f-amount'), 'Enter moves to amount');
  await page.fill('#f-kcal', '540'); await page.fill('#f-protein', '38'); await page.fill('#f-fat', '21'); await page.fill('#f-carbs', '48');
  await page.press('#f-carbs', 'Enter'); await settle();
  check((await page.locator('.entry').count()) === 2, 'Enter on last field saves');

  // re-log from Recent in two taps
  await page.click('.fab'); await settle();
  const recent = await page.locator('#suggest-list button').allInnerTexts();
  check(recent.length === 2 && recent[0].startsWith('Chicken wrap'), 'recent list, newest first');
  await shot('04-add-recent');
  await page.click('#suggest-list button:has-text("Greek yogurt")');
  check((await page.inputValue('#f-kcal')) === '180' && (await page.inputValue('#f-protein')) === '12.5', 'tapping a recent food fills the form');
  await page.click('#f-save'); await settle();
  check((await text('.big')) === '900', 'totals 900 after re-log');

  // search
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'chi'); await page.waitForTimeout(400);
  const found = await page.locator('#suggest-list button').allInnerTexts();
  check(found.length === 1 && found[0].startsWith('Chicken wrap'), 'search "chi" finds Chicken wrap');
  check((await page.locator('#suggest-title').textContent()) === 'Logged before', 'search heading');
  await page.fill('#f-name', 'pizza'); await page.waitForTimeout(400);
  check((await page.locator('#suggest-title').textContent()) === 'No matches', 'no-match state');
  await page.fill('#f-name', 'gre'); await page.waitForTimeout(400);
  const yog = await page.locator('#suggest-list button').allInnerTexts();
  check(yog[0].includes('logged 2×'), 'uses count shown');
  await shot('05-search');
  // validation
  await page.fill('#f-name', 'Mystery'); await page.waitForTimeout(400); await page.click('#f-save'); await settle();
  check((await text('#form-error')) === 'Calories are required.', 'kcal required message');
  await page.fill('#f-kcal', '12a'); await page.click('#f-save'); await settle();
  check((await text('#form-error')).startsWith('Use plain numbers'), 'bad number message');
  // back button closes the sheet
  await page.goBack(); await settle();
  check(!(await page.locator('#sheet.open').count()) && page.url().endsWith('#/day'), 'back button closes sheet, stays on day');

  // edit
  await page.click('.entry:has-text("Chicken wrap")'); await settle();
  check((await text('#sheet-title')).startsWith('Edit entry') && (await page.inputValue('#f-kcal')) === '540', 'edit sheet prefilled');
  check(await page.locator('#f-delete').isVisible() && !(await page.locator('#suggest').isVisible()), 'edit sheet: Delete shown, suggestions hidden');
  await shot('06-edit');
  await page.fill('#f-kcal', '600'); await page.click('#f-save'); await settle();
  check((await text('.big')) === '960', 'edit saved: 960');

  // delete + undo
  await page.click('.entry:has-text("Chicken wrap")'); await settle();
  await page.click('#f-delete'); await settle();
  check((await page.locator('.entry').count()) === 2 && (await text('.big')) === '360', 'deleted: 360');
  check((await text('#toast')).includes('Undo'), 'undo offered');
  await shot('07-deleted-toast');
  await page.click('#toast button'); await page.waitForTimeout(500);
  const names = await page.locator('.entry .ename').allInnerTexts();
  check(names.join('|') === 'Greek yogurt|Chicken wrap|Greek yogurt' && (await text('.big')) === '960', 'undo restores in original place');

  // over goal
  await page.click('.fab'); await settle();
  await page.fill('#f-name', 'Pizza'); await page.fill('#f-kcal', '1500'); await page.click('#f-save'); await settle();
  check((await page.locator('.summary.over').count()) === 1 && (await text('.left')) === '260 over', 'over goal shown: 260 over');
  await shot('08-over');

  // previous day + quick add without name
  await page.click('[aria-label="Previous day"]'); await settle();
  check((await text('.date-title')) === 'Yesterday' && (await page.locator('.today-link').count()) === 1, 'previous day is Yesterday, back-to-today shown');
  await page.click('.fab'); await settle();
  await page.fill('#f-kcal', '300'); await page.click('#f-save'); await settle();
  check((await text('.entry .ename')) === 'Quick add', 'nameless entry shows as Quick add');
  await shot('09-yesterday');
  await page.click('.today-link'); await settle();
  check((await text('.date-title')) === 'Today', 'back to today');
  await page.click('.fab'); await settle();
  const rec2 = await page.locator('#suggest-list button').allInnerTexts();
  check(!rec2.some(t => t.startsWith('Quick add')), 'quick add not in recent foods');
  await page.goBack(); await settle();

  // history
  await page.click('.tabs a[data-tab=history]'); await settle();
  const rows = await page.locator('.hrow').allInnerTexts();
  check(rows.length === 2 && rows[0].startsWith('Today') && rows[1].startsWith('Yesterday'), 'history: Today, Yesterday');
  check((await page.locator('.hrow.over').count()) === 1, 'history flags over day');
  check(!(await page.locator('.more').isVisible()), 'no "Show older days" when everything fits');
  check(!(await page.locator('#toast').isVisible()) || (await page.locator('#toast.show').count()) === 1, 'hidden toast is not visible');
  await shot('10-history');
  await page.click('.hrow:has-text("Yesterday")'); await settle();
  check((await text('.date-title')) === 'Yesterday', 'history row opens that day');
  await page.goBack(); await settle();
  check((await page.locator('.hrow').count()) === 2, 'back returns to history');
});
