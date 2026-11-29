# Roadmap

## v0.15 — the demo piece (shipped)

fox-hunt-web is the public demonstration of fox hunting: two foxes, one
transmitting and one receiving on a laptop, the number climbs. Localising
a fox properly is another project's job.

- **Carrier-keyed Morse** (firmware 0.6.0 `keying`), decoded **on the
  receiving fox** from its SQ wire (`decode`/`decoded`) — text over the
  console with no audio path, so it works on any device that reaches the
  console. The audio decoders stay as the fallback for tone foxes.
- **Squelch timing** bench tool (`keytest` + Bench → Squelch timing):
  measure how fast the SA868 squelch follows the carrier before trusting a
  speed.
- Demo beacon preset; optional expected-ID accuracy meter; bench pair
  removed; `inputs` setting ahead of a Bluetooth console.

## Next

- **Bluetooth console** for the phone, when the fox hardware can do it:
  a UART-style service carrying the same bytes, `FOX-<callsign>` as the
  name, a `BleLink` beside `SerialLink`, `inputs` to turn either off.
- **Next hardware rev** (ESP32-C5 fox): SQ routed to a GPIO and a
  GND / AF_OUT / MIC_IN / 3V3 header — no soldering; a per-board pin map.
- A recording of a real fox for tuning the audio decoders.


One page, three jobs: a demo table, a test bench, and a hunter's pocket.
Each release below is useful on its own. Items are sized so one can be an
issue. Decisions already made are at the bottom so they don't get re-argued.

## Platforms (what the About page will say)

| Device | Serial to a fox | Audio decoders | Compass / bearing | Location |
|---|---|---|---|---|
| Laptop / desktop, Chrome or Edge | yes | yes | no compass | coarse (Wi-Fi) |
| Android phone or tablet, Chrome, USB-OTG cable | yes | yes (cable to mic jack, or USB sound card via OTG hub) | yes | GPS |
| ChromeOS | yes | yes | usually no | varies |
| iPhone / iPad (Safari; no other engine allowed) | **no** | yes | after a permission tap | GPS |
| Firefox, any platform | no | yes | varies | varies |

The simulated fox and session replay work everywhere.

## v0.4 — see over time (page only) — shipped

- **Scan waterfall**: channel × time, one row per completed scan, palettes
  from tinysa-web, per-channel max hold; hover reads channel, time, RSSI.
- **RSSI heat strip** under the line plot (the single-channel waterfall).
- **Session save / load / replay**: everything the recorder holds as one
  JSON; a scrub bar replays readings and scans into the windows at 1–10×.
- **Geolocation stamps** on readings and scans: off by default, a visible
  indicator while on, "last fix 4 s ago · ±12 m" next to it, accuracy in
  every stamp; CSV gains `lat,lon,accuracy_m`.
- **About page** (`about.html`): what the page is, the platform table,
  what the firmware can and can't do, the audio and location transparency
  statements, license split, attribution chain.
- Transparency on the Audio panel: constraints requested vs granted
  (`track.getSettings()`), permission state with the fix for "denied", and
  the statement that nothing is kept unless Recording is on.

## v0.5 — the hunt (page only) — shipped

- **Hunt mode**: a mode switch on the one page (Bench / Hunt). Hunt is one
  column, the RSSI readout and the countdown huge, the hunt board under
  them, everything else behind a tap. Bench is the current layout.
- **Autoseek**: step the channel list, stop when RSSI exceeds the running
  floor by a margin, dwell while it stays up, resume on drop or timeout;
  skip and lock buttons; margin and dwell adjustable.
- **Fox cycle timing**: on-time and period from threshold crossings on the
  tuned channel; countdown to the next burst; shown with how many cycles it
  rests on. Resets on retune.
- **CW identification**: while dwelling (or tuned) with audio running, a
  decoded callsign pins the channel with the ID and the time.
- **Hunt board**: pinned foxes — channel, ID, last heard, countdown, RSSI
  sparkline, max; add by hand or from autoseek; reorder; clear.
- **Attenuation bookkeeping**: a dB field with a preset list (0, 3, 6, 10,
  20, 30, 40 and sums), applied as an offset in the log and shown on the
  plot as a step, never to the raw byte; "no attenuator" is the default.

## v0.6 — bearing (phone) — shipped

- **Bearing capture**: hold, rotate, release; RSSI against heading from the
  device compass; polar plot; peak bearing and a width estimate; several
  captures kept and overlaid; a manual "pointing north now" marker for
  devices with no usable compass.
- Compass permission flow (iOS needs a tap; Android doesn't) and a
  calibration hint when heading accuracy is poor.
- Captures stamped with location and saved with the session, so two
  captures from two spots give a fix on paper.

## v0.7 / v0.8 — bench and firmware (shipped, except SSTV transmit)

- ~~**Bench pair**~~ (0.8.0–0.14.0): two serial ports in one page. Removed in
  0.15.0 — a browser drives one port at a time; two foxes are two tabs.
- **SQ wire + `events`** (0.8.0, firmware 0.4.0): SA868 pin 1 to `D2`;
  firmware timestamps edges, `events` returns them; cycle timing uses them
  when the wire is declared, RSSI thresholds otherwise. An optional solder
  job until the next PCB revision routes it. Autoseek still decides from
  RSSI (it hops channels, where the wire's edges would be its own hops).
- ~~**SSTV transmit**~~ shipped in 0.10 —: sound card out → MIC pin, firmware keys for the
  duration (`tx on <s>`), page plays the encoded picture. Needs the MIC
  audio path on the board checked for level.
- Firmware `rssi stream` (unprompted, cancel on any byte) if the polled
  rate turns out to limit anything.

## v0.11 — listen, sessions, release — shipped

- Listen output, session completeness, scan the event, release workflow;
  the page kit decoupled from tinysa-web.

## v0.10 — SSTV transmit, Setup page, noise quieting — shipped

- SSTV transmit through a sound card into MIC_IN (`mic line`), the Setup
  page with event channels, noise quieting as a second carrier detector.

## v0.9 — audit and simulated hardware — shipped

- Firmware simulator (real `code.py`, fake CircuitPython + SA868), page
  tests in headless Chromium, ShellLink framing tests; the three criticals
  and the state races they found, fixed. Pins page. Sidebar regrouped.

## Hardware test checklist (needs a real fox)

- The in-page installer against a real board's "Press any key to enter the REPL" step (modelled in FakeRepl, unproven).
- RX build: `version`/`info` on first connect (banner handling), `rssi 10`
  gives 10 lines, `scan` restores the tuned frequency, the installer round
  trip from the page.
- SQ wire: `sq on`, light follows a keyed handheld, `events` edges, the
  pin's polarity (expected low = carrier).
- TX build: `tone 800 500` level into the SA868 MIC (PWM square wave may
  need the dc34fox divider), `morse` timing by ear, beacon keeps answering
  `info` during a cycle, `fox stop` mid-cycle, the 60 s cap, H/L polarity
  with a power meter (the two NiceRF documents disagree).
- Android: Web Serial over OTG, compass source, scroll.

## Later / maybe

- Noise-quieting strength metric from audio (works where RSSI saturates).
- WAV capture of a fox ID.
- A small map sketch for bearing fixes (no tiles; just the two lines).
- PD-series SSTV modes.
- Event mode: a channel plan file for a hunt (foxes, frequencies, IDs)
  loaded into the hunt board in one go.

## Decisions

- **No sensors on the fox.** The fox is a transmit beacon for most of its
  life; hunt-only hardware (compass, GPS) does not go on it. Bench = fox on
  a laptop, Hunt = fox on an Android phone, which has both.

- **Serial on mobile is Android-only.** iOS gets audio, replay and the
  simulated fox. The no-serial banner names the platforms.
- **One page, a mode switch** (Bench / Hunt), not a second HTML file.
- **SQ wire** is an optional upgrade until the PCB revision; every feature
  works without it.
- **Attenuators**: free dB field plus common presets; default none.
- **Bearing capture** is compass-based with a manual north marker as the
  fallback.
- **Transparency**: every browser-side capability the page uses (audio,
  location, compass) is off by default, shows its state, shows what was
  granted, and says what is kept.
- **Firmware ships receive-only** (`TX_ENABLED = False`); nothing in the
  roadmap changes that.
