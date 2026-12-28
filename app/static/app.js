'use strict';
// kcal page. Routes (hash): #/day (today), #/day/<date>, #/day/<date>/add, #/day/<date>/edit/<id>,
// #/day/<date>/copy, #/history, #/goal. Tabs and day arrows replace the current history entry, so
// Android's back button closes the add/edit or copy sheet (a pushed route) or leaves the page; it
// never steps through days.

const $ = (sel, root = document) => root.querySelector(sel);
const view = $('#view');
const sheet = $('#sheet');
const form = $('#entry-form');
const fName = $('#f-name');
const fAmount = $('#f-amount');
const fUnit = $('#f-unit');
const fWeight = $('#f-weight');
const fields = { kcal: $('#f-kcal'), protein: $('#f-protein'), fat: $('#f-fat'), carbs: $('#f-carbs') };
const MACROS = [['protein', 'Protein', 'P'], ['fat', 'Fat', 'F'], ['carbs', 'Carbs', 'C']];
const finePointer = matchMedia('(pointer: fine)').matches;

const ICON = {
  left: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>',
  right: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg>',
  plus: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
  close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>',
};

// ---------- dates: always the phone's local time ----------
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const today = () => iso(new Date());
function parseISO(s) { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); }
function addDays(s, n) { const d = parseISO(s); d.setDate(d.getDate() + n); return iso(d); }
const daysFrom = (a, b) => Math.round((parseISO(b) - parseISO(a)) / 86400000);
function fullDate(s) {
  const d = parseISO(s);
  const o = { weekday: 'short', day: 'numeric', month: 'short' };
  if (d.getFullYear() !== new Date().getFullYear()) o.year = 'numeric';
  return d.toLocaleDateString('en-GB', o);
}
function dayMonth(s) { // "15 Jan", "15 Jan 2027" in another year
  const d = parseISO(s);
  const o = { day: 'numeric', month: 'short' };
  if (d.getFullYear() !== new Date().getFullYear()) o.year = 'numeric';
  return d.toLocaleDateString('en-GB', o);
}
function dayLabel(s) {
  const n = daysFrom(today(), s);
  return n === 0 ? 'Today' : n === -1 ? 'Yesterday' : n === 1 ? 'Tomorrow' : fullDate(s);
}
const dayHash = day => (day === today() ? '#/day' : `#/day/${day}`);

// ---------- numbers ----------
const nf = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });
const kc = n => nf.format(Math.round(n));
const g0 = n => nf.format(Math.round(n));
const g1 = n => String(Math.round(n * 10) / 10);
const g2 = n => String(Math.round(n * 100) / 100); // amounts: "0.25 cup"
const inputVal = n => (n ? g1(n) : '');
const w1 = n => (Math.round(n * 10) / 10).toFixed(1); // averages and trends of body weights: always "67.0"
const signed = n => { // "+0.4", "−1.2", "±0"
  const r = Math.round(n * 10) / 10;
  return r === 0 ? '±0' : `${r > 0 ? '+' : '−'}${g1(Math.abs(r))}`;
};
function parseNum(s) { // '' -> null, bad -> NaN; accepts a decimal comma
  s = s.trim().replace(/\s+/g, '').replace(',', '.');
  if (s === '') return null;
  return /^(\d+\.?\d*|\.\d+)$/.test(s) ? Number(s) : NaN;
}
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const macroLine = (o, fmt) => MACROS.map(([k, , s]) => `${s} ${fmt(o[k])}`).join(' · ');

// Units an amount can be in (the server's UNITS). Values typed "per" are per 100 g/ml, as on a
// label, or per 1 of any other unit: one egg, one tbsp of oil, one oz. holds: the g or ml in one,
// for the units where that doesn't depend on the food. The fluid ounce is the American one.
const UNITS = {
  g: { per: 100 }, ml: { per: 100 },
  oz: { per: 1, holds: 28.349523125, of: 'g' }, 'fl oz': { per: 1, holds: 29.5735295625, of: 'ml' },
  pc: { per: 1, one: 'pc', many: 'pcs', each: 'piece' },
  tsp: { per: 1 }, tbsp: { per: 1 },
  cup: { per: 1, many: 'cups' }, slice: { per: 1, many: 'slices' }, serving: { per: 1, many: 'servings' },
};
const unitName = (u, n) => { // plural unless the amount is 1 or less ("0.5 cup")
  const d = UNITS[u] || {};
  return (n > 0 && n <= 1 ? d.one : d.many) || u;
};
const perText = u => (UNITS[u].per === 100 ? `100 ${u}` : UNITS[u].each || u); // "100 g", "piece"
const amountText = o => (o.amount ? `${g2(o.amount)} ${unitName(o.unit, o.amount)} · ` : '');

// The units chosen on the Goal page. The server and its API know body weights only in kg, so they
// are turned into lb where they are shown and back where they are typed. An amount of food stays
// in the unit it was logged in; the setting decides which units are offered and come first.
const LB = 0.45359237; // kg
const WEIGHT_RANGE = { kg: [20, 400], lb: [45, 880] }; // the server takes 20 to 400 kg
const imperial = () => config.units === 'imperial';
const bodyUnit = () => (imperial() ? 'lb' : 'kg');
const fromKg = kg => (imperial() ? kg / LB : kg);
// A weight someone typed, n in the unit shown. In kg it keeps a second decimal if it has one: "82.85",
// but "82.9" and "67.0". In lb it has one decimal: the server's two decimals of a kg can't bring back
// a second one. A goal weight looks the same, but without the ".0".
const weighIn = n => (imperial() ? w1(n) : (Math.round(n * 100) / 100).toFixed(2).replace(/0$/, ''));
const goalWeight = n => (imperial() ? g1(n) : g2(n));
const weightText = kg => `${weighIn(fromKg(kg))} ${bodyUnit()}`;
const weightOk = n => n >= WEIGHT_RANGE[bodyUnit()][0] && n <= WEIGHT_RANGE[bodyUnit()][1];
const rangeHint = () => `in ${bodyUnit()} (${WEIGHT_RANGE[bodyUnit()].join(' to ')})`;
// The kg of a weight typed in a field that showed was (kg, or null). A number nobody changed is
// still exactly that weight, so saving a form again in the other unit doesn't move it.
const typedKg = (n, was) => (was != null && weighIn(n) === weighIn(fromKg(was)) ? was : Number(weighIn(n)) * (imperial() ? LB : 1));
const foodUnit = u => (imperial() ? { g: 'oz', ml: 'fl oz' }[u] : u); // for a food per 100 g or ml

// Last unit and basis used for a new entry, so per-100 g or per-piece logging stays one tap away.
// Per viewer convenience only: storage may be blocked, and that's fine.
const prefs = {
  get(key, fallback, allowed) {
    try { const v = localStorage.getItem(`kcal.${key}`); return allowed.includes(v) ? v : fallback; } catch { return fallback; }
  },
  set(key, value) { try { localStorage.setItem(`kcal.${key}`, value); } catch { /* ignore */ } },
};

// ---------- API ----------
async function api(method, path, body) {
  // X-Kcal: a header another website can't add, so the server knows a barcode lookup comes from here
  const opt = { method, headers: { 'X-Kcal': '1' } };
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  let r;
  try { r = await fetch(`/api/${path}`, opt); } catch { throw new Error("Can't reach the kcal server. Check your connection."); }
  if (r.status === 401 && path !== 'login') { await signIn(); return api(method, path, body); }
  if (r.ok && r.headers.get('Content-Type')?.startsWith('text/csv')) return r.blob(); // the export
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error ? data.error[0].toUpperCase() + data.error.slice(1) + '.' : `Server error (${r.status})`);
  return data;
}

// What the server offers (GET /api/config), loaded before the first view.
let config = { version: '', repo: '', login: false, signed_in: true, photos: false, photos_local: false, units: 'metric' };
async function loadConfig() {
  try { config = await api('GET', 'config'); } catch { /* route() shows that the server is away */ }
}

// ---------- sign-in ----------
// Shown when the server has a password and this browser no session: at the start, or on the first
// 401 when a session ends mid-use. It covers whatever is open without touching it, and api() waits
// here and then sends its call again, so a half-typed entry stays put and a tapped Add still adds.
// The form exists only while it's needed: password managers offer to save once it's gone.
const signin = $('#signin');
let signingIn = null; // the promise all waiting calls share

function signIn() {
  signingIn ||= new Promise(done => {
    const before = document.activeElement;
    const rest = [...document.body.children].filter(el => el !== signin);
    signin.innerHTML = `<form novalidate>
        <img src="icon.svg" alt="" width="64" height="64">
        <h1 id="signin-title">Sign in to kcal</h1>
        <input type="text" name="username" value="kcal" autocomplete="username" hidden>
        <label class="field"><span>Password</span>
          <input id="si-password" name="password" type="password" autocomplete="current-password" enterkeyhint="go"></label>
        <p class="form-error" role="alert" hidden></p>
        <button class="primary" type="submit">Sign in</button>
      </form>`;
    const f = signin.querySelector('form');
    const input = f.querySelector('#si-password');
    const err = f.querySelector('.form-error');
    const btn = f.querySelector('.primary');
    const fail = msg => { err.textContent = msg; err.hidden = false; input.classList.add('invalid'); input.focus(); input.select(); };
    input.addEventListener('input', () => { err.hidden = true; input.classList.remove('invalid'); });
    f.addEventListener('submit', async ev => {
      ev.preventDefault();
      if (!input.value) { fail('Enter the password.'); return; }
      btn.disabled = true;
      try {
        await api('POST', 'login', { password: input.value });
        const now = await api('GET', 'config');
        if (!now.signed_in) throw new Error("Your browser didn't keep the sign-in. Allow cookies for kcal and try again.");
        config = now;
      } catch (e) {
        btn.disabled = false;
        fail(e.message);
        return;
      }
      signin.hidden = true;
      signin.innerHTML = '';
      for (const el of rest) el.inert = false;
      if (finePointer && before) before.focus();
      signingIn = null;
      done();
    });
    for (const el of rest) el.inert = true;
    signin.hidden = false;
    input.focus();
  });
  return signingIn;
}

async function signOut(everywhere) { // everywhere: on every device, for a lost phone
  try { await api('POST', everywhere ? 'logout/everywhere' : 'logout', {}); } catch (e) { toast(e.message); return; }
  location.reload(); // drops everything loaded, and opens on the sign-in screen
}

// ---------- toast ----------
let toastTimer;
function toast(msg, actionLabel, action) {
  const el = $('#toast');
  el.innerHTML = `<span>${esc(msg)}</span>${actionLabel ? `<button type="button">${esc(actionLabel)}</button>` : ''}`;
  if (actionLabel) el.querySelector('button').onclick = () => { hideToast(); action(); };
  el.hidden = false;
  void el.offsetWidth;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, actionLabel ? 6000 : 2500);
}
function hideToast() {
  const el = $('#toast');
  el.classList.remove('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 200);
}

// ---------- router ----------
let routeSeq = 0;
let sheetPushed = false; // we pushed the sheet's route, so closing it is history.back()
let dayData = null;

function parseRoute() {
  const p = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  if (p[0] === 'history') return { view: 'history' };
  if (p[0] === 'goal') return { view: 'goal' };
  const day = /^\d{4}-\d{2}-\d{2}$/.test(p[1] || '') ? p[1] : today();
  const r = { view: 'day', day };
  if (p[2] === 'add') r.sheet = { mode: 'add' };
  else if (p[2] === 'edit' && /^\d+$/.test(p[3] || '')) r.sheet = { mode: 'edit', id: Number(p[3]) };
  else if (p[2] === 'copy') r.copy = true;
  return r;
}

async function route() {
  const seq = ++routeSeq;
  const r = parseRoute();
  for (const a of document.querySelectorAll('.tabs a')) {
    if (a.dataset.tab === r.view) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  if (!r.sheet && !r.copy) sheetPushed = false;
  if (!r.sheet) closeSheetUI();
  if (!r.copy) closeCopyUI();
  try {
    if (r.view === 'day') {
      const data = await api('GET', `day/${r.day}`);
      if (seq !== routeSeq) return;
      renderDay(data);
      if (r.sheet) openSheetUI(r.day, r.sheet);
      else if (r.copy) openCopyUI(r.day);
    } else if (r.view === 'history') {
      await renderHistory(seq);
    } else {
      const { goal } = await api('GET', `goal?day=${today()}`);
      if (seq !== routeSeq) return;
      renderGoal(goal);
    }
  } catch (e) {
    if (seq !== routeSeq) return;
    view.innerHTML = `<p class="error">${esc(e.message)}</p><button class="more" type="button">Try again</button>`;
    view.querySelector('.more').onclick = () => loadConfig().then(route); // config may be missing too
  }
}

function go(hash, push) {
  if (location.hash === hash) return route();
  if (push) location.hash = hash; else location.replace(hash);
}

// ---------- Day ----------
function bar(value, target, cls) {
  const pct = target > 0 ? Math.min(100, (value / target) * 100) : 0;
  return `<div class="bar ${cls}${target > 0 && value > target ? ' over' : ''}"><i style="width:${pct.toFixed(1)}%"></i></div>`;
}

function summaryCard(t, g) {
  const left = g ? g.kcal - t.kcal : 0;
  const over = g && left < 0;
  const macro = ([k, label]) => {
    const target = g ? g[k] : 0;
    return `<div class="macro ${k}">
      <span class="mlabel">${label}</span>
      <span class="mval"><b>${g0(t[k])}</b>${target > 0 ? ` / ${g0(target)}` : ''} g</span>
      ${target > 0 ? bar(t[k], target, k) : '<span></span>'}
    </div>`;
  };
  return `<section class="card summary${over ? ' over' : ''}">
    <div class="kcal-row">
      <div><span class="big">${kc(t.kcal)}</span><span class="of"> ${g ? `/ ${kc(g.kcal)} ` : ''}kcal</span></div>
      ${g ? `<div class="left">${over ? `${kc(-left)} over` : `${kc(left)} left`}</div>` : ''}
    </div>
    ${g ? bar(t.kcal, g.kcal, 'kcal') : ''}
    <div class="macros">${MACROS.map(macro).join('')}</div>
    ${g ? '' : '<a class="set-goal" href="#/goal">Set a goal →</a>'}
  </section>`;
}

function renderDay(data) {
  dayData = data;
  const { day, entries } = data;
  const t = today();
  const label = dayLabel(day);
  const n = daysFrom(t, day);
  const sub = label !== fullDate(day) ? fullDate(day) : n < 0 ? `${-n} days ago` : `in ${n} days`;
  view.innerHTML = `
    <header class="dayhead">
      <button class="icon-btn" type="button" data-go="${addDays(day, -1)}" aria-label="Previous day">${ICON.left}</button>
      <label class="date-pick">
        <span class="date-title">${esc(label)}</span>
        <span class="date-sub">${esc(sub)}</span>
        <input type="date" value="${day}" aria-label="Pick a date">
      </label>
      <button class="icon-btn" type="button" data-go="${addDays(day, 1)}" aria-label="Next day">${ICON.right}</button>
    </header>
    ${day !== t ? `<button class="today-link" type="button" data-go="${t}">Back to today</button>` : ''}
    ${summaryCard(data.totals, data.goal)}
    <section class="weight-box">${weightRow(data)}</section>
    <section class="entries" aria-label="Entries">
      ${entries.length ? entries.map(e => `
        <button class="entry" type="button" data-id="${e.id}">
          <span class="ename${e.name ? '' : ' quick'}">${esc(e.name || 'Quick add')}</span>
          <span class="ekcal">${kc(e.kcal)} <small>kcal</small></span>
          <span class="emacros">${esc(amountText(e))}${macroLine(e, g1)}</span>
        </button>`).join('')
      : `<p class="empty">Nothing logged ${day === t ? 'today' : 'on this day'} yet.<br>Tap + to add an entry.</p>`}
    </section>
    <button class="copy-link" type="button">Copy from another day</button>
    <button class="fab" type="button" aria-label="Add entry">${ICON.plus}</button>`;

  for (const b of view.querySelectorAll('[data-go]')) b.onclick = () => go(dayHash(b.dataset.go));
  const picker = view.querySelector('.date-pick input');
  picker.onclick = () => { try { picker.showPicker(); } catch { /* opens natively */ } };
  picker.onchange = () => { if (picker.value) go(dayHash(picker.value)); };
  for (const b of view.querySelectorAll('.entry')) {
    b.onclick = () => { sheetPushed = true; go(`#/day/${day}/edit/${b.dataset.id}`, true); };
  }
  view.querySelector('.fab').onclick = () => { sheetPushed = true; go(`#/day/${day}/add`, true); };
  view.querySelector('.copy-link').onclick = () => { sheetPushed = true; go(`#/day/${day}/copy`, true); };
  view.querySelector('.weight-row').onclick = () => editWeight(data);
}

// ---------- weight: one weigh-in a day, typed on the day view ----------
const sinceText = s => { const n = daysFrom(today(), s); return n === 0 ? 'today' : n === -1 ? 'yesterday' : fullDate(s); };

function weightRow(data) {
  const w = data.weight, b = data.weight_before;
  const change = w && b ? `${signed(fromKg(w.kg - b.kg))} ${bodyUnit()} since ${sinceText(b.day)}` : '';
  return `<button class="weight-row" type="button">
      <span class="wlabel">Weight</span>
      <span class="wchange">${esc(change)}</span>
      ${w ? `<span class="wval"><b>${weighIn(fromKg(w.kg))}</b> ${bodyUnit()}</span>` : '<span class="wadd">Add</span>'}
    </button>`;
}

function editWeight(data) {
  const box = view.querySelector('.weight-box');
  const w = data.weight, b = data.weight_before;
  box.innerHTML = `<form class="weight-form" novalidate autocomplete="off">
      <label class="field"><span>${esc({ today: 'Weight today', yesterday: 'Weight yesterday' }[sinceText(data.day)] || `Weight on ${fullDate(data.day)}`)}</span>
        <span class="unit-wrap"><input id="w-weight" inputmode="decimal" enterkeyhint="done"
          value="${w ? weighIn(fromKg(w.kg)) : ''}" placeholder="${b ? weighIn(fromKg(b.kg)) : ''}"><span class="unit">${bodyUnit()}</span></span></label>
      <button class="wsave" type="submit">Save</button>
      <button class="icon-btn wcancel" type="button" aria-label="Cancel">${ICON.close}</button>
      <p class="form-error" role="alert" hidden></p>
      ${w ? '<button class="danger-link wremove" type="button">Remove this weigh-in</button>' : ''}
    </form>`;
  const f = box.querySelector('form');
  const input = f.querySelector('#w-weight');
  const err = f.querySelector('.form-error');
  const fail = msg => { err.textContent = msg; err.hidden = false; input.classList.add('invalid'); input.focus(); };
  input.focus();
  input.addEventListener('input', () => { err.hidden = true; input.classList.remove('invalid'); });
  f.querySelector('.wcancel').onclick = () => { box.innerHTML = weightRow(data); box.querySelector('.weight-row').onclick = () => editWeight(data); };
  f.addEventListener('submit', async ev => {
    ev.preventDefault();
    const n = parseNum(input.value);
    if (!weightOk(n)) { fail(`Enter your weight ${rangeHint()}.`); return; }
    f.querySelector('.wsave').disabled = true;
    try {
      await api('PUT', `weight/${data.day}`, { kg: typedKg(n, w && w.kg) });
      toast('Weight saved');
      route();
    } catch (e) { fail(e.message); f.querySelector('.wsave').disabled = false; }
  });
  const remove = f.querySelector('.wremove');
  if (remove) remove.onclick = async () => {
    try {
      const { weight: gone } = await api('DELETE', `weight/${data.day}`);
      toast('Weight removed', 'Undo', async () => {
        try { await api('PUT', `weight/${gone.day}`, { kg: gone.kg }); route(); toast('Restored'); } catch (e) { toast(e.message); }
      });
      route();
    } catch (e) { fail(e.message); }
  };
}

// ---------- add / edit sheet ----------
// Amount (any unit) is optional. Values are typed either for the whole portion or per 100 g/ml
// / per 1 of a count unit; "per" needs the amount (its hint says so), and the line under the
// numbers shows the worked-out totals.
// The form can also be filled from a food in the food database (a scanned barcode or a database
// search result): sheetState.food. It is a working copy that the form edits; sheetState.saved is
// the product as the server has it, so adding an entry knows whether the product changed.
// A food logged before and an entry being edited are such a food too, so that their numbers
// follow when the unit changes. Its values are per 100 g/ml (food.per), or for one piece, cup, ...
// (food.each: { unit, values }), or both; food.portions has what one of each unit weighs, but for
// oz and fl oz, which always hold the same (UNITS).
let sheetState = null; // { day, mode, entry, food, saved, note }
let formUnit = 'g';
let formBasis = 'total';
let suggestions = [];
let dbFoods = [];
let suggestSeq = 0;
let suggestTimer;
let saving = false;

function openSheetUI(day, spec) {
  let entry = null;
  if (spec.mode === 'edit') {
    entry = dayData && dayData.entries.find(e => e.id === spec.id);
    if (!entry) { go(dayHash(day)); return; }
  }
  const wasOpen = !!sheetState;
  sheetState = { day, mode: spec.mode, entry, food: null, saved: null, note: null, meal: null, mealName: null, estimated: false };
  cancelPhoto();
  fDetails.value = '';
  setFood(null);
  $('#sheet-title').firstChild.textContent = entry ? 'Edit entry ' : 'New entry ';
  $('#sheet-day').textContent = dayLabel(day) === 'Today' ? `Today, ${fullDate(day)}` : dayLabel(day);
  $('#f-scan').hidden = !!entry;
  $('#f-photo-btn').hidden = !!entry || !config.photos;
  if (config.photos_local) { // the texts that name Claude, for a model of your own
    for (const el of sheet.querySelectorAll('[data-local]')) el.textContent = el.dataset.local;
  }
  showPhotoPanel(null);
  listUnits();
  if (entry) { fillForm(entry, false); findWeights(entry); }
  else {
    fName.value = fAmount.value = '';
    for (const el of Object.values(fields)) el.value = '';
    setUnit(prefs.get('unit', foodUnit('g'), offeredUnits()));
    setBasis(prefs.get('basis', 'total', ['total', 'per']));
    labelUnits();
  }
  showResultsNear(false);
  clearErrors();
  $('#f-save').textContent = entry ? 'Save' : 'Add';
  $('#f-delete').hidden = !entry;
  $('#suggest').hidden = !!entry;
  if (!entry) {
    $('#suggest-list').innerHTML = ''; $('#suggest-title').textContent = '';
    $('#suggest-db').hidden = true;
    loadSuggestions('');
  }
  sheet.scrollTop = 0;
  if (!wasOpen) {
    sheet.hidden = false;
    void sheet.offsetWidth; // start the slide-in from below
    sheet.classList.add('open');
    document.body.classList.add('locked');
  }
  if (finePointer) fName.focus();
}

function closeSheetUI() {
  if (!sheetState) return;
  closeScanner(true);
  sheetState = null;
  sheet.classList.remove('open');
  document.body.classList.remove('locked');
  if (sheet.contains(document.activeElement)) document.activeElement.blur();
  setTimeout(() => { if (!sheetState) sheet.hidden = true; }, 230);
}

function closeSheet() { // leave the sheet's route; route() then closes it and refreshes the day
  if (!sheetState) return;
  const day = sheetState.day;
  if (sheetPushed) { sheetPushed = false; history.back(); } else go(dayHash(day));
}

// Fill the form from an entry (edit) or a food (re-log). A food that had an amount is filled
// per 100 g/ml or per piece/tbsp/..., so changing the amount scales it; an entry is shown the
// way it was typed in.
function fillForm(src, scale) {
  const per = Boolean(src.amount) && (scale || src.basis === 'per');
  const vals = per ? src.per : src;
  sheetState.food = per ? asFood(src) : null;
  fName.value = src.name;
  fAmount.value = src.amount ? g2(src.amount) : '';
  if (src.unit) setUnit(src.unit);
  setBasis(per ? 'per' : 'total');
  labelUnits();
  fields.kcal.value = g1(vals.kcal);
  for (const [k] of MACROS) fields[k].value = inputVal(vals[k]);
  updatePreview();
}

function asFood(src) { // src: an entry or a food logged before, with per values
  const count = isCount(src.unit);
  const food = { name: src.name, unit: count ? UNITS[src.unit].of || 'g' : src.unit, portions: {},
    per: count ? null : src.per, each: count ? { unit: src.unit, values: src.per } : null };
  useWeights(food, src.weights);
  return food;
}
function useWeights(food, weights) { // weights: { unit, portions } from the food database, or null
  if (!weights || (food.per && weights.unit !== food.unit)) return;
  food.unit = weights.unit;
  food.portions = { ...weights.portions, ...food.portions };
}
async function findWeights(entry) { // an entry comes without them; the search has them by name
  const food = sheetState.food;
  if (!food) return;
  try {
    const { foods } = await api('GET', `foods?limit=50&q=${encodeURIComponent(entry.name)}`);
    const same = foods.find(f => f.name === entry.name);
    if (same && sheetState && sheetState.food === food) useWeights(food, same.weights);
  } catch { /* the form asks for the weight then */ }
}

function setSeg(seg, value) {
  for (const b of seg.querySelectorAll('button')) b.setAttribute('aria-checked', String(b.dataset.v === value));
}
function setUnit(u) {
  formUnit = UNITS[u] ? u : 'g';
  if (![...fUnit.options].some(o => o.value === formUnit)) listUnits(formUnit); // logged in oz before
  fUnit.value = formUnit;
  $('#f-basis .u').textContent = perText(formUnit);
  followFood();
  updatePreview();
}
function setBasis(b) {
  formBasis = b;
  setSeg($('#f-basis'), b);
  fAmount.placeholder = b === 'per' ? 'Required' : 'Optional'; // whatever the unit
  followFood();
  updatePreview();
}

// ---------- food from the database ----------
const isCount = u => UNITS[u].per === 1;
const scaled = (v, f) => Object.fromEntries(Object.keys(fields).map(k => [k, (v[k] || 0) * f]));
const sameValues = (a, b) => Boolean(b) && Object.keys(fields).every(k => g1(a[k]) === g1(b[k] || 0)); // as shown
// Values per 100 g/ml <-> the ones for unit u, which is g, ml, oz or fl oz.
const fromLabel = (per, u) => (UNITS[u].holds ? scaled(per, UNITS[u].holds / 100) : per);
const toLabel = (v, u) => (UNITS[u].holds ? scaled(v, 100 / UNITS[u].holds) : v);
const isMeasure = u => !isCount(u) || Boolean(UNITS[u].holds); // g, ml, oz, fl oz: the same for every food
const SOURCES = { off: 'Open Food Facts', mine: 'Your saved product', usda: 'USDA' };

// The chip under the Food field says where the values came from: a food (brand · source ·
// barcode), a note such as a meal estimate's breakdown, or, while a photo is read, busyText.
function setFood(food, note) {
  if (!sheetState) return;
  sheetState.food = food;
  if (food || note) showResultsNear(false);
  sheetState.estimated = false; // applyMeal sets it after this
  sheetState.note = note || (food ? [food.brand, SOURCES[food.source], food.barcode].filter(Boolean).join(' · ') : null);
  renderChip();
  followFood();
}
function renderChip(busyText) {
  const text = busyText || (sheetState && sheetState.note);
  $('#f-food').hidden = !text;
  $('#f-food').classList.toggle('busy', Boolean(busyText));
  $('#f-food-text').textContent = text || '';
  $('#f-food-more').hidden = Boolean(busyText) || !(sheetState && sheetState.estimated && sheetState.meal);
}

// Fill the form from a food, amount left for you. The values are per 100 g/ml, or per oz/fl oz if
// you use those; with a note there's a label to compare with or to type from, so per 100 g/ml.
// saved: the product as the server has it, when the food's values come from a label photo.
function useFood(food, note, saved) {
  const copy = JSON.parse(JSON.stringify(food));
  copy.portions ||= {};
  sheetState.saved = saved !== undefined ? saved : food.barcode && food.source ? food : null;
  setFood(copy, note);
  fName.value = copy.name;
  fAmount.value = '';
  if (!copy.per) fillValues(null);
  setBasis('per');
  setUnit(note ? copy.unit : foodUnit(copy.unit));
  labelUnits();
  clearErrors();
}

function fillValues(v) {
  fields.kcal.value = v ? g1(v.kcal) : '';
  for (const [k] of MACROS) fields[k].value = v ? inputVal(v[k]) : '';
}

// The values typed in the number fields, or null while kcal is missing or something isn't a number.
function typedValues() {
  const v = {};
  for (const [k, el] of Object.entries(fields)) {
    const n = parseNum(el.value);
    if (Number.isNaN(n) || (k === 'kcal' && n === null)) return null;
    v[k] = n ?? 0;
  }
  return v;
}

// A food's values per 100 g/ml, if only through what one piece weighs, or null.
function labelPer(food) {
  const w = food.each && (UNITS[food.each.unit].holds || food.portions[food.each.unit]);
  return food.per || (w > 0 ? scaled(food.each.values, 100 / w) : null);
}
const isEach = food => Boolean(food.each) && food.each.unit === formUnit; // known for one of the form's unit

// The unit whose weight the form asks for, because it links the food's values to the form's unit.
function weightUnit() {
  const food = sheetState && sheetState.food;
  if (!food || formBasis !== 'per') return null;
  if (isMeasure(formUnit)) return food.per || !food.each || isMeasure(food.each.unit) ? null : food.each.unit;
  if (food.barcode) return formUnit; // the weight is saved with the product
  return isEach(food) || !labelPer(food) ? null : formUnit;
}

// While a food is in use and values are "per", the numbers are its values for the form's unit:
// per 100 g/ml, for one oz, or for one piece/cup/... through the weight field (filled when the food
// knows it).
// They are empty while they can't be worked out, never those of another unit.
function followFood() {
  const food = sheetState && sheetState.food;
  const unit = weightUnit();
  $('#f-weight-row').hidden = !unit;
  const w = unit && food.portions[unit];
  fWeight.value = w ? g1(w) : '';
  if (unit) {
    $('#f-weight-label').textContent = `1 ${UNITS[unit].each || unit} ${food.unit === 'ml' ? 'holds' : 'weighs'}`;
    $('#f-weight-unit').textContent = food.unit;
  }
  if (!food || formBasis !== 'per') return;
  if (isEach(food)) fillValues(food.each.values);
  else if (food.per || food.each) weightToValues();
  // else a new product: the values are typed
}

function weightToValues() {
  const food = sheetState.food;
  const per = labelPer(food);
  const w = parseNum(fWeight.value);
  if (isMeasure(formUnit)) fillValues(per && fromLabel(per, formUnit));
  else fillValues(per && w > 0 ? scaled(per, w / 100) : null);
}

// Values typed over a food's stay with it when the unit changes and changes back.
function keepTypedLabel() {
  const food = sheetState && sheetState.food;
  const v = food && formBasis === 'per' ? typedValues() : null;
  if (!v) return;
  const label = labelPer(food);
  if (isMeasure(formUnit)) {
    if (!sameValues(v, label && fromLabel(label, formUnit))) { food.per = toLabel(v, formUnit); food.each = null; }
  } else if (isEach(food) ? !sameValues(v, food.each.values) : !(label && parseNum(fWeight.value) > 0)) {
    food.each = { unit: formUnit, values: v };
  }
}

// What to save for a scanned product when the entry is added: null when nothing changed, or when
// its values per 100 g/ml can't be known (logged per piece without a weight). Database foods
// without a barcode (USDA) are never changed.
function productToSave(per) {
  const food = sheetState.food;
  if (!food || !food.barcode || formBasis !== 'per') return null;
  const draft = { name: fName.value.trim(), brand: food.brand || '', unit: food.unit, per: food.per, portions: { ...food.portions } };
  if (!isCount(formUnit)) { draft.unit = formUnit; draft.per = per; }
  else if (isMeasure(formUnit)) { // in oz: only a change counts, since these values are rounded
    if (!sameValues(per, draft.per && fromLabel(draft.per, formUnit))) {
      draft.unit = UNITS[formUnit].of;
      draft.per = toLabel(per, formUnit);
    }
  } else if (!draft.per) {
    const w = draft.portions[formUnit];
    if (!(w > 0)) return null;
    draft.per = scaled(per, 100 / w);
  }
  if (!draft.name) return null;
  const r1 = v => Object.fromEntries(Object.keys(fields).map(k => [k, Math.round((v[k] || 0) * 10) / 10]));
  draft.per = r1(draft.per);
  const same = (a, b) => JSON.stringify([a.name, a.brand, a.unit, r1(a.per), Object.entries(a.portions).sort()])
    === JSON.stringify([b.name, b.brand, b.unit, r1(b.per), Object.entries(b.portions).sort()]);
  return sheetState.saved && same(draft, sheetState.saved) ? null : draft;
}

$('#f-food-clear').addEventListener('click', () => {
  cancelPhoto();
  sheetState.meal = null; // forget the estimate's photo too
  setFood(null);
  showPhotoPanel(null);
  updatePreview();
});
fWeight.addEventListener('input', () => {
  const food = sheetState && sheetState.food;
  const unit = weightUnit();
  if (!unit) return;
  const w = parseNum(fWeight.value);
  if (w > 0) food.portions[unit] = w; else delete food.portions[unit];
  if (food.per && isEach(food)) food.each = null; // from here on they come from the weight
  if (food.per || (food.each && !isEach(food))) weightToValues(); // else they are typed for one
  updatePreview();
  if (!$('#form-error').hidden) clearErrors();
});

// oz and fl oz are in the unit list only with imperial units, or for a food that was logged in one
// of them (also).
const offeredUnits = also => Object.keys(UNITS).filter(u => !UNITS[u].holds || imperial() || u === also);
function listUnits(also) {
  fUnit.innerHTML = offeredUnits(also).map(u => `<option value="${u}"></option>`).join('');
  labelUnits();
}
// It reads with the amount: "1 slice", "2 slices".
function labelUnits() {
  const n = parseNum(fAmount.value);
  for (const o of fUnit.options) o.textContent = unitName(o.value, n);
}

// "Per" mode: show what the entry will add, worked out as you type.
function updatePreview() {
  const p = $('#f-preview');
  p.hidden = formBasis !== 'per';
  if (p.hidden) return;
  const amt = parseNum(fAmount.value);
  const v = Object.fromEntries(Object.entries(fields).map(([k, el]) => [k, parseNum(el.value)]));
  if (!(amt > 0)) { p.textContent = 'Enter the amount to work out the totals.'; return; }
  const food = sheetState && sheetState.food;
  const { holds, of } = UNITS[formUnit];
  const w = holds || (food && isCount(formUnit) ? parseNum(fWeight.value) : null);
  const amtText = `${g2(amt)} ${unitName(formUnit, amt)}${w > 0 ? ` (${g1(amt * w)} ${of || food.unit})` : ''}`;
  if (v.kcal === null || Object.values(v).some(Number.isNaN)) { p.textContent = `Totals for ${amtText} show here.`; return; }
  const t = k => ((v[k] || 0) * amt) / UNITS[formUnit].per;
  p.innerHTML = `${esc(amtText)} = <b>${kc(t('kcal'))} kcal</b> · ${macroLine({ protein: t('protein'), fat: t('fat'), carbs: t('carbs') }, g1)}`;
}

$('#f-basis').addEventListener('click', e => {
  const b = e.target.closest('button[data-v]');
  if (!b) return;
  keepTypedLabel();
  // a food's values become those of the amount; numbers you typed stay as they are
  const v = formBasis === 'per' && b.dataset.v === 'total' && sheetState.food && sheetState.mode === 'add' && typedValues();
  const amt = parseNum(fAmount.value);
  setBasis(b.dataset.v);
  if (v && amt > 0) fillValues(scaled(v, amt / UNITS[formUnit].per));
  clearErrors();
});
fUnit.addEventListener('change', () => { keepTypedLabel(); setUnit(fUnit.value); clearErrors(); });
fAmount.addEventListener('input', labelUnits);
for (const el of [fAmount, ...Object.values(fields)]) {
  el.addEventListener('input', () => {
    updatePreview();
    if (!$('#form-error').hidden) clearErrors(); // fixing a field clears the complaint
  });
}

function clearErrors() {
  $('#form-error').hidden = true;
  for (const el of [fAmount, fWeight, ...Object.values(fields)]) el.classList.remove('invalid');
}
function showFormError(msg) {
  const el = $('#form-error');
  el.textContent = msg;
  el.hidden = false;
}

// The API body for the form: totals (basis "total") or per values plus the amount.
function readForm() {
  clearErrors();
  const body = { name: fName.value.trim(), amount: null, unit: null };
  let firstBad = null;
  let msg = '';
  const bad = (el, text) => { el.classList.add('invalid'); msg ||= text; firstBad ||= el; };
  if (sheetState.mode === 'add' && !sheetState.food && body.name && (suggestions.length || dbFoods.length)
    && parseNum(fields.kcal.value) === null) bad(fields.kcal, 'Tap a food in the list below, or type its calories.');
  const amt = parseNum(fAmount.value);
  if (Number.isNaN(amt)) bad(fAmount, 'Use plain numbers, like 12.5.');
  else if (amt === 0) bad(fAmount, 'The amount must be above 0.');
  else if (amt !== null) { body.amount = amt; body.unit = formUnit; }
  else if (formBasis === 'per') bad(fAmount, `Enter the amount to use values per ${perText(formUnit)}.`);
  if (!$('#f-weight-row').hidden && Number.isNaN(parseNum(fWeight.value))) bad(fWeight, 'Use plain numbers, like 12.5.');
  const vals = {};
  for (const [k, el] of Object.entries(fields)) {
    const v = parseNum(el.value);
    if (k === 'kcal' && v === null) {
      const { food } = sheetState;
      const needWeight = !$('#f-weight-row').hidden && (food.per || food.each) && parseNum(fWeight.value) === null;
      if (needWeight) bad(fWeight, `Enter what ${$('#f-weight-label').textContent}, or type the values ${isMeasure(formUnit) ? `per ${perText(formUnit)}` : 'for one'}.`);
      else bad(el, 'Calories are required.');
    }
    else if (Number.isNaN(v)) bad(el, 'Use plain numbers, like 12.5.');
    else vals[k] = v ?? 0;
  }
  if (firstBad) { showFormError(msg); firstBad.focus(); return null; }
  if (formBasis === 'per') body.per = vals;
  else Object.assign(body, vals, { basis: 'total' });
  return body;
}

form.addEventListener('submit', async ev => {
  ev.preventDefault();
  if (!sheetState || saving) return;
  const vals = readForm();
  if (!vals) return;
  const { mode, day, entry } = sheetState;
  saving = true;
  $('#f-save').disabled = true;
  try {
    if (mode === 'edit') {
      await api('PATCH', `entries/${entry.id}`, vals);
      toast('Saved');
    } else {
      const product = vals.per ? productToSave(vals.per) : null;
      const isNew = product && !sheetState.saved;
      if (product) sheetState.saved = (await api('PUT', `barcode/${sheetState.food.barcode}`, product)).food;
      const saved = await api('POST', 'entries', { day, ...vals });
      prefs.set('unit', formUnit);
      prefs.set('basis', formBasis);
      toast(`Added ${saved.name || `${kc(saved.kcal)} kcal`}${isNew ? '; product saved' : ''}`);
    }
    closeSheet();
  } catch (e) {
    showFormError(e.message);
  } finally {
    saving = false;
    $('#f-save').disabled = false;
  }
});

$('#f-delete').addEventListener('click', async () => {
  if (!sheetState || !sheetState.entry || saving) return;
  saving = true;
  try {
    const gone = await api('DELETE', `entries/${sheetState.entry.id}`);
    closeSheet();
    toast(`Deleted ${gone.name || 'quick add'}`, 'Undo', async () => {
      const { id, per, ...back } = gone; // totals + basis restore it exactly
      try {
        await api('POST', 'entries', back);
        if (parseRoute().view === 'day' && !sheetState) route();
        toast('Restored');
      } catch (e) { toast(e.message); }
    });
  } catch (e) {
    showFormError(e.message);
  } finally {
    saving = false;
  }
});

$('#sheet-close').addEventListener('click', closeSheet);
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || signingIn) return;
  if (sheetState) closeSheet(); else if (copyState) closeCopy();
});

// Enter moves through the visible fields; Enter on the last one saves.
const order = [fName, fAmount, fWeight, fields.kcal, fields.protein, fields.fat, fields.carbs];
for (const [i, el] of order.entries()) {
  el.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.isComposing) return;
    e.preventDefault();
    const next = order.slice(i + 1).find(x => !x.closest('[hidden]'));
    if (next) next.focus(); else form.requestSubmit();
  });
}

// While you type a name, the results sit right under the Food field, where a phone's keyboard
// doesn't cover them. They go back under the form when you pick one or move on to another field.
function showResultsNear(near) {
  const list = $('#suggest');
  if (list.classList.contains('near') === near) return;
  list.classList.toggle('near', near);
  if (near) fName.closest('.field').after(list); else form.after(list);
  list.scrollTop = 0;
}
form.addEventListener('focusin', e => {
  if (e.target !== fName && e.target.matches('input, select, textarea')) showResultsNear(false);
});

fName.addEventListener('input', () => {
  if (!sheetState || sheetState.mode !== 'add') return;
  showResultsNear(Boolean(fName.value.trim()));
  $('#suggest').scrollTop = 0;
  clearTimeout(suggestTimer);
  suggestTimer = setTimeout(() => loadSuggestions(fName.value), 120);
});

async function loadSuggestions(q) {
  const seq = ++suggestSeq;
  let data;
  try { data = await api('GET', `foods?limit=15&q=${encodeURIComponent(q.trim())}`); } catch { return; }
  if (seq !== suggestSeq || !sheetState || sheetState.mode !== 'add') return;
  suggestions = data.foods;
  dbFoods = data.db || [];
  $('#suggest').hidden = false;
  renderLogged(q.trim());
  $('#suggest-db').hidden = !dbFoods.length;
  $('#db-list').innerHTML = dbFoods.map((f, i) => {
    const unit = foodUnit(f.unit), v = fromLabel(f.per, unit);
    return `<li><button type="button" data-i="${i}">
      <span class="sname">${esc(f.name)}</span>
      <span class="skcal">${kc(v.kcal)} <small>kcal</small></span>
      <span class="smacros">${esc(f.brand || SOURCES[f.source])} · per ${perText(unit)} · ${macroLine(v, g1)}</span>
    </button></li>`;
  }).join('');
}

function renderLogged(q) {
  const list = $('#suggest-list');
  $('#suggest-logged').hidden = !suggestions.length && dbFoods.length > 0;
  if (!suggestions.length) {
    $('#suggest-title').textContent = q ? 'No matches' : 'Recent';
    list.innerHTML = `<li class="hint">${q
      ? 'Nothing by that name yet. Fill in the numbers to add it as a new food, or scan its barcode.'
      : 'Foods you log show up here, so you can add them again in two taps.'}</li>`;
    return;
  }
  $('#suggest-title').textContent = q ? 'Logged before' : 'Recent';
  list.innerHTML = suggestions.map((f, i) => `<li><button type="button" data-i="${i}">
      <span class="sname">${esc(f.name)}</span>
      <span class="skcal">${kc(f.kcal)} <small>kcal</small></span>
      <span class="smacros">${esc(amountText(f))}${macroLine(f, g1)}${f.uses > 1 ? ` · logged ${f.uses}×` : ''}</span>
    </button></li>`).join('');
}

function picked(b) {
  showResultsNear(false);
  for (const x of document.querySelectorAll('#suggest .picked')) x.classList.remove('picked');
  b.classList.add('picked');
  if (sheet.contains(document.activeElement)) document.activeElement.blur(); // drop the keyboard
  sheet.scrollTo({ top: 0, behavior: 'smooth' });
}

$('#suggest-list').addEventListener('click', e => {
  const b = e.target.closest('button[data-i]');
  if (!b || !sheetState) return;
  cancelPhoto();
  setFood(null);
  fillForm(suggestions[Number(b.dataset.i)], true);
  clearErrors();
  picked(b);
});

$('#db-list').addEventListener('click', e => {
  const b = e.target.closest('button[data-i]');
  if (!b || !sheetState) return;
  cancelPhoto();
  useFood(dbFoods[Number(b.dataset.i)]);
  picked(b);
  fAmount.focus({ preventScroll: true }); // the one thing still missing
});

// ---------- barcode scanner ----------
// The camera needs a secure context (the https address) and Chrome's BarcodeDetector, which
// Android has; anywhere else the scanner screen just offers typing the number. Back closes it.
const scanner = $('#scanner');
const video = $('#scan-video');
const FORMATS = ['ean_13', 'ean_8', 'upc_a', 'upc_e'];
let scan = null; // { stream, detector, timer, busy } while the scanner is open
let ignorePop = false;

function scanStatus(msg) { $('#scan-status').textContent = msg; }

// Without a camera the screen is just the number field; why says what's missing.
function noCamera(why) {
  scanner.classList.toggle('nocam', Boolean(why));
  $('#scan-code').placeholder = why ? 'Barcode number' : 'Or type the number';
  if (why) scanStatus(why);
}

// The GS1 check digit (EAN-13, UPC-A, GTIN-14), as the server checks it: typos fail here at once.
function checkDigitOk(code) {
  const d = [...code].map(Number);
  const sum = d.slice(0, -1).reverse().reduce((a, n, i) => a + n * (i % 2 ? 1 : 3), 0);
  return (10 - (sum % 10)) % 10 === d[d.length - 1];
}

function openScanner() {
  if (scan || !sheetState) return;
  scan = {};
  history.pushState({ scanner: true }, ''); // same URL: Back pops this, not the sheet
  if (sheet.contains(document.activeElement)) document.activeElement.blur();
  $('#scan-code').value = '';
  scanner.hidden = false;
  const why = !window.isSecureContext ? 'Camera scanning needs the https address of kcal. Type the number for now.'
    : !('BarcodeDetector' in window) || !navigator.mediaDevices ? "This browser can't read barcodes. Type the number instead."
    : '';
  noCamera(why);
  if (why) { $('#scan-code').focus(); return; }
  startCamera(scan);
}

async function startCamera(s) {
  scanStatus('Starting the camera…');
  try {
    const formats = (await BarcodeDetector.getSupportedFormats()).filter(f => FORMATS.includes(f));
    if (!formats.length) throw Object.assign(new Error('no formats'), { name: 'NoFormats' });
    s.detector = new BarcodeDetector({ formats });
    s.stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
    });
    if (scan !== s) { stopCamera(s); return; } // closed while the permission prompt was up
    const [track] = s.stream.getVideoTracks();
    track.applyConstraints({ advanced: [{ focusMode: 'continuous' }] }).catch(() => {});
    video.srcObject = s.stream;
    await video.play();
    scanStatus('Point the camera at the barcode.');
    detect(s);
  } catch (e) {
    if (scan !== s) return;
    stopCamera(s);
    noCamera(e.name === 'NotAllowedError' ? 'kcal may not use the camera. Allow it in the site settings, or type the number.'
      : e.name === 'NotFoundError' ? 'No camera found. Type the number instead.'
      : e.name === 'NoFormats' ? "This phone can't read product barcodes. Type the number instead."
      : "The camera didn't start. Type the number instead.");
  }
}

async function detect(s) {
  if (scan !== s || s.busy) return;
  try {
    if (video.readyState >= 2) {
      const codes = await s.detector.detect(video);
      const code = codes.map(c => c.rawValue).find(v => /^\d{8,14}$/.test(v));
      if (code && scan === s && !s.busy) {
        if (navigator.vibrate) navigator.vibrate(40);
        lookup(code);
        return;
      }
    }
  } catch { /* a frame it couldn't read */ }
  s.timer = setTimeout(() => detect(s), 150);
}

function stopCamera(s) {
  clearTimeout(s.timer);
  if (s.stream) for (const t of s.stream.getTracks()) t.stop();
  s.stream = null;
  video.srcObject = null;
}

async function lookup(code) {
  const s = scan;
  if (!s || s.busy) return;
  s.busy = true;
  scanStatus(`Looking up ${code}…`);
  try {
    const res = await api('GET', `barcode/${encodeURIComponent(code)}`);
    if (scan !== s) return;
    closeScanner();
    applyLookup(res);
  } catch (e) {
    if (scan !== s) return;
    s.busy = false;
    scanStatus(e.message);
    if (s.stream) s.timer = setTimeout(() => detect(s), 1500); // try again after a moment
  }
}

// fromBack: the Back button already popped the scanner's history entry (or the sheet is closing).
function closeScanner(fromBack) {
  const s = scan;
  if (!s) return;
  scan = null;
  stopCamera(s);
  scanner.hidden = true;
  if (!fromBack) { ignorePop = true; history.back(); }
}

function applyLookup(res) {
  if (!sheetState) return;
  cancelPhoto();
  if (res.food) {
    useFood(res.food);
    if (finePointer) fAmount.focus();
    return;
  }
  const hint = res.hint || {};
  useFood({ barcode: res.barcode, source: null, name: hint.name || '', brand: hint.brand || '', unit: 'g', per: null, portions: {} },
    res.offline
      ? `Open Food Facts didn't answer. Type the label values per 100 g, and kcal will remember them for ${res.barcode}.`
      : `${res.barcode} is new to kcal. Type its label values per 100 g, and kcal will remember them.`);
  if (finePointer) (fName.value ? fields.kcal : fName).focus();
}

$('#f-scan').addEventListener('click', openScanner);
$('#scan-close').addEventListener('click', () => closeScanner());
$('#scan-form').addEventListener('submit', e => {
  e.preventDefault();
  const code = $('#scan-code').value.replace(/[\s-]/g, '');
  if (!/^(\d{8}|\d{12,14})$/.test(code)) { scanStatus('A barcode number has 8, 12, 13 or 14 digits.'); return; }
  if (code.length > 8 && !checkDigitOk(code)) { scanStatus("That barcode's last digit doesn't fit. Check the number."); return; }
  lookup(code);
});
window.addEventListener('popstate', () => {
  if (ignorePop) { ignorePop = false; return; }
  if (scan) closeScanner(true);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape' && scan && !signingIn) { e.stopImmediatePropagation(); closeScanner(); } }, true);

// ---------- photos: a nutrition label or a meal, read by Claude ----------
// The page shrinks the photo to 1600 px (a few hundred KB of JPEG) and posts it to /api/photo,
// which sends it to Anthropic, where Claude reads it; the photo menu says so before the first one.
// A label fills the form like a scanned product: values per 100 g/ml, the serving size as a
// portion, and if the form holds a scanned barcode, adding the entry saves the values for it. A
// meal fills whole-portion totals and shows the breakdown.
// Before a meal photo you can tell Claude more (size, ingredients, how much you ate); the photo
// is kept until the sheet closes, so "Tell Claude more" can correct an estimate without a new one.
const photoInput = $('#f-photo');
const mealPanel = $('#meal-panel');
const fDetails = $('#f-details');
let photoKind = 'label';
let photoSeq = 0; // bumped to drop the answer of a photo that's no longer wanted

// Under the Food row: the photo menu, the meal panel, or neither (null).
function showPhotoPanel(which) {
  if (which) showResultsNear(false);
  $('#photo-menu').hidden = which !== 'menu';
  mealPanel.hidden = which !== 'meal';
  $('#f-photo-btn').setAttribute('aria-expanded', String(which !== null));
  if (which !== 'meal') return;
  const again = Boolean(sheetState && sheetState.meal);
  $('#f-meal-again').hidden = !again;
  $('#f-meal-shoot').textContent = again ? 'New photo' : 'Take photo';
}

// The Food name as the user typed it, for the model; not the name an earlier estimate filled in.
function typedName() {
  const name = fName.value.trim();
  return name && name !== sheetState.mealName ? name : '';
}

function cancelPhoto() {
  photoSeq += 1;
  $('#f-photo-btn').disabled = false;
  if (sheetState) renderChip();
}

async function shrinkPhoto(file) {
  let bitmap;
  try { bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' }); }
  catch { throw new Error("kcal can't open that file as a photo."); }
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  if (bitmap.close) bitmap.close();
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

function applyLabel(res) {
  if (!res.readable) {
    showFormError("Couldn't read a nutrition label in that photo. Try again closer and straight on, without glare.");
    return;
  }
  const prev = sheetState.food;
  const barcode = (prev && prev.barcode) || null;
  const food = {
    barcode, source: barcode && prev.source ? prev.source : null,
    name: fName.value.trim() || res.name || '', brand: (prev && prev.brand) || '',
    unit: res.unit, per: res.per,
    portions: { ...(prev && prev.portions), ...(res.serving ? { serving: res.serving } : {}) },
  };
  const note = ['Read from the label photo. Check the numbers.', barcode && `Adding saves them for ${barcode}.`, res.note]
    .filter(Boolean).join(' ');
  useFood(food, note, barcode ? sheetState.saved : null);
  if (finePointer) (fName.value ? fAmount : fName).focus();
}

function applyMeal(res) {
  if (!res.is_food) { showFormError("That photo doesn't look like food."); return; }
  const unit = foodUnit('g');
  const weigh = grams => (imperial() ? g1(grams / UNITS.oz.holds) : String(Math.round(grams)));
  const parts = res.items.map(i => `${i.name} ${weigh(i.grams)} ${unit}`).join(', ');
  setFood(null, `Estimate (${res.confidence} confidence)${parts ? `: ${parts}` : ''}. ${res.assumptions} Adjust anything that looks off.`.replace(/\s+/g, ' '));
  sheetState.estimated = true;
  renderChip();
  if (!typedName()) fName.value = sheetState.mealName = res.name;
  const amount = weigh(res.items.reduce((sum, i) => sum + i.grams, 0));
  fAmount.value = amount > 0 ? amount : '';
  setBasis('total');
  setUnit(unit);
  labelUnits();
  fillValues(res.total);
  updatePreview();
}

function takePhoto(kind) {
  photoKind = kind;
  photoInput.value = '';
  photoInput.click(); // the camera (or a file picker on a computer)
}

$('#f-photo-btn').addEventListener('click', () => {
  const open = !$('#photo-menu').hidden || !mealPanel.hidden;
  showPhotoPanel(open ? null : 'menu');
});
$('#photo-menu').addEventListener('click', e => {
  const b = e.target.closest('button[data-kind]');
  if (!b) return;
  if (b.dataset.kind === 'meal') {
    showPhotoPanel('meal');
    if (finePointer) fDetails.focus();
    return;
  }
  showPhotoPanel(null);
  takePhoto('label');
});
// The panel stays open while the camera is up, so cancelling it comes back to the details.
$('#f-meal-shoot').addEventListener('click', () => takePhoto('meal'));
$('#f-meal-again').addEventListener('click', () => {
  if (!sheetState || !sheetState.meal) return;
  showPhotoPanel(null);
  readPhoto('meal', sheetState.meal.image);
});
$('#f-food-more').addEventListener('click', () => {
  showPhotoPanel('meal');
  fDetails.focus();
  mealPanel.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
});
photoInput.addEventListener('change', () => {
  const file = photoInput.files[0];
  if (!file || !sheetState) return;
  showPhotoPanel(null);
  readPhoto(photoKind, file);
});

// source: the File just taken, or the kept (already shrunk) JPEG of the last meal photo.
async function readPhoto(kind, source) {
  const seq = ++photoSeq;
  clearErrors();
  $('#f-photo-btn').disabled = true;
  renderChip(kind === 'label' ? 'Reading the label…' : `Estimating the meal…${config.photos_local ? '' : ' about 10 seconds'}`);
  try {
    const image = typeof source === 'string' ? source : await shrinkPhoto(source);
    if (seq !== photoSeq || !sheetState) return;
    sheetState.meal = kind === 'meal' ? { image } : null;
    const body = { kind, image };
    if (kind === 'meal') Object.assign(body, { hint: typedName(), details: fDetails.value.trim() });
    const res = await api('POST', 'photo', body);
    if (seq !== photoSeq || !sheetState) return;
    renderChip();
    if (kind === 'label') applyLabel(res); else applyMeal(res);
  } catch (e) {
    if (seq !== photoSeq || !sheetState) return;
    renderChip();
    showFormError(e.message);
  } finally {
    if (seq === photoSeq) $('#f-photo-btn').disabled = false;
  }
}

// ---------- copy entries from another day ----------
// Any logged day's entries can be copied to this day. Entries added within MEAL_GAP of each other
// are shown as one group (a meal logged in one sitting), so a usual lunch is one tap to pick.
const copySheet = $('#copy');
const MEAL_GAP = 20 * 60000;
let copyState = null; // { day, days: other logged days (newest first), i, entries, picked, seq, busy }

function mealGroups(entries) { // entries come in the order they were added
  const groups = [];
  let last = -Infinity;
  for (const e of entries) {
    const t = Date.parse(e.created_at);
    if (!groups.length || t - last > MEAL_GAP) groups.push([]);
    groups[groups.length - 1].push(e);
    last = t;
  }
  return groups;
}
function addedText(e, day) { // when the group was logged; its date only when that's another day
  const d = new Date(e.created_at);
  const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return iso(d) === day ? `Added ${time}` : `Added ${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}, ${time}`;
}
const countText = n => `${n} ${n === 1 ? 'entry' : 'entries'}`;
const sumKcal = list => list.reduce((a, e) => a + e.kcal, 0);

async function openCopyUI(day) {
  if (copyState && copyState.day === day) return;
  const wasOpen = !!copyState;
  const s = copyState = { day, days: [], i: 0, entries: [], picked: new Set(), seq: 0, busy: false };
  $('#copy-to').textContent = dayLabel(day) === 'Today' ? `To today, ${fullDate(day)}` : `To ${dayLabel(day)}`;
  $('#copy-error').hidden = true;
  $('#copy-nav').hidden = true;
  $('#copy-list').innerHTML = '';
  updateCopyButton();
  copySheet.scrollTop = 0;
  if (!wasOpen) {
    copySheet.hidden = false;
    void copySheet.offsetWidth;
    copySheet.classList.add('open');
    document.body.classList.add('locked');
  }
  try {
    const { days } = await api('GET', 'history?limit=90');
    if (copyState !== s) return;
    s.days = days.map(d => d.day).filter(d => d !== day);
    // start on the latest day before this one; with none, on the earliest one after it
    const before = s.days.findIndex(d => d < day);
    s.i = before >= 0 ? before : s.days.length - 1;
    await showCopyDay();
  } catch (e) { copyFail(e.message); }
}

function closeCopyUI() {
  if (!copyState) return;
  copyState = null;
  copySheet.classList.remove('open');
  document.body.classList.remove('locked');
  if (copySheet.contains(document.activeElement)) document.activeElement.blur();
  setTimeout(() => { if (!copyState) copySheet.hidden = true; }, 230);
}
function closeCopy() {
  if (!copyState) return;
  const day = copyState.day;
  if (sheetPushed) { sheetPushed = false; history.back(); } else go(dayHash(day));
}
function copyFail(msg) { $('#copy-error').textContent = msg; $('#copy-error').hidden = false; }

async function showCopyDay() {
  const s = copyState;
  const seq = ++s.seq;
  const src = s.days[s.i];
  s.picked.clear();
  s.entries = [];
  updateCopyButton();
  $('#copy-error').hidden = true;
  if (!src) {
    $('#copy-list').innerHTML = '<p class="empty">Nothing logged on other days yet.</p>';
    return;
  }
  $('#copy-nav').hidden = false;
  $('#copy-older').disabled = s.i >= s.days.length - 1;
  $('#copy-newer').disabled = s.i <= 0;
  $('#copy-src-title').textContent = dayLabel(src);
  $('#copy-src-sub').textContent = dayLabel(src) !== fullDate(src) ? fullDate(src) : ' ';
  const data = await api('GET', `day/${src}`);
  if (copyState !== s || seq !== s.seq) return;
  s.entries = data.entries;
  $('#copy-src-sub').textContent = [dayLabel(src) !== fullDate(src) ? fullDate(src) : '', `${kc(data.totals.kcal)} kcal`].filter(Boolean).join(' · ');
  $('#copy-list').innerHTML = mealGroups(data.entries).map((g, gi) => `<section class="copy-group">
      <label class="copy-ghead">
        <input type="checkbox" data-g="${gi}">
        <span class="cg-title">${esc(addedText(g[0], src))}</span>
        <span class="cg-kcal">${kc(sumKcal(g))} <small>kcal</small></span>
        <span class="cg-sub">${countText(g.length)}</span>
      </label>
      ${g.map(e => `<label class="copy-item">
          <input type="checkbox" data-id="${e.id}" data-in="${gi}">
          <span class="ci-name${e.name ? '' : ' quick'}">${esc(e.name || 'Quick add')}</span>
          <span class="ci-kcal">${kc(e.kcal)} <small>kcal</small></span>
          <span class="ci-sub">${esc(amountText(e))}${macroLine(e, g1)}</span>
        </label>`).join('')}
    </section>`).join('');
}

function updateCopyButton() {
  const btn = $('#copy-save');
  const s = copyState;
  const picked = s ? s.entries.filter(e => s.picked.has(e.id)) : [];
  btn.disabled = !picked.length || (s && s.busy);
  btn.textContent = picked.length ? `Copy ${countText(picked.length)} · ${kc(sumKcal(picked))} kcal` : 'Pick entries to copy';
  for (const head of document.querySelectorAll('#copy-list input[data-g]')) {
    const items = [...document.querySelectorAll(`#copy-list input[data-in="${head.dataset.g}"]`)];
    const n = items.filter(i => i.checked).length;
    head.checked = n === items.length;
    head.indeterminate = n > 0 && n < items.length;
  }
}

$('#copy-list').addEventListener('change', e => {
  const box = e.target;
  if (!copyState || box.type !== 'checkbox') return;
  const items = box.dataset.g !== undefined
    ? [...document.querySelectorAll(`#copy-list input[data-in="${box.dataset.g}"]`)] : [box];
  for (const i of items) {
    i.checked = box.checked;
    if (box.checked) copyState.picked.add(Number(i.dataset.id)); else copyState.picked.delete(Number(i.dataset.id));
  }
  updateCopyButton();
});
$('#copy-older').addEventListener('click', () => { if (copyState) { copyState.i += 1; showCopyDay().catch(e => copyFail(e.message)); } });
$('#copy-newer').addEventListener('click', () => { if (copyState) { copyState.i -= 1; showCopyDay().catch(e => copyFail(e.message)); } });
$('#copy-close').addEventListener('click', closeCopy);
$('#copy-save').addEventListener('click', async () => {
  const s = copyState;
  if (!s || s.busy || !s.picked.size) return;
  s.busy = true;
  updateCopyButton();
  try {
    const ids = s.entries.filter(e => s.picked.has(e.id)).map(e => e.id);
    const { entries } = await api('POST', 'entries/copy', { day: s.day, ids });
    closeCopy();
    toast(`Copied ${countText(entries.length)}`, 'Undo', async () => {
      try {
        for (const e of entries) await api('DELETE', `entries/${e.id}`);
        if (parseRoute().view === 'day' && !sheetState && !copyState) route();
        toast('Copy undone');
      } catch (e) { toast(e.message); }
    });
  } catch (e) {
    copyFail(e.message);
  } finally {
    s.busy = false;
    if (copyState === s) updateCopyButton();
  }
});

// ---------- History: weeks, and the weight trend ----------
function historyRow(d) {
  const g = d.goal;
  const weight = d.weight != null ? weightText(d.weight) : '';
  const date = `<span class="hdate">${esc(dayLabel(d.day))}${dayLabel(d.day) !== fullDate(d.day) ? `<small>${esc(fullDate(d.day))}</small>` : ''}</span>`;
  if (!d.entries) {
    return `<a class="hrow" href="#/day/${d.day}">${date}<span class="hkcal"><small>no food logged</small></span>
      <span class="hmacros">Weight ${weight}</span></a>`;
  }
  return `<a class="hrow${g && d.kcal > g.kcal ? ' over' : ''}" href="#/day/${d.day}">${date}
    <span class="hkcal">${kc(d.kcal)}${g ? `<small> / ${kc(g.kcal)}</small>` : ' <small>kcal</small>'}</span>
    ${g ? bar(d.kcal, g.kcal, 'kcal') : ''}
    <span class="hmacros">${macroLine(d, g0)} · ${countText(d.entries)}${weight ? ` · ${weight}` : ''}</span>
  </a>`;
}

const mondayOf = s => addDays(s, -((parseISO(s).getDay() + 6) % 7));
function rangeText(a, b) { // "10–16 Nov", "27 Oct – 2 Nov"
  const da = parseISO(a), db = parseISO(b);
  const o = { day: 'numeric', month: 'short' };
  const end = db.toLocaleDateString('en-GB', db.getFullYear() !== new Date().getFullYear() ? { ...o, year: 'numeric' } : o);
  return da.getMonth() === db.getMonth() ? `${da.getDate()}–${end}` : `${da.toLocaleDateString('en-GB', o)} – ${end}`;
}

function weekBlock(w) {
  const t = today(), thisWeek = mondayOf(t);
  const range = rangeText(w.start, w.end);
  const title = w.start === thisWeek ? 'This week' : w.start === addDays(thisWeek, -7) ? 'Last week' : range;
  const a = w.avg, g = w.goal;
  const todayLogged = w.days.some(d => d.day === t && d.entries);
  const lines = [];
  if (a) lines.push(`${macroLine(a, g0)} · average of ${w.logged} ${w.logged === 1 ? 'day' : 'days'}${todayLogged ? ', not counting today' : ''}`);
  if (w.weight) {
    const { avg, n } = w.weight;
    lines.push(`Weight ${n > 1 ? `${w1(fromKg(avg))} ${bodyUnit()} avg` : weightText(avg)}${w.weight.change !== null ? ` · ${signed(fromKg(w.weight.change))} ${bodyUnit()} from the week before` : ''}`);
  }
  return `<section class="week">
    <div class="week-head${a && g && a.kcal > g.kcal ? ' over' : ''}">
      <span class="wk-title">${esc(title)}${title !== range ? `<small>${esc(range)}</small>` : ''}</span>
      <span class="wk-kcal">${a ? `${kc(a.kcal)}<small>${g ? ` / ${kc(g.kcal)}` : ''} kcal a day</small>` : `<small>${todayLogged ? 'the average starts tomorrow' : 'no food logged'}</small>`}</span>
      ${a && g ? bar(a.kcal, g.kcal, 'kcal') : ''}
      ${lines.length ? `<span class="wk-sub">${lines.map(esc).join('<br>')}</span>` : ''}
    </div>
    <div class="hist">${w.days.map(historyRow).join('')}</div>
  </section>`;
}

// From here to renderHistory, weights are in the unit shown: ws = [{ day, weight }], oldest first.
// Weight trend: for each weigh-in, the mean of the weigh-ins in the 7 days up to it, which
// smooths out water and food swings. The rate is a straight-line fit over the last 4 weeks.
function weightTrend(ws) {
  return ws.map((w, i) => {
    const near = ws.slice(0, i + 1).filter(v => daysFrom(v.day, w.day) <= 6);
    return { day: w.day, weight: near.reduce((a, v) => a + v.weight, 0) / near.length };
  });
}
function weeklyRate(ws) {
  if (!ws.length) return null;
  const last = ws[ws.length - 1].day;
  const pts = ws.filter(w => daysFrom(w.day, last) <= 27).map(w => [daysFrom(ws[0].day, w.day), w.weight]);
  const span = pts.length ? pts[pts.length - 1][0] - pts[0][0] : 0;
  if (pts.length < 3 || span < 7) return null;
  const mx = pts.reduce((a, p) => a + p[0], 0) / pts.length, my = pts.reduce((a, p) => a + p[1], 0) / pts.length;
  const slope = pts.reduce((a, p) => a + (p[0] - mx) * (p[1] - my), 0) / pts.reduce((a, p) => a + (p[0] - mx) ** 2, 0);
  // fit(day) = the fitted line's weight on that day; the goal projection follows it forward
  const fit = d => my + slope * (daysFrom(ws[0].day, d) - mx);
  return { perWeek: slope * 7, perDay: slope, days: span + 1, from: addDays(ws[0].day, pts[0][0]), last, fit };
}

// The goal weight against the trend: how far the trend is from it and, while the 4-week line
// heads toward it, the day that line gets there ("at this pace"). Over a year out gets no date.
function goalOutlook(ws, goal) {
  if (goal == null || !ws.length) return null;
  const trend = weightTrend(ws);
  const gap = trend[trend.length - 1].weight - goal; // above the goal when > 0
  const out = { goal, eta: null, rate: null };
  const head = `Goal ${goalWeight(goal)} ${bodyUnit()}`, off = `${w1(Math.abs(gap))} ${bodyUnit()}`;
  if (Math.abs(gap) < 0.05) return { ...out, text: `${head} · you're there` };
  const rate = weeklyRate(ws);
  if (!rate || gap * rate.perDay >= 0) {
    return { ...out, text: `${head} · ${off} ${gap > 0 ? 'above' : 'below'} it${rate ? " · the trend isn't heading there" : ''}` };
  }
  // the line may already be past the goal while the 7-day trend isn't yet: "any day now"
  const days = Math.max(0, Math.ceil((goal - rate.fit(rate.last)) / rate.perDay));
  if (days > 365) return { ...out, text: `${head} · ${off} to go · over a year away at this pace` };
  const eta = addDays(rate.last, days);
  const when = eta <= today() ? 'any day now' : `around ${dayMonth(eta)}`;
  return { ...out, eta, rate, text: `${head} · ${off} to go · ${when} at this pace` };
}

function weightCard(ws, outlook) {
  if (!ws.length) {
    return `<section class="card wcard"><h2>Weight</h2>
      <p class="note">Add your weight on the Day tab, under the day's totals. Weigh in a few times a week and the trend shows up here.</p></section>`;
  }
  const last = ws[ws.length - 1];
  return `<section class="card wcard">
    <div class="wc-head"><h2>Weight</h2><span class="wc-now"><b>${weighIn(last.weight)}</b> ${bodyUnit()} <small>${esc(sinceText(last.day))}</small></span></div>
    ${ws.length > 1 ? '<div class="wchart"></div>' : ''}
    <p class="wc-readout" aria-live="polite"></p>
    <p class="wc-goal">${outlook ? esc(outlook.text) : '<a href="#/goal">Set a goal weight →</a>'}</p>
  </section>`;
}

function weightSummary(ws, trend) {
  if (ws.length < 2) return 'Weigh in a few more times to see the trend.';
  const rate = weeklyRate(ws);
  return `Trend ${w1(trend[trend.length - 1].weight)} ${bodyUnit()}${rate ? ` · ${signed(rate.perWeek)} ${bodyUnit()} a week over the last ${rate.days} days` : ''}`;
}

// The chart: weigh-ins as dots, the trend as a line; touching it reads out the nearest day.
// With a goal weight and a goal date, the 4-week fit line runs on a little past today (a third of
// the days shown, up to the goal date), so the weigh-ins keep most of the width; touching that
// part reads out its weight. The goal gets a dashed line once it's near the data; while it's far
// off, a "↓ goal 72 kg" note at the edge stands in, so the dots aren't squashed into a strip.
function drawWeightChart(card, ws, outlook) {
  const readout = card && card.querySelector('.wc-readout');
  if (!readout) return;
  const unit = bodyUnit();
  const trend = weightTrend(ws);
  const summary = weightSummary(ws, trend);
  readout.textContent = summary;
  const box = card.querySelector('.wchart');
  if (!box) return;
  const W = Math.max(240, box.clientWidth), H = box.clientHeight || 150;
  const L = 36, R = 10, T = 8, B = 22;
  const first = ws[0].day, lastDay = ws[ws.length - 1].day;
  let end = lastDay > today() ? lastDay : today();
  const proj = outlook && outlook.eta ? outlook.rate : null;
  let projEnd = null;
  // the goal date is the first whole day at or past the goal: don't draw or read out beyond it
  const projAt = d => (proj.perDay < 0 ? Math.max : Math.min)(proj.fit(d), outlook.goal);
  if (proj) {
    const ahead = addDays(end, Math.max(3, Math.round(daysFrom(first, end) / 3)));
    projEnd = outlook.eta < ahead ? outlook.eta : ahead;
    if (projEnd > end) end = projEnd;
  }
  const spanDays = Math.max(1, daysFrom(first, end));
  const all = [...ws.map(w => w.weight), ...trend.map(w => w.weight), ...(proj ? [proj.fit(proj.from), projAt(projEnd)] : [])];
  // the goal joins the scale only when that stretches it by at most 60%
  const dLo = Math.min(...all), dHi = Math.max(...all), reach = Math.max(fromKg(1), dHi - dLo) * 0.6;
  if (outlook && outlook.goal >= dLo - reach && outlook.goal <= dHi + reach) all.push(outlook.goal);
  let lo = Math.min(...all), hi = Math.max(...all);
  const step = [0.2, 0.5, 1, 2, 5, 10].find(s => (hi - lo) / s <= 3) || 20;
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  if (hi - lo < step * 2) hi = lo + step * 2;
  const goalOn = outlook && outlook.goal >= lo && outlook.goal <= hi; // rounding may take it in too
  const x = d => L + (daysFrom(first, d) / spanDays) * (W - L - R);
  const y = v => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(v);
  const label = v => (step < 1 ? v.toFixed(1) : String(Math.round(v)));
  const short = d => parseISO(d).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`Weight from ${weighIn(ws[0].weight)} ${unit} on ${fullDate(first)} to ${weighIn(ws[ws.length - 1].weight)} ${unit} on ${fullDate(ws[ws.length - 1].day)}`)}">
      ${ticks.map(v => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${label(v)}</text>`).join('')}
      <text x="${L}" y="${H - 5}">${esc(short(first))}</text>
      <text x="${W - R}" y="${H - 5}" text-anchor="end">${esc(short(end))}</text>
      ${goalOn ? `<line class="goal-line" x1="${L}" x2="${W - R}" y1="${y(outlook.goal).toFixed(1)}" y2="${y(outlook.goal).toFixed(1)}"/>
      <text class="goal-label" x="${L + 4}" y="${(y(outlook.goal) - 5).toFixed(1)}">goal</text>` : ''}
      ${outlook && !goalOn ? `<text class="goal-label" x="${L + 4}" y="${outlook.goal < lo ? H - B - 6 : T + 12}">${outlook.goal < lo ? '↓' : '↑'} goal ${esc(goalWeight(outlook.goal))} ${unit}</text>` : ''}
      ${proj ? `<line class="projection" x1="${x(proj.from).toFixed(1)}" y1="${y(proj.fit(proj.from)).toFixed(1)}" x2="${x(projEnd).toFixed(1)}" y2="${y(projAt(projEnd)).toFixed(1)}"/>` : ''}
      <line class="hover-line" x1="0" x2="0" y1="${T}" y2="${H - B}" visibility="hidden"/>
      <polyline class="trend" points="${trend.map(p => `${x(p.day).toFixed(1)},${y(p.weight).toFixed(1)}`).join(' ')}"/>
      ${ws.map((w, i) => `<circle class="dot" data-i="${i}" cx="${x(w.day).toFixed(1)}" cy="${y(w.weight).toFixed(1)}" r="4"/>`).join('')}
    </svg>`;
  const svg = box.querySelector('svg');
  const line = svg.querySelector('.hover-line');
  const dots = [...svg.querySelectorAll('.dot')];
  const show = ev => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    const at = addDays(first, Math.round(((px - L) / (W - L - R)) * spanDays));
    if (proj && at > lastDay) { // the projection
      const d = at > projEnd ? projEnd : at;
      line.setAttribute('x1', x(d)); line.setAttribute('x2', x(d)); line.setAttribute('visibility', 'visible');
      dots.forEach(dot => dot.classList.remove('on'));
      readout.textContent = `${fullDate(d)}: about ${w1(projAt(d))} ${unit} at this pace`;
      return;
    }
    let best = 0;
    ws.forEach((w, i) => { if (Math.abs(x(w.day) - px) < Math.abs(x(ws[best].day) - px)) best = i; });
    const bx = x(ws[best].day);
    line.setAttribute('x1', bx); line.setAttribute('x2', bx); line.setAttribute('visibility', 'visible');
    dots.forEach((d, i) => d.classList.toggle('on', i === best));
    readout.textContent = `${fullDate(ws[best].day)}: ${weighIn(ws[best].weight)} ${unit} · trend ${w1(trend[best].weight)} ${unit}`;
  };
  const hide = () => {
    line.setAttribute('visibility', 'hidden');
    dots.forEach(d => d.classList.remove('on'));
    readout.textContent = summary;
  };
  svg.addEventListener('pointerdown', show);
  svg.addEventListener('pointermove', show);
  svg.addEventListener('pointerleave', hide);
  svg.addEventListener('pointercancel', hide);
}

async function renderHistory(seq) {
  const t = today();
  const [first, { weights }, { goal }] = await Promise.all([
    api('GET', `weeks?limit=4&today=${t}`),
    api('GET', `weights?from=${addDays(t, -90)}`),
    api('GET', `goal?day=${t}`),
  ]);
  if (seq !== routeSeq) return;
  const ws = weights.map(w => ({ day: w.day, weight: fromKg(w.kg) }));
  const outlook = goalOutlook(ws, goal && goal.weight != null ? fromKg(goal.weight) : null);
  view.innerHTML = `<header class="pagehead"><h1>History</h1></header>
    ${weightCard(ws, outlook)}
    <section class="weeks"></section>
    <button class="more" type="button" hidden>Show older weeks</button>`;
  drawWeightChart(view.querySelector('.wcard'), ws, outlook);
  const list = view.querySelector('.weeks');
  const more = view.querySelector('.more');
  const add = page => {
    list.insertAdjacentHTML('beforeend', page.weeks.map(weekBlock).join(''));
    more.hidden = !page.more;
    more.dataset.before = page.weeks.length ? page.weeks[page.weeks.length - 1].start : '';
  };
  if (!first.weeks.length) list.innerHTML = '<p class="empty">No days logged yet.</p>';
  add(first);
  more.onclick = async () => {
    more.disabled = true;
    try { add(await api('GET', `weeks?limit=4&today=${t}&before=${more.dataset.before}`)); }
    catch (e) { toast(e.message); }
    finally { more.disabled = false; }
  };
}

// ---------- Goal ----------
function aboutBlock() { // at the bottom of the Goal page
  const link = (url, text) => `<a href="${esc(url)}" target="_blank" rel="noopener">${text}</a>`;
  return `<section class="about">
      <h2>About</h2>
      <p>kcal ${esc(config.version)}${config.repo ? ` · ${link(config.repo, 'Source code')}` : ''}</p>
      <p>Product data © ${link('https://world.openfoodfacts.org', 'Open Food Facts')} contributors, under the Open Database License.
        Generic foods from USDA FoodData Central.</p>
      ${config.login ? `<div class="signouts"><button class="signout" type="button">Sign out</button>
        <button class="signout-all" type="button">Sign out everywhere</button></div>` : ''}
    </section>`;
}

function unitsBlock() {
  return `<section class="card units">
      <h2 id="units-label">Units</h2>
      <div class="seg" role="radiogroup" aria-labelledby="units-label">
        <button type="button" role="radio" data-v="metric">Metric <small>kg, g, ml</small></button>
        <button type="button" role="radio" data-v="imperial">Imperial <small>lb, oz, fl oz</small></button>
      </div>
      <p class="note">For your weight and amounts of food, on all your devices. Entries keep the unit they were logged in.</p>
    </section>`;
}

function exportBlock() {
  const field = (id, label, day) => `<label class="field"><span>${label}</span>
      <input id="${id}" type="date" value="${day}"></label>`;
  return `<form class="card export" novalidate>
      <h2>Export</h2>
      <div class="dates">${field('x-from', 'From', addDays(today(), -29))}${field('x-to', 'To', today())}</div>
      <p class="form-error" role="alert" hidden></p>
      <button class="download" type="submit">Download CSV</button>
      <p class="note">Every entry from the first day to the last, for a spreadsheet. This is not a backup: your goals and weights are not in it.</p>
    </form>`;
}

async function saveFile(blob, name) {
  // In a home-screen app on an iPhone or iPad (only those have navigator.standalone), a download
  // opens a screen that has no way back: https://bugs.webkit.org/show_bug.cgi?id=290847. The share
  // sheet can save the file too, but browsers offer it only over https.
  if (navigator.standalone) {
    const files = [new File([blob], name, { type: 'text/csv' })];
    if (!navigator.canShare?.({ files })) throw new Error("The home-screen app can't save files without https. Open kcal in Safari instead.");
    try { await navigator.share({ files }); } catch (e) {
      if (e.name === 'NotAllowedError') throw new Error('That took too long. Tap Download CSV again.'); // the tap has to be recent
      if (e.name !== 'AbortError') throw e; // AbortError: closed without saving
    }
    return;
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

function wireExport(f) {
  const err = f.querySelector('.form-error');
  const btn = f.querySelector('.download');
  f.addEventListener('input', () => { err.hidden = true; });
  f.addEventListener('submit', async ev => {
    ev.preventDefault();
    err.hidden = true;
    btn.disabled = true;
    try {
      const [from, to] = ['#x-from', '#x-to'].map(id => f.querySelector(id).value);
      if (!from || !to) throw new Error('Pick the first and the last day.');
      if (from > to) throw new Error('The first day must not be after the last.');
      const csv = await api('GET', `export.csv?from=${from}&to=${to}`);
      if (!(await csv.text()).trim().includes('\n')) throw new Error('Nothing is logged on those days.'); // only the column names
      await saveFile(csv, 'kcal-export.csv');
    } catch (e) {
      err.textContent = e.message;
      err.hidden = false;
    } finally {
      btn.disabled = false;
    }
  });
}

function renderGoal(goal) {
  const v = k => (goal ? (k === 'kcal' ? String(goal.kcal) : inputVal(goal[k])) : '');
  const unitField = (id, label, unit, value) => `<label class="field"><span>${label}</span>
      <span class="unit-wrap"><input id="${id}" inputmode="decimal" value="${esc(value)}"><span class="unit">${unit}</span></span></label>`;
  view.innerHTML = `<header class="pagehead"><h1>Goal</h1>
      <p>${goal ? `Current goal since ${esc(fullDate(goal.effective_from))}` : 'No goal yet'}</p></header>
    <form class="card goal" novalidate autocomplete="off">
      ${unitField('g-kcal', 'Calories', 'kcal', v('kcal'))}
      <div class="grams">${MACROS.map(([k, label]) => unitField(`g-${k}`, `${label} <br>(optional)`, 'g', v(k))).join('')}</div>
      <p class="macro-sum" aria-live="polite"></p>
      ${unitField('g-weight', 'Goal weight (optional)', bodyUnit(), goal && goal.weight != null ? goalWeight(fromKg(goal.weight)) : '')}
      <p class="form-error" role="alert" hidden></p>
      <button class="primary" type="submit">Save goal</button>
      <p class="note">A new goal applies from today. Past days keep the goal they had, and days before your first goal show that one. The weight chart in History shows your goal weight and when the trend should reach it.</p>
    </form>
    ${unitsBlock()}
    ${exportBlock()}
    ${aboutBlock()}`;
  wireExport(view.querySelector('.export'));
  if (config.login) {
    view.querySelector('.signout').onclick = () => signOut(false);
    view.querySelector('.signout-all').onclick = () => signOut(true);
  }
  const f = view.querySelector('form');
  const inp = k => f.querySelector(`#g-${k}`);
  let goalKg = goal ? goal.weight : null; // what the goal weight field shows, unrounded
  const seg = view.querySelector('.units .seg');
  setSeg(seg, imperial() ? 'imperial' : 'metric');
  seg.addEventListener('click', async ev => { // saved at once; the form above keeps what is typed in it
    const b = ev.target.closest('button[data-v]');
    if (!b || b.getAttribute('aria-checked') === 'true') return;
    let units;
    try { ({ units } = await api('PUT', 'settings', { units: b.dataset.v })); } catch (e) { toast(e.message); return; }
    const typed = parseNum(inp('weight').value);
    if (typed > 0) goalKg = typedKg(typed, goalKg);
    config.units = units;
    if (typed > 0) inp('weight').value = goalWeight(fromKg(goalKg));
    inp('weight').parentElement.querySelector('.unit').textContent = bodyUnit();
    err.hidden = true;
    setSeg(seg, units);
  });
  const sum = f.querySelector('.macro-sum');
  const err = f.querySelector('.form-error');
  const update = () => {
    const [p, fat, c] = MACROS.map(([k]) => parseNum(inp(k).value) || 0);
    const kcal = parseNum(inp('kcal').value);
    const fromMacros = Math.round(4 * p + 9 * fat + 4 * c);
    sum.classList.remove('off');
    if (!fromMacros) { sum.textContent = ''; return; }
    let text = `Macros add up to ${kc(fromMacros)} kcal`;
    if (kcal > 0) {
      const diff = fromMacros - kcal;
      if (Math.abs(diff) <= Math.max(25, kcal * 0.02)) text += ', which matches the calorie goal.';
      else { text += `, ${kc(Math.abs(diff))} ${diff > 0 ? 'over' : 'under'} the calorie goal.`; sum.classList.add('off'); }
    }
    sum.textContent = text;
  };
  f.addEventListener('input', () => { update(); err.hidden = true; });
  update();
  f.addEventListener('submit', async ev => {
    ev.preventDefault();
    err.hidden = true;
    const body = { from: today() };
    for (const k of ['kcal', ...MACROS.map(([k]) => k)]) {
      const val = parseNum(inp(k).value);
      if (Number.isNaN(val) || (k === 'kcal' && !(val > 0))) {
        err.textContent = k === 'kcal' ? 'Enter a calorie goal.' : 'Use plain numbers, like 12.5.';
        err.hidden = false;
        inp(k).focus();
        return;
      }
      body[k] = val ?? 0;
    }
    const weight = parseNum(inp('weight').value); // blank = no goal weight
    if (weight !== null && !weightOk(weight)) {
      err.textContent = `Enter a goal weight ${rangeHint()}, or leave it empty.`;
      err.hidden = false;
      inp('weight').focus();
      return;
    }
    body.weight = weight === null ? null : typedKg(weight, goalKg);
    const btn = f.querySelector('.primary');
    btn.disabled = true;
    try {
      const { goal: saved } = await api('PUT', 'goal', body);
      toast('Goal saved');
      if (document.activeElement) document.activeElement.blur();
      view.querySelector('.pagehead p').textContent = `Current goal since ${fullDate(saved.effective_from)}`;
    } catch (e) {
      err.textContent = e.message;
      err.hidden = false;
    } finally {
      btn.disabled = false;
    }
  });
}

// ---------- wiring ----------
for (const a of document.querySelectorAll('.tabs a')) {
  a.addEventListener('click', e => { e.preventDefault(); go(a.getAttribute('href')); });
}
window.addEventListener('hashchange', route);
// Coming back to the page (phone unlocked, app switched): show fresh data, and the new
// "today" after midnight, in the units chosen meanwhile on another device. Not on the Goal tab,
// where it would wipe what you're typing.
const canRefresh = () => document.visibilityState === 'visible' && !sheetState && !copyState && parseRoute().view !== 'goal';
document.addEventListener('visibilitychange', async () => {
  if (!canRefresh()) return;
  const now = await api('GET', 'config').catch(() => config);
  if (!canRefresh()) return; // a form was opened meanwhile: its units must not change under it
  config = now;
  route();
});
loadConfig().then(() => config.signed_in || signIn()).then(route);
