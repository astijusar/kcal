// Makes the README's clip, docs/clip-<light|dark>.webp: searching for a food, adding it, the day's
// numbers, and the weight chart in History. An animated WebP, because GitHub plays that by itself in
// a README, and doesn't play a video file from the repository.
//   cd tests && npm run clip        (once before: npm ci && npx playwright install chromium)
// It uses the log, the stopped clock and the font of the pictures (demo.js). Watch it afterwards: the
// checks here only find cut-off names, errors, and messages that don't belong there.
const fs = require('fs'), path = require('path');
const { fillLog, stopClock, useFont, cutOff, frame } = require('./demo');
const DOCS = path.join(__dirname, '..', 'docs');
const STEP = 40; // ms a frame: 25 a second
const SCALE = 1.5; // 618 pixels wide, for about 300 in the README
const SCHEMES = ['light', 'dark'];
// Four foods, so that the fifth lands above the + button and the message.
const TODAY = [[['Porridge oats', 60], ['Milk', 250], ['Blueberries', 80]], [['Vegetable curry', 1]]];

// In the page, before its own code: time stands still until tick(ms) moves the timers and the
// transitions on. So every frame is exact, however long a screenshot takes. latency(url): how long
// the server seems to take to answer.
const holdTime = () => {
  let now = 0, id = 0, requests = 0;
  const timers = new Map(), { fetch, setTimeout } = window;
  window.setTimeout = (f, ms = 0, ...a) => { timers.set(++id, { at: now + ms, run: () => f(...a) }); return id; };
  window.clearTimeout = i => timers.delete(i);
  window.latency = () => 120;
  window.fetch = async (url, ...a) => {
    requests++;
    const r = await fetch(url, ...a), body = await r.arrayBuffer();
    requests--;
    await new Promise(done => window.setTimeout(done, window.latency(url)));
    return new Response(body, r);
  };
  // by then the page has done what it does at once, such as following a link
  const drawn = () => new Promise(r => requestAnimationFrame(() => setTimeout(r)));
  window.tick = async ms => { // resolves to whether the page may look different now
    do await drawn(); while (requests);
    now += ms;
    const moving = document.getAnimations(), due = [...timers].filter(([, t]) => t.at <= now);
    for (const a of moving) a.currentTime += ms;
    for (const [i, t] of due) { timers.delete(i); t.run(); }
    if (due.length) await drawn();
    return Boolean(moving.length || due.length);
  };
  // The finger: a spot that comes down for 320 ms, presses for 160 and fades away.
  window.finger = (x, y) => {
    let spot = document.getElementById('finger');
    if (!spot) {
      spot = Object.assign(document.createElement('div'), { id: 'finger' });
      spot.style.cssText = `position: fixed; z-index: 99; width: 46px; height: 46px; margin: -23px; border-radius: 50%; opacity: 0;
        pointer-events: none; background: rgba(90, 100, 95, .45); border: 2.5px solid #fff; box-shadow: 0 0 0 1.5px rgba(20, 30, 20, .55)`;
      document.body.append(spot);
    }
    Object.assign(spot.style, { left: `${x}px`, top: `${y}px` });
    spot.animate([{ opacity: 0, scale: 1.7 }, { opacity: 1, scale: 1, offset: 0.36 }, { opacity: 1, scale: 0.9, offset: 0.55 },
      { opacity: 0, scale: 1.5 }], 880);
  };
};

// In a page: the part of a picture that differs from the one before, as { x, y, width, height, webp },
// or null if nothing does. Exact, so that a message that faded away leaves no trace.
const change = async ([png, scale]) => {
  const canvas = await window.frame(png, scale), { width, height } = canvas;
  const now = new Uint32Array(canvas.getContext('2d').getImageData(0, 0, width, height).data.buffer), { before } = window;
  window.before = now;
  let left = width, top = height, right = -1, bottom = -1;
  for (let i = 0; i < now.length; i++) {
    if (before && before[i] === now[i]) continue;
    const x = i % width, y = (i - x) / width;
    left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = y;
  }
  if (right < 0) return null;
  left -= left % 2; top -= top % 2; // the format wants even numbers here
  const part = Object.assign(document.createElement('canvas'), { width: right + 1 - left, height: bottom + 1 - top });
  part.getContext('2d').drawImage(canvas, -left, -top);
  const [lossy, exact] = [0.8, 1].map(quality => part.toDataURL('image/webp', quality).split(',')[1]);
  return { x: left, y: top, width: part.width, height: part.height, webp: exact.length < lossy.length ? exact : lossy };
};

// Puts such parts together as an animated WebP that starts again at its end. parts: [part, ms] each.
// The format: https://developers.google.com/speed/webp/docs/riff_container
const animate = parts => {
  const number = (n, bytes) => { const b = Buffer.alloc(bytes); b.writeUIntLE(n, 0, bytes); return b; };
  const chunk = (name, ...data) => {
    const body = Buffer.concat(data);
    return Buffer.concat([Buffer.from(name), number(body.length, 4), body, Buffer.alloc(body.length % 2)]);
  };
  const size = ({ width, height }) => Buffer.concat([number(width - 1, 3), number(height - 1, 3)]);
  const pixels = webp => { // of the file's chunks, only the transparency and the picture
    const file = Buffer.from(webp, 'base64'), chunks = [];
    for (let at = 12, end; at < file.length; at = end) {
      const length = file.readUInt32LE(at + 4);
      end = at + 8 + length + length % 2;
      if (['ALPH', 'VP8 ', 'VP8L'].includes(file.toString('latin1', at, at + 4))) chunks.push(file.subarray(at, end));
    }
    return Buffer.concat(chunks);
  };
  return chunk('RIFF', Buffer.from('WEBP'),
    chunk('VP8X', number(0x12, 4), size(parts[0][0])), // animated, with transparency
    chunk('ANIM', number(0, 4), number(0, 2)), // no background, no end
    ...parts.map(([part, ms]) => chunk('ANMF', number(part.x / 2, 3), number(part.y / 2, 3), size(part), number(ms, 3),
      number(2, 1), pixels(part.webp)))); // 2: replaces what was there
};

// In the page (this needs an https or local address): how a browser reads such a file.
const play = async webp => {
  const decoder = new ImageDecoder({ type: 'image/webp', data: Uint8Array.from(atob(webp), c => c.charCodeAt(0)) });
  await Promise.all([decoder.tracks.ready, decoder.completed]);
  const { frameCount, repetitionCount } = decoder.tracks.selectedTrack;
  let ms = 0;
  for (let frameIndex = 0; frameIndex < frameCount; frameIndex++) ms += (await decoder.decode({ frameIndex })).image.duration / 1000;
  return { ms, pictures: frameCount, endless: repetitionCount === Infinity };
};

require('./browser')(async ({ BASE, browser, check, api, watchErrors }) => {
  await fillLog(api, TODAY);
  const page = await browser.newPage({ viewport: { width: 412, height: 892 }, deviceScaleFactor: SCALE, isMobile: true, hasTouch: true });
  watchErrors(page);
  await stopClock(page);
  await page.addInitScript(holdTime);
  await page.goto(BASE);
  await useFont(page);
  await page.addStyleTag({ content: 'input { caret-animation: manual; }' }); // a caret that doesn't blink
  const devtools = await page.context().newCDPSession(page);
  await devtools.send('Animation.enable');
  await devtools.send('Animation.setPlaybackRate', { playbackRate: 0 });
  while (!await page.locator('.entry').count()) await page.evaluate(() => window.tick(100));

  const clips = await Promise.all(SCHEMES.map(async colorScheme => {
    const framer = await browser.newPage();
    await framer.evaluate(`window.frame = ${frame}`);
    return { colorScheme, framer, parts: [], ready: Promise.resolve() };
  }));
  const times = []; // how long each picture stays, in ms
  const cut = new Set(), messages = new Set();
  const shoot = async () => {
    for (const clip of clips) {
      await page.emulateMedia({ colorScheme: clip.colorScheme });
      const png = (await page.screenshot({ caret: 'initial' })).toString('base64');
      clip.ready = clip.ready.then(async () => { clip.parts.push(await clip.framer.evaluate(change, [png, SCALE])); });
    }
    for (const name of await cutOff(page)) cut.add(name);
    for (const text of await page.locator('#toast:visible, .form-error:visible, .error:visible').allInnerTexts()) messages.add(text);
    times.push(0);
  };
  const film = async ms => {
    for (let t = 0; t < ms; t += STEP) {
      const changed = await page.evaluate(step => window.tick(step), STEP);
      if (changed || t === 0) await shoot();
      times[times.length - 1] += STEP;
    }
  };
  const tap = async selector => {
    const { x, y, width, height } = await page.locator(selector).boundingBox();
    const at = [x + width / 2, y + height / 2];
    await page.evaluate(([x, y]) => window.finger(x, y), at);
    await film(320);
    await page.mouse.move(...at); await page.mouse.down();
    await film(160);
    await page.mouse.up();
  };

  await film(1600);
  await tap('.fab'); await film(1400);
  await tap('#f-name'); await film(700);
  for (const letter of 'yog') { await page.keyboard.type(letter); await film(320); }
  await film(1200);
  await tap('#suggest-list button:has-text("Greek yogurt")'); await film(2200);
  // The day answers late, so that its new numbers come when the sheet no longer covers them.
  await page.evaluate(() => { window.latency = url => (url.includes('/day/') ? 700 : 120); });
  await tap('#f-save'); await film(4200);
  await tap('.tabs [data-tab=history]'); await film(4800);

  check(!cut.size, `nothing cut off ${[...cut].join(' | ')}`);
  check([...messages].join() === 'Added Greek yogurt', `one message: ${[...messages].join(' | ')}`);
  for (const { colorScheme, parts, ready } of clips) {
    await ready;
    const changes = [];
    for (const [i, part] of parts.entries()) if (part) changes.push([part, times[i]]); else changes.at(-1)[1] += times[i];
    const webp = animate(changes), file = `clip-${colorScheme}.webp`;
    fs.writeFileSync(path.join(DOCS, file), webp);
    const { ms, pictures, endless } = await page.evaluate(play, webp.toString('base64'));
    check(endless && pictures === changes.length && ms === times.reduce((a, b) => a + b, 0),
      `${file} plays: ${ms / 1000} s, ${pictures} pictures, ${Math.round(webp.length / 1000)} kB`);
  }
});
