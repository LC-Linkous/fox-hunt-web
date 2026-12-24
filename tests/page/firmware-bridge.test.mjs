// The page against the real firmware/code.py: two simulated boards in real time, one transmitting, one listening.
// The page's own simulated fox agrees with the page by construction; this is where the two can disagree.
// SPDX-License-Identifier: GPL-2.0-only
//
// Run:  node --test tests/page/firmware-bridge.test.mjs     (needs Playwright and python3; takes about three minutes)

import { test, before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
let pw = null;
try { pw = await import('playwright'); } catch { try { pw = await import('/opt/npm-tools/node_modules/playwright/index.mjs'); } catch {} }

let srv, base, browser, pages = [];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const post = (p, body = '') => fetch(base + p, { method: 'POST', body });
const ptt = async (b = 'tx') => (await (await fetch(`${base}/pins/${b}`)).json());
const air = list => post('/air', JSON.stringify(list));

before(async () => {
  if (!pw) return;
  try { browser = await pw.chromium.launch(); } catch { return; }
  srv = spawn(process.env.PYTHON || 'python3', [path.join(HERE, 'bridge.py')], { stdio: ['ignore', 'pipe', 'inherit'] });
  const port = await new Promise((ok, no) => { srv.stdout.once('data', d => ok(String(d).trim())); srv.once('error', no); srv.once('exit', c => no(new Error(`bridge.py exited: ${c}`))); });
  base = `http://127.0.0.1:${port}`;
});
after(async () => { if (browser) await browser.close(); if (srv) srv.kill(); });
beforeEach(async () => { if (base) { await post('/reset'); await sleep(900); } });
afterEach(async () => {
  const mine = pages; pages = [];
  for (const p of mine) await p.context().close();
  if (!base) return;
  for (const p of mine) assert.deepEqual(p.errors, [], 'no page errors');
  for (const b of ['tx', 'rx']) assert.equal((await ptt(b)).error, null, `${b}: the firmware kept running`);
});
const btest = (name, fn) => test(name, async t => { if (!browser) { if (process.env.REQUIRE_BROWSER) throw new Error('REQUIRE_BROWSER is set and Playwright/Chromium is not available'); return t.skip('Playwright/Chromium not available'); } await fn(t); });

/** A page connected to one board, module set. */
async function on(board, { connect = true } = {}) {
  const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(); pages.push(page); page.errors = [];
  page.on('pageerror', e => page.errors.push(e.message)); page.on('dialog', d => d.accept());
  await page.addInitScript({ path: path.join(HERE, 'bridge-serial.js') }); await page.addInitScript(b => { window.__board = b; }, board);
  page.T = id => page.evaluate(i => document.getElementById(i).textContent.trim(), id);
  page.until = (fn, arg, timeout = 12000) => page.waitForFunction(fn, arg, { timeout });
  await page.goto(base + '/index.html');
  if (connect) { await page.click('#sConnectBtn'); await connected(page); await page.click('#modeSetup'); await page.selectOption('#bandSel', 'vhf'); await page.until(() => /VHF/.test(document.getElementById('statusText').textContent)); }
  return page;
}
const connected = page => page.until(() => /^Connected/.test(document.getElementById('statusText').textContent), null, 15000);
/** The transmitting fox, callsign stored and armed, every hand tool unfolded. */
async function armed() {
  const tx = await on('tx');
  await tx.fill('#callsign', 'w1aw'); await tx.click('#callsignBtn'); await tx.until(() => /stored/.test(document.getElementById('foxStatus').textContent));
  await tx.click('#modeTx'); await tx.check('#txArm'); await tx.until(() => document.getElementById('txState').textContent === 'armed');
  await tx.evaluate(() => document.querySelectorAll('#txPanel details').forEach(d => { d.open = true; }));
  return tx;
}
const tune = async (page, f) => { await page.click('#modeBench'); await page.fill('#freq', f); await page.click('#tuneBtn'); await page.until(x => document.getElementById('tunedNow').textContent.startsWith(x), f); };
const keyedBy = async (want, ms) => { const t = Date.now(); while ((await ptt()).ptt_low !== want) { if (Date.now() - t > ms) return Infinity; await sleep(10); } return Date.now() - t; };

btest('Transmit fields reach the board when they are left, and are not put back', async () => {
  const tx = await armed();
  for (const [id, v] of [['foxDelay', '10'], ['txWpm', '20'], ['foxMsg', 'HELLO']]) { await tx.fill('#' + id, v); await tx.focus('#morseText'); }
  await sleep(2500);
  assert.deepEqual([await tx.inputValue('#foxDelay'), await tx.inputValue('#txWpm'), await tx.inputValue('#foxMsg')], ['10', '20', 'HELLO']);
  // and from a second page on the same board: that is what it holds
  await tx.fill('#foxDelay', '2'); await tx.focus('#morseText');     // under the firmware's minimum
  await tx.until(() => document.getElementById('foxDelay').value === '10');
});

btest('everything that transmits shows it, and Stop ends it within a second', async () => {
  const tx = await armed();
  const ways = {
    Morse: async () => { await tx.fill('#morseText', 'W1AW W1AW W1AW W1AW'); await tx.click('#morseBtn'); },
    pulses: () => tx.click('#keytestBtn'),
    beacon: () => tx.click('#foxBtn'),
    'console Morse': async () => { if (await tx.locator('#sendInput').isHidden()) await tx.click('#conToggle'); await tx.fill('#sendInput', 'morse W1AW W1AW W1AW'); await tx.press('#sendInput', 'Enter'); },
  };
  for (const [name, go] of Object.entries(ways)) {
    await go(); assert.ok(await keyedBy(true, 3000) < 3000, `${name}: keyed`); await sleep(1200);      // past a status poll
    assert.equal(await tx.isVisible('#txStopBtn'), true, `${name}: Stop is there`); assert.equal(await tx.isVisible('#txBadge'), true, `${name}: tag`);
    await tx.click('#txStopBtn');
    await sleep(700); for (let i = 0; i < 8; i++) { assert.equal((await ptt()).ptt_low, false, `${name}: stays off after Stop`); await sleep(60); }
    await tx.until(() => document.getElementById('txStopBtn').hidden); assert.equal(await tx.T('txState'), 'armed', `${name}: still armed`);
  }
});

btest('the on-air tag never drops out during Morse, wherever the status poll lands', async () => {
  const tx = await armed(); await tx.fill('#morseText', 'EEEE');
  for (let i = 0; i < 6; i++) {
    await tx.waitForTimeout(170 * i); await tx.click('#morseBtn'); assert.ok(await keyedBy(true, 2000) < 2000); await sleep(350);
    assert.equal(await tx.isVisible('#txStopBtn'), true, `try ${i}`); await tx.until(() => document.getElementById('morseBtn').textContent === 'Send');
  }
});

btest('holding the key past the limit: the board lets go and the button says so', async () => {
  const tx = await armed(); const b = await tx.locator('#keyBtn').boundingBox();
  await tx.mouse.move(b.x + 5, b.y + 5); await tx.mouse.down(); await tx.until(() => /KEYED/.test(document.getElementById('keyBtn').textContent));
  await sleep(11800); assert.equal((await ptt()).ptt_low, false); assert.match(await tx.T('keyBtn'), /limit/i);
  await tx.mouse.up(); await tx.until(() => document.getElementById('keyBtn').textContent === 'Hold to key');
});

btest('Disconnect and leaving the page both stop the fox and disarm it', async () => {
  const tx = await armed(); await tx.click('#foxBtn'); assert.ok(await keyedBy(true, 3000) < 3000);
  await tx.click('#connectBtn'); await tx.until(() => /Not connected/.test(document.getElementById('statusText').textContent)); assert.equal((await ptt()).ptt_low, false);
  await tx.click('#connectBtn'); await connected(tx); await tx.click('#modeTx'); assert.equal(await tx.T('txState'), 'disarmed');
  await tx.check('#txArm'); await tx.until(() => document.getElementById('txState').textContent === 'armed');
  await tx.click('#foxBtn'); assert.ok(await keyedBy(true, 3000) < 3000);   // at once: the board's reply may still be on its way
  await tx.goto('about:blank'); assert.ok(await keyedBy(false, 1500) < 1500); await sleep(500); assert.equal((await ptt()).ptt_low, false);
});

for (const wire of [false, true]) for (const keying of ['tone', 'carrier']) {
  btest(`Hunt learns a ${keying} beacon's cycle ${wire ? 'from the SQ wire' : 'from RSSI'}`, async () => {
    const [tx, rx] = [await armed(), await on('rx')];
    await tx.selectOption('#txKeying', keying); await tx.click('#demoPresetBtn'); await tx.fill('#foxDelay', '6');
    if (wire) await rx.check('#sqWire');
    await tune(rx, '146.5000'); await tune(rx, '146.5650'); await rx.click('#modeHunt'); await rx.click('#hLiveBtn');
    await sleep(1500); await tx.click('#foxBtn');
    await rx.until(() => /from [3-9] bursts/.test(document.getElementById('hCycle').textContent), null, 75000);
    const m = /on (\d+) s every (\d+) s/.exec(await rx.T('hCycle'));
    // the truth, off the PTT pin: runs closer than 3 s are one transmission
    const runs = []; let start = null;
    for (const [ms, low] of (await ptt()).log) { if (low && start == null) start = ms; else if (!low && start != null) { const l = runs.at(-1); if (l && start - l[1] < 3000) l[1] = ms; else runs.push([start, ms]); start = null; } }
    const period = (runs[1][0] - runs[0][0]) / 1000, dur = (runs[0][1] - runs[0][0]) / 1000;
    assert.ok(Math.abs(m[2] - period) <= 1, `every ${m[2]} s, truth ${period.toFixed(1)}`); assert.ok(Math.abs(m[1] - dur) <= 1.2, `on ${m[1]} s, truth ${dur.toFixed(1)}`);
  });
}

btest('wire edges from one frequency are not credited to the next', async () => {
  const rx = await on('rx'); await rx.check('#sqWire');
  await air([{ f: 146.55, rssi: 200, on: 1, period: 3 }]); await tune(rx, '146.5500'); await sleep(10000);   // receiver stopped: the board keeps the edges
  await tune(rx, '146.5000'); await rx.click('#modeHunt'); await rx.click('#hLiveBtn'); await sleep(3500);
  assert.doesNotMatch(await rx.T('hCycle'), /bursts/); await air([]);
});

btest('unplugged: the same fox reconnects by itself, a different one is let go', async () => {
  const rx = await on('rx'); await rx.click('#modeHunt'); await rx.click('#hLiveBtn'); await rx.until(() => /Stop/.test(document.getElementById('hLiveBtn').textContent));
  await rx.evaluate(() => window.__serial.yank()); await rx.until(() => /plug it back in/.test(document.getElementById('statusText').textContent));
  await rx.evaluate(() => window.__serial.plug('tx')); await rx.until(() => /different fox/.test(document.getElementById('statusText').textContent), null, 15000);
  await rx.evaluate(() => window.__serial.plug('rx')); await connected(rx); await rx.until(() => /Stop/.test(document.getElementById('hLiveBtn').textContent));
});

btest('the receiver\'s keys work on Hunt and Bench only', async () => {
  const rx = await on('rx'); const live = () => rx.T('hLiveBtn');
  await rx.click('#modeSetup'); await rx.evaluate(() => document.activeElement.blur()); await rx.keyboard.press(' '); await rx.keyboard.press('r'); await sleep(400);
  assert.equal(await live(), 'Start receiver'); assert.equal(await rx.isVisible('#recBadge'), false);
  await rx.click('#modeHunt'); await rx.evaluate(() => document.activeElement.blur()); await rx.keyboard.press(' '); await sleep(400); assert.equal(await live(), 'Stop receiver');
});

btest('a port that never answers: the first-run page says what to do', async () => {
  const p = await on('rx', { connect: false });
  await p.evaluate(() => { navigator.serial.requestPort = async () => ({ getInfo: () => ({}), async open() { this.readable = new ReadableStream({}); this.writable = new WritableStream({}); }, async close() {} }); });
  await p.click('#sConnectBtn'); await p.until(() => /stock fox/i.test(document.getElementById('sErr').textContent), null, 20000);
  assert.equal(await p.isVisible('#sErr'), true); assert.equal(await p.isVisible('#toast'), false, 'one message, not two');
});

btest('the hunt follows a fox that weakens, does not blame an attenuator, and says when the fox is gone', async () => {
  const rx = await on('rx'); const fox = rssi => air([{ f: 146.55, rssi, on: 2, period: 5 }]);
  await fox(220); await tune(rx, '146.5500'); await rx.click('#modeHunt'); await rx.click('#hLiveBtn'); await rx.keyboard.press('b');
  await rx.until(() => document.getElementById('bWord').textContent === 'SAME', null, 20000);
  await fox(80); await rx.until(() => document.getElementById('bWord').textContent === 'COLDER', null, 15000);
  await rx.evaluate(() => { const s = document.getElementById('hAtten'); s.selectedIndex = 2; s.dispatchEvent(new Event('change')); }); await sleep(600);
  assert.equal(await rx.T('bWord'), '—', 'a new attenuator starts the comparison over');
  await air([]); await rx.until(() => /not heard/.test(document.getElementById('bLine').textContent), null, 20000); assert.equal(await rx.T('bNext'), 'silent');
});

btest('a session file cannot run script, and does not replace an unsaved recording by accident', async () => {
  const rx = await on('rx'); const file = o => ({ name: 's.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify({ tool: 'fox-hunt-web', kind: 'session', readings: [], scans: [], ...o })) });
  const load = async o => { const [fc] = await Promise.all([rx.waitForEvent('filechooser'), rx.evaluate(() => document.getElementById('sessLoadBtn').click())]); await fc.setFiles(file(o)); await sleep(700); };
  await rx.click('#modeHunt'); await rx.click('#hRecBtn'); await rx.click('#hLiveBtn'); await sleep(3000); await rx.click('#hLiveBtn'); await sleep(500); await rx.click('#hRecBtn'); const n = +await rx.T('recReadings'); assert.ok(n > 5);
  await load({}); assert.equal(+await rx.T('recReadings'), n, 'an empty session changes nothing');
  const bad = '<img src=x onerror="window.__pwn=1">';
  rx.removeAllListeners('dialog'); rx.once('dialog', d => d.dismiss()); await load({ readings: [{ t: 1, f: 146.565, rssi: 9 }] }); assert.equal(+await rx.T('recReadings'), n, 'asked, and the answer was no');
  rx.on('dialog', d => d.accept());
  await load({ readings: [{ t: 1, f: 146.565, rssi: 9 }], settings: { attenDb: 20, channels: [{ label: bad, f: 146.6 }] }, board: [{ f: 146.565, label: bad, id: bad }] });
  await rx.click('#modeHunt'); await sleep(700); assert.equal(await rx.evaluate(() => window.__pwn), undefined); assert.equal(+await rx.T('recReadings'), 1);
  await rx.click('#hLiveBtn'); await sleep(400); assert.equal(await rx.inputValue('#hAtten'), '0', 'the file\'s attenuator does not stay on this bench');
});

btest('a listening fox connected after a beacon receives: nothing of the last fox is left behind', async () => {
  const p = await armed(); await p.click('#foxBtn'); assert.ok(await keyedBy(true, 3000) < 3000);
  await p.click('#connectBtn'); await p.until(() => /Not connected/.test(document.getElementById('statusText').textContent));
  await p.evaluate(() => { window.__board = 'rx'; }); await p.click('#connectBtn'); await connected(p);
  await p.click('#modeSetup'); await p.selectOption('#bandSel', 'vhf'); await sleep(500);
  await p.click('#modeHunt'); await p.click('#hLiveBtn'); await p.until(() => /^\d+$/.test(document.getElementById('hRssi').textContent)); assert.equal(await p.T('hStatus'), '');
  await tune(p, '146.5200'); assert.equal(await p.isVisible('#txBadge'), false);
});

btest('Bench shows the settings the board has', async () => {
  const p = await on('rx'); await p.click('#modeBench');
  if (await p.locator('#sendInput').isHidden()) await p.click('#conToggle');
  for (const c of ['squelch 0', 'bw 0', 'volume 2']) { await p.fill('#sendInput', c); await p.press('#sendInput', 'Enter'); await sleep(300); }
  await p.reload(); await p.evaluate(() => document.getElementById('connectBtn').click()); await connected(p); await sleep(300);
  assert.deepEqual([await p.inputValue('#sqSel'), await p.inputValue('#bwSel'), await p.inputValue('#volSel')], ['0', '0', '2']);
  assert.equal(await p.evaluate(() => document.getElementById('demoBtn').disabled), true, 'the simulation is not a click away from a connected fox');
});

btest('nothing transmits outside the amateur allocations while that setting is on', async () => {
  const p = await armed(); await p.click('#modeBench');
  if (await p.locator('#sendInput').isHidden()) await p.click('#conToggle');
  await p.fill('#sendInput', 'tune 155.0625'); await p.press('#sendInput', 'Enter'); await p.until(() => /155\.0625/.test(document.getElementById('tunedNow').textContent));
  await p.click('#modeTx'); await p.click('#foxBtn'); await sleep(800); assert.match(await p.T('txStatus'), /outside the amateur/); assert.equal((await ptt()).ptt_low, false); assert.equal(await p.isVisible('#txBadge'), false);
  await p.click('#modeBench'); for (const c of ['tx on 1', 'fox start', 'morse E']) { await p.fill('#sendInput', c); await p.press('#sendInput', 'Enter'); await sleep(400); assert.equal((await ptt()).ptt_low, false, c); }
});

btest('Disarm stops Morse at once, and the Key button works from the keyboard', async () => {
  const p = await armed(); await p.fill('#morseText', 'W1AW W1AW W1AW W1AW'); await p.click('#morseBtn'); assert.ok(await keyedBy(true, 3000) < 3000);
  await p.click('#txDisarmBtn'); assert.ok(await keyedBy(false, 1000) < 1000); await p.until(() => document.getElementById('txState').textContent === 'disarmed');
  await p.check('#txArm'); await p.until(() => document.getElementById('txState').textContent === 'armed');
  await p.focus('#keyBtn'); await p.keyboard.down('Enter'); assert.ok(await keyedBy(true, 1500) < 1500); await p.keyboard.up('Enter'); assert.ok(await keyedBy(false, 1500) < 1500);
});

btest('tuning by hand ends Seek and goes on listening there', async () => {
  const p = await on('rx'); await air([{ f: 146.52, rssi: 200, on: 1, period: 1 }]); await p.click('#modeHunt'); await p.click('#hSeekBtn'); await sleep(2500);
  await tune(p, '146.5200'); await p.until(() => document.getElementById('hLiveBtn').textContent === 'Stop receiver'); assert.equal(await p.T('hSeekBtn'), 'Seek');
  await p.until(() => +document.getElementById('hRssi').textContent > 150); await air([]);
});
