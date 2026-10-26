// audio.js — the audio passband: spectrum 0–3 kHz with the CW pitch and the SSTV tones marked.
// SPDX-License-Identifier: GPL-2.0-only
import { clamp, niceStep } from '../fmt.js';
import { cssVar } from './common.js';

/**
 * spec: { db: Float32Array, binHz } from the analyser, or null.
 * opts: { toneHz, cwOn, cwFloor, cwPeak, cwLevel } for the CW overlay.
 */
export function renderAudio(ctx, W, H, spec, { toneHz = 800, cwOn = false, cwFloor = null, cwPeak = null, cwLevel = null } = {}) {
  const pad = { l: 52, r: 18, t: 16, b: 34 }, pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
  const fMax = 3000, y0 = -100, y1 = -10;
  ctx.font = '12px ' + cssVar('--font'); ctx.lineWidth = 1;
  ctx.strokeStyle = cssVar('--axis'); ctx.beginPath(); ctx.rect(pad.l, pad.t, pw, ph); ctx.stroke();
  const sx = f => pad.l + clamp(f / fMax, 0, 1) * pw, sy = v => pad.t + ph - (clamp(v, y0, y1) - y0) / (y1 - y0) * ph;
  ctx.strokeStyle = cssVar('--grid'); ctx.fillStyle = cssVar('--ink-2'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  for (let y = y0; y <= y1; y += 20) { const yy = sy(y); ctx.beginPath(); ctx.moveTo(pad.l, yy); ctx.lineTo(pad.l + pw, yy); ctx.stroke(); ctx.fillText(String(y), pad.l - 8, yy); }
  ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  for (let f = 0; f <= fMax; f += 500) { const x = sx(f); ctx.strokeStyle = cssVar('--grid'); ctx.beginPath(); ctx.moveTo(x, pad.t); ctx.lineTo(x, pad.t + ph); ctx.stroke(); ctx.fillText(f === 0 ? '0' : (f / 1000).toFixed(1) + ' kHz', x, pad.t + ph + 6); }
  ctx.save(); ctx.translate(14, pad.t + ph / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('dBFS', 0, 0); ctx.restore();
  // SSTV tones, faint
  ctx.setLineDash([2, 4]); ctx.strokeStyle = cssVar('--ink-3');
  for (const [f, l] of [[1200, 'sync'], [1500, 'black'], [1900, 'VIS'], [2300, 'white']]) { const x = sx(f); ctx.beginPath(); ctx.moveTo(x, pad.t); ctx.lineTo(x, pad.t + ph); ctx.stroke(); ctx.fillStyle = cssVar('--ink-3'); ctx.textAlign = 'center'; ctx.textBaseline = 'bottom'; ctx.fillText(l, x, pad.t + ph - 2); }
  ctx.setLineDash([]);
  if (!spec) { ctx.fillStyle = cssVar('--ink-3'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('Start audio to see the receiver\'s passband.', W / 2, H / 2); return; }
  // spectrum
  const n = Math.min(spec.db.length, Math.ceil(fMax / spec.binHz));
  ctx.strokeStyle = cssVar('--trace'); ctx.lineWidth = 1.5; ctx.beginPath();
  for (let i = 0; i < n; i++) { const x = sx(i * spec.binHz), y = sy(spec.db[i]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
  ctx.stroke(); ctx.lineWidth = 1;
  // CW pitch marker and detector levels
  const x = sx(toneHz);
  ctx.strokeStyle = cwOn ? cssVar('--maxhold') : cssVar('--minhold'); ctx.beginPath(); ctx.moveTo(x, pad.t); ctx.lineTo(x, pad.t + ph); ctx.stroke();
  ctx.fillStyle = ctx.strokeStyle; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.font = 'bold 12px ' + cssVar('--mono');
  ctx.fillText(`CW ${Math.round(toneHz)} Hz${cwOn ? ' ●' : ''}`, x + 6, pad.t + 4);
  if (cwFloor != null && cwPeak != null && cwPeak > cwFloor + 6) {
    // the detector's own scale is Goertzel power, not dBFS; drawn as a small bar next to the marker
    const bx = x + 6, by = pad.t + 22, bw = 90, bh = 8, span = Math.max(20, cwPeak - cwFloor);
    ctx.fillStyle = cssVar('--grid'); ctx.fillRect(bx, by, bw, bh);
    ctx.fillStyle = cwOn ? cssVar('--maxhold') : cssVar('--minhold'); ctx.fillRect(bx, by, bw * clamp((cwLevel - cwFloor) / span, 0, 1), bh);
    ctx.strokeStyle = cssVar('--ink'); ctx.beginPath(); ctx.moveTo(bx + bw * 0.5, by - 2); ctx.lineTo(bx + bw * 0.5, by + bh + 2); ctx.stroke();
    ctx.font = '11px ' + cssVar('--font'); ctx.fillStyle = cssVar('--ink-2'); ctx.fillText(`${(cwPeak - cwFloor).toFixed(0)} dB over floor`, bx + bw + 6, by - 2);
  }
}

/**
 * Audio waterfall: time across, frequency up (0–fMax), the last `rows.length`
 * spectra (each a Float32Array of dB per bin, oldest first). Morse shows as
 * dashes on a line (a tone) or as hiss cutting in and out (a bare carrier).
 * marks: parallel arrays of booleans per row for the tone and carrier
 * detectors, drawn as two strips under the plot.
 */
export function renderAudioWaterfall(ctx, W, H, rows, { binHz = 23.4, fMax = 3000, lut = null, toneHz = 800, toneOn = [], carrierOn = [], seconds = 20, floorDb = -90, topDb = -20 } = {}) {
  const pad = { l: 52, r: 18, t: 16, b: 44 }, pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
  ctx.font = '12px ' + cssVar('--font'); ctx.lineWidth = 1;
  ctx.strokeStyle = cssVar('--axis'); ctx.beginPath(); ctx.rect(pad.l, pad.t, pw, ph); ctx.stroke();
  const sy = f => pad.t + ph - clamp(f / fMax, 0, 1) * ph;
  ctx.fillStyle = cssVar('--ink-2'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  for (let f = 0; f <= fMax; f += 500) { const y = sy(f); ctx.strokeStyle = cssVar('--grid'); ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + pw, y); ctx.stroke(); ctx.fillText(f ? (f / 1000).toFixed(1) + 'k' : '0', pad.l - 6, y); }
  ctx.save(); ctx.translate(14, pad.t + ph / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = 'center'; ctx.fillText('Hz', 0, 0); ctx.restore();
  if (!rows.length) { ctx.fillStyle = cssVar('--ink-3'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('Start audio: the last 20 s of the passband scroll here. Morse shows as dashes.', pad.l + pw / 2, pad.t + ph / 2); return; }
  const n = rows.length, colW = pw / Math.max(n, 1), nb = Math.min(rows[0].length, Math.ceil(fMax / binHz));
  // the palette LUT is 256 CSS colour strings (shared with the scan waterfall); parse once into bytes
  let rgb = lut && lut._rgb; if (lut && !rgb) { rgb = new Uint8ClampedArray(256 * 3); for (let i = 0; i < 256; i++) { const m = /(\d+),\s*(\d+),\s*(\d+)/.exec(lut[i]); if (m) { rgb[i * 3] = +m[1]; rgb[i * 3 + 1] = +m[2]; rgb[i * 3 + 2] = +m[3]; } } lut._rgb = rgb; }
  const img = ctx.createImageData(Math.max(1, Math.round(pw)), Math.max(1, Math.round(ph)));
  const iw = img.width, ih = img.height, d = img.data;
  for (let x = 0; x < iw; x++) {
    const r = rows[Math.min(n - 1, Math.floor(x / iw * n))];
    for (let y = 0; y < ih; y++) {
      const f = (1 - y / ih) * fMax, b = Math.min(nb - 1, Math.floor(f / binHz)), v = clamp((r[b] - floorDb) / (topDb - floorDb), 0, 1);
      const o = (y * iw + x) * 4;
      if (rgb) { const k = Math.round(v * 255) * 3; d[o] = rgb[k]; d[o + 1] = rgb[k + 1]; d[o + 2] = rgb[k + 2]; }
      else { const g = Math.round(v * 255); d[o] = g; d[o + 1] = g; d[o + 2] = g; }
      d[o + 3] = 255;
    }
  }
  ctx.putImageData(img, pad.l, pad.t);
  // pitch marker
  const y = sy(toneHz); ctx.strokeStyle = cssVar('--maxhold'); ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + pw, y); ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle = cssVar('--maxhold'); ctx.textAlign = 'left'; ctx.textBaseline = 'bottom'; ctx.font = 'bold 11px ' + cssVar('--mono'); ctx.fillText(`tone ${Math.round(toneHz)} Hz`, pad.l + 4, y - 2);
  // detector strips: tone on/off, carrier on/off
  const strips = [['tone', toneOn, cssVar('--maxhold')], ['carrier', carrierOn, cssVar('--trace')]];
  ctx.font = '11px ' + cssVar('--font'); ctx.textBaseline = 'middle';
  strips.forEach(([label, arr, color], i) => {
    const sy0 = pad.t + ph + 6 + i * 13, sh = 9;
    ctx.fillStyle = cssVar('--ink-2'); ctx.textAlign = 'right'; ctx.fillText(label, pad.l - 6, sy0 + sh / 2);
    ctx.fillStyle = cssVar('--grid'); ctx.fillRect(pad.l, sy0, pw, sh);
    ctx.fillStyle = color;
    for (let k = 0; k < arr.length; k++) if (arr[k]) ctx.fillRect(pad.l + k * colW, sy0, Math.ceil(colW), sh);
  });
  ctx.fillStyle = cssVar('--ink-2'); ctx.textAlign = 'right'; ctx.textBaseline = 'top'; ctx.font = '12px ' + cssVar('--font');
  ctx.fillText('now', pad.l + pw, pad.t + ph + 32); ctx.textAlign = 'left'; ctx.fillText(`${seconds} s ago`, pad.l, pad.t + ph + 32);
}
