// What the README's pictures (screenshots.js) and its clip (clip.js) share: a month of made-up food
// and weights, a clock that stands still on a Thursday afternoon, and the look of a picture.
const NOW = new Date('2026-11-19T15:40:00');

// name: [unit, kcal, protein, fat, carbs], per 100 g or ml, or per 1 of any other unit
const FOODS = {
  'Porridge oats': ['g', 372, 13.5, 7, 60], 'Milk': ['ml', 50, 3.4, 2, 4.8], 'Granola': ['g', 450, 10, 17, 62],
  'Greek yogurt': ['g', 73, 9.9, 1.9, 3.9], 'Honey': ['tsp', 21, 0, 0, 5.8], 'Blueberries': ['g', 57, 0.7, 0.3, 14.5],
  'Banana': ['pc', 105, 1.3, 0.4, 27], 'Apple': ['pc', 95, 0.5, 0.3, 25], 'Almonds': ['g', 579, 21, 50, 21.5],
  'Coffee with milk': ['cup', 30, 1.6, 1, 3], 'Dark chocolate': ['g', 570, 7.5, 42, 46],
  'Boiled egg': ['pc', 78, 6.3, 5.3, 0.6], 'Wholegrain bread': ['slice', 96, 4.6, 1.3, 16], 'Butter': ['tsp', 34, 0, 3.8, 0],
  'Hummus': ['tbsp', 35, 1.2, 2.6, 2.3], 'Green salad': ['g', 20, 1.3, 0.2, 3.5], 'Olive oil': ['tbsp', 119, 0, 13.5, 0],
  'Chicken breast, grilled': ['g', 165, 31, 3.6, 0], 'Rice, cooked': ['g', 130, 2.7, 0.3, 28],
  'Salmon, baked': ['g', 206, 22, 12.5, 0], 'Boiled potatoes': ['g', 86, 1.8, 0.1, 20], 'Broccoli, steamed': ['g', 35, 2.4, 0.4, 7],
  'Lentil soup': ['serving', 230, 13, 5, 33], 'Pasta, cooked': ['g', 158, 5.8, 0.9, 31], 'Tomato sauce': ['g', 45, 1.5, 1.5, 7],
  'Grated cheese': ['g', 400, 25, 33, 1], 'Vegetable curry': ['serving', 420, 12, 16, 56], 'Homemade pizza': ['slice', 270, 11, 10, 33],
  'Tofu stir-fry': ['serving', 390, 24, 19, 31], 'Vegetable omelette': ['serving', 310, 20, 22, 7],
};
// What is eaten at 8:10, 12:50, 16:00 and 19:20. The days go through these in turn.
const MENUS = [
  [[['Boiled egg', 2], ['Wholegrain bread', 2], ['Butter', 2], ['Coffee with milk', 1]], [['Lentil soup', 1.5], ['Wholegrain bread', 1]],
    [['Greek yogurt', 200], ['Honey', 2], ['Almonds', 25]], [['Pasta, cooked', 260], ['Tomato sauce', 150], ['Grated cheese', 30]]],
  [[['Porridge oats', 60], ['Milk', 250], ['Banana', 1]], [['Chicken breast, grilled', 150], ['Rice, cooked', 200], ['Green salad', 120], ['Olive oil', 1]],
    [['Apple', 1], ['Coffee with milk', 1]], [['Salmon, baked', 140], ['Boiled potatoes', 250], ['Broccoli, steamed', 150]]],
  [[['Greek yogurt', 250], ['Granola', 60], ['Banana', 1]], [['Vegetable curry', 1], ['Rice, cooked', 160]],
    [['Coffee with milk', 1], ['Dark chocolate', 20]], [['Homemade pizza', 2], ['Green salad', 100]]],
  [[['Porridge oats', 60], ['Milk', 250], ['Blueberries', 80]], [['Wholegrain bread', 3], ['Hummus', 4], ['Boiled egg', 2]],
    [['Apple', 1], ['Almonds', 30]], [['Tofu stir-fry', 1], ['Rice, cooked', 220]]],
  [[['Wholegrain bread', 2], ['Butter', 2], ['Coffee with milk', 1]], [['Chicken breast, grilled', 160], ['Boiled potatoes', 280], ['Green salad', 150], ['Olive oil', 1]],
    [['Greek yogurt', 150], ['Blueberries', 100]], [['Lentil soup', 2], ['Wholegrain bread', 2], ['Dark chocolate', 30]]],
  [[['Greek yogurt', 200], ['Granola', 70], ['Coffee with milk', 1]], [['Vegetable omelette', 1], ['Wholegrain bread', 2]],
    [['Banana', 1], ['Almonds', 25]], [['Salmon, baked', 150], ['Rice, cooked', 220], ['Broccoli, steamed', 200]]],
];
const TODAY = [[['Porridge oats', 60], ['Milk', 250], ['Blueberries', 80]], [['Chicken breast, grilled', 150], ['Rice, cooked', 180]]];
const TIMES = ['08:10', '12:50', '16:00', '19:20'];
const FORGOTTEN = 17; // days ago: one day without any food
// [days ago, kg]
const WEIGHTS = [[33, 68.7], [31, 68.3], [28, 68.6], [26, 68.0], [24, 68.4], [21, 68.1], [19, 67.6], [17, 67.9], [14, 67.7],
  [12, 67.2], [10, 67.5], [7, 67.1], [5, 67.3], [3, 66.8], [0, 66.9]];

const daysAgo = n => {
  const d = new Date(NOW); d.setDate(d.getDate() - n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const entry = (day, meal, i, [name, amount]) => {
  const [unit, kcal, protein, fat, carbs] = FOODS[name];
  const at = new Date(`${day}T${TIMES[meal]}:00`);
  at.setMinutes(at.getMinutes() + i);
  return { day, name, amount, unit, per: { kcal, protein, fat, carbs }, created_at: at.toISOString() };
};

// Fills an empty log. today: what is eaten on the last day, as in MENUS.
const fillLog = async (api, today = TODAY) => {
  await api('PUT', '/api/goal', { from: daysAgo(33), kcal: 1900, protein: 110, fat: 65, carbs: 220, weight: 65 });
  for (const [n, kg] of WEIGHTS) await api('PUT', `/api/weight/${daysAgo(n)}`, { kg });
  for (let n = 33; n >= 0; n--) {
    if (n === FORGOTTEN) continue;
    const meals = n ? MENUS[n % MENUS.length] : today;
    await Promise.all(meals.flatMap((foods, m) => foods.map((f, i) => api('POST', '/api/entries', entry(daysAgo(n), m, i, f)))));
  }
};

const stopClock = page => page.addInitScript(now => { // not page.clock, which slows settle() down to its limit
  window.Date = class extends Date {
    constructor(...a) { if (a.length) super(...a); else super(now); }
    static now() { return now; }
  };
}, NOW.getTime());

const useFont = page => page.addStyleTag({ content: 'body { font-family: Roboto, "Segoe UI", "Helvetica Neue", Arial, sans-serif; }' });

// What spoils a picture: the names that are cut off, and any message on top of the page.
const cutOff = page => page.evaluate(() => [...document.querySelectorAll('body *')]
  .filter(el => el.checkVisibility() && el.scrollWidth > el.clientWidth
    && (el.matches('input') || getComputedStyle(el).textOverflow === 'ellipsis'))
  .map(el => el.value || el.textContent.trim()));

// In a page: draws a screenshot (a PNG in base64) with round corners and a thin edge on a canvas.
const frame = async (png, scale) => {
  const image = await createImageBitmap(await (await fetch(`data:image/png;base64,${png}`)).blob());
  const canvas = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height });
  const ctx = canvas.getContext('2d');
  const edge = scale / 2; // half of it, on each side of the line
  ctx.roundRect(edge, edge, image.width - 2 * edge, image.height - 2 * edge, 22 * scale);
  ctx.save(); ctx.clip(); ctx.drawImage(image, 0, 0); ctx.restore();
  Object.assign(ctx, { strokeStyle: '#8c958f', lineWidth: scale }).stroke();
  return canvas;
};

module.exports = { fillLog, stopClock, useFont, cutOff, frame };
