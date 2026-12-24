// bridge-serial.js — a Web Serial stand-in wired to bridge.py. Injected before the page's scripts.
// window.__board picks the board the chooser "returns". Like Chrome, a replugged device is a NEW port object.
// SPDX-License-Identifier: GPL-2.0-only
(() => {
  const serial = new EventTarget();
  class Port extends EventTarget {
    constructor(board) { super(); this.board = board; this.alive = false; }
    getInfo() { return { usbVendorId: 0x303a, usbProductId: 0x1001 }; }
    async open() {
      if (this.gone) throw new DOMException('Failed to open serial port.', 'NetworkError');
      this.alive = true;
      this.readable = new ReadableStream({ start: c => { this.ctl = c; }, cancel: () => { this.alive = false; } });
      this.writable = new WritableStream({ write: b => { if (!this.alive) throw new DOMException('The device has been lost.', 'NetworkError'); return fetch(`/io/${this.board}`, { method: 'POST', body: b, keepalive: true }); } });
      (async () => { while (this.alive) { const r = await fetch(`/io/${this.board}`); const b = new Uint8Array(await r.arrayBuffer()); if (b.length && this.alive) this.ctl.enqueue(b); } })().catch(() => {});
    }
    async close() { this.alive = false; }
  }
  let port = null;
  const ports = {};
  serial.requestPort = async () => { const b = window.__board || 'rx'; return port = ports[b] ||= new Port(b); };
  serial.getPorts = async () => Object.values(ports);
  window.__serial = {
    yank() { const p = port; p.alive = false; p.gone = true; delete ports[p.board]; p.ctl.error(new DOMException('The device has been lost.', 'NetworkError')); },
    plug(board) { const p = port = ports[board] = new Port(board); const e = new Event('connect'); Object.defineProperty(e, 'target', { value: p }); serial.dispatchEvent(e); },
  };
  Object.defineProperty(navigator, 'serial', { value: serial, configurable: true });
})();
