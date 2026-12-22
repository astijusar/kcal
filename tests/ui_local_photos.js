// With a model of your own (LOCAL_VISION_URL, here fake_local.py), the page works as with Claude but
// doesn't say that photos go to Anthropic, and asks to check the numbers.
const PHOTO = require('path').join(__dirname, '..', 'app', 'static', 'icon-512.png');
require('./browser')(async ({ BASE, page, check, shot, text, field, settle }) => {
  const take = async button => {
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.click(button)]);
    await chooser.setFiles(PHOTO);
    await page.waitForFunction(() => !document.querySelector('#f-photo-btn').disabled, null, { timeout: 5000 });
    await settle();
  };
  await page.goto(BASE); await settle();
  await page.click('.fab'); await settle();
  check(!/Claude|Anthropic/.test(await page.locator('#sheet').textContent().then(t => t.replace('not to Anthropic', ''))), 'nothing on the sheet says that Claude reads photos');
  await page.click('#f-photo-btn'); await settle();
  check((await text('#photo-menu')).startsWith('Photos go to the AI model set up for this kcal, not to Anthropic'), 'the menu first says where photos go');
  check((await text('#photo-menu')).includes('check the numbers'), 'and to check the numbers');
  await shot('60-photo-menu');
  await take('#photo-menu [data-kind=label]');
  check((await field('#f-name')) === 'Frozen pizza' && (await field('#f-kcal')) === '250', 'a label photo fills the form');
  await shot('61-label');
  await page.goBack(); await settle();

  await page.click('.fab'); await settle();
  await page.click('#f-photo-btn'); await page.click('#photo-menu [data-kind=meal]'); await settle();
  check((await text('#meal-panel .photo-tip')).endsWith('The model also sees the Food name.'), 'the meal panel says what the model sees');
  await shot('62-meal-panel');
  await take('#f-meal-shoot');
  check((await field('#f-kcal')) === '703', 'a meal photo fills the form');
  check((await text('#f-food-more')) === 'Add details', 'more details can be added');
  await shot('63-meal');
  await page.click('#f-food-more'); await page.fill('#f-details', 'I ate half');
  await page.click('#f-meal-again');
  await page.waitForFunction(() => document.querySelector('#f-food-text').textContent.includes('details: I ate half'));
  check(true, 'the details go to the model with the same photo');
});
