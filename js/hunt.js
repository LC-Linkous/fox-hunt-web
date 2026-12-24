// hunt.js — the hunt logic, with no DOM and no device: cycle timing, autoseek decisions, the board.
// SPDX-License-Identifier: GPL-2.0-only
//
// Everything here is fed readings and returns decisions, so the tests can
// drive it with a synthetic fox and the page can drive it with a real one.

// ---------------------------------------------------------------- cycle timing
/**
 * Watches one channel's RSSI over time and learns the fox's keying: how
 * long each burst lasts and how often it comes, from threshold crossings.
 * Threshold sits halfway from a running floor to the running peak, but never more than maxMargin
 * over the floor: a fox that was strong a moment ago and is now far off (or behind an attenuator)
 * is still a fox. A burst needs ≥ minOnMs to count, so a scan hopping through doesn't register.
 * Readings more than LISTEN_GAP_MS apart were not one spell of listening: what was on in between is unknown.
 */
/** Carrier-keyed Morse is one burst made of short runs: gaps up to HOLD_MS (a word gap at 5 wpm is 1.7 s) belong to it. A run longer than any dah ends the burst when it ends. */
const HOLD_MS = 2500, LONG_RUN_MS = 1500, LISTEN_GAP_MS = 2000;
export function createCycleTracker({ minOnMs = 800, minMargin = 20, maxMargin = 30, keep = 8 } = {}) {
  // raw: the carrier right now; on: a burst is in progress, element gaps included
  const ct = { keep, floor: null, peak: null, on: false, raw: false, runT: null, offT: null, onsetT: null, onsetValid: false, onsets: [], durations: [], lastOff: null, seenOff: false, hardware: false, lastT: null, sinceT: null };   // lastT, sinceT: this spell of listening
  ct.reset = () => { ct.floor = null; ct.peak = null; ct.on = false; ct.raw = false; ct.runT = null; ct.offT = null; ct.onsetT = null; ct.onsetValid = false; ct.onsets = []; ct.durations = []; ct.lastOff = null; ct.seenOff = false; ct.lastT = null; ct.sinceT = null; };
  ct.threshold = () => ct.floor == null ? Infinity : ct.floor + Math.min(maxMargin, Math.max(minMargin, (ct.peak - ct.floor) / 2));
  const end = () => {
    ct.on = false; ct.seenOff = true; const dur = ct.offT - ct.onsetT;
    if (dur >= minOnMs && ct.onsetValid) { ct.onsets.push(ct.onsetT); ct.durations.push(dur); if (ct.onsets.length > keep) { ct.onsets.shift(); ct.durations.shift(); } ct.lastOff = ct.offT; }
  };
  ct.feed = (t, rssi) => {
    if (rssi < 0) return;
    if (!ct.hardware && ct.lastT != null && t < ct.lastT - 1000) ct.reset();   // a replay moved back: learn it again, not twice
    if (ct.lastT == null || t - ct.lastT > LISTEN_GAP_MS) { ct.sinceT = t; ct.on = false; if (!ct.hardware) { ct.raw = false; ct.seenOff = false; } }
    ct.lastT = t;
    if (ct.floor == null) { ct.floor = rssi; ct.peak = rssi; }
    if (!ct.raw) ct.floor = rssi < ct.floor ? ct.floor * 0.5 + rssi * 0.5 : ct.floor * 0.98 + rssi * 0.02;
    ct.peak = rssi > ct.peak ? rssi : Math.max(ct.peak - 0.05, ct.floor + minMargin);
    if (ct.hardware) return;   // the SQ wire owns on/off; RSSI only keeps the floor and peak
    const thr = ct.threshold(), raw = ct.raw ? rssi > thr - 6 : rssi > thr + 6;
    if (raw && !ct.raw) { ct.raw = true; ct.runT = t; if (!ct.on) { ct.on = true; ct.onsetT = t; ct.onsetValid = ct.seenOff; } }   // a burst already on when listening began has no known onset
    else if (!raw && ct.raw) { ct.raw = false; ct.offT = t; if (t - ct.runT >= LONG_RUN_MS) end(); }
    else if (!raw && ct.on) { if (t - ct.offT > HOLD_MS) end(); }
    else if (!raw) ct.seenOff = true;
  };
  const median = a => { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s[s.length >> 1]; };
  /**
   * { cycles, onMs, periodMs, nextAt, confidence, lost, quietMs } — nextAt is null until two bursts have been seen, and
   * again when it can no longer be promised: `lost` when two due bursts did not come while listening, or after 30 periods unheard.
   */
  ct.status = (now = Date.now()) => {
    const n = ct.onsets.length, on = ct.on && (ct.lastT == null || now - ct.lastT < LISTEN_GAP_MS + 1000);   // not heard lately: not known to be on
    const onMs = median(ct.durations);
    const gaps = []; for (let i = 1; i < n; i++) gaps.push(ct.onsets[i] - ct.onsets[i - 1]);
    const periodMs = median(gaps);
    let nextAt = null;
    const lastOnset = on && ct.onsetValid ? ct.onsetT : ct.onsets[n - 1]; // a burst in progress counts from its own onset
    const spread = gaps.length >= 2 ? (Math.max(...gaps) - Math.min(...gaps)) / periodMs : 1;
    let lost = false;
    if (periodMs && n >= 2) {
      if (!on && ct.lastT != null && now - ct.lastT < LISTEN_GAP_MS + 1000) lost = ct.lastT - Math.max(lastOnset, ct.sinceT) > periodMs * (spread > 0.4 && gaps.length >= 2 ? 3 : 2) + 1500;
      if (!lost && now - lastOnset < 30 * periodMs) nextAt = lastOnset + periodMs * Math.max(1, Math.ceil((now - lastOnset) / periodMs));   // roll forward if a burst was missed
    }
    return { cycles: n, onMs, periodMs, nextAt, lost, quietMs: ct.lastOff != null ? now - ct.lastOff : null, on, spread, hardware: ct.hardware, confidence: n < 2 ? 0 : Math.min(1, (n - 1) / 4) * (spread < 0.15 ? 1 : spread < 0.4 ? 0.6 : 0.3), floor: ct.floor, peak: ct.peak, threshold: ct.threshold() };
  };
  return ct;
}

/**
 * Hardware edges from the SQ wire, fed into a cycle tracker as exact bursts.
 * The fox reports its own ms ticks; `sync(foxNow, hostNow)` keeps the
 * offset so onsets land on page time. Edges within `minOnMs` of each other
 * (squelch flutter at the burst edges) are merged.
 */
export function createEdgeFeeder(tracker, { minOnMs = 300 } = {}) {
  // open: a burst is being collected; runT/offT: the current carrier run and the last carrier drop
  const ef = { offset: null, level: null, onsetT: null, runT: null, offT: null, open: false, gaps: 0, bursts: 0, flutter: 0 };
  ef.sync = (foxNow, hostNow = Date.now()) => { ef.offset = hostNow - foxNow; };
  const finish = long => {
    ef.open = false; const dur = ef.offT - ef.onsetT;
    if (long) ef.flutter += ef.gaps;   // short gaps before a long carrier were the squelch bouncing; in a keyed ID they are the Morse
    ef.gaps = 0;
    if (dur < minOnMs) { ef.flutter++; return 0; }
    // a tracker burst: push the onset/duration directly, keeping its own ring
    tracker.onsets.push(ef.onsetT); tracker.durations.push(dur); tracker.lastOff = ef.offT; tracker.seenOff = true;
    const keep = tracker.keep ?? 8; while (tracker.onsets.length > keep) { tracker.onsets.shift(); tracker.durations.shift(); }
    ef.bursts++; return 1;
  };
  /** { ms, on } edges in order; returns the number of complete bursts recorded. */
  ef.feed = edges => {
    if (ef.offset == null) return 0;
    let n = 0;
    for (const e of edges) {
      const t = e.ms + ef.offset;
      if (e.on === ef.level) continue;
      ef.level = e.on;
      if (e.on) {
        const gap = ef.offT == null ? Infinity : t - ef.offT;
        if (ef.open && gap > HOLD_MS) n += finish();
        if (!ef.open && gap < minOnMs && ef.bursts && tracker.lastOff === ef.offT) {   // a fade inside a long carrier: the same burst goes on
          ef.onsetT = tracker.onsets.pop(); tracker.durations.pop(); ef.bursts--; n--; ef.open = true; ef.gaps++;
        } else if (!ef.open) { ef.open = true; ef.onsetT = t; ef.gaps = 0; }
        else ef.gaps++;
        ef.runT = t;
      } else {
        const known = ef.runT != null; ef.offT = t;               // the first edge ever may be a drop: its onset is unknown
        if (ef.open && known && t - ef.runT >= LONG_RUN_MS) n += finish(true);
      }
    }
    return n;
  };
  /** Mirrors the wire onto the tracker, and closes a keyed burst once it has been quiet long enough. Call it regularly, not only on edges. */
  ef.apply = (carrier, foxNow) => {
    if (ef.offset == null) return 0; const t = foxNow + ef.offset; let n = 0;
    if (!(tracker.lastT >= t)) tracker.lastT = t; tracker.sinceT ??= t;   // the wire is listening too
    if (!carrier && ef.open && ef.offT != null && t - ef.offT > HOLD_MS) n = finish();
    const on = carrier || ef.open;
    if (on && !tracker.on) { tracker.on = true; tracker.onsetT = ef.open ? ef.onsetT : t; tracker.onsetValid = ef.open; }
    else if (!on && tracker.on) { tracker.on = false; tracker.seenOff = true; }
    return n;
  };
  return ef;
}

// ---------------------------------------------------------------- warmer / colder
/**
 * Compares this burst with the one before it on the same channel, by its peak (the 90th percentile
 * of the readings while the fox was on: fading pulls the middle of a burst about, the peak much less). Element gaps in keyed Morse are shorter than gapMs, so a whole ID counts as one burst.
 * compare() is null until there are two bursts to compare: one reading is not warmer than anything.
 */
export function createTrend({ step = 8, gapMs = 2500, minReads = 10 } = {}) {
  const tr = { f: null, cur: [], prev: null, last: null, lastOnT: null };
  const peak = a => { const s = [...a].sort((x, y) => x - y); return s[Math.floor((s.length - 1) * 0.9)]; };
  tr.reset = () => { tr.cur = []; tr.prev = null; tr.last = null; tr.lastOnT = null; };
  tr.feed = (t, rssi, on, f = null) => {
    if (f !== tr.f) { tr.reset(); tr.f = f; }
    if (tr.lastOnT != null && t - tr.lastOnT > gapMs && tr.cur.length) { if (tr.cur.length >= minReads) { tr.prev = tr.last; tr.last = peak(tr.cur); } tr.cur = []; }
    if (on && rssi >= 0) { tr.cur.push(rssi); tr.lastOnT = t; }
  };
  /** { word: 'warmer'|'colder'|'same', delta, level, live }. A burst's peak only rises, so mid-burst it can already be warmer but not yet colder. */
  tr.compare = () => {
    const now = tr.cur.length >= minReads && tr.last != null ? peak(tr.cur) : null;
    const live = now != null && now - tr.last >= step, level = live ? now : tr.last, ref = live ? tr.last : tr.prev;
    if (level == null || ref == null) return null;
    const delta = level - ref;
    return { word: delta >= step ? 'warmer' : delta <= -step ? 'colder' : 'same', delta, level, live };
  };
  return tr;
}

// ---------------------------------------------------------------- autoseek
/**
 * Decides where the receiver goes next. The page tunes and reads; this
 * says "stay" or "step". Per-channel floors are learned as it goes, so a
 * channel that is always noisy does not keep stopping the seek. A channel
 * that stands margin over the others all the time stops it once: noise, or
 * a fox that never pauses.
 */
export function createSeeker({ channels = [], margin = 20, settleReads = 3, dwellMs = 20000, dropMs = 2500, locked = null } = {}) {
  const sk = { channels: channels.slice(), i: 0, margin, settleReads, dwellMs, dropMs, floors: new Map(), state: 'step', dwellSince: null, belowSince: null, reads: 0, found: null, locked, steady: new Set() };
  sk.channel = () => sk.locked ?? sk.channels[sk.i];
  sk.setChannels = ch => { sk.channels = ch.slice(); sk.i = 0; sk.state = 'step'; sk.reads = 0; sk.steady.clear(); };
  /** A middling floor among the other channels, or null before enough of them have been heard. */
  const others = f => { const a = [...sk.floors].filter(([k]) => k !== f && sk.channels.includes(k)).map(x => x[1]).sort((x, y) => x - y); return a.length && a.length >= sk.channels.length - 1 ? a[(a.length - 1) >> 1] : null; };
  sk.lock = f => { sk.locked = f; sk.state = 'dwell'; sk.dwellSince = Date.now(); sk.belowSince = null; };
  sk.unlock = () => { sk.locked = null; sk.state = 'step'; sk.reads = 0; };
  sk.skip = () => { sk.locked = null; sk.state = 'step'; sk.reads = 0; sk.belowSince = null; sk.i = (sk.i + 1) % Math.max(1, sk.channels.length); };
  sk.floor = f => sk.floors.get(f) ?? null;
  /**
   * One reading on the current channel. Returns { action: 'stay'|'step'|'found'|'lost', channel, floor, over }.
   * 'found' is the moment a dwell begins; 'lost' the moment it ends.
   */
  sk.feed = (t, rssi) => {
    const f = sk.channel(); if (f == null) return { action: 'stay', channel: null };
    if (rssi < 0) return { action: 'stay', channel: f };
    const fl = sk.floors.get(f);
    const floor = fl == null ? rssi : (rssi < fl ? fl * 0.6 + rssi * 0.4 : fl * 0.995 + rssi * 0.005);
    sk.floors.set(f, floor);
    const over = rssi - floor;
    if (sk.state === 'step') {
      sk.reads++;
      const ref = sk.steady.has(f) ? null : others(f);
      if (ref != null && floor - ref >= sk.margin && rssi - ref >= sk.margin && sk.reads >= Math.min(2, sk.settleReads)) {
        sk.steady.add(f); sk.floors.set(f, ref); sk.state = 'dwell'; sk.dwellSince = t; sk.belowSince = null; sk.found = f;
        return { action: 'found', channel: f, floor: ref, over: rssi - ref, steady: true };
      }
      if (over >= sk.margin && sk.reads >= 1) { sk.state = 'dwell'; sk.dwellSince = t; sk.belowSince = null; sk.found = f; return { action: 'found', channel: f, floor, over }; }
      if (sk.reads >= sk.settleReads) { sk.reads = 0; if (sk.locked == null) sk.i = (sk.i + 1) % sk.channels.length; return { action: 'step', channel: sk.channel(), floor, over }; }
      return { action: 'stay', channel: f, floor, over };
    }
    // dwelling
    if (over < sk.margin / 2) { if (sk.belowSince == null) sk.belowSince = t; } else sk.belowSince = null;
    const dropped = sk.belowSince != null && t - sk.belowSince >= sk.dropMs, timedOut = t - sk.dwellSince >= sk.dwellMs;
    if ((dropped || timedOut) && sk.locked == null) { if (sk.steady.has(f)) sk.floors.set(f, rssi); sk.state = 'step'; sk.reads = 0; sk.i = (sk.i + 1) % sk.channels.length; return { action: 'lost', channel: sk.channel(), floor, over, why: dropped ? 'signal gone' : 'dwell timeout' }; }
    return { action: 'stay', channel: f, floor, over };
  };
  return sk;
}

// ---------------------------------------------------------------- the board
/** Pinned foxes: one entry per frequency, with what has been learned about it. */
export function createBoard() {
  const bd = { foxes: new Map(), onChange: null };
  const changed = () => bd.onChange?.();
  bd.list = () => [...bd.foxes.values()].sort((a, b) => a.f - b.f);
  bd.get = f => bd.foxes.get(key(f));
  const key = f => +(+f).toFixed(4);
  bd.pin = (f, { id = null, label = '' } = {}) => {
    const k = key(f); let x = bd.foxes.get(k);
    if (!x) { x = { f: k, id, label, firstSeen: Date.now(), lastHeard: null, max: -1, spark: [], cycle: createCycleTracker(), notes: '' }; bd.foxes.set(k, x); }
    else if (id) x.id = id;
    changed(); return x;
  };
  bd.unpin = f => { bd.foxes.delete(key(f)); changed(); };
  bd.clear = () => { bd.foxes.clear(); changed(); };
  /** A reading on a pinned frequency: feeds its cycle tracker and sparkline. Returns true if the frequency was pinned. */
  bd.note = (f, t, rssi) => {
    const x = bd.foxes.get(key(f)); if (!x) return false;
    x.cycle.feed(t, rssi);
    if (rssi >= 0) { x.spark.push(rssi); if (x.spark.length > 120) x.spark.shift(); if (rssi > x.max) x.max = rssi; const st = x.cycle.status(t); if (st.on || rssi > (st.threshold ?? Infinity)) x.lastHeard = t; }
    return true;
  };
  bd.identify = (f, id, t = Date.now()) => { const x = bd.foxes.get(key(f)); if (!x) return false; x.id = id; x.idAt = t; x.lastHeard = t; changed(); return true; };
  /** For the session file. */
  bd.serialize = () => bd.list().map(x => ({ f: x.f, id: x.id, label: x.label, firstSeen: x.firstSeen, lastHeard: x.lastHeard, max: x.max, idAt: x.idAt || null, notes: x.notes, onsets: x.cycle.onsets.slice(), durations: x.cycle.durations.slice() }));
  bd.restore = list => { bd.foxes.clear(); for (const e of list || []) { const x = bd.pin(e.f, { id: e.id, label: e.label }); Object.assign(x, { firstSeen: e.firstSeen, lastHeard: e.lastHeard, max: e.max ?? -1, idAt: e.idAt, notes: e.notes || '' }); x.cycle.onsets = (e.onsets || []).slice(); x.cycle.durations = (e.durations || []).slice(); } changed(); };
  return bd;
}

/** A callsign in decoded text: prefix letters, a digit, suffix letters (W1AW, N0CALL, VE3ABC, 2E0ABC). */
export const CALLSIGN_RE = /\b(?:[A-Z]{1,2}|[0-9][A-Z])[0-9][A-Z]{1,4}\b/g;
export function findCallsigns(text) { return [...String(text).toUpperCase().matchAll(CALLSIGN_RE)].map(m => m[0]); }
