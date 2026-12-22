// Runs the browser tests (tests/ui_*.js), each against its own throwaway kcal with an empty log,
// a fake Open Food Facts and a fake Claude or Ollama, all on free local ports. Suites run side by
// side, as many at once as there are cores; everything started here is stopped and deleted at the end.
//   cd tests && npm ci && npx playwright install chromium     (once)
//   npm test                 every suite
//   npm test -- ui_day       only the named ones
//   npm run screenshots      not a test: makes the README's pictures (screenshots.js)
//   npm run clip             not a test: makes the README's clip (clip.js)
// Settings: PYTHON (default python3), UI_PORT (first port to try, default 8400).
// A suite is started as `node ui_x.js <folder for screenshots>` with KCAL_URL and the settings of
// its server (below) in the environment. It fails with a FAIL line or an exit code other than 0.
const { spawn } = require('child_process');
const fs = require('fs'), net = require('net'), os = require('os'), path = require('path');

// What a suite's server gets besides the usual.
const SETTINGS = { ui_login: { KCAL_PASSWORD: 'test-password' } };
const NOT_TESTS = ['screenshots', 'clip']; // only run by name
const PHOTO_FAKE = { ui_no_photos: [], ui_local_photos: ['fake_local.py'] };
const FAKES = suite => ['fake_off.py', ...(PHOTO_FAKE[suite] || ['fake_claude.py'])];
const TIMEOUT = 5 * 60e3; // one suite
const PYTHON = process.env.PYTHON || 'python3';
const APP = path.join(__dirname, '..', 'app', 'server.py');
const SHOTS = path.join(__dirname, 'ui-shots');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kcal-ui-'));
const running = new Set();
// Not the whole environment: a real ANTHROPIC_API_KEY, say, must not reach a test server.
const base = Object.fromEntries(['PATH', 'HOME', 'LANG', 'TZ', 'SYSTEMROOT'].filter(k => process.env[k]).map(k => [k, process.env[k]]));

function start(command, args, env) {
  const child = spawn(command, args, { env, stdio: ['ignore', 'pipe', 'pipe'] });
  child.output = '';
  child.ended = new Promise(done => {
    child.on('error', e => { child.output += `${command}: ${e.message}\n`; done(1); });
    child.on('close', code => done(code ?? 1));
  }).finally(() => running.delete(child));
  for (const stream of [child.stdout, child.stderr]) stream.on('data', d => { child.output += d; });
  running.add(child);
  return child;
}

let nextPort = Number(process.env.UI_PORT || 8400);
async function freePort() {
  for (;;) {
    const port = nextPort++;
    const free = await new Promise(done => {
      const s = net.createServer().once('error', () => done(false));
      s.listen(port, '127.0.0.1', () => s.close(() => done(true)));
    });
    if (free) return port;
  }
}

async function until(child, ready) {
  for (let i = 0; i < 300; i++) { // 30 s
    const got = await ready();
    if (got) return got;
    if (!running.has(child)) break;
    await new Promise(r => setTimeout(r, 100));
  }
  throw new Error(`a server didn't start:\n${child.output}`);
}

async function run(suite) {
  const settings = { ...SETTINGS[suite] };
  const servers = [];
  try {
    for (const fake of FAKES(suite)) {
      const child = start(PYTHON, [path.join(__dirname, fake), String(await freePort())], base);
      servers.push(child);
      // It prints what kcal needs to find it: "fake Open Food Facts: OFF_URL=http://..."
      const found = await until(child, () => /\n/.test(child.output) && [...child.output.matchAll(/\b([A-Z][A-Z_]+)=(\S+)/g)]);
      for (const [, name, value] of found) settings[name] = value;
    }
    const port = await freePort(), url = `http://127.0.0.1:${port}/`;
    const app = start(PYTHON, [APP], { ...base, ...settings, PORT: port, BIND: '127.0.0.1', DB_PATH: path.join(tmp, suite, 'kcal.db') });
    servers.push(app);
    await until(app, () => fetch(`${url}healthz`).then(r => r.ok, () => false));

    const shots = path.join(SHOTS, suite);
    fs.rmSync(shots, { recursive: true, force: true });
    fs.mkdirSync(shots, { recursive: true });
    const test = start(process.execPath, [path.join(__dirname, `${suite}.js`), shots], { ...process.env, ...settings, KCAL_URL: url });
    const timer = setTimeout(() => { test.output += `FAIL took over ${TIMEOUT / 60e3} minutes\n`; test.kill(); }, TIMEOUT);
    const code = await test.ended;
    clearTimeout(timer);
    fs.writeFileSync(path.join(shots, 'output.txt'), test.output);
    const ok = code === 0 && !/^FAIL /m.test(test.output);
    return { ok, output: test.output + (ok ? '' : `--- its server said:\n${app.output}`) };
  } catch (e) {
    return { ok: false, output: `${e.message}\n` };
  } finally {
    for (const s of servers) s.kill();
    await Promise.all(servers.map(s => s.ended));
  }
}

function cleanUp() {
  for (const child of running) child.kill();
  fs.rmSync(tmp, { recursive: true, force: true });
}
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => { cleanUp(); process.exit(1); });

(async () => {
  const all = fs.readdirSync(__dirname).filter(f => /^ui_\w+\.js$/.test(f)).map(f => f.slice(0, -3));
  const wanted = process.argv.slice(2).map(a => path.basename(a, '.js'));
  const unknown = wanted.filter(w => !all.includes(w) && !NOT_TESTS.includes(w));
  if (unknown.length) throw new Error(`no such suite: ${unknown.join(', ')} (there are ${all.join(', ')})`);
  const queue = wanted.length ? wanted : all;
  let failed = 0, total = 0;
  const worker = async () => {
    for (let suite; (suite = queue.shift());) await report(suite);
  };
  const report = async suite => {
    const began = Date.now(), { ok, output } = await run(suite);
    if (!ok) failed++;
    const passes = (output.match(/^PASS /gm) || []).length;
    total += passes;
    // A suite that passed is one line; one that failed shows everything but its passes.
    console.log(`${ok ? 'ok    ' : 'FAILED'} ${suite}: ${passes} checks passed, ${((Date.now() - began) / 1000).toFixed(0)} s`);
    if (!ok) console.log(output.replace(/^PASS .*\n/gm, '').replace(/^/gm, '    '));
  };
  await Promise.all(Array.from({ length: os.availableParallelism() }, worker));
  console.log(`${failed ? `${failed} suites FAILED` : 'all passed'}: ${total} checks. Screenshots and output: ${SHOTS}`);
  process.exitCode = failed ? 1 : 0;
})().catch(e => { console.error(e.message); process.exitCode = 1; }).finally(cleanUp);
