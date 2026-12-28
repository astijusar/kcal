// Weigh-ins, copying from another day, History's weeks and weight chart, the goal weight, then the
// layout, dark mode and a small phone. Starts with a goal, two entries today and one yesterday.
require('./browser')(async ({ BASE, page, check, api, isoDaysAgo, shot, text, svgText, settle }) => {
  const [today, yesterday] = [isoDaysAgo(0), isoDaysAgo(1)];
  await api('PUT', '/api/goal', { from: today, kcal: 2200, protein: 160, fat: 70, carbs: 230 });
  await api('POST', '/api/entries', { day: today, name: 'Greek yogurt', kcal: 180, protein: 12.5, fat: 5, carbs: 12 });
  await api('POST', '/api/entries', { day: today, name: 'Pizza', kcal: 1500 });
  await api('POST', '/api/entries', { day: yesterday, kcal: 300 });

  // ---- weight on the day view ----
  const bigNum = async () => Number((await text('.big')).replace(/,/g, ''));
  await page.goto(BASE); await settle();
  check((await text('.weight-row')).includes('Add'), 'no weight yet: the row offers Add');
  await page.click('.weight-row'); await settle();
  check(await page.evaluate(() => document.activeElement.id === 'w-weight') && (await text('.weight-form .field span')) === 'Weight today', 'weight field opens, focused');
  await page.fill('#w-weight', '5'); await page.click('.wsave'); await settle();
  check((await text('.weight-form .form-error')) === 'Enter your weight in kg (20 to 400).', 'a weight out of range is refused');
  await page.click('.wcancel'); await settle();
  check((await text('.weight-row')).includes('Add'), 'cancel brings the row back');
  await page.click('[aria-label="Previous day"]'); await settle();
  await page.click('.weight-row'); await page.fill('#w-weight', '75.1'); await page.press('#w-weight', 'Enter'); await settle();
  check((await text('.weight-row .wval')) === '75.1 kg', 'yesterday: 75.1 kg (Enter saves)');
  await page.click('.today-link'); await settle();
  await page.click('.weight-row');
  check((await page.getAttribute('#w-weight', 'placeholder')) === '75.1', 'the last weigh-in is the placeholder');
  await page.fill('#w-weight', '74,4'); await page.click('.wsave'); await settle();
  check((await text('#toast')) === 'Weight saved', 'weight saved toast');
  check((await text('.weight-row .wval')) === '74.4 kg' && (await text('.weight-row .wchange')) === '−0.7 kg since yesterday', 'today: 74.4 kg, −0.7 kg since yesterday');
  await shot('31-weight');
  await page.click('.weight-row'); await page.click('.wremove'); await settle();
  check((await text('.weight-row')).includes('Add') && (await text('#toast')).includes('Undo'), 'weigh-in removed, undo offered');
  await page.click('#toast button'); await settle();
  check((await text('.weight-row .wval')) === '74.4 kg', 'undo brings the weigh-in back');

  // ---- copy entries from another day ----
  // two meals logged three days ago, hours apart (created_at set through the API)
  const d3 = isoDaysAgo(3);
  await page.evaluate(async day => {
    const at = (h, m) => { const d = new Date(`${day}T00:00:00`); d.setHours(h, m); return d.toISOString(); };
    const post = b => fetch('/api/entries', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ day, ...b }) });
    await post({ name: 'Salmon', amount: 150, unit: 'g', per: { kcal: 200, protein: 20, fat: 13 }, created_at: at(12, 5) });
    await post({ name: 'Potatoes', amount: 250, unit: 'g', per: { kcal: 80, protein: 2, carbs: 17 }, created_at: at(12, 6) });
    await post({ name: 'Butter', amount: 1, unit: 'tsp', per: { kcal: 35, fat: 4 }, created_at: at(12, 7) });
    await post({ name: 'Orange juice', amount: 200, unit: 'ml', per: { kcal: 45, carbs: 10 }, created_at: at(19, 40) });
  }, d3);
  await page.goto(BASE); await settle();
  const totalBefore = await bigNum();
  const entriesBefore = await page.locator('.entry').count();
  await page.click('.copy-link'); await settle();
  check(await page.locator('#copy.open').isVisible() && (await text('#copy-to')).startsWith('To today'), 'copy sheet opens for today');
  check((await text('#copy-src-title')) === 'Yesterday' && (await page.locator('#copy-list .copy-item').count()) === 1, 'it starts on the latest day before: yesterday');
  check(await page.locator('#copy-save').isDisabled() && (await text('#copy-save')) === 'Pick entries to copy', 'nothing picked yet');
  check(await page.locator('#copy-newer').isDisabled(), 'no later day than yesterday (today is the target)');
  await page.click('#copy-older'); await settle();
  const heads = await page.locator('#copy-list .copy-ghead').allInnerTexts();
  check(heads.length === 2 && heads[0].includes('Added 12:05') && heads[0].includes('3 entries') && heads[1].includes('Added 19:40'), 'entries logged together form groups: 12:05 (3), 19:40 (1)');
  check(await page.locator('#copy-older').isDisabled(), 'no earlier logged day');
  await page.click('#copy-list input[data-g="0"]');
  check((await text('#copy-save')) === 'Copy 3 entries · 535 kcal', 'the group checkbox picks the whole meal');
  await page.click('#copy-list .copy-item:has-text("Butter")');
  check((await text('#copy-save')) === 'Copy 2 entries · 500 kcal' && await page.$eval('#copy-list input[data-g="0"]', i => i.indeterminate), 'unpicking one leaves the group half-picked');
  await page.click('#copy-list .copy-item:has-text("Butter")');
  check(await page.$eval('#copy-list input[data-g="0"]', i => i.checked && !i.indeterminate), 'picking it again completes the group');
  await shot('32-copy');
  await page.click('#copy-save'); await settle();
  check(!(await page.locator('#copy.open').count()) && !page.url().includes('/copy'), 'copy sheet closes on the day');
  check((await text('#toast')).startsWith('Copied 3 entries'), 'copied toast with Undo');
  const names2 = await page.locator('.entry .ename').allInnerTexts();
  check(names2.length === entriesBefore + 3 && names2.slice(-3).join('|') === 'Salmon|Potatoes|Butter', 'copies added in order at the end');
  check(await bigNum() === totalBefore + 535, 'day total +535');
  check((await page.locator('.entry:has-text("Potatoes") .emacros').last().innerText()).startsWith('250 g'), 'copies keep their amount');
  await page.click('#toast button'); await page.waitForTimeout(600);
  check((await page.locator('.entry').count()) === entriesBefore && await bigNum() === totalBefore, 'undo removes the copies');
  await page.click('.copy-link'); await settle();
  await page.goBack(); await settle();
  check(!(await page.locator('#copy.open').count()) && !page.url().includes('/copy') && (await text('.date-title')) === 'Today', 'back closes the copy sheet');

  // ---- history: weeks and the weight chart ----
  for (const [n, kg] of [[10, 75.9], [6, 75.4]]) {
    const day = isoDaysAgo(n);
    await page.evaluate(([day, kg]) => fetch(`/api/weight/${day}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kg }) }), [day, kg]);
  }
  await page.click('.tabs a[data-tab=history]'); await settle();
  check((await text('.week .wk-title')).startsWith('This week'), 'history starts with This week');
  const head = await text('.week .week-head');
  check(head.includes('not counting today') || head.includes('the average starts tomorrow'), "the week's average leaves today out");
  check((await page.locator('.wchart svg .dot').count()) === 4 && (await page.locator('.wchart .trend').count()) === 1, 'weight chart: 4 weigh-ins and a trend line');
  check((await text('.wc-now')).startsWith('74.4 kg'), 'latest weight shown');
  check(/^Trend \d+(\.\d)? kg · [−+±][\d.]* kg a week over the last 11 days$/.test(await text('.wc-readout')), 'trend and weekly rate: ' + await text('.wc-readout'));
  check((await page.locator('.hrow:has-text("no food logged")').count()) === 2, 'weigh-in-only days are listed');
  const svgBox = await page.locator('.wchart svg').boundingBox();
  await page.mouse.move(svgBox.x + svgBox.width - 4, svgBox.y + svgBox.height / 2);
  check((await text('.wc-readout')).includes(': 74.4 kg · trend'), 'pointing at the chart reads out the nearest weigh-in');
  await shot('33-history-weeks');
  await page.mouse.move(2, 2);

  // ---- goal weight: a line on the chart, and when the trend gets there ----
  check((await text('.wc-goal')) === 'Set a goal weight →' && !(await page.locator('.wchart .goal-line').count()), 'no goal weight: History offers to set one');
  const saveGoalWeight = async kg => {
    await page.click('.tabs a[data-tab=goal]'); await settle();
    await page.fill('#g-weight', kg); await page.click('.goal .primary'); await settle();
  };
  await saveGoalWeight('500');
  check((await text('.goal .form-error')) === 'Enter a goal weight in kg (20 to 400), or leave it empty.', 'a goal weight out of range is refused');
  await saveGoalWeight('72');
  check((await text('#toast')).includes('Goal saved'), 'goal weight saved');
  await page.click('.tabs a[data-tab=history]'); await settle();
  check((await page.locator('.wchart .projection').count()) === 1 && !(await page.locator('.wchart .goal-line').count()) && (await svgText('.wchart .goal-label')) === '↓ goal 72 kg', 'chart: a short projection; a far goal is a note at the edge, not on the scale');
  const outlook = await text('.wc-goal');
  check(/^Goal 72 kg · \d+\.\d kg to go · around \d{1,2} [A-Z][a-z]{2}( \d{4})? at this pace$/.test(outlook), 'goal outlook: ' + outlook);
  const gBox = await page.locator('.wchart svg').boundingBox();
  await page.mouse.move(gBox.x + gBox.width - 4, gBox.y + gBox.height / 2);
  check(/: about \d+\.\d kg at this pace$/.test(await text('.wc-readout')), 'pointing at the projection reads it out: ' + await text('.wc-readout'));
  await shot('36-history-goal');
  await page.mouse.move(2, 2);
  await saveGoalWeight('74');
  await page.click('.tabs a[data-tab=history]'); await settle();
  check((await page.locator('.wchart .goal-line').count()) === 1 && (await svgText('.wchart .goal-label')) === 'goal', 'a near goal gets a dashed line on the scale');
  await shot('37-history-goal-near');
  await saveGoalWeight('82');
  check((await page.inputValue('#g-weight')) === '82', 'goal page keeps the goal weight');
  await page.click('.tabs a[data-tab=history]'); await settle();
  check(/^Goal 82 kg · \d+\.\d kg below it · the trend isn't heading there$/.test(await text('.wc-goal')) && !(await page.locator('.wchart .projection').count()), 'goal the trend moves away from: no date: ' + await text('.wc-goal'));
  check((await svgText('.wchart .goal-label')) === '↑ goal 82 kg', 'a far goal above: note at the top');
  await saveGoalWeight('');
  await page.click('.tabs a[data-tab=history]'); await settle();
  check((await text('.wc-goal')) === 'Set a goal weight →' && !(await page.locator('.wchart .goal-line, .wchart .goal-label').count()), 'clearing the goal weight removes it');
  await saveGoalWeight('72');

  // ---- two decimals: a weight in kg is saved and shown as typed; averages and trends keep one ----
  const stored = async day => (await (await fetch(`${BASE}api/day/${day}`)).json());
  const weigh = async kg => { await page.click('.weight-row'); await page.fill('#w-weight', kg); await page.click('.wsave'); await settle(); };
  await api('PUT', `/api/weight/${yesterday}`, { kg: 75.15 });
  await page.click('.tabs a[data-tab=day]'); await settle();
  await weigh('74.45');
  check((await text('.weight-row .wval')) === '74.45 kg' && (await stored(today)).weight.kg === 74.45, 'a weigh-in of 74.45 kg is shown and stored as 74.45');
  await page.click('.weight-row');
  check((await page.inputValue('#w-weight')) === '74.45' && (await page.getAttribute('#w-weight', 'placeholder')) === '75.15', 'its field shows both decimals, and so does the placeholder');
  await page.click('.wcancel'); await settle();
  await weigh('74,47');
  check((await text('.weight-row .wval')) === '74.47 kg' && (await stored(today)).weight.kg === 74.47, 'a correction by 0.02 kg is saved');
  check((await text('.weight-row .wchange')) === '−0.7 kg since yesterday', 'the change since yesterday keeps one decimal');
  await saveGoalWeight('72.25');
  check((await stored(today)).goal.weight === 72.25, 'a goal weight of 72.25 kg is stored as typed');
  await page.click('.tabs a[data-tab=history]'); await settle();
  check((await text('.wc-now')).startsWith('74.47 kg'), 'history: the latest weight has both decimals');
  check((await text(`.hrow[href="#/day/${today}"] .hmacros`)).endsWith(' · 74.47 kg') && (await text(`.hrow[href="#/day/${yesterday}"] .hmacros`)).endsWith(' · 75.15 kg'), 'and so do the days');
  check((await text(`.hrow[href="#/day/${isoDaysAgo(6)}"] .hmacros`)) === 'Weight 75.4 kg', 'a weigh-in with one decimal gets no extra 0');
  check(/^Trend \d+\.\d kg · /.test(await text('.wc-readout')), 'the trend keeps one decimal: ' + await text('.wc-readout'));
  check(/^Goal 72\.25 kg · \d+\.\d kg to go · /.test(await text('.wc-goal')) && (await svgText('.wchart .goal-label')) === '↓ goal 72.25 kg', 'the goal weight is shown as typed: ' + await text('.wc-goal'));
  check(/ to 74\.47 kg on /.test(await page.getAttribute('.wchart svg', 'aria-label')), "the chart's description has both decimals");
  const dot = await page.locator('.wchart .dot').last().boundingBox();
  await page.mouse.move(dot.x + dot.width / 2, dot.y + dot.height / 2);
  check(/: 74\.47 kg · trend \d+\.\d kg$/.test(await text('.wc-readout')), 'pointing at the chart: the weigh-in as typed, the trend with one decimal: ' + await text('.wc-readout'));
  await shot('38-two-decimals');
  await page.mouse.move(2, 2);
  await page.click('.tabs a[data-tab=goal]'); await settle();
  check((await page.inputValue('#g-weight')) === '72.25', 'the goal page shows 72.25 again');
  // a week of its own, three weeks back: the week's line is the weigh-in itself until there are two
  const oldWeek = (new Date().getDay() + 6) % 7 + 21;
  for (const [n, kg, line] of [[oldWeek, 76.25, 'Weight 76.25 kg'], [oldWeek - 1, 76.6, 'Weight 76.4 kg avg']]) {
    await api('PUT', `/api/weight/${isoDaysAgo(n)}`, { kg });
    await page.click('.tabs a[data-tab=goal]'); await settle();
    await page.click('.tabs a[data-tab=history]'); await settle();
    check((await text('.week:last-child .wk-sub')) === line, `the week's line: ${line}`);
  }

  // layout: no sideways scroll on any view
  for (const tab of ['day', 'history', 'goal']) {
    await page.click(`.tabs a[data-tab=${tab}]`); await settle();
    const w = await page.evaluate(() => document.documentElement.scrollWidth);
    check(w <= 390, `no horizontal scroll on ${tab} (${w}px)`);
  }

  // dark mode screenshots
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.click('.tabs a[data-tab=day]'); await settle();
  await shot('11-dark-day');
  await page.click('.fab'); await settle(); await shot('12-dark-add');
  await page.goBack(); await settle();
  await page.click('.copy-link'); await settle(); await shot('34-dark-copy');
  await page.goBack(); await settle();
  await page.click('.tabs a[data-tab=history]'); await settle(); await shot('35-dark-history');
  await page.click('.tabs a[data-tab=day]'); await settle();
  await page.click('.fab'); await settle();

  // small phone
  await page.setViewportSize({ width: 340, height: 700 });
  await page.goBack(); await settle(); await page.emulateMedia({ colorScheme: 'light' });
  await shot('13-narrow-day');
  const w2 = await page.evaluate(() => document.documentElement.scrollWidth);
  check(w2 <= 340, `no horizontal scroll at 340px (${w2}px)`);
});
