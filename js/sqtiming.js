// sqtiming.js — how fast the SA868's squelch follows carrier keying, from SQ-wire edges.
// The receiving fox records edges (`events`) while the other fox sends a known pulse train
// (`keytest`); the on/off periods against the sent widths give the open/close delay and
// the jitter, and from that the shortest dit carrier-keyed Morse can use.

export /** On/off durations from SQ edges against the sent pulse widths: how fast the squelch follows the carrier, and what dit that allows. */
function squelchReport(e, on, off) {
  if (e.length < 2) return `only ${e.length} edge${e.length === 1 ? '' : 's'} seen. Is the wire on, the squelch above 0 and the other fox on this frequency?`;
  const ons = [], offs = []; let skipped = 0;
  for (let i = 1; i < e.length; i++) {
    const d = e[i].ms - e[i - 1].ms;
    // a period several times longer than its pulse is not a pulse: the wait before the train, a burst from something else
    if (e[i - 1].on && !e[i].on) { if (d <= on * 5) ons.push(d); else skipped++; }
    else if (!e[i - 1].on && e[i].on) { if (d <= off * 5) offs.push(d); else skipped++; }
  }
  if (!ons.length && !offs.length) return `${e.length} edges, but none of the periods are near ${on} / ${off} ms. Was the pulse pattern sent on this frequency, with the same widths as entered here?`;
  const mean = a => a.reduce((p, q) => p + q, 0) / a.length;
  const stat = a => { if (!a.length) return '—'; const s = [...a].sort((x, y) => x - y), m = mean(a), sd = Math.sqrt(mean(a.map(v => (v - m) ** 2))); return `median ${s[s.length >> 1]} ms, mean ${m.toFixed(0)}, sd ${sd.toFixed(0)}, n=${a.length}`; };
  const err = (a, sent) => a.length ? ` (sent ${sent}: ${mean(a) - sent >= 0 ? '+' : ''}${(mean(a) - sent).toFixed(0)} ms)` : '';
  const lines = [`${e.length} edges, ${ons.length} carrier-on and ${offs.length} carrier-off periods`, `carrier seen on:  ${stat(ons)}${err(ons, on)}`, `carrier seen off: ${stat(offs)}${err(offs, off)}`];
  if (ons.length && offs.length) lines.push(`open − close delay: ${(mean(ons) - on).toFixed(0)} ms (positive: the squelch closes later than it opens, so dits stretch and gaps shrink by this much)`);
  if (ons.length) { const spread = Math.max(...ons) - Math.min(...ons), minDit = Math.max(40, 3 * spread, Math.abs(mean(ons) - on) * 2); lines.push(`on-time spread ${spread} ms → shortest safe dit about ${minDit.toFixed(0)} ms, i.e. carrier-keyed Morse up to ~${Math.max(1, Math.floor(1200 / minDit))} wpm`); }
  if (skipped) lines.push(`${skipped} period${skipped === 1 ? '' : 's'} much longer than the pulses ignored (the wait before the train, or another carrier).`);
  lines.push('Fewer periods than pulses sent means the squelch never opened for some: the pulse was shorter than its attack time.');
  return lines.join('\n');
}
