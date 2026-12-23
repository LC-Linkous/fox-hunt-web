// settings.js — persisted user settings (localStorage) and the Settings panel.
// SPDX-License-Identifier: GPL-2.0-only
// Same shape as tinysa-web's settings.js; the keys are this page's.

import { PALETTES, DEFAULT_PALETTE, cssGradient } from '../plot/palettes.js';

const KEY = 'fox-hunt-web.settings';
const DEFAULTS = {
  theme: 'dark',          // 'dark' | 'light'
  traces: 'instrument',   // trace colour scheme, shared with tinysa-web's theme.css
  windowS: 60,            // seconds of RSSI history on screen
  rssiLo: 0, rssiHi: 255, // the RSSI axis
  hamOnly: true,          // keep tuning inside the amateur allocations
  rawBytes: false,        // echo every received chunk in the console
  palette: DEFAULT_PALETTE,   // waterfall and heat-strip colours
  heatStrip: true,        // the strip under the RSSI plot
  attenDb: 0,             // attenuator in line, dB; bookkeeping only (see the Receiver section)
  mode: 'hunt',          // 'bench' | 'hunt' | 'tx' | 'setup' layout
  consoleOpen: false,     // the console drawer on Bench and Transmit
  channels: [],           // the event's frequencies: [{ label, f }] (Setup page)
  seekChannels: false,    // autoseek steps the event channels rather than a scan range
  quieting: false,        // noise quieting from the audio path as a second carrier signal
  wireAudioIn: false,     // this fox's AF_OUT goes to the sound card the page listens to
  wireAudioOut: false,    // a sound card's output goes to this fox's MIC_IN (SSTV transmit)
  listen: 0,              // listen level 0..1 for the captured audio (Audio section / hunt page)
  expectedId: '',         // what the transmitting fox sends, if known (Setup): decoded text is marked against it
  seekMargin: 20, seekDwell: 30, seekPin: true,
  manualHeading: 0,       // the heading slider, for devices without a compass
};

export const settings = { ...DEFAULTS, huntFirst: false };
try { Object.assign(settings, JSON.parse(localStorage.getItem(KEY) || localStorage.getItem('fox-demo-web.settings') || '{}')); } catch {}   // the old key: the project's name before v0.5

if (!settings.huntFirst) { settings.mode = 'hunt'; settings.huntFirst = true; }   // v0.16: Hunt is the first tab; a browser that remembered Bench sees it once

export function save() { try { localStorage.setItem(KEY, JSON.stringify(settings)); } catch {} }

export function applyTheme() {
  const root = document.documentElement;
  root.setAttribute('data-theme', settings.theme);
  root.setAttribute('data-traces', settings.traces);
}
export const rssiRange = () => [Math.min(settings.rssiLo, settings.rssiHi - 10), settings.rssiHi];

/** Wire the settings form. onChange(key) is called after any change. */
export function initSettingsPanel(form, onChange) {
  const sel = form.querySelector('[name=palette]');
  sel.innerHTML = Object.entries(PALETTES).map(([k, p]) => `<option value="${k}">${p.name}</option>`).join('');
  const swatch = form.querySelector('.palette-swatch');
  const refresh = () => {
    sel.value = settings.palette; swatch.style.background = cssGradient(settings.palette);
    form.querySelector(`[name=theme][value=${settings.theme}]`).checked = true;
    form.querySelector(`[name=traces][value=${settings.traces}]`).checked = true;
    form.querySelector('[name=windowS]').value = String(settings.windowS);
    form.querySelector('[name=rssiLo]').value = settings.rssiLo;
    form.querySelector('[name=rssiHi]').value = settings.rssiHi;
    for (const k of ['hamOnly', 'rawBytes', 'heatStrip']) form.querySelector(`[name=${k}]`).checked = settings[k];
  };
  refresh();
  form.addEventListener('change', e => {
    const el = e.target, n = el.name; if (!n) return;
    if (el.type === 'checkbox') settings[n] = el.checked;
    else if (n === 'windowS') settings[n] = parseInt(el.value, 10) || 60;
    else if (n === 'rssiLo' || n === 'rssiHi') settings[n] = Math.min(255, Math.max(0, parseInt(el.value, 10) || 0));
    else settings[n] = el.value;
    save(); applyTheme(); swatch.style.background = cssGradient(settings.palette); onChange(n);
  });
  form.addEventListener('submit', e => e.preventDefault());
}
