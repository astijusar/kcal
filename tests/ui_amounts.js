// Amounts: values per 100 g or ml, per piece, tbsp and so on, what the form remembers, logging a
// food again at another amount. Starts with one entry logged today.
require('./browser')(async ({ BASE, page, check, api, isoDaysAgo, shot, text, settle }) => {
  await api('POST', '/api/entries', { day: isoDaysAgo(0), name: 'Chicken wrap', kcal: 600, protein: 38, fat: 21, carbs: 48 });

  // amounts and per-100 values
  await page.goto(BASE); await settle();
  const before = Number((await text('.big')).replace(/,/g, ''));
  await page.click('.fab'); await settle();
  check((await page.getAttribute('#f-basis [data-v=total]', 'aria-checked')) === 'true', 'new entry defaults to whole portion');
  const hint = () => page.getAttribute('#f-amount', 'placeholder');
  check((await hint()) === 'Optional', 'whole portion: the amount is optional');
  await page.click('#f-basis [data-v=per]');
  check((await text('#f-preview')) === 'Enter the amount to work out the totals.', 'per-100 asks for the amount');
  check((await hint()) === 'Required', 'per-100: the amount is required');
  await page.selectOption('#f-unit', 'pc');
  check((await hint()) === 'Required', 'per piece: still required');
  await page.click('#f-basis [data-v=total]');
  check((await hint()) === 'Optional', 'back to whole portion: optional again');
  await page.selectOption('#f-unit', 'g');
  check((await hint()) === 'Optional', 'whole portion in another unit: still optional');
  await page.click('#f-basis [data-v=per]');
  await page.fill('#f-name', 'Oats'); await page.fill('#f-kcal', '389'); await page.fill('#f-protein', '12,5');
  await page.fill('#f-fat', '6.9'); await page.fill('#f-carbs', '66.3');
  await page.click('#f-save'); await settle();
  check((await text('#form-error')) === 'Enter the amount to use values per 100 g.' && await page.locator('#f-amount.invalid').count() === 1, 'per-100 without amount is refused');
  await page.fill('#f-amount', '45');
  check(await page.locator('#form-error').isHidden() && !(await page.locator('#f-amount.invalid').count()), 'typing the amount clears the error');
  check((await text('#f-preview')) === '45 g = 175 kcal · P 5.6 · F 3.1 · C 29.8', 'preview shows totals for 45 g');
  await shot('14-per100');
  await page.click('#f-save'); await settle();
  const oatsRow = page.locator('.entry:has-text("Oats")');
  check((await oatsRow.locator('.emacros').innerText()) === '45 g · P 5.6 · F 3.1 · C 29.8' && (await oatsRow.locator('.ekcal').innerText()).startsWith('175'), 'entry row shows amount and worked-out totals');
  check(Number((await text('.big')).replace(/,/g, '')) === before + 175, 'day total adds 175');

  // per-100 is remembered; re-logging a food with an amount scales with a new amount
  await page.click('.fab'); await settle();
  check((await page.getAttribute('#f-basis [data-v=per]', 'aria-checked')) === 'true', 'per-100 remembered for the next entry');
  check((await hint()) === 'Required', '... and so is that it needs an amount');
  await page.click('#suggest-list button:has-text("Oats")');
  check((await page.inputValue('#f-amount')) === '45' && (await page.inputValue('#f-kcal')) === '389', 'tapping Oats fills per-100 values and the amount');
  await page.fill('#f-amount', '60');
  check((await text('#f-preview')).startsWith('60 g = 233 kcal'), 'new amount rescales the totals');
  await page.click('#f-save'); await settle();

  // whole portion with an amount, then re-logged at a different amount: scales via per 100 g
  await page.click('.fab'); await settle();
  await page.click('#f-basis [data-v=total]');
  check(await page.locator('#f-preview').isHidden(), 'no preview for whole portion');
  await page.fill('#f-name', 'Burrito'); await page.fill('#f-amount', '250'); await page.fill('#f-kcal', '540'); await page.fill('#f-protein', '38');
  await page.click('#f-save'); await settle();
  await page.click('.fab'); await settle();
  await page.click('#suggest-list button:has-text("Burrito")');
  check((await page.getAttribute('#f-basis [data-v=per]', 'aria-checked')) === 'true' && (await page.inputValue('#f-kcal')) === '216', 'whole-portion food re-logs per 100 g (216)');
  await page.fill('#f-amount', '300');
  check((await text('#f-preview')).startsWith('300 g = 648 kcal'), 'burrito at 300 g = 648 kcal');
  // ml
  await page.selectOption('#f-unit', 'ml');
  check((await text('#f-basis [data-v=per]')) === 'Per 100 ml' && (await text('#f-preview')).startsWith('300 ml'), 'ml relabels per 100 ml');
  await page.goBack(); await settle();

  // editing shows an entry the way it was typed in
  await page.click('.entry:has-text("Burrito")'); await settle();
  check((await page.getAttribute('#f-basis [data-v=total]', 'aria-checked')) === 'true' && (await page.inputValue('#f-kcal')) === '540' && (await page.inputValue('#f-amount')) === '250', 'edit keeps whole-portion values');
  await page.goBack(); await settle();
  await page.locator('.entry:has-text("Oats")').first().click(); await settle();
  check((await page.getAttribute('#f-basis [data-v=per]', 'aria-checked')) === 'true' && (await page.inputValue('#f-kcal')) === '389', 'edit keeps per-100 values');
  await page.fill('#f-amount', '50'); await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("Oats") .emacros').first().innerText()).startsWith('50 g'), 'edited amount saved');

  // delete + undo of a per-100 entry keeps its per-100 values
  await page.locator('.entry:has-text("Oats")').first().click(); await settle();
  await page.click('#f-delete'); await settle();
  await page.click('#toast button'); await page.waitForTimeout(500);
  await page.locator('.entry:has-text("Oats")').first().click(); await settle();
  check((await page.inputValue('#f-kcal')) === '389' && (await page.inputValue('#f-amount')) === '50', 'undo restores per-100 entry exactly');
  await shot('15-edit-per100');
  await page.goBack(); await settle();
  await shot('16-day-with-amounts');

  // count units: per piece, labels follow the amount (1 pc, 2 pcs)
  const unitText = () => page.$eval('#f-unit', s => s.selectedOptions[0].textContent);
  await page.click('.fab'); await settle();
  check((await page.inputValue('#f-unit')) === 'g', 'unit select starts on the remembered g');
  await page.selectOption('#f-unit', 'pc');
  check((await text('#f-basis [data-v=per]')) === 'Per piece', 'pieces relabel the basis: Per piece');
  await page.click('#f-basis [data-v=per]');
  await page.fill('#f-name', 'Egg'); await page.fill('#f-amount', '1');
  check((await unitText()) === 'pc', 'amount 1 reads "pc"');
  await page.fill('#f-amount', '2');
  check((await unitText()) === 'pcs', 'amount 2 reads "pcs"');
  await page.fill('#f-kcal', '72'); await page.fill('#f-protein', '6,3'); await page.fill('#f-fat', '4.8'); await page.fill('#f-carbs', '0.4');
  check((await text('#f-preview')) === '2 pcs = 144 kcal · P 12.6 · F 9.6 · C 0.8', 'preview for 2 eggs');
  await shot('17-pieces');
  await page.click('#f-save'); await settle();
  const eggRow = page.locator('.entry:has-text("Egg")');
  check((await eggRow.locator('.emacros').innerText()) === '2 pcs · P 12.6 · F 9.6 · C 0.8' && (await eggRow.locator('.ekcal').innerText()).startsWith('144'), 'egg row: 2 pcs, 144 kcal');

  // re-log scales by count; unit and basis are remembered
  await page.click('.fab'); await settle();
  check((await page.inputValue('#f-unit')) === 'pc' && (await page.getAttribute('#f-basis [data-v=per]', 'aria-checked')) === 'true', 'pieces and per piece remembered');
  check((await page.locator('#suggest-list button:has-text("Egg") .smacros').innerText()).startsWith('2 pcs · '), 'recent list shows 2 pcs');
  await page.click('#suggest-list button:has-text("Egg")');
  check((await page.inputValue('#f-amount')) === '2' && (await page.inputValue('#f-kcal')) === '72', 're-log fills per piece');
  await page.fill('#f-amount', '3');
  check((await text('#f-preview')).startsWith('3 pcs = 216 kcal'), '3 eggs = 216 kcal');
  await page.goBack(); await settle();

  // whole portion in tbsp, with a decimal comma
  await page.click('.fab'); await settle();
  await page.click('#f-basis [data-v=total]');
  await page.fill('#f-name', 'Olive oil'); await page.fill('#f-amount', '1,5'); await page.selectOption('#f-unit', 'tbsp');
  await page.fill('#f-kcal', '179'); await page.fill('#f-fat', '20');
  await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("Olive oil") .emacros').innerText()) === '1.5 tbsp · P 0 · F 20 · C 0', 'oil row: 1.5 tbsp');
  // ... and re-logged per tbsp
  await page.click('.fab'); await settle();
  await page.click('#suggest-list button:has-text("Olive oil")');
  check((await page.inputValue('#f-unit')) === 'tbsp' && (await text('#f-basis [data-v=per]')) === 'Per tbsp' && (await page.inputValue('#f-kcal')) === '119.3', 'oil re-logs per tbsp (119.3)');
  // quarter cup: two decimals, singular label
  await page.selectOption('#f-unit', 'cup'); await page.fill('#f-amount', '0.25'); await page.fill('#f-kcal', '685');
  check((await unitText()) === 'cup' && (await text('#f-preview')).startsWith('0.25 cup = 171 kcal'), '0.25 cup = 171 kcal');
  await page.fill('#f-name', 'Rice'); await page.click('#f-save'); await settle();
  check((await page.locator('.entry:has-text("Rice") .emacros').innerText()).startsWith('0.25 cup · '), 'rice row: 0.25 cup');
  await page.locator('.entry:has-text("Rice")').click(); await settle();
  check((await page.inputValue('#f-amount')) === '0.25' && (await page.inputValue('#f-unit')) === 'cup' && (await page.inputValue('#f-kcal')) === '685', 'edit shows 0.25 cup, 685 per cup');
  await page.goBack(); await settle();
});
