// The page in headless Chromium against the simulated fox. No hardware.
// SPDX-License-Identifier: GPL-2.0-only
//
// Run:  node --test tests/page/        (needs `playwright` resolvable: npm i -D playwright, or NODE_PATH)
// Skipped, not failed, when Playwright or its Chromium is not available, so
// the plain device tests still run anywhere.

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.py': 'text/plain', '.png': 'image/png', '.svg': 'image/svg+xml', '.md': 'text/plain' };

let pw = null;
try { pw = await import('playwright'); } catch { try { pw = await import('/opt/npm-tools/node_modules/playwright/index.mjs'); } catch {} }

let server, base, browser;
before(async () => {
  if (!pw) return;
  server = http.createServer((req, res) => {
    const p = path.join(ROOT, decodeURIComponent(new URL(req.url, 'http://x').pathname));
    if (!p.startsWith(ROOT) || !fs.existsSync(p) || fs.statSync(p).isDirectory()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'content-type': TYPES[path.extname(p)] || 'application/octet-stream' }); fs.createReadStream(p).pipe(res);
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${server.address().port}/`;
  try { browser = await pw.chromium.launch(); } catch { browser = null; }
});
after(async () => { if (browser) await browser.close(); if (server) server.close(); });

/** test() whose body runs only when the browser came up (decided after `before`, not at registration). */
const ptest = (name, fn) => test(name, async t => { if (!browser) { if (process.env.REQUIRE_BROWSER) throw new Error('REQUIRE_BROWSER is set and Playwright/Chromium is not available'); return t.skip('Playwright/Chromium not available'); } await fn(t); });

/** A fresh page on the simulated fox, with every console error collected. */
async function demoPage({ viewport = { width: 1300, height: 900 }, geolocation = null, device = null, tab = '#modeBench' } = {}) {
  const ctx = await browser.newContext({ ...(device || { viewport }), ...(geolocation ? { geolocation, permissions: ['geolocation'] } : {}) });
  const page = await ctx.newPage(); const errors = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  await page.goto(base + 'index.html'); await page.waitForSelector('#sDemoBtn');
  await page.click('#sDemoBtn'); await page.waitForFunction(() => document.getElementById('statusText').textContent.includes('Simulated'));
  if (tab) await page.click(tab);   // most tests start on the Bench; the page itself opens on Hunt
  // open a sidebar section; 'setup' is the Setup page now, so that switches mode (and back to Bench on the next sidebar section)
  const open = async sec => {
    if (sec === 'setup') { await page.click('#modeSetup'); return; }
    if (sec === 'transmit') { await page.click('#modeTx'); await page.evaluate(() => document.querySelectorAll('#txPanel details').forEach(x => { x.open = true; })); return; }   // with every hand tool unfolded
    if (sec === 'hunt') { await page.click('#modeHunt'); return; }
    if (await page.evaluate(() => document.body.classList.contains('setup') || document.body.classList.contains('tx') || document.body.classList.contains('hunt'))) await page.click('#modeBench');
    const h = page.locator(`section[data-section="${sec}"] h2 button`); if (await h.getAttribute('aria-expanded') !== 'true') await h.click();
  };
  const text = async id => (await page.locator('#' + id).innerText()).trim();
  const close = async () => { assert.deepEqual(errors, [], 'no page errors'); await ctx.close(); };
  return { page, ctx, open, text, errors, close };
}

ptest('loads, connects to the simulated fox, identifies it', async () => {
  const d = await demoPage();
  assert.match(await d.text('statusText'), /Simulated · SA868 dual-band/);
  await d.open('setup'); assert.equal(await d.page.locator('#bandSel').inputValue(), 'dual'); await d.page.click('#modeBench');
  assert.equal(await d.page.locator('#tuneBtn').isDisabled(), false);
  await d.open('setup');
  assert.match(await d.text('fwBoardText'), /0\.6\.2, transmit, up to date/); assert.equal(await d.page.locator('#fwNvm').textContent(), 'yes');
  await d.close();
});

ptest('receiver: presets tune, live run fills the readout, stop restores the button', async () => {
  const d = await demoPage(); await d.open('receiver');
  await d.page.locator('#presets button').first().click();
  assert.equal(await d.text('tunedNow'), '146.5650 MHz');
  await d.page.click('#liveBtn');
  await d.page.waitForFunction(() => /^\d+$/.test(document.getElementById('rssiNow').textContent));
  await d.page.waitForFunction(() => document.getElementById('rateNow').textContent !== '—', null, { timeout: 8000 });
  assert.match(await d.text('rateNow'), /\d+(\.\d+)? \/ s/);
  assert.equal(await d.text('liveBtn'), 'Stop receiver');
  await d.page.click('#liveBtn'); assert.equal(await d.text('liveBtn'), 'Start receiver');
  // one reading on demand
  await d.page.click('#oneBtn'); assert.match(await d.text('rssiNow'), /^\d+$/);
  await d.close();
});

ptest('scan: one scan finds the keyed fox, pin-peak puts it on the board', async () => {
  const d = await demoPage(); await d.open('scan');
  await d.page.fill('#scanStart', '146.5000'); await d.page.fill('#scanStop', '146.6000'); await d.page.selectOption('#scanStep', '25');
  await d.page.click('#scanBtn');
  await d.page.waitForFunction(() => document.getElementById('scanPeak').textContent !== '—', null, { timeout: 10000 });
  assert.match(await d.text('scanPeak'), /146\.5\d{3}/);
  await d.page.click('#pinPeakBtn'); await d.open('hunt');
  assert.equal(await d.page.locator('#boardBody tr').count(), 1);
  assert.match(await d.page.locator('#boardBody tr').first().innerText(), /146\.5\d{3}/);
  await d.page.click('#boardClearBtn'); assert.equal(await d.page.locator('#boardBody tr').count(), 0);
  await d.close();
});

ptest('autoseek stops on the keyed fox and pins it', async () => {
  const d = await demoPage(); await d.open('scan');
  // clear of the simulated station on 146.520, which calls every 17 s and would rightly stop the seek too
  await d.page.fill('#scanStart', '146.5400'); await d.page.fill('#scanStop', '146.6000'); await d.page.selectOption('#scanStep', '25');
  await d.page.click('#seekBtn');
  await d.page.waitForFunction(() => /(stopped on|on) 146\.5(40|65|90)0 MHz/.test(document.getElementById('seekStatus').textContent), null, { timeout: 60000 });
  assert.equal(await d.page.locator('#seekSkipBtn').isDisabled(), false);
  await d.page.click('#seekBtn');
  await d.open('hunt'); assert.ok(await d.page.locator('#boardBody tr').count() >= 1);
  await d.close();
});

ptest('bearing capture with the heading slider finds the fox to the ENE', async () => {
  const d = await demoPage(); await d.open('receiver'); await d.page.click('#liveBtn'); await d.open('hunt');
  const slider = d.page.locator('#hHeadingSlider');
  await slider.evaluate(el => { el.value = 0; el.dispatchEvent(new Event('input', { bubbles: true })); });
  const btn = d.page.locator('#hCaptureBtn'); await btn.scrollIntoViewIfNeeded(); const box = await btn.boundingBox();
  await d.page.mouse.move(box.x + 10, box.y + 10); await d.page.mouse.down();
  for (let h = 0; h <= 360; h += 15) { await slider.evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })); }, h); await d.page.waitForTimeout(350); }
  await d.page.mouse.up();
  await d.page.waitForFunction(() => /bearing \d+°/.test(document.getElementById('captureStatus').textContent), null, { timeout: 5000 });
  const m = /bearing (\d+)°/.exec(await d.text('captureStatus')); const b = +m[1];
  assert.ok(Math.abs(b - 60) <= 20, `bearing ${b}° should be near 60°`);
  assert.equal(await d.page.locator('#bearingBody tr').count(), 1);
  await d.close();
});

ptest('session: record, save as JSON, load it back as a replay, return to live', async () => {
  const d = await demoPage(); await d.open('session');
  await d.page.click('#recBtn'); await d.open('receiver'); await d.page.click('#liveBtn'); await d.page.waitForTimeout(2500); await d.page.click('#liveBtn');
  await d.open('session'); assert.ok(parseInt(await d.text('recReadings'), 10) >= 10);
  const [dl] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#recJsonBtn')]);
  const file = await dl.path(); const sess = JSON.parse(fs.readFileSync(file, 'utf8'));
  assert.equal(sess.tool, 'fox-hunt-web'); assert.ok(sess.readings.length >= 10);
  const [chooser] = await Promise.all([d.page.waitForEvent('filechooser'), d.page.click('#sessLoadBtn')]);
  await chooser.setFiles(file);
  await d.page.waitForFunction(() => !document.getElementById('replayBadge').hidden);
  assert.equal(await d.page.locator('#clipPlayBtn').isDisabled(), false);
  await d.page.click('#clipExitBtn'); assert.ok(await d.page.locator('#replayBadge').isHidden());
  await d.close();
});

ptest('SQ wire: declared on the page, the carrier light follows the simulated pin', async () => {
  const d = await demoPage(); await d.open('setup');
  assert.equal(await d.text('sqLevel'), 'off');
  await d.page.check('#sqWire'); await d.page.waitForFunction(() => /quiet|carrier/.test(document.getElementById('sqLevel').textContent));
  await d.open('receiver'); await d.page.click('#liveBtn');
  // the keyed demo fox is on 12 s of 40: within 45 s both levels are seen
  const seen = new Set(); const t0 = Date.now();
  while (seen.size < 2 && Date.now() - t0 < 45000) { seen.add(await d.text('sqLevel')); await d.page.waitForTimeout(500); }
  assert.deepEqual([...seen].sort(), ['carrier', 'quiet']);
  await d.page.click('#liveBtn');
  await d.open('setup'); await d.page.uncheck('#sqWire'); await d.page.waitForFunction(() => document.getElementById('sqLevel').textContent === 'off');
  await d.close();
});

ptest('carrier-keyed Morse on the TX side: keying mode, demo preset, squelch test pulses', async () => {
  const d = await demoPage(); await d.open('setup'); await d.page.fill('#callsign', 'w1aw'); await d.page.click('#callsignBtn');
  await d.open('transmit'); await d.page.waitForFunction(() => !document.getElementById('txArm').disabled);
  assert.equal(await d.page.locator('#txKeying').isDisabled(), false, 'keying select is live on firmware 0.6.0');
  assert.equal(await d.page.locator('#keytestBtn').isDisabled(), true, 'pulses need arming');
  await d.page.selectOption('#txKeying', 'carrier'); await d.page.waitForFunction(() => /keying: carrier/.test(document.getElementById('txStatus').textContent));
  await d.page.check('#txArm'); await d.page.waitForFunction(() => !document.getElementById('keytestBtn').disabled);
  await d.page.click('#demoPresetBtn'); await d.page.waitForFunction(() => /demo preset/.test(document.getElementById('txStatus').textContent));
  assert.equal(await d.page.inputValue('#txWpm'), '12'); assert.equal(await d.page.inputValue('#foxDelay'), '20'); assert.equal(await d.page.inputValue('#foxMsg'), 'FOX');
  await d.page.click('#keytestBtn'); await d.page.waitForFunction(() => /sent 10 x \(200 on, 200 off\)/.test(document.getElementById('keytestNote').textContent), null, { timeout: 8000 });
  await d.page.selectOption('#txKeying', 'tone'); await d.page.waitForFunction(() => /keying: tone/.test(document.getElementById('txStatus').textContent));
  await d.close();
});

ptest('RX side: squelch timing from the SQ edges, and Morse decoded on the fox from the keyed demo fox', async () => {
  const d = await demoPage(); await d.open('receiver'); await d.page.fill('#freq', '146.5650'); await d.page.click('#tuneBtn'); await d.page.waitForFunction(() => document.getElementById('tunedNow').textContent.startsWith('146.5650'));
  await d.open('audio'); assert.equal(await d.page.locator('#foxDecodeChk').isDisabled(), true, 'decoding on the fox needs the wire');
  await d.open('setup'); await d.page.check('#sqWire'); await d.page.waitForFunction(() => /quiet|carrier/.test(document.getElementById('sqLevel').textContent));
  await d.page.fill('#expectedId', 'w1aw fox'); await d.page.press('#expectedId', 'Tab');
  await d.open('audio'); await d.page.check('#foxDecodeChk'); await d.page.waitForFunction(() => document.getElementById('foxDecodeText').textContent === 'listening');
  await d.open('sqtest'); await d.page.click('#sqtClearBtn'); await d.page.waitForFunction(() => /edges cleared/.test(document.getElementById('sqtOut').textContent));
  // the keyed demo fox is on 12 s of 40: idle for a cycle and a burst (52 s), the wire has recorded a full on-period and one burst has ended
  await d.page.fill('#sqtOn', '12000'); await d.page.fill('#sqtOff', '28000');   // the demo fox's own burst: a beacon can be measured the same way
  await d.page.waitForTimeout(53000); await d.page.click('#sqtReadBtn');
  await d.page.waitForFunction(() => /carrier seen on/.test(document.getElementById('sqtOut').textContent));
  assert.match(await d.text('sqtOut'), /carrier seen on:\s+median 120\d\d ms/, 'the 12 s burst shows as one carrier-on period');
  await d.open('receiver'); await d.page.click('#liveBtn');
  await d.page.waitForFunction(() => /W1AW FOX/.test(document.getElementById('foxDecodeText').textContent), null, { timeout: 15000 });
  assert.ok((await d.page.locator('#foxDecodeText .hit').count()) >= 7, 'the expected ID marks the matching characters');
  assert.match(await d.text('hFoxDecode'), /fox: W1AW FOX/);
  assert.match(await d.text('cwLog'), /on the fox 12 wpm\s+W1AW FOX/);
  await d.page.click('#liveBtn'); await d.close();
});

ptest('transmit on the receiver fox: arming needs a callsign; the receiver pauses while keyed', async () => {
  const d = await demoPage(); await d.open('transmit');
  assert.equal(await d.page.locator('#txArm').isDisabled(), true, 'no callsign yet');
  await d.open('setup'); await d.page.fill('#callsign', 'w1aw'); await d.page.click('#callsignBtn');
  await d.open('transmit'); await d.page.waitForFunction(() => !document.getElementById('txArm').disabled);
  await d.page.check('#txArm'); await d.page.waitForFunction(() => !document.getElementById('keyBtn').disabled);
  await d.page.click('#toneBtn'); await d.page.waitForFunction(() => /sent 800 Hz/.test(document.getElementById('txStatus').textContent), null, { timeout: 5000 });
  // the TX tag is on every tab while a beacon runs, and clicking it returns to Transmit
  await d.page.fill('#foxDelay', '5'); await d.page.click('#foxBtn'); await d.page.waitForFunction(() => !document.getElementById('txBadge').hidden);
  assert.match(await d.text('txBadge'), /beacon on 146\.5650/);
  await d.page.click('#modeBench'); assert.ok(await d.page.locator('#txBadge').isVisible(), 'tag stays on the bench');
  await d.page.click('#txBadge'); assert.ok(await d.page.locator('#txPanel').isVisible());
  assert.ok(await d.page.locator('#foxBtn').isHidden(), 'one way to stop while on the air'); await d.page.click('#txStopBtn'); await d.page.waitForFunction(() => document.getElementById('txBadge').hidden);
  assert.match(await d.text('txStatus'), /beacon stopped/); assert.equal(await d.text('txState'), 'armed');
  await d.page.uncheck('#txArm'); await d.page.waitForFunction(() => document.getElementById('keyBtn').disabled);
  await d.close();
});

ptest('disconnect disables the controls; reconnect brings them back', async () => {
  const d = await demoPage();
  await d.page.click('#demoBtn'); await d.page.waitForFunction(() => document.getElementById('statusText').textContent.includes('Not connected'));
  assert.equal(await d.page.locator('#tuneBtn').isDisabled(), true); assert.equal(await d.page.locator('#liveBtn').isDisabled(), true);
  await d.page.click('#demoBtn'); await d.page.waitForFunction(() => document.getElementById('statusText').textContent.includes('Simulated'));
  assert.equal(await d.page.locator('#tuneBtn').isDisabled(), false);
  await d.close();
});

ptest('hunt mode on an Android phone: panel shown, sidebar hidden, no horizontal scroll, touch live works', async () => {
  const d = await demoPage({ device: pw.devices['Pixel 7'] });
  await d.page.tap('#modeHunt');
  assert.ok(await d.page.locator('#huntPanel').isVisible()); assert.ok(await d.page.locator('#sidebar').isHidden());
  assert.ok(await d.page.locator('#firmwareSection').isHidden(), 'the installer is not in the hunt column');
  const over = await d.page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(over <= 0, `horizontal overflow ${over}px`);
  assert.match(await d.text('hGuideText'), /Start receiver/);
  await d.page.tap('#hLiveBtn'); await d.page.waitForFunction(() => /^\d+$/.test(document.getElementById('hRssi').textContent));
  await d.page.waitForFunction(() => /FOX IS ON|Listening on|floor/.test(document.getElementById('hGuideText').textContent), null, { timeout: 15000 });
  await d.page.tap('#hHelpBtn'); assert.ok(await d.page.locator('#hHelp').isVisible());
  // the heading slider stands in for a compass the phone did not offer
  await d.page.locator('#hHeadingSlider').evaluate(el => { el.value = 90; el.dispatchEvent(new Event('input', { bubbles: true })); });
  assert.match(await d.text('hHeading'), /90° \(manual\)/);
  await d.page.tap('#modeBench'); assert.ok(await d.page.locator('#huntPanel').isHidden());
  await d.close();
});

ptest('about page and the firmware section load without errors', async () => {
  const ctx = await browser.newContext(); const page = await ctx.newPage(); const errors = [];
  page.on('pageerror', e => errors.push(e.message)); page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto(base + 'about.html'); await page.waitForSelector('h1');
  await page.goto(base + 'index.html#firmwareSection'); await page.waitForSelector('#fwInstallBtn');
  assert.match(await page.locator('#fwVersionText').innerText(), /0\.6\.2/);
  const [dl] = await Promise.all([page.waitForEvent('download'), page.click('#fwDownloadBtn')]);
  const text = fs.readFileSync(await dl.path(), 'utf8');
  assert.match(text, /^TX_ENABLED = False$/m); assert.match(text, /FW_VERSION = "0\.6\.2"/);
  assert.deepEqual(errors, []); await ctx.close();
});

ptest('every tab: the top bar keeps the full width, and a phone never scrolls sideways', async () => {
  for (const viewport of [{ width: 1366, height: 768 }, { width: 390, height: 844 }, { width: 360, height: 740 }]) {
    const d = await demoPage({ viewport });
    for (const m of ['modeBench', 'modeHunt', 'modeTx', 'modeSetup']) {
      await d.page.click('#' + m);
      const [bar, over] = await d.page.evaluate(() => [document.querySelector('.topbar').getBoundingClientRect().width / document.documentElement.clientWidth, document.documentElement.scrollWidth - document.documentElement.clientWidth]);
      assert.equal(bar, 1, `${m} at ${viewport.width}: top bar width`); assert.ok(over <= 0, `${m} at ${viewport.width}: ${over}px overflow`);
    }
    await d.close();
  }
});

ptest('touch: buttons and fields are at least 40 px tall on every tab', async () => {
  const d = await demoPage({ device: pw.devices['Pixel 7'] });
  for (const m of ['modeBench', 'modeHunt', 'modeTx', 'modeSetup']) {
    await d.page.tap('#' + m);
    const small = await d.page.evaluate(() => [...document.querySelectorAll('.app .btn, .app select, .app input[type=number], .app input[type=text], .topbar .btn')].filter(e => e.offsetParent && e.getBoundingClientRect().height < 39.5).map(e => e.id || e.textContent));
    assert.deepEqual(small, [], m);
  }
  await d.close();
});

ptest('errors reach the user where the console is hidden; installer links work from Hunt', async () => {
  const d = await demoPage(); await d.open('hunt');
  await d.page.evaluate(() => { document.getElementById('freq').value = '100'; document.getElementById('tuneBtn').click(); });
  await d.page.waitForFunction(() => /outside/.test(document.getElementById('toast').innerText));
  await d.page.keyboard.press('Escape'); assert.ok(await d.page.locator('#toast').isHidden());
  await d.page.click('footer a[href="#firmwareSection"]');
  assert.ok(await d.page.locator('#fwInstallBtn').isVisible(), 'the link opened Setup with the installer on it');
  await d.close();
});

ptest('keyboard: 1-4 tabs, Space runs the receiver, R records; typing in a field is left alone; nothing transmits', async () => {
  const d = await demoPage(); await d.page.evaluate(() => document.activeElement.blur());
  await d.page.keyboard.press('1'); assert.ok(await d.page.locator('#huntPanel').isVisible());
  await d.page.keyboard.press(' '); await d.page.waitForFunction(() => document.getElementById('hLiveBtn').textContent === 'Stop receiver');
  await d.page.keyboard.press('r'); assert.ok(await d.page.locator('#recBadge').isVisible());
  await d.page.keyboard.press(' '); assert.equal(await d.text('hLiveBtn'), 'Start receiver');
  await d.page.keyboard.press('/'); assert.equal(await d.page.evaluate(() => document.activeElement.id), 'sendInput');
  await d.page.keyboard.type('r2'); assert.equal(await d.page.inputValue('#sendInput'), 'r2'); assert.ok(await d.page.locator('#huntPanel').isHidden());
  assert.ok(await d.page.locator('#txBadge').isHidden());
  await d.close();
});

ptest('a reload comes back to the tab it left; an unsaved recording asks before leaving', async () => {
  const d = await demoPage(); await d.open('setup'); await d.page.reload(); await d.page.waitForSelector('h1');
  assert.ok(await d.page.locator('#setupPanel').isVisible());
  await d.page.click('#demoBtn'); await d.page.waitForFunction(() => document.getElementById('statusText').textContent.includes('Simulated'));
  await d.open('session'); await d.page.click('#recBtn'); await d.open('receiver'); await d.page.click('#oneBtn');
  await d.page.waitForFunction(() => document.getElementById('recReadings').textContent === '1');
  const asks = () => d.page.evaluate(() => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; });
  assert.equal(await asks(), true);
  await d.open('session'); await d.page.click('#recBtn');
  await Promise.all([d.page.waitForEvent('download'), d.page.click('#recJsonBtn')]);
  assert.equal(await asks(), false, 'saved: free to go');
  await d.close();
});

ptest('unplugged and plugged back in: a new port object of the same fox reconnects without the chooser, receiver resumed, not armed', async () => {
  const ctx = await browser.newContext(); const page = await ctx.newPage(); const errors = []; page.on('pageerror', e => errors.push(e.message));
  // a Web Serial stand-in whose port is answered by the page's own simulated fox
  await page.addInitScript(() => {
    const serial = new EventTarget(); let chooser = 0;
    class Port extends EventTarget {
      getInfo() { return { usbVendorId: 0x303a, usbProductId: 0x1001 }; }
      async open() {
        const { DemoLink } = await import('/js/device/demo-link.js'); const sim = new DemoLink({ txEnabled: true, callsign: 'W1AW' });
        this.readable = new ReadableStream({ start: c => { this.ctl = c; } });
        sim._feed = b => { try { this.ctl.enqueue(b); } catch {} };
        this.writable = new WritableStream({ write: b => { sim._write(new TextDecoder().decode(b)); } });
      }
      async close() {}
      yank() { this.ctl.error(new Error('The device has been lost.')); }
    }
    const port = new Port(); window.__port = port; window.__chooser = () => chooser;
    // events from a port bubble to navigator.serial with the port as target
    port.dispatchToSerial = () => { /* as Chrome: a new object */ const back = new Port(); const e = new Event('connect'); Object.defineProperty(e, 'target', { value: back }); serial.dispatchEvent(e); };
    serial.requestPort = async () => { chooser++; return port; }; serial.getPorts = async () => [port];
    Object.defineProperty(navigator, 'serial', { value: serial, configurable: true });
  });
  await page.goto(base + 'index.html'); await page.click('#modeBench'); await page.click('#connectBtn');
  await page.waitForFunction(() => /^Connected/.test(document.getElementById('statusText').textContent), null, { timeout: 10000 });
  await page.click('#liveBtn'); await page.waitForFunction(() => /^\d+$/.test(document.getElementById('rssiNow').textContent));
  await page.evaluate(() => window.__port.yank());
  await page.waitForFunction(() => /plug it back in/.test(document.getElementById('statusText').textContent));
  await page.evaluate(() => window.__port.dispatchToSerial());
  await page.waitForFunction(() => /^Connected/.test(document.getElementById('statusText').textContent), null, { timeout: 10000 });
  await page.waitForFunction(() => document.getElementById('liveBtn').textContent === 'Stop receiver');
  assert.equal(await page.evaluate(() => window.__chooser()), 1, 'the chooser opened once, for the first connect');
  assert.equal(await page.evaluate(() => document.getElementById('txArm').checked), false);
  assert.deepEqual(errors, []); await ctx.close();
});

ptest('Hunt opens first, and once for a browser that remembered Bench; after that the last tab wins', async () => {
  const d = await demoPage({ tab: null });
  assert.ok(await d.page.locator('#huntPanel').isVisible()); assert.equal(await d.page.locator('.mode-tabs .btn').first().innerText(), 'Hunt');
  await d.page.evaluate(() => localStorage.setItem('fox-hunt-web.settings', JSON.stringify({ mode: 'bench' })));
  await d.page.reload(); await d.page.waitForSelector('h1'); assert.equal(await d.page.locator('#modeHunt').getAttribute('aria-pressed'), 'true', 'shown once after the update');
  await d.page.click('#modeBench'); await d.page.reload(); await d.page.waitForSelector('h1'); assert.ok(await d.page.locator('#sidebar').isVisible(), 'then Bench is remembered');
  await d.close();
});

ptest('big screen: RSSI named with its channel and scale, fits without scrolling, Esc leaves', async () => {
  for (const viewport of [{ width: 1366, height: 768 }, { width: 1920, height: 1080 }, { width: 1024, height: 768 }]) {
    const d = await demoPage({ viewport, tab: null });
    await d.page.click('#hBigBtn'); assert.ok(await d.page.locator('#bigPanel').isVisible()); assert.ok(await d.page.locator('.topbar').isHidden());
    await d.page.click('#bLiveBtn'); await d.page.waitForFunction(() => /^\d+$/.test(document.getElementById('bRssi').textContent));
    assert.match(await d.text('bigPanel'), /RSSI · 146\.5650 MHz · simulated/); assert.match(await d.text('bSub'), /out of 255 · max \d+/);
    assert.equal(await d.text('bWord'), '—', 'no claim before two bursts');
    const bad = await d.page.evaluate(() => { const W = innerWidth, H = innerHeight; return [...document.querySelectorAll('#bigPanel *')].filter(e => e.offsetParent && (r => r.right > W + 1 || r.bottom > H + 1 || r.left < -1)(e.getBoundingClientRect())).map(e => e.id || e.className); });
    assert.deepEqual(bad, [], `${viewport.width}x${viewport.height}`);
    assert.ok(await d.page.evaluate(() => document.getElementById('bCanvas').clientHeight) >= 118);
    if (viewport.width === 1366) { await d.page.evaluate(() => document.activeElement.blur()); await d.page.keyboard.press('Escape'); } else await d.page.click('#bLeaveBtn');
    await d.page.waitForFunction(() => !document.getElementById('huntPanel').hidden && document.getElementById('bigPanel').hidden);
    await d.close();
  }
});

ptest('big screen: a beacon on the air is still announced', async () => {
  const d = await demoPage({ tab: null }); await d.open('setup'); await d.page.fill('#callsign', 'w1aw'); await d.page.click('#callsignBtn');
  await d.open('transmit'); await d.page.waitForFunction(() => !document.getElementById('txArm').disabled); await d.page.check('#txArm'); await d.page.waitForFunction(() => !document.getElementById('foxBtn').disabled); await d.page.click('#foxBtn');
  await d.page.waitForFunction(() => !document.getElementById('txBadge').hidden);
  await d.open('hunt'); await d.page.click('#hBigBtn'); assert.ok(await d.page.locator('#bTx').isVisible()); assert.match(await d.text('bTx'), /TX · beacon on 146/);
  await d.close();
});

ptest('first run: two choices, nothing greyed out; the simulation and a saved session start from it; disconnecting keeps your readings up', async () => {
  const d = await demoPage({ tab: null });
  await d.page.click('#hLiveBtn'); await d.page.waitForFunction(() => /^\d+$/.test(document.getElementById('hRssi').textContent));
  await d.page.click('#hRecBtn'); await d.page.waitForTimeout(1500); await d.page.click('#hRecBtn'); await d.open('session');
  const [dl] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#recJsonBtn')]); const file = await dl.path();
  await d.page.click('#modeHunt'); await d.page.click('#demoBtn'); assert.ok(await d.page.locator('#huntPanel').isVisible(), 'the trace is still there to look at');
  await d.page.reload(); await d.page.waitForSelector('#startPanel:not([hidden])'); assert.ok(await d.page.locator('#huntPanel').isHidden()); assert.ok(await d.page.locator('#connectBtn').isHidden());
  await d.page.click('#sStockBtn'); assert.ok(await d.page.locator('#fwInstallBtn').isVisible()); await d.page.click('#modeHunt');
  const [chooser] = await Promise.all([d.page.waitForEvent('filechooser'), d.page.click('#sLoadBtn')]); await chooser.setFiles(file);
  await d.page.waitForFunction(() => !document.getElementById('clipPlayBtn').disabled); assert.ok(await d.page.locator('#clipPlayBtn').isVisible(), 'the play controls are in front of you');
  await d.close();
});

ptest('bench: tuning and RSSI on top, everything that matters above the fold, one view at a time, console folded', async () => {
  const d = await demoPage({ viewport: { width: 1366, height: 768 } });
  const box = async id => d.page.evaluate(x => { const r = document.getElementById(x).getBoundingClientRect(); return [r.top, r.bottom, r.left, r.right]; }, id);
  for (const id of ['freq', 'liveBtn', 'rssiCanvas', 'scanCanvas', 'conToggle']) { const [t, b] = await box(id); assert.ok(t >= 0 && b <= 768, `${id} ${t}-${b}`); }
  assert.ok(await d.page.locator('#log').isHidden()); assert.match(await d.text('conLast'), /./);
  await d.page.click('[data-audio-view=cw]'); assert.ok(await d.page.locator('#cwText').isVisible()); assert.ok(await d.page.locator('#scanCanvas').isHidden());
  assert.equal(await d.page.locator('.view-bar [aria-pressed=true]').count(), 1);
  await d.page.click('#scanBtn'); assert.ok(await d.page.locator('#scanCanvas').isVisible(), 'a scan brings its view up');
  await d.page.waitForFunction(() => document.getElementById('scanPeak').textContent !== '—', null, { timeout: 15000 });
  await d.page.click('#conToggle'); assert.ok(await d.page.locator('#log').isVisible()); await d.page.reload(); await d.page.waitForSelector('#log'); assert.ok(await d.page.locator('#log').isVisible(), 'remembered open');
  await d.close();
});

ptest('transmit: the checklist fills in order, and one button stops a held Morse message', async () => {
  const d = await demoPage(); await d.page.click('#modeTx');
  const done = () => d.page.evaluate(() => [...document.querySelectorAll('.steps li')].map(x => x.classList.contains('done')));
  assert.deepEqual(await done(), [true, false, false, false]);
  await d.page.click('#stepCallBtn'); assert.equal(await d.page.evaluate(() => document.activeElement.id), 'callsign'); await d.page.keyboard.type('w1aw'); await d.page.keyboard.press('Enter');
  await d.page.waitForFunction(() => /W1AW stored/.test(document.getElementById('foxStatus').textContent)); await d.open('transmit'); assert.deepEqual(await done(), [true, true, false, false]);
  await d.page.check('#txArm'); await d.page.waitForFunction(() => document.getElementById('txState').textContent === 'armed'); assert.deepEqual(await done(), [true, true, true, true]);
  assert.ok(await d.page.locator('#txStopBtn').isHidden());
  const b = await d.page.locator('#keyBtn').boundingBox(); await d.page.mouse.move(b.x + 5, b.y + 5); await d.page.mouse.down(); await d.page.waitForSelector('#txStopBtn:not([hidden])'); await d.page.mouse.up(); await d.page.waitForFunction(() => document.getElementById('txStopBtn').hidden);
  await d.page.click('#foxBtn'); await d.page.click('#txStopBtn'); await d.page.waitForFunction(() => document.getElementById('txBadge').hidden);
  await d.page.click('#txDisarmBtn'); await d.page.waitForFunction(() => document.getElementById('txState').textContent === 'disarmed'); assert.deepEqual(await done(), [true, true, false, false]);
  await d.close();
});

ptest('setup: the role picks the build that is downloaded; the next fox does not inherit a callsign; typing survives a refresh', async () => {
  const d = await demoPage(); await d.open('setup'); assert.ok(await d.page.locator('#roleTx').isChecked(), 'follows what is on the board');
  const build = async () => { const [dl] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#fwDownloadBtn')]); return /^TX_ENABLED = (\w+)$/m.exec(fs.readFileSync(await dl.path(), 'utf8'))[1]; };
  assert.equal(await build(), 'True'); await d.page.check('#roleRx'); assert.equal(await d.text('fwInstallBtn'), 'Install the listening firmware'); assert.equal(await build(), 'False');
  await d.page.fill('#callsign', 'w1'); await d.page.check('#sqWire'); await d.page.waitForTimeout(600); assert.equal(await d.page.inputValue('#callsign'), 'w1'); assert.ok(await d.page.locator('#roleRx').isChecked(), 'the choice stands');
  await d.page.fill('#callsign', 'w1aw'); await d.page.click('#callsignBtn'); await d.page.waitForFunction(() => document.getElementById('callsign').value === 'W1AW');
  await d.page.click('#demoBtn'); await d.page.waitForFunction(() => /Not connected/.test(document.getElementById('statusText').textContent)); assert.equal(await d.page.inputValue('#callsign'), ''); assert.equal(await d.page.inputValue('#bandSel'), 'auto');
  await d.close();
});

ptest('hunt on a phone: Start, Seek and Rec stay under the thumb and cover nothing at the end of the page', async () => {
  const d = await demoPage({ device: pw.devices['Pixel 7'], tab: null });
  for (const y of [0, 99999]) { await d.page.evaluate(v => window.scrollTo(0, v), y); const r = await d.page.locator('#hLiveBtn').boundingBox(); const H = await d.page.evaluate(() => innerHeight); assert.ok(r.y > H - 90 && r.y + r.height <= H, `at ${y}: ${r.y} of ${H}`); }
  const [foot, bar] = await d.page.evaluate(() => [document.querySelector('footer .fw').getBoundingClientRect().bottom, document.querySelector('.hunt-bar').getBoundingClientRect().top]); assert.ok(foot <= bar, `footer ${foot} under the bar ${bar}`);
  await d.close();
});

// ---- the audio path, with Chromium's fake microphone playing our own encoders' output
import os from 'node:os';
import { buildFoxAudioWav } from './make-fixture.mjs';

ptest('audio: the CW decoder reads W1AW from the sound card and the SSTV decoder draws the picture', async t => {
  const wav = path.join(os.tmpdir(), `fox-audio-${process.pid}.wav`); const secs = buildFoxAudioWav(wav);
  // the headless *shell* Playwright uses by default has no audio capture; full Chromium in --headless=new does
  let b2; try { b2 = await pw.chromium.launch({ headless: false, args: ['--headless=new', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] }); }
  catch (e) { fs.rmSync(wav, { force: true }); return t.skip('full Chromium not available for the fake microphone: ' + e.message.split('\n')[0]); }
  const ctx = await b2.newContext({ permissions: ['microphone'] }); const page = await ctx.newPage(); const errors = [];
  page.on('pageerror', e => errors.push(e.message)); page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });   // full Chromium asks for a favicon
  try {
    await page.goto(base + 'index.html'); await page.click('#modeBench'); await page.click('#demoBtn'); await page.waitForFunction(() => document.getElementById('statusText').textContent.includes('Simulated'));
    const h = page.locator('section[data-section="audio"] h2 button'); if (await h.getAttribute('aria-expanded') !== 'true') await h.click();
    await page.check('#quietChk');
    await page.click('#audioBtn');
    await page.waitForFunction(() => /dBFS/.test(document.getElementById('audioLevel').textContent), null, { timeout: 10000 });
    await page.click('#wavRecBtn'); assert.match(await page.locator('#wavRecBtn').innerText(), /Stop recording/);
    await page.waitForFunction(() => /W1AW/.test(document.getElementById('cwDecoded').textContent), null, { timeout: 15000 });
    await page.waitForFunction(() => /line|image|done|decod/i.test(document.getElementById('sstvStatus').textContent), null, { timeout: 20000 });
    await page.waitForFunction(() => /done|complete|finished/i.test(document.getElementById('sstvStatus').textContent), null, { timeout: (secs + 15) * 1000 });
    // the picture: red on the left, green on the right
    const px = await page.evaluate(() => { const c = document.getElementById('sstvCanvas'), g = c.getContext('2d'); const l = g.getImageData(40, 100, 1, 1).data, r = g.getImageData(280, 100, 1, 1).data; return [[...l].slice(0, 3), [...r].slice(0, 3)]; });
    assert.ok(px[0][0] > 150 && px[0][1] < 100, `left pixel ${px[0]} should be red`); assert.ok(px[1][1] > 150 && px[1][0] < 100, `right pixel ${px[1]} should be green`);
    assert.match(await page.locator('#quietText').innerText(), /dB/);
    // the decoded log has the burst with its time and pitch; the WAV we recorded replays through the same decoders
    assert.match(await page.locator('#cwLog').innerText(), /800 Hz.*W1AW/s);
    await page.click('#wavRecBtn'); assert.match(await page.locator('#wavText').innerText(), /\d+ s recorded/);
    const [dl] = await Promise.all([page.waitForEvent('download'), page.click('#wavSaveBtn')]); const wavFile = await dl.path();
    assert.ok(fs.statSync(wavFile).size > 1_000_000, 'a real WAV came out');
    await page.click('#cwClearBtn'); await page.click('#audioBtn');                                   // stop live audio, then replay the file fast
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.click('#wavOpenBtn')]); await chooser.setFiles(wavFile);
    await page.waitForFunction(() => /^replayed/.test(document.getElementById('wavText').textContent), null, { timeout: 60000 }).catch(async () => { throw new Error('replay: wavText=' + await page.locator('#wavText').innerText() + ' errors=' + JSON.stringify(errors)); });
    assert.match(await page.locator('#cwDecoded').innerText(), /W1AW/);
    // listen: the slider sets the monitor gain and the hunt button mirrors it
    await page.locator('#listenLevel').evaluate(el => { el.value = 50; el.dispatchEvent(new Event('input', { bubbles: true })); });
    assert.equal(await page.locator('#listenText').innerText(), '50%'); assert.equal(await page.locator('#hListenBtn').innerText(), 'Listen 50%');
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem('fox-hunt-web.settings')).listen), 0.5);
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); await b2.close(); fs.rmSync(wav, { force: true }); }
});

ptest('setup page: event channels feed the presets, the board and autoseek; export/import round-trips', async () => {
  const d = await demoPage(); await d.page.click('#modeSetup');
  assert.ok(await d.page.locator('#setupPanel').isVisible()); assert.ok(await d.page.locator('#sidebar').isHidden()); assert.ok(await d.page.locator('#firmwareSection').isVisible());
  await d.page.click('#chanAddBtn');                               // the prefilled row adds on the first click
  assert.equal(await d.page.locator('#chanBody tr').count(), 1); assert.match(await d.text('chanNote'), /added 146\.5650/);
  await d.page.fill('#chanLabel', 'Fox A'); await d.page.fill('#chanFreq', '146.52'); await d.page.click('#chanAddBtn');
  await d.page.click('#chanDefaultsBtn');
  assert.equal(await d.page.locator('#chanBody tr').count(), 3);
  await d.page.click('#chanPinAllBtn'); assert.match(await d.text('chanNote'), /3 pinned/);
  const [dl] = await Promise.all([d.page.waitForEvent('download'), d.page.click('#chanExportBtn')]);
  const file = await dl.path(); const o = JSON.parse(fs.readFileSync(file, 'utf8')); assert.equal(o.channels.length, 3); assert.equal(o.channels[0].f, 146.52);
  await d.page.locator('#chanBody tr').first().locator('button').click(); assert.equal(await d.page.locator('#chanBody tr').count(), 2);
  const [chooser] = await Promise.all([d.page.waitForEvent('filechooser'), d.page.click('#chanImportBtn')]); await chooser.setFiles(file);
  await d.page.waitForFunction(() => document.getElementById('chanBody').querySelectorAll('tr').length === 3);
  await d.page.click('#chanSeekBtn');
  await d.page.click('#modeHunt'); assert.equal(await d.page.locator('#hChannels button').count(), 3);
  await d.page.locator('#hChannels button').first().click(); await d.page.waitForFunction(() => document.getElementById('hFreq').textContent.startsWith('146.5200'));
  await d.page.click('#modeBench');
  assert.match((await d.text('presets')).replace(/\s+/g, ' '), /146\.520 Fox A/);
  await d.open('hunt'); assert.equal(await d.page.locator('#boardBody tr').count(), 3);
  await d.open('scan'); assert.ok(await d.page.locator('#seekChans').isChecked());
  await d.page.click('#scanEventBtn');                                // lowest to highest event channel, at the step
  await d.page.waitForFunction(() => document.getElementById('scanPeak').textContent !== '—', null, { timeout: 15000 });
  assert.equal(await d.page.locator('#scanStart').inputValue(), '146.5075'); assert.equal(await d.page.locator('#scanStop').inputValue(), '146.5775');
  await d.page.click('#seekBtn'); await d.page.waitForFunction(() => /146\.5(2|65)00 MHz/.test(document.getElementById('seekStatus').textContent), null, { timeout: 30000 });
  await d.page.click('#seekBtn');
  await d.close();
});

ptest('SSTV transmit: a picture keys the fox in line mode for the frame, Stop unkeys and restores mic pwm', async () => {
  const d = await demoPage();
  await d.page.click('#modeSetup'); await d.page.fill('#callsign', 'w1aw'); await d.page.click('#callsignBtn'); await d.page.waitForFunction(() => /W1AW stored/.test(document.getElementById('foxStatus').textContent));
  await d.page.click('#modeBench'); await d.open('transmit');
  assert.ok(await d.page.locator('#sstvTxBlock').isHidden(), 'hidden until the MIC_IN wire is ticked'); assert.ok(await d.page.locator('#sstvTxOff').isVisible());
  await d.page.click('#modeSetup'); await d.page.check('#wireAudioOut'); await d.page.click('#modeBench'); await d.open('transmit');
  assert.ok(await d.page.locator('#sstvTxBlock').isVisible());
  await d.page.waitForFunction(() => !document.getElementById('txArm').disabled); await d.page.check('#txArm'); await d.page.waitForFunction(() => !document.getElementById('keyBtn').disabled);
  const png = await d.page.evaluate(() => { const c = document.createElement('canvas'); c.width = 160; c.height = 120; const g = c.getContext('2d'); g.fillStyle = '#f00'; g.fillRect(0, 0, 160, 120); return c.toDataURL('image/png'); });
  await d.page.setInputFiles('#sstvFile', { name: 't.png', mimeType: 'image/png', buffer: Buffer.from(png.split(',')[1], 'base64') });
  await d.page.waitForFunction(() => !document.getElementById('sstvSendBtn').disabled);
  assert.match(await d.text('sstvTxNote'), /Robot36.*about 3[5-9] s/);
  await d.page.click('#sstvSendBtn');
  await d.page.waitForFunction(() => /keyed/.test(document.getElementById('txState').textContent), null, { timeout: 5000 });
  const log = await d.page.locator('#log').textContent();
  assert.match(log, /> mic line/); assert.match(log, /> tx on 3[5-9](\.\d+)?/);
  await d.page.click('#sstvStopBtn');
  await d.page.waitForFunction(() => document.getElementById('txState').textContent === 'armed', null, { timeout: 5000 }).catch(async () => { throw new Error('after stop: note=' + await d.text('sstvTxNote') + ' state=' + await d.text('txState') + ' log tail=' + (await d.page.locator('#log').textContent()).slice(-300)); });
  assert.match(await d.page.locator('#log').textContent(), /> mic pwm/);
  assert.equal(await d.text('sstvTxNote'), 'stopped');
  await d.close();
});
