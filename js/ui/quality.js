// quality.js — small page comforts: a toast for errors the console would hide,
// keyboard shortcuts, a screen wake lock while something is running.
// SPDX-License-Identifier: GPL-2.0-only

/** One message at a time, bottom of the screen. A repeat of the message on show counts up instead of stacking. */
export function createToast(el, { ms = 7000 } = {}) {
  let timer = null, last = '', n = 0;
  const text = el.querySelector('span'), hide = () => { clearTimeout(timer); el.hidden = true; last = ''; n = 0; };
  el.querySelector('button').addEventListener('click', hide);
  return { hide, show(t) {
    n = t === last && !el.hidden ? n + 1 : 1; last = t;
    text.textContent = n > 1 ? `${t} (×${n})` : t; el.hidden = false;
    clearTimeout(timer); timer = setTimeout(hide, ms);
  } };
}

/** keys: { ' ': fn, h: fn, … }. Ignored while typing, with a modifier held, or when Space/Enter belongs to the focused control. */
export function initShortcuts(keys) {
  window.addEventListener('keydown', e => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || e.defaultPrevented) return;
    const t = e.target;
    if (t.closest?.('input, select, textarea, [contenteditable]')) return;
    if (e.key === ' ' && t.closest?.('button, a, summary')) return;
    const fn = keys[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (fn && fn() !== false) e.preventDefault();   // false: not here; the key keeps its usual meaning
  });
}

/** Holds a screen wake lock while wanted() is true; the browser drops it when the tab is hidden, so it is asked for again. */
export function createWakeLock(wanted) {
  let lock = null, asking = false;
  return async function update() {
    if (!('wakeLock' in navigator)) return;
    const want = wanted() && document.visibilityState === 'visible';
    if (want && !lock && !asking) {
      asking = true;
      try { lock = await navigator.wakeLock.request('screen'); lock.addEventListener('release', () => { lock = null; }); } catch {} finally { asking = false; }
    } else if (!want && lock) { const l = lock; lock = null; try { await l.release(); } catch {} }
  };
}
