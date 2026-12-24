"""The page against the real firmware: serves the site and two simulated boards running firmware/code.py.

Board `tx` (transmit build) and board `rx` (listening build, SQ wire fitted) share one real-time clock,
and rx hears tx's carrier. The page reaches a board through a Web Serial stand-in (bridge-serial.js):
POST /io/<board> with bytes writes to its console, GET /io/<board> long-polls what it printed.

  GET  /pins/<board>     {"ptt_low": bool, "log": [[ms, low], ...], "now": ms}  — PTT as the hardware sees it
  POST /air              [{"f": MHz, "rssi": n, "on": s|null, "period": s}, ...] — other stations rx hears
  POST /reset            reboot both boards (NVM cleared)

Usage: bridge.py [port]   prints the port it listens on. SPDX-License-Identifier: GPL-2.0-only
"""
import http.server
import json
import mimetypes
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'firmware'))
import sim as S  # noqa: E402


class RealClock:
    """The simulator's clock at wall speed, so the page and the firmware live in the same time."""
    def __init__(self):
        self.t0 = time.monotonic()

    @property
    def ms(self):
        return (time.monotonic() - self.t0) * 1000.0 + 1000.0

    def sleep(self, s):
        time.sleep(max(0.0002, s))


boards = {}


def reset():
    for b in boards.values():
        b.stop()
    clock = RealClock()
    tx = S.Sim(tx_enabled=True, clock=clock)
    rx = S.Sim(sq_wired=True, clock=clock, peer=tx, sq_latency_ms=35)
    boards.update(tx=tx, rx=rx)
    for b in (tx, rx):
        b.start()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def reply(self, body=b'', ctype='application/octet-stream', code=200):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        p = self.path.strip('/').split('/')
        if p[0] == 'io':
            for ch in body.decode('utf-8', 'replace'):
                boards[p[1]].stdin.put(ch)
        elif p[0] == 'air':
            boards['rx'].module.carriers = json.loads(body)
        elif p[0] == 'reset':
            reset()
        self.reply()

    def do_GET(self):
        path = self.path.split('?')[0].strip('/')
        p = path.split('/')
        if p[0] == 'io':
            end = time.monotonic() + 1.0
            b = boards[p[1]]
            out = b.take()
            while not out and time.monotonic() < end:
                time.sleep(0.002)
                out = b.take()
            return self.reply(out.encode('utf-8'))
        if p[0] == 'pins':
            b = boards[p[1]]
            log = [[e[1], not e[2]] for e in b.pin_log if e[0] == 'D3' and len(e) == 3]
            err = repr(b.error) if b.error else None
            return self.reply(json.dumps({'ptt_low': not b.pins['D3'].value, 'log': log, 'now': b.clock.ms, 'error': err}).encode(), 'application/json')
        f = os.path.normpath(os.path.join(ROOT, path or 'index.html'))
        if not f.startswith(ROOT) or not os.path.isfile(f):
            return self.reply(b'', code=404)
        ctype = 'text/javascript' if f.endswith(('.js', '.mjs')) else mimetypes.guess_type(f)[0] or 'text/plain'
        with open(f, 'rb') as fh:
            self.reply(fh.read(), ctype)


if __name__ == '__main__':
    reset()
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1]) if len(sys.argv) > 1 else 0), Handler)
    srv.daemon_threads = True
    srv.handle_error = lambda *a: None   # a page that closed mid-poll
    print(srv.server_port, flush=True)
    srv.serve_forever()
