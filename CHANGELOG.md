# Changelog

## v0.17.2 — second audit, firmware 0.6.3

**Reflash both foxes** (Setup → Install). A second reviewer went over the page
and the firmware from scratch; the firmware simulator now computes with the
C3's own 30-bit floats and starts its clock where the C3 does.

Firmware 0.6.3
- **UHF was off by a digit.** CircuitPython keeps about 5.5 digits of a float,
  so 433.9000 became 433.8999 on the way to the module, and so did about a
  third of the 70 cm channels. Frequencies are whole numbers now.
- `tx off` ends a beacon. It came back on the air within milliseconds.
- The key-down limit holds during every command: `tx on 1` followed by
  `rssi 200` stayed keyed for 20 s, slow Morse for over five minutes. Text too long for
  one key-down is refused, and `rssi` is refused while keyed.
- Nothing is keyed until the module has confirmed the frequency shown.
- `tune`, `band` and `scan` are refused while the beacon runs. A `tune` the
  module refused no longer counts as tuned.
- Long Morse keeps its speed; a beacon that is cut off still pauses.

Hunting
- A fox that got much weaker (220 to 90: an attenuator, a corner) went unheard
  for minutes, with the page saying it was quiet. It is heard at its next
  burst, and COLDER is said.
- The countdown went on promising bursts after the fox had stopped. After two
  missed ones it says the fox is silent.
- Changing the attenuator starts warmer / colder over.
- Listening again in the middle of a burst no longer invents a start time, and
  a channel left while its fox was on is not "ON AIR" for ever.
- Seek stops, once, at a fox that never pauses. Tuning by hand ends Seek.
- A callsign decoded on one channel could be pinned to the next.
- A bearing taken while the fox paused says so.

The page
- After a beacon, a listening fox connected to the same page never received.
- Transmitting outside the amateur allocations is refused while that box is ticked.
- Disarm stops Morse at once. A picture sent during a beacon left the board
  unable to send tones.
- Bandwidth, squelch and audio level show what the board has.
- Session files: labels in one could run script in the page; the attenuation
  was lost on loading; an unsaved recording was replaced without asking; the
  file's attenuator stayed set afterwards.
- Hold to key and Hold to capture work from the keyboard. Mark north no longer
  freezes the heading when the compass is off.

`foxdiag` 0.1.2 puts the foxes back as it found them (power always low), stops
reading when the carrier does, and exits with 1 when a measurement failed.

## v0.17.1 — audit: the page against the real firmware

Page only: firmware stays **0.6.2**. The page was run against
`firmware/code.py` itself on two simulated boards instead of its own
simulated fox. What that turned up, fixed:

Transmitting
- *Disconnect* sent `rx`, which leaves the board armed. It sends `tx disarm`.
- Leaving the page while transmitting could leave the fox transmitting: a
  write at the last moment may never reach the port. The fox is now stopped
  when the browser asks whether to leave.
- Test pulses, the test tone and anything typed in the console showed no
  on-air tag and no Stop. During Morse the tag could vanish at a status poll.
- *Wait* and *Message* went back to the board's value a second after being
  left. They are sent when left, like *WPM* and *Power*.
- A key held past the 10 s limit went on saying KEYED after the board let go.
- Status polls queued up behind long commands; the installer now disarms first.

Hunting
- A beacon keyed by carrier (Morse without a tone) never got a countdown, or
  got nonsense ("on 0 s every 1 s") with the SQ wire. One ID is one burst.
- SQ-wire edges from the previous frequency, or from a scan, were credited to
  the new one: a quiet channel could show a learned beacon.
- A carrier that never pauses left Hunt saying "stay here until it jumps".
  After 45 s it gives the RSSI and says so.

Connecting
- Plugging a fox back in only reconnected if Chrome returned the same port
  object. Now the same kind of device is opened and checked to be the fox that
  left; another one is let go.
- A stock fox gave only `no "ch>" prompt`. The first-run page points to the
  installer; a busy port and an empty chooser have their own advice.
- Unplugging right after an install was not noticed.

Also: the receiver's keys (Space, S, R, P) work on Hunt and Bench only;
readings carry the time they were taken, not queued; a saved CSV counts as
saved. New tests: `tests/page/firmware-bridge.test.mjs`.

## v0.17.0 — first run, Bench, Transmit and Setup rebuilt

Page only: firmware stays **0.6.2**. Everything the old layouts did is
still there; it moved.

- **First run.** With nothing connected, Hunt offers two choices: connect a
  fox, or try the simulated one. Also a way to the installer for a stock
  fox, and to a saved session (which opens with its play controls).
  Disconnecting keeps the last readings on screen.
- **Bench.** Frequency, presets, RSSI, max and Start are a strip on top; the
  RSSI plot and one lower window fit a 1366×768 laptop without scrolling.
  Channels, scan waterfall, board and the audio views share that window;
  starting a scan or the audio brings its view up. Folded sidebar sections
  show their state. The console folds to one line and remembers.
- **Transmit.** A four-step checklist, the beacon, and the by-hand tools
  folded. While anything is on the air: one red bar, one *Stop
  transmitting* button that ends a held key, Morse, pulses, the beacon or a
  picture and leaves the fox armed. The RSSI plot is gone from this tab,
  since the receiver is paused while the fox transmits.
- **Setup.** *What is this fox for?* Listening or Hiding picks the firmware
  build. One module and one callsign field instead of two of each: applied
  at once on a connected fox, or right after an install. A callsign is
  cleared on disconnect so the next fox does not inherit it.
- **Hunt on a phone**: Start, Seek and Rec stay at the bottom.

## v0.16.0 — the big screen, Hunt first

Page only: firmware stays **0.6.2**.

- **Big screen** (Hunt → *Big screen*, or `B`): the RSSI across the whole
  display for a table or a booth, named as RSSI, with its channel, its
  0–255 scale, max, the labelled trace, the countdown and the decoded ID.
  Fits 1024×768 to 1920×1080 without scrolling. The TX tag still shows.
  A simulated or replayed fox is labelled as one.
- **Warmer / colder** on it: this burst's peak RSSI against the last
  burst's on the same channel. Nothing is claimed before two bursts.
- **Hunt is the first tab** and the one the page opens on; a browser that
  remembered Bench sees Hunt once, then its last tab as before. Keys 1 and
  2 swapped to match. The Hunt layout itself is unchanged.
- A link to `#firmwareSection` opens Setup at the installer.

## v0.15.3 — quality of life

Page and tools only: firmware stays **0.6.2**, nothing to reflash.

Fixed:

- **Attenuation was missing from the CSV exports.** The page said it went
  in its own column; it was only in the session JSON. Readings and scans
  CSV now end with `atten_db` (0 when none).
- Errors on Hunt and Setup went only to the console, which those tabs
  hide. They now also show as a message at the bottom of the screen
  whenever the console is not in view.
- "Install from this page" did nothing on Hunt and Transmit; it now opens
  Setup at the installer.
- Bench and Transmit scrolled sideways on a phone. The top bar shrank and
  moved when switching to Hunt or Setup.
- The live number sat on top of the trace and the max line; it has its own
  band now. The heading number and a hint overlapped on the bearing plot.
- The hunt guide called whatever RSSI it saw first "the floor", even in
  the middle of a burst.
- Leftover wording: the second-fox card, the "Module dropdown".

New:

- A fox unplugged mid-session **reconnects by itself** when it is plugged
  back in, and the receiver resumes. It is never re-armed. Tested against
  a stand-in serial port, not yet on a real cable.
- Keys: 1–4, Space, S, R, P, /, Esc (About → Keys). None of them transmits.
- Leaving the page with an unsaved recording asks first. The screen stays
  awake while receiving, seeking or recording. A reload returns to the tab
  it left.
- Touch controls are at least 40 px tall; hint text has more contrast.
- `foxdiag.py` 0.1.1: `--list` shows the ports and marks the foxes; Ctrl-C
  unkeys, closes and keeps what is finished; a cable pulled mid-run fails
  that measurement instead of the whole run; clear messages for a busy
  port and a missing pyserial.

## v0.15.2 — bench diagnostics script, decoder classifies at the character gap

Firmware **0.6.2**.

- **`tools/foxdiag.py`**: diagnostics on the bench laptop over pyserial,
  no browser, one or two foxes at once. Ten measurements (`probe`,
  `latency`, `rssi`, `noise`, `scan`, `sq`, `sqtiming`, `morse`, `beacon`,
  `drift`) into one session folder: raw console transcripts with
  timestamps, a CSV of every reading per measurement, `summary.json`,
  `REPORT.md`. `--sim` runs the identical code against the firmware
  simulator (two simulated foxes on one clock, a noisy floor, a squelch
  latency), and a unit test runs that end to end. README has the table.
- Decoder: elements are classified as dit or dah at the character gap,
  with the speed estimate as it stands then, instead of the moment each
  one ends — the first letter from a 20 wpm or 8 wpm sender no longer
  comes out wrong while the estimate converges from its 12 wpm start.
  Found by the diagnostics' own `morse` sweep against the simulator.


## v0.15.1 — audit of the carrier-keyed path, with the tests that found the holes

Firmware **0.6.1**. Twelve new firmware tests drive the SQ-pin decoder
directly with scripted timings (edges only, coarse samples, dropouts,
spikes, speed changes, bursts, noise runs) and the `keytest` limits; six
new node tests cover `keying`/`keytest`/`decode`/`decoded` over the
simulated fox and the squelch report's outlier handling. What they found:

- **Decoder: time between samples was dropped at every edge**, so a gap
  seen only at its edges looked like 0 ms and was glued into the mark. The
  elapsed time now belongs to the level seen at the previous sample; fed
  only at the edges the decoder is exact.
- **Decoder: a slower sender read as all dahs.** The ratio rule tracks
  drift but cannot tell a slow dit from a fast dah; a six-mark window now
  takes the shorter of two present lengths as the dit.
- **Decoder: a noise spike inside a letter gap split the gap** and merged
  two characters; the gap now continues through it. A run of more than
  eight elements is dropped as a whole, not just its first eight.
- **Decoder: burst start** is now the key-up of the first character, not
  the time its first letter was decoded; `decode on` starts fresh.
- **`keytest` could hold PTT past the key-down limit**: the blocking loop
  never looked at the board's deadline. A pattern longer than the limit is
  refused; the deadline aborts a running one.
- `morse`/`fox` in `keying carrier` no longer need `mic pwm` (no tone goes
  out); carrier modes no longer blip PTT low for a few µs at key-up; the
  edge ring holds 128 edges.
- Page: the fox is polled for decoded text about once a second whether or
  not Live is running; a new connection forgets the last fox's text; the
  squelch report ignores periods several times longer than the pulses
  (the wait before the train, a beacon burst) and says so.
- Simulated fox: `decoded` reported a burst only if it began *and* ended
  inside one polling window, so a 12 s burst never reached a 1 s poll.
- Firmware refusals from `events`/`decoded` are reported as the fox's
  (`REFUSED`), not the page's (`BLOCKED`).


## v0.15.0 — the demo piece: carrier-keyed Morse decoded on the fox, squelch timing

fox-hunt-web is now framed as what it is good at: the public demonstration
of fox hunting — a transmitting fox, a receiving fox on a laptop, the
number climbs. Firmware **0.6.0**.

- **Carrier-keyed Morse.** Transmit → *How Morse goes on the air*: `tone`
  (as before), `carrier` (PTT keyed per element, no tone) or `both`.
  Firmware `keying`, persisted.
- **Decoded on the receiving fox.** With the SQ wire on, firmware 0.6.0
  decodes carrier-keyed Morse from the pin itself (`decode on`, polled with
  `decoded`): the text shows under Bench → Audio → *On the fox*, on the
  Hunt tab, and in the decoded log as `on the fox` lines. No sound card,
  no microphone, no audio path — only the console. The page's timing
  decoder (`CwTiming`) is ported to the firmware for it.
- **Squelch timing.** Transmit → *Squelch test pulses* (`keytest 10 200
  200`) on one fox, Bench → *Squelch timing* → *Clear edges* / *Read
  edges* on the other: the on/off periods the wire saw against what was
  sent, the open/close delay, the spread, and the shortest dit (and wpm)
  it allows. This is the measurement that decides whether carrier keying
  is usable at demo speed; take it before trusting the decoder.
- **Demo preset** on Transmit: 800 Hz, 12 wpm, `<callsign> FOX` every
  20 s.
- **Expected ID** (Setup, optional): decoded text is shown with the
  characters that match it marked — a bench accuracy meter.
- **Bench pair removed.** A browser drives one serial port at a time; two
  foxes on the bench are two tabs or two laptops. The Transmit tab is this
  fox only.
- Firmware `inputs usb|ble|both` (persisted) ahead of a Bluetooth console;
  `info` reports `keying`, `inputs`, `decode`, `ble`.
- README: the demo framing, the carrier-keyed path and the squelch
  procedure, an honest *On a phone* section (the laptop is the platform
  until a Bluetooth console exists).
- Simulator: two `Sim`s on one clock with a `peer` whose PTT the other
  hears on RSSI and SQ, with a squelch latency; tests for keying modes,
  decoding at 10 wpm through 40 ms of latency, and `keytest` edges. The
  simulated fox on the page answers `keying`, `keytest`, `decode`,
  `decoded`. Tests: 55 node, 32 firmware, 16 page.


## v0.14.0 — the audio you can see: waterfall, carrier-keyed Morse

- **Audio waterfall** is the Audio window's default view: the last 20 s of
  the passband, time across, 0–3 kHz up, with the tone pitch marked and
  two strips under it — what the tone detector and the carrier detector
  saw. Morse shows as dashes on a line (a tone fox) or as hiss cutting in
  and out (a bare-carrier fox).
- **Two Morse decoders run at once.** *Tone* is the Goertzel decoder;
  *Carrier* is new — the hiss on/off from noise quieting fed into the same
  timing decoder, so a fox that keys a bare carrier decodes too. Both
  streams show in CW text and in the decoded log (`tone` / `carrier`
  column). The pitch finder now needs a real peak (well above the rest of
  the band, not on the search edge) and returns to the set pitch after 5 s
  without one — it used to park on 400 or 1150 Hz and chop hiss into
  letters.
- **Audio section reorganised**: Input (device, start, level, listen;
  permission/processing folded away), Morse, SSTV, Record and replay.
- Quieting uses 20 ms blocks with a symmetric two-block debounce, so
  Morse timing through it is preserved.
- Tests: carrier-keyed Morse through quieting + timing. 54 node.

## v0.13.0 — four tabs

- **Transmit is a tab**, beside Bench, Hunt and Setup: this fox, a second
  fox as the beacon, SSTV pictures, with a status strip (disarmed / armed
  / ON THE AIR) and the Signal strength window and console still visible.
  Nothing on the Bench tab can key a fox. A red **TX** tag in the top bar
  shows what is on the air from every tab and clicks through to Transmit;
  switching tabs never stops a transmission.
- **Hunt tab absorbs the Hunt section**: bearings taken (table, fix,
  copy), the full board (with a Pin-by-frequency box and sparklines), plus
  a **channel strip** of the event channels as tap targets and a **Rec**
  button. The bench's Channels window gets a **Board** view in place of
  the bearing plot (a slider-driven bearing on a laptop is a number without
  meaning).
- **Module band moves to Setup → This fox**; the top bar is name, Connect,
  simulation, the four tabs, status.
- Bench sidebar: Receiver, Scan & seek, Audio, Session.
- Fixed: the "RX only" badge showed on transmit-capable foxes.

## v0.12.0 — record and replay audio, decoded log, steadier CW

- **Record audio** (Audio section): what the sound card hears, to a WAV
  (16-bit mono, up to 10 min), *Save WAV*. **Open a WAV** replays a file
  through the decoders — fast, or in real time with Listen on. A recording
  of a real fox is how the decoders get tuned; send one with an issue.
- **Decoded log**: one line per burst with time, frequency, pitch and
  speed; *Save log* writes it as tab-separated text. *Save text* still
  saves the plain stream.
- **CW decoder**: a mark is held until the space after it is longer than
  a dropout (0.3 dit), so an FM fade inside a dah no longer splits it into
  two dits; a run of more than eight elements is dropped as noise rather
  than printed as `¿`.
- Installer: when the board reboots without printing its prompt, the
  console now shows what it did print (the traceback, usually).
- Tests: WAV round trip and file replay; CW dropout/noise cases; the page
  audio test records, saves and replays its own WAV. 53 node + 26
  firmware + 15 page.

## v0.11.0 — listen, session completeness, scan the event, release workflow

- **Listen**: the captured audio to this device's speaker or headphones —
  a level slider in Audio and a Listen button on the hunt page. Makes the
  sound-card setup audible on a phone without juggling headphones.
- **Hunt page**: a one-line key for the Start / Seek / Skip / Lock / Pin
  row; the status line no longer repeats the guide; the top bar on a phone
  drops the "Module" label; the simulation button reads "Leave the
  simulation".
- **Sessions** carry carrier edges (SQ wire or quieting), and on load the
  event channels merge into this device's list, the wiring settings come
  across, and the edges rebuild the board's cycle trackers so the
  countdown returns with the session.
- **Scan the event** (Scan & seek): one scan from the lowest event channel
  to the highest in the receiver's band, at the chosen step.
- About: the platform table has audio-in / audio-out columns and the three
  layouts; Pins: the four-pin header proposal (GND, AF_OUT, MIC_IN, 3V3)
  that makes the sound card, an earpiece or a small speaker a plug-in.
- **Release workflow**: a `vX.Y.Z` tag publishes a GitHub release with
  `code.py` and a zip attached and the changelog section as notes.
- The page kit is this project's own now; the byte-identical rule with
  tinysa-web is dropped (tinysa-web v0.5.1 took the `data-app` and echo
  fixes so the tools keep separate state on one origin).
- Tests: session edges/channels/wiring; page tests for Listen and Scan the
  event. 50 node + 26 firmware + 15 page.

## v0.10.1 — hunt guide, wires, small fixes

- **Hunt page**: a "what now" line at the top that follows the state — connect,
  start on the channel, listening for the first burst, FOX IS ON (walk /
  swing / capture), the gap countdown, coming up — and a "?" that opens a
  six-step how-a-hunt-goes.
- **Setup → Wires on this fox**: SQ (firmware), AF_OUT → sound card, sound
  card → MIC_IN. The page shows the matching features: SSTV transmit only
  with the MIC_IN wire; noise quieting drives the countdown only when the
  audio is this fox's own. Audio from any other radio still decodes.
- README: which wire does what, the no-soldering setup (stock fox + a
  handheld's headphone jack into the sound card), phones without a jack
  (OTG hub + USB sound card).
- Event channels: the add row is prefilled and adds on the first click; the
  empty-list note wraps; labels say "Fox", not an event name.
- About: affiliation line corrected.

## v0.10.0 — SSTV transmit, Setup page, noise quieting

- **Firmware 0.5.0**: `mic pwm|line` — in line mode D1 floats while keyed
  so a sound card on the MIC_IN pad is the modulation; `tx on` cap raised to
  120 s for a Martin M1 frame; `tone`/`morse`/`fox start` refused in line
  mode.
- **SSTV transmit** (Transmit → Send a picture): image file, mode, output
  device, preview; `mic line` → key for the frame → play → unkey → `mic
  pwm`; Preview tones without keying; Stop at any point, including during
  the PTT lead.
- **Setup page**: a third top-level mode beside Bench and Hunt. Event
  channels (label + MHz; feed the Receiver presets, scan presets, autoseek
  — "Step the event channels" — and a one-click set of board pins;
  export/import JSON), this fox's stored settings, this page's settings,
  with the firmware installer below. The sidebar is six sections.
- **Noise quieting** (Audio): the 2.5–4 kHz hiss against a slow reference
  as a carrier detector with hysteresis; feeds the burst countdown when no
  SQ wire is declared ("· quieting" in the hunt panel).
- Scan step choices come from the model (12.5/25/50/100 kHz).
- Tests: firmware simulator models the SA868's reply latency; FakeRepl
  models CircuitPython's "Press any key to enter the REPL"; page tests add
  an Android (Pixel 7) touch profile, the Setup page, SSTV transmit, and
  the audio path end to end with Chromium's fake microphone fed by our own
  encoders (CW "W1AW" decoded, a Robot36 frame drawn); `quieting.test.mjs`.
  49 node + 26 firmware + 15 page.

## v0.9.0 — audit, simulated hardware, pins

A critical review of the page and the firmware, with two new test layers
that would have caught what it found.

- **Firmware 0.4.0 fixes** (all in the TX build unless noted):
  - `tone_off()` re-claimed D1 on every unkey (`ValueError: D1 in use`);
    the key-down deadline path would have crashed `code.py` with PTT low.
    `unkey()` now releases PTT first, whatever else fails. `rx` on the
    receive-only build returned that error too.
  - The beacon aborted at its first Morse element on any serial byte — and
    the page polls `tx`/`fox` once a second. A beacon cycle is now a state
    machine stepped from the main loop: the shell answers during a cycle,
    and `fox stop`/`tx off`/`tx disarm`/`rx` end it at the next element.
    `morse` and `tone` stay blocking (the page never sends during them).
  - The page's `\r\n` left the `\n` queued, which `rssi N`, `scan` and
    Morse read as "stop" (receive-only build too: `rssi 10` gave one line).
  - The SQ wire was sampled only between commands; it is now sampled inside
    every wait, so an edge during an `rssi 10` burst is stamped on time.
  - `supervisor.ticks_ms()` wraps after 6.2 days; `ms()` no longer does.
  - `tune`/`scan`/`band` refuse while keyed. `info` retries the SA868
    handshake if it failed at boot. `power` is refused in the RX build.
- **Page fixes**: "Pin strongest" never enabled after a scan; a stale Module
  dropdown could rewrite a different fox's stored band (now only a fox with
  no band is written); a failed connect left a half-connected state; stop
  then start could leave two receiver/scan/seek loops running (generation
  counters); an armed or beaconing fox found at connect is now polled and
  the receiver says why it waits; TX stops a seek; scan and tune refuse while
  keyed; the 1 Hz TX poll no longer overwrites a field being typed in; a
  pinned channel's cycle tracker was fed twice per reading; error loops give
  up after five failures; the installer drains the link first and recovers a
  board left in the raw REPL; identify tolerates the boot banner landing on
  the first command; `pagehide` sends `rx` when keyed; a custom attenuator
  shows in Hunt mode; the firmware section is hidden in Hunt mode.
- **Service worker**: network first with a 4 s budget, cache as the
  fallback, one versioned set — no more mixed old/new modules after a
  deploy, and the installer never flashes a cached previous release.
- **Sidebar regrouped** into seven sections in hunt order: Receiver, Scan &
  seek, Hunt (bearing + board), Audio, Session (recording, location, replay,
  pictures/CSV), Transmit (this fox + a second fox as beacon), Setup (this
  fox + this page). Same controls, same ids.
- **Pins page** (`pins.html`): the XIAO ESP32-C3 and SA868 pin maps as the
  fox uses them, where the AF_OUT and SQ wires go and why D2, how to check
  the wire, the H/L datasheet discrepancy.
- **Tests**: `tests/firmware/` runs the real `code.py` on simulated
  CircuitPython with a simulated SA868 (25 tests, ~10 s); `tests/page/`
  drives the page in headless Chromium against the simulated fox (12
  flows); `tests/shell-link.test.mjs` covers framing; DemoLink can simulate
  a chip reset on open and refuses `power` in the RX build like the
  firmware. CI runs all three layers. 47 node + 25 firmware + 12 page.
- Shared kit (port to tinysa-web/nanovna-web): `<html data-app>` scopes
  localStorage keys and the console download name per tool; ShellLink
  matches the echo as a whole line, not a substring.
- Docs corrected to match: PROTOCOL (ticks, beacon replies, SQ sampling),
  README (TX via the installer, section names), About (compass).

## v0.8.0 — the SQ wire and the bench pair

- **Firmware 0.4.0**: optional SQ wire on `D2` (`sq on|off`, persisted in
  NVM); carrier edges timestamped in the main loop; `events` returns them
  with the fox's clock. Nothing is read on D2 until `sq on`.
- **Page**: SQ wire checkbox and carrier light in Fox configuration; while
  the receiver (or an autoseek dwell) runs, `events` is polled once a
  second and hardware edges feed the cycle tracker (`createEdgeFeeder`:
  clock offset, flutter merge); the hunt panel marks "· SQ wire". RSSI
  readings still keep the floor and peak. Firmware older than 0.4.0 shows
  "needs firmware 0.4.0" and the checkbox stays off.
- **Bench pair**: a second fox on another port as the beacon — callsign,
  arm, tune (or "= receiver"), start/stop its `fox` cycle, key 5 s, tone;
  its commands show as `[B]` in the console. In the simulation a paired
  beacon is heard by the simulated receiver (shared air).
- Simulation: the yagi pattern applies only during a bearing capture or
  with a live compass, so the keyed demo fox is strong out of the box;
  carrier detect follows the same signal model as RSSI.
- "(settling)" now wins over "(irregular)" under four bursts.
- Tests: 41 (SQ through the device layer, hardware-edge cycle timing, the
  simulated pair).

## v0.7.0 — install from the page, offline, phones that scroll

- **Firmware installer** on the page: band, callsign, TX gate; writes
  `code.py` through the CircuitPython raw REPL (`code.py.new` → rename),
  reboots, identifies, applies the settings. Download still there.
- **Offline**: service worker caches the page, scripts and firmware.
- **Phone scrolling**: plots use `touch-action: pan-y` (hold buttons keep
  `none`); resize is debounced and ignores height-only changes (the address
  bar); device-pixel ratio capped at 2 for plots; the hunt-mode timers
  redraw only when something changed — zero canvas work on an idle page.
- Nav: "Other tools" → lc-linkous.github.io/tools. About: running locally
  and offline.
- Tests: 4 installer tests against a simulated raw REPL (38 total).

## v0.6.0 — bearing

- **Bearing capture**: hold, turn, release; 5° bins, lobe centre by
  parabolic interpolation, width at half-way between floor and peak,
  coverage and quality; partial-circle and broad-lobe notes.
- **Heading source**: device compass (`deviceorientationabsolute` on
  Android, `webkitCompassHeading` on iOS after permission) with a manual
  slider fallback and *Mark north*; a heading history so each reading is
  tagged with the heading at its own time; short RSSI bursts while
  capturing.
- **Polar plot** in the Channels window (Bearing tab) and the Hunt panel;
  several captures overlaid, the active one solid, the needle for the
  current heading.
- **Fix** from the last two located captures (flat-earth intersection,
  rejects near-parallel or diverging bearings), with Copy.
- Captures saved in the session. The simulated fox carries a bearing and a
  yagi pattern so the bench demo produces one.
- Tests: 5 bearing tests (34 total).

## v0.5.0 — the hunt

- **Hunt mode** (Bench / Hunt switch): one column, huge RSSI and countdown,
  Start / Seek / Skip / Lock / Pin, attenuator, plot, board, last Morse.
- **Autoseek** over the scan channel list with per-channel floors, margin,
  dwell limit, Skip and Lock; pins what it stops on.
- **Fox cycle timing** with a countdown to the next burst; a burst in
  progress at start is not an onset; "settling" until four bursts.
- **CW identification** pins and labels the tuned channel from a decoded
  callsign.
- **Hunt board** with per-fox last heard, max, cycle, sparkline; saved in
  the session.
- `js/hunt.js` is pure logic; `tests/hunt.test.mjs` drives it with a
  synthetic 12 s / 40 s fox (29 tests total).

## v0.4.1 — renamed to fox-hunt-web

- The project was `fox-demo-web` until here. Firmware reports `foxhunt`
  (0.3.1); the page still accepts `foxdemo`, loads `fox-demo-web` session
  files, and migrates settings from the old key. The repo, Pages URL and
  firmware download path change with the name.

## v0.4.0 — see over time

- **Scan waterfall** (channel × time, one row per scan, tinysa-web palettes)
  as a second view of the Channels window; click a cell to tune. **Heat
  strip** under the signal-strength plot.
- **Sessions**: Save session (readings, scans, settings, fox identity) and
  Load session with replay — scrub bar, play/pause, 1–30×, REPLAY badge,
  Live to return. Readings carry the frequency for the replay readout.
- **Location stamps**: off by default, GPS badge, accuracy and fix age shown,
  stale fixes not used; `lat,lon,accuracy_m` columns in both CSVs and the
  session.
- **Attenuator bookkeeping**: presets and custom dB, logged as `atten_db`,
  marked on the plot, never applied to the byte.
- **Audio transparency**: permission state, requested vs granted processing
  with anything left on flagged in red, and a plain statement of what is
  kept.
- **About page** with the platform table; the no-serial banner names the
  platforms (Android Chrome yes, iOS no).
- Tests: 3 session/replay/recorder tests (24 total).

## v0.3.0 — transmit (gated) and audio decoding

- **Firmware:** `TX_ENABLED` flag (shipped `False`); with it on, `tx
  arm|disarm|on|off`, `tone`, `morse`, `power`, `wpm`, `foxmsg`, `foxdelay`,
  `fox start|stop` behind the callsign gate and per-session arming, every
  key-down with a deadline enforced by the main loop, Morse abortable by any
  serial byte. `rx` stops the beacon. `info` reports the TX state.
- **Page:** Transmit section (hidden when the firmware says `tx: disabled`):
  arm, hold-to-key, test tone, Morse with air-time estimate, beacon
  start/stop, power, WPM, TX badge; receiver and scan pause while on the air.
- **Audio:** sound-card capture via AudioWorklet (AGC/EC/NS off); CW decoder
  (Goertzel, dB-domain floor/peak tracking, adaptive element clock,
  auto-pitch); SSTV decoder for Martin M1/M2, Scottie S1/S2, Robot36 with VIS
  detection and per-line sync tracking, plus the matching encoder; Audio
  window with passband / CW text / picture views; save text and PNG.
- Simulated fox gains a transmitter (1/10 real time) for the demo and tests.
- Tests: 21 device-layer, 7 audio (synthesized Morse in noise; SSTV round
  trips in three modes). Google Fonts dropped: system fonts.

## v0.2.0 — any SA868 band, one firmware

- **Module band is a setting.** `band vhf|uhf|dual` on the firmware, kept in
  the ESP32's NVM; the page's *Module* dropdown reads and writes it. One
  `code.py` for every fox. `tune` and `scan` are refused until it is set.
- **Callsign** stored the same way (`callsign`), ahead of the TX-capable build.
- **Page:** Receiver (tune, presets, bw / squelch / volume, live RSSI at
  ~10 Hz with max hold), Scan (channel list, click a bar to tune, continuous),
  Recording (readings and scans, CSV / JSON), Export (PNG, scan CSV), Fox
  configuration, Settings, the console with log download.
- **Simulated fox** with three signals for the demo and the tests.
- Tests: 10 device-layer tests over the simulated fox's byte stream.
- GitHub Pages deploy; the firmware is served from the page's footer.

## v0.1.0 — receive-only bridge (as fox-rx-web)

- Firmware: `ch>` console, SA868 over UART, `tune`, `rssi [n]`, `scan`,
  `squelch`, `bw`, `volume`, `at`; PTT held high. Dual-band only.
- Device layer: `fox.js`, `models.js`; `PROTOCOL.md`.
