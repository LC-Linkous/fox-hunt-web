#!/usr/bin/env python3
"""foxdiag — bench diagnostics for the fox over USB serial. No browser.

Talks the `ch> ` console (PROTOCOL.md) to one fox (the receiver) or two (a
receiver and a transmitter on two ports — a laptop can hold both, which the
browser cannot), runs a set of measurements, and writes one session folder
holding everything: the raw console transcripts with timestamps, a CSV per
measurement, a JSON summary and a readable report. The point is a dataset,
not a verdict: every raw reading is kept next to the statistics.

    foxdiag.py --rx /dev/ttyACM0 probe latency rssi noise scan
    foxdiag.py --rx /dev/ttyACM0 --tx /dev/ttyACM1 all
    foxdiag.py --rx COM5 --tx COM7 sqtiming morse --squelch 1,3,5 --freq 146.565
    foxdiag.py --list                          # which ports are foxes
    foxdiag.py --sim all                       # the same against the firmware simulator

Measurements (receiver only unless noted):
  probe      version, info, help, NVM, module version — who is on each port
  latency    console round trip per command word, `rssi N` read rate, tune and scan time
  rssi       long RSSI capture: quiet, and (with a TX) carrier at low and high power
  noise      squelch 0..8: RSSI, and whether the SQ wire opens on noise / on a carrier
  scan       the band segment scanned repeatedly, with and without a carrier on it (TX)
  sq         SQ-wire chatter while idle, and host-timed carrier on/off edges (TX)
  sqtiming   TX `keytest` pulse trains × squelch levels → attack, release, jitter, max wpm (TX, wire)
  morse      carrier-keyed Morse at a sweep of wpm, decoded on the RX fox → accuracy (TX, wire)
  beacon     the TX beacon (demo preset) for N cycles, RX RSSI + edges + decoded text (TX)
  drift      slow RSSI capture over many minutes (thermal drift)
  all        every measurement the connected foxes allow

Needs Python 3.8+ and pyserial (`pip install pyserial`) for real ports; nothing for --sim.
SPDX-License-Identifier: GPL-2.0-only
"""
import argparse
import csv
import json
import math
import os
import platform
import random
import statistics
import sys
import time

VERSION = '0.1.2'
PROMPT = b'ch> '
TESTS = ['probe', 'latency', 'rssi', 'noise', 'scan', 'sq', 'sqtiming', 'morse', 'beacon', 'drift']
NEEDS_TX = {'sqtiming', 'morse', 'beacon'}
NEEDS_WIRE = {'sqtiming', 'morse'}


# ---------------------------------------------------------------------------- clocks and links
class RealClock:
    def now(self):
        return time.monotonic()

    def sleep(self, s):
        time.sleep(s)


class SimClock:
    """The simulator's virtual clock, shared with the foxes: a 10-minute drift run takes seconds."""
    def __init__(self, vc):
        self.vc = vc

    def now(self):
        return self.vc.ms / 1000.0

    def sleep(self, s):
        end = self.vc.ms + s * 1000
        while self.vc.ms < end:           # in small steps, so the firmware threads get their turns
            self.vc.sleep(min(0.004, (end - self.vc.ms) / 1000))


class SerialLink:
    def __init__(self, port, baud=115200):
        serial = need_pyserial()
        try:
            self.ser = serial.Serial(port, baud, timeout=0, write_timeout=2)
        except serial.SerialException as e:
            sys.exit('cannot open %s: %s\nIs the page, Thonny or another foxdiag holding it? `foxdiag.py --list` shows the ports.' % (port, e))
        try:
            self.ser.dtr = True             # some boards need DTR to talk
        except Exception:
            pass

    def read(self):
        n = self.ser.in_waiting
        return self.ser.read(n) if n else b''

    def write(self, b):
        self.ser.write(b)

    def close(self):
        self.ser.close()


class SimLink:
    def __init__(self, sim):
        self.sim = sim

    def read(self):
        return self.sim.take().encode('utf-8')

    def write(self, b):
        for ch in b.decode('utf-8', 'replace'):
            self.sim.stdin.put(ch)

    def close(self):
        self.sim.stop()


class ConsoleError(Exception):
    pass


def need_pyserial():
    try:
        import serial
        import serial.tools.list_ports  # noqa: F401
        return serial
    except ImportError:
        sys.exit('pyserial is not installed: pip install pyserial')


def list_ports():
    """Every serial port, the ones that look like a fox (Espressif USB-Serial/JTAG) marked."""
    ports = sorted(need_pyserial().tools.list_ports.comports(), key=lambda p: p.device)
    if not ports:
        print('no serial ports found')
    for p in ports:
        fox = p.vid == 0x303a and p.pid == 0x1001
        print('%-22s %s%s' % (p.device, p.description, '   <- ESP32-C3, probably a fox (serial %s)' % p.serial_number if fox else ''))
    return 0


# seconds each measurement takes with the default options, from a full simulator run; scaled by nothing, so a guide only
TYPICAL_S = {'probe': 1, 'latency': 8, 'rssi': 126, 'noise': 81, 'scan': 18, 'sq': 80, 'sqtiming': 63, 'morse': 470, 'beacon': 104, 'drift': 605}


class Console:
    """Line protocol over a link: one command at a time, reply up to the prompt, everything transcribed."""
    def __init__(self, link, name, clock, logdir):
        self.link, self.name, self.clock = link, name, clock
        self.t0 = clock.now()
        self.log = open(os.path.join(logdir, 'console-%s.log' % name), 'w', encoding='utf-8')
        self.latency = {}                   # command word → [round-trip ms]
        self.buf = b''

    def _log(self, direction, data):
        t = (self.clock.now() - self.t0) * 1000
        self.log.write('%10.1f %s %r\n' % (t, direction, data))

    def _pump(self):
        try:
            d = self.link.read()
        except OSError as e:                # pyserial's SerialException is an OSError: the cable came out
            raise ConsoleError('%s: port lost (%s)' % (self.name, e))
        if d:
            self.buf += d
            self._log('<', d)
        return bool(d)

    def open(self, timeout=10.0):
        """Settle the port: a board that resets on open prints a banner; a quiet one answers an empty line."""
        end = self.clock.now() + timeout
        self.clock.sleep(0.3)
        self._pump()
        self.link.write(b'\r\n'); self._log('>', b'\r\n')
        while self.clock.now() < end:
            self._pump()
            if PROMPT in self.buf:
                banner = self.buf.decode('utf-8', 'replace')
                self.buf = b''
                return banner
            if b'any key' in self.buf.lower():          # CircuitPython's "Press any key to enter the REPL" is not ours
                self.link.write(b'\x04'); self._log('>', b'\x04')
                self.buf = b''
            self.clock.sleep(0.05)
        raise ConsoleError('%s: no `ch> ` prompt in %.0f s (got %r)' % (self.name, timeout, self.buf[-200:]))

    def cmd(self, line, timeout=5.0):
        """Send `line`; return the reply lines (echo and prompt stripped). `usage:`/`error:` replies raise."""
        self.buf = b''
        self._pump(); self.buf = b''
        t0 = self.clock.now()
        try:
            self.link.write((line + '\r\n').encode('utf-8')); self._log('>', line)
        except OSError as e:
            raise ConsoleError('%s: port lost (%s)' % (self.name, e))
        end = t0 + timeout
        while PROMPT not in self.buf:
            if self.clock.now() > end:
                raise ConsoleError('%s: `%s` had no prompt in %.1f s (got %r)' % (self.name, line, timeout, self.buf[-300:]))
            if not self._pump():
                self.clock.sleep(0.002)
        ms = round((self.clock.now() - t0) * 1000, 1)
        parts = line.split()
        word = parts[0] + (' N' if parts[0] in ('rssi', 'keytest', 'morse', 'scan') and len(parts) > 1 else '')
        self.latency.setdefault(word, []).append(ms)
        text = self.buf[:self.buf.index(PROMPT)].decode('utf-8', 'replace').replace('\r\n', '\n')
        self.buf = self.buf[self.buf.index(PROMPT) + len(PROMPT):]
        lines = text.split('\n')
        if lines and lines[0].strip() == line.strip():
            lines = lines[1:]
        while lines and lines[-1] == '':
            lines.pop()
        if lines and (lines[0].startswith('usage:') or lines[0].startswith('error:')):
            raise ConsoleError('%s: `%s` → %s' % (self.name, line, lines[0]))
        return lines

    def one(self, line, **kw):
        r = self.cmd(line, **kw)
        return r[0] if r else ''

    def close(self):
        self.log.close()
        self.link.close()


# ---------------------------------------------------------------------------- a fox
class Fox:
    def __init__(self, con):
        self.con = con
        self.name = con.name
        self.info = {}

    def refresh(self):
        d = {}
        for l in self.con.cmd('info'):
            if ': ' in l:
                k, v = l.split(': ', 1)
                d[k.strip()] = v.strip()
        self.info = d
        return d

    @property
    def build(self):
        try:
            return tuple(int(x) for x in self.info.get('firmware', 'foxhunt 0.0.0').split()[1].split('.'))
        except Exception:
            return (0, 0, 0)

    @property
    def tx_available(self):
        return self.info.get('tx') == 'available'

    @property
    def sq_wired(self):
        return self.info.get('sq', 'off').startswith('on')

    # receive
    def tune(self, mhz):
        return self.con.one('tune %.4f' % mhz)

    def squelch(self, n):
        return self.con.one('squelch %d' % n)

    def rssi(self):
        return int(self.con.one('rssi'))

    def rssi_burst(self, n):
        """[(fox_ms, rssi)] — `rssi N` lines `ms rssi`."""
        out = []
        for l in self.con.cmd('rssi %d' % n, timeout=5 + n * 0.15):
            p = l.split()
            if len(p) == 2:
                out.append((int(p[0]), int(p[1])))
        return out

    def scan(self, a, b, step_khz):
        out = []
        n = int(round((b - a) * 1000 / step_khz)) + 1
        for l in self.con.cmd('scan %.4f %.4f %g' % (a, b, step_khz), timeout=5 + n * 0.2):
            p = l.split()
            if len(p) == 2:
                out.append((float(p[0]), int(p[1])))
        return out

    def sq(self, on=None):
        return self.con.one('sq' if on is None else ('sq on' if on else 'sq off'))

    def events(self):
        """(fox_now_ms, level 'carrier'|'quiet', [(fox_ms, on)])."""
        lines = self.con.cmd('events')
        head = lines[0].split()
        edges = [(int(l.split()[0]), l.split()[1] == '1') for l in lines[1:] if len(l.split()) == 2]
        return int(head[1]), head[2], edges

    def decode(self, on):
        return self.con.one('decode on' if on else 'decode off')

    def decoded(self):
        lines = self.con.cmd('decoded')
        head = lines[0].split()
        bursts = []
        for l in lines[1:]:
            p = l.split(' ', 1)
            if p and p[0].isdigit():
                bursts.append((int(p[0]), p[1] if len(p) > 1 else ''))
        return int(head[1]), int(head[2]), bursts

    # transmit
    def arm(self):
        return self.con.one('tx arm')

    def disarm(self):
        return self.con.one('tx disarm')

    def tx_on(self, s):
        return self.con.one('tx on %g' % s)

    def tx_off(self):
        return self.con.one('tx off')

    def power(self, p):
        return self.con.one('power %s' % p)

    def keying(self, m):
        return self.con.one('keying %s' % m)

    def keytest(self, n, on, off):
        return self.con.one('keytest %d %d %d' % (n, on, off), timeout=n * (on + off) / 1000 + 5)

    def wpm(self, n):
        return self.con.one('wpm %d' % n)

    def morse(self, text, timeout):
        return self.con.one('morse %s' % text, timeout=timeout)


# ---------------------------------------------------------------------------- numbers
def stats(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return {'n': 0}
    s = sorted(xs)
    q = lambda p: s[min(len(s) - 1, int(p * len(s)))]
    r = lambda v: round(v, 2) if isinstance(v, float) else v
    return {'n': len(s), 'mean': round(statistics.fmean(s), 2), 'sd': round(statistics.pstdev(s), 2) if len(s) > 1 else 0.0,
            'min': r(s[0]), 'p5': r(q(0.05)), 'median': r(q(0.5)), 'p95': r(q(0.95)), 'max': r(s[-1])}


def lag1(xs):
    if len(xs) < 3:
        return None
    m = statistics.fmean(xs)
    num = sum((a - m) * (b - m) for a, b in zip(xs, xs[1:]))
    den = sum((a - m) ** 2 for a in xs)
    return round(num / den, 3) if den else None


def levenshtein(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def periods(edges, sent_on, sent_off):
    """On/off periods from SQ edges, dropping periods many times longer than the pulses (not pulses)."""
    ons, offs, skipped = [], [], 0
    for (t0, on0), (t1, on1) in zip(edges, edges[1:]):
        d = t1 - t0
        if on0 and not on1:
            if d <= sent_on * 5: ons.append(d)
            else: skipped += 1
        elif not on0 and on1:
            if d <= sent_off * 5: offs.append(d)
            else: skipped += 1
    return ons, offs, skipped


# ---------------------------------------------------------------------------- the session
class Session:
    def __init__(self, args):
        self.args = args
        self.sims = None
        if args.sim:
            self.clock = self._build_sims(args)
            args.sq_wire = True             # the simulated receiver has the wire
        else:
            self.clock = RealClock()
        stamp = time.strftime('%Y%m%d-%H%M%S')
        self.dir = args.out or ('foxdiag-%s%s' % (stamp, '-sim' if args.sim else ''))
        os.makedirs(self.dir, exist_ok=True)
        self.found = {}
        self.summary = {'foxdiag': VERSION, 'started': time.strftime('%Y-%m-%dT%H:%M:%S'), 'args': vars(args),
                        'host': {'platform': platform.platform(), 'python': platform.python_version()},
                        'notes': args.note or '', 'tests': {}}
        self.rx = self.tx = None
        self.report = ['# foxdiag %s — %s%s' % (VERSION, self.summary['started'], ' (simulator)' if args.sim else ''), '']
        if args.note:
            self.report += ['Notes: ' + args.note, '']

    # --- simulator -------------------------------------------------------------
    def _build_sims(self, args):
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, os.path.join(here, '..', 'tests', 'firmware'))
        import sim as S
        vc = S.VirtualClock()
        tx = S.Sim(tx_enabled=True, clock=vc)
        rx = S.Sim(sq_wired=True, clock=vc, peer=tx, sq_latency_ms=args.sim_latency)
        rng = random.Random(1)
        # a floor that moves like a real one: noise around 28 with a slow wander, and a small bump next to the carrier
        base = rx.module.rssi_now

        def noisy():
            t = vc.ms / 1000.0
            v = base()
            if v <= rx.module.floor:
                v = rx.module.floor + 2 * math.sin(t / 37.0) + rng.gauss(0, 1.5)
            else:
                v += rng.gauss(0, 0.8)
            return int(max(0, min(255, round(v))))
        rx.module.rssi_now = noisy
        # in the simulator the squelch opens on a carrier only; a very low setting also opens on noise now and then
        base_open = rx.module.squelch_open

        def chatter(at_ms=None):
            if base_open(at_ms):
                return True
            return rx.module.squelch == 0 and rng.random() < 0.002
        rx.module.squelch_open = chatter
        for s in (tx, rx):
            s.start(); s.wait_prompt(real_timeout=5)
        tx.cmd('band vhf'); tx.cmd('callsign w1aw'); rx.cmd('band vhf'); rx.cmd('callsign n0rx')
        self.sims = {'rx': rx, 'tx': tx}
        return SimClock(vc)

    # --- plumbing --------------------------------------------------------------
    def connect(self):
        a = self.args
        if a.sim:
            self.rx = Fox(Console(SimLink(self.sims['rx']), 'rx', self.clock, self.dir))
            self.tx = Fox(Console(SimLink(self.sims['tx']), 'tx', self.clock, self.dir))
        else:
            if not a.rx:
                sys.exit('--rx PORT is required (or --sim)')
            self.rx = Fox(Console(SerialLink(a.rx), 'rx', self.clock, self.dir))
            if a.tx:
                self.tx = Fox(Console(SerialLink(a.tx), 'tx', self.clock, self.dir))
        for f in (self.rx, self.tx):
            if f:
                banner = f.con.open()
                f.refresh()
                self.found[f.name] = dict(f.info)       # how it was before anything here touched it
                self.summary.setdefault('foxes', {})[f.name] = {'banner': banner.strip()[-200:], 'info': dict(f.info)}
                self.say('%s: %s, %s, tx %s, sq %s, callsign %s' % (f.name, f.info.get('firmware'), f.info.get('module'),
                                                                 f.info.get('tx'), f.info.get('sq'), f.info.get('callsign')))
        if self.tx and not self.tx.tx_available:
            self.say('WARNING: the TX fox runs the receive-only build; transmit measurements will be skipped')
            self.tx = None
        if self.tx and self.tx.info.get('callsign', 'N0CALL') == 'N0CALL':
            sys.exit('the TX fox has no callsign; set one with `callsign` first (it is yours to give)')

    def say(self, s):
        print(s, flush=True)

    def csv(self, name, header, rows):
        p = os.path.join(self.dir, name + '.csv')
        with open(p, 'w', newline='', encoding='utf-8') as fh:
            w = csv.writer(fh); w.writerow(header); w.writerows(rows)
        return p

    def done(self, name, result, lines):
        self.summary['tests'][name] = result
        self.report += ['## ' + name, ''] + lines + ['']
        self.flush()

    def flush(self):
        self.summary['finished'] = time.strftime('%Y-%m-%dT%H:%M:%S')
        with open(os.path.join(self.dir, 'summary.json'), 'w', encoding='utf-8') as fh:
            json.dump(self.summary, fh, indent=1, default=str)
        with open(os.path.join(self.dir, 'REPORT.md'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(self.report) + '\n')

    def prepare_rx(self):
        self.rx.tune(self.args.freq)
        self.rx.squelch(self.args.rx_squelch)

    def prepare_tx(self):
        self.tx.tune(self.args.freq)
        self.tx.arm()

    def host_ms(self):
        return (self.clock.now() - self.rx.con.t0) * 1000

    def tick_map(self, fox_now):
        """Given the fox's `now` tick read just now, a function from fox ticks to host ms (ticks are ms; one offset)."""
        off = self.host_ms() - fox_now
        return lambda tick: tick + off

    def wire_ok(self):
        if self.rx.sq_wired:
            return True
        if self.args.sq_wire:
            self.rx.sq(True); self.rx.refresh()
            return self.rx.sq_wired
        return False

    def close(self):
        for f in (self.tx, self.rx):
            if f:
                was, lines = self.found.get(f.name, {}), []
                if f.tx_available:
                    lines += ['fox stop', 'tx off', 'tx disarm', 'power low']     # low whatever it was: the next beacon should not surprise anyone
                    lines += ['%s %s' % (k, was[k]) for k in ('keying', 'wpm', 'foxmsg', 'foxdelay') if was.get(k)]
                lines += ['%s %s' % (k, was[k]) for k in ('squelch', 'bw', 'decode') if was.get(k)]
                if was.get('band', 'unset') != 'unset' and was.get('freq'):
                    lines.append('tune ' + was['freq'])
                if was.get('sq') == 'off' and f.sq_wired:
                    lines.append('sq off')
                for line in lines:
                    try:
                        f.con.cmd(line)
                    except ConsoleError:
                        pass            # not armed, no wire: nothing to undo
                f.con.close()
        self.flush()


# ---------------------------------------------------------------------------- measurements
def t_probe(S):
    res = {}
    lines = []
    for f in (S.rx, S.tx):
        if not f:
            continue
        v = f.con.one('version')
        helps = f.con.cmd('help')
        words = sorted({w for l in helps for w in l.replace(',', ' ').split() if w.isalpha() and w.islower()})
        res[f.name] = {'version': v, 'info': f.info, 'help_words': words}
        lines += ['- **%s**: `%s`' % (f.name, v), '  - ' + ', '.join('%s=%s' % kv for kv in f.info.items())]
    S.done('probe', res, lines)


def t_latency(S):
    rx, A = S.rx, S.args
    S.prepare_rx()
    for _ in range(A.latency_n):
        rx.con.one('version')
    for _ in range(A.latency_n):
        rx.rssi()
    for _ in range(10):
        rx.tune(A.freq)
    t0 = S.clock.now(); b = rx.rssi_burst(50); el = (S.clock.now() - t0) * 1000
    fox_span = (b[-1][0] - b[0][0]) if len(b) > 1 else 0
    gaps = [y[0] - x[0] for x, y in zip(b, b[1:])]
    t0 = S.clock.now(); sc = rx.scan(A.freq - 0.1, A.freq + 0.1, 25); el_scan = (S.clock.now() - t0) * 1000
    rx.tune(A.freq)
    res = {'round_trip_ms': {k: stats(v) for k, v in rx.con.latency.items()},
           'rssi_burst_50': {'host_ms': round(el, 1), 'fox_span_ms': fox_span, 'readings_per_s': round(50 / (el / 1000), 1), 'gap_ms': stats(gaps)},
           'scan_ms_per_channel': round(el_scan / max(1, len(sc)), 1)}
    rows = [(k, v['n'], v['median'], v['mean'], v['sd'], v['min'], v['max']) for k, v in res['round_trip_ms'].items()]
    S.csv('latency', ['command', 'n', 'median_ms', 'mean_ms', 'sd_ms', 'min_ms', 'max_ms'], rows)
    lines = ['| command | n | median ms | mean | sd | min | max |', '|---|---|---|---|---|---|---|'] + ['| %s | %s | %s | %s | %s | %s | %s |' % r for r in rows]
    lines += ['', '`rssi 50`: %.0f ms on the host for %d ms of fox ticks → %.1f readings/s; gaps between readings %s ms (median)' % (
        el, fox_span, res['rssi_burst_50']['readings_per_s'], res['rssi_burst_50']['gap_ms'].get('median')),
        'scan: %.0f ms per channel' % res['scan_ms_per_channel']]
    S.done('latency', res, lines)


def capture_rssi(S, seconds, label, rows):
    """`rssi 100` bursts back to back for `seconds`; appends (label, host_ms, fox_ms, rssi) rows; returns the values."""
    vals = []
    end = S.clock.now() + seconds
    while S.clock.now() < end - 0.2:
        h0 = S.host_ms()
        for fox_ms, r in S.rx.rssi_burst(max(2, min(100, int((end - S.clock.now()) * 9)))):   # not past the end: the carrier goes with it
            rows.append((label, round(h0 + fox_ms, 1), fox_ms, r))
            vals.append(r)
    return vals


def runs(xs):
    """Lengths of runs of identical consecutive values: how coarse the byte is in practice."""
    out, n = [], 1
    for a, b in zip(xs, xs[1:]):
        if a == b: n += 1
        else: out.append(n); n = 1
    out.append(n)
    return out


def t_rssi(S):
    A, rows, res = S.args, [], {}
    S.prepare_rx()
    conds = [('quiet', None)]
    if S.tx:
        S.prepare_tx()
        conds += [('carrier_low', 'low'), ('carrier_high', 'high')]
    for label, power in conds:
        if power:
            S.tx.power(power); S.tx.tx_on(min(120, A.seconds + 5))
            S.clock.sleep(0.5)
        vals = capture_rssi(S, A.seconds if label == 'quiet' else min(A.seconds, 30), label, rows)
        if power:
            S.tx.tx_off()
        st = stats(vals)
        n = len(vals)
        head, tail = vals[:max(1, n // 6)], vals[-max(1, n // 6):]
        hist = {}
        for v in vals:
            hist[v] = hist.get(v, 0) + 1
        res[label] = {**st, 'lag1': lag1(vals), 'drift_first_to_last_sixth': round(statistics.fmean(tail) - statistics.fmean(head), 2) if n else None,
                      'run_length': stats(runs(vals)), 'distinct_values': len(hist), 'histogram': dict(sorted(hist.items()))}
    if S.tx and 'carrier_low' in res:
        res['margin'] = {'low_minus_quiet_median': res['carrier_low']['median'] - res['quiet']['median'],
                         'high_minus_low_median': res['carrier_high']['median'] - res['carrier_low']['median'],
                         'quiet_p95': res['quiet']['p95'], 'saturated': res['carrier_high']['p95'] >= 250}
    S.csv('rssi', ['condition', 'host_ms', 'fox_ms', 'rssi'], rows)
    lines = ['| condition | n | median | mean | sd | min | p5 | p95 | max | lag-1 | drift | distinct |', '|---|---|---|---|---|---|---|---|---|---|---|---|']
    for k in ('quiet', 'carrier_low', 'carrier_high'):
        if k in res:
            r = res[k]
            lines.append('| %s | %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %d |' % (k, r['n'], r['median'], r['mean'], r['sd'], r['min'], r['p5'], r['p95'], r['max'], r['lag1'], r['drift_first_to_last_sixth'], r['distinct_values']))
    if 'margin' in res:
        m = res['margin']
        lines += ['', 'carrier (low) over quiet: **+%s** median; high over low: +%s; quiet p95 %s%s' % (
            m['low_minus_quiet_median'], m['high_minus_low_median'], m['quiet_p95'], ' — **saturated at high power**: move the foxes apart or add attenuation' if m['saturated'] else '')]
    lines += ['', 'The byte is uncalibrated; what matters is sd and lag-1 (noise and how slowly it wanders), the run lengths (how many identical readings in a row — the effective resolution), and the margin between quiet and carrier.']
    S.done('rssi', res, lines)


def t_noise(S):
    A, rows, res = S.args, [], {}
    S.prepare_rx()
    wire = S.wire_ok()
    if S.tx:
        S.prepare_tx(); S.tx.power('low')
    for level in range(0, 9):
        S.rx.squelch(level)
        S.clock.sleep(0.3)
        if wire:
            S.rx.events()               # clear
        vals = [r for _, r in S.rx.rssi_burst(40)]
        q = {'rssi': stats(vals)}
        if wire:
            _, lvl, edges = S.rx.events()
            q['sq_on_noise'] = lvl == 'carrier'
            q['noise_edges_4s'] = len(edges)
        if S.tx:
            S.tx.tx_on(6); S.clock.sleep(0.8)
            if wire:
                S.rx.events()
            cv = [r for _, r in S.rx.rssi_burst(30)]
            q['rssi_carrier'] = stats(cv)
            if wire:
                _, lvl, edges = S.rx.events()
                q['sq_on_carrier'] = lvl == 'carrier'
                q['carrier_edges_3s'] = len(edges)
            S.tx.tx_off(); S.clock.sleep(0.5)
        res[level] = q
        rows.append((level, q['rssi']['median'], q['rssi']['sd'], q.get('sq_on_noise'), q.get('noise_edges_4s'),
                     q.get('rssi_carrier', {}).get('median'), q.get('sq_on_carrier'), q.get('carrier_edges_3s')))
    S.rx.squelch(A.rx_squelch)
    S.csv('noise', ['squelch', 'quiet_median', 'quiet_sd', 'sq_open_on_noise', 'noise_edges_4s', 'carrier_median', 'sq_open_on_carrier', 'carrier_edges_3s'], rows)
    lines = ['| squelch | quiet median | sd | SQ on noise | noise edges/4 s | carrier median | SQ on carrier | carrier edges/3 s |', '|---|---|---|---|---|---|---|---|']
    lines += ['| %s | %s | %s | %s | %s | %s | %s | %s |' % tuple('—' if v is None else v for v in r) for r in rows]
    if wire and S.tx:
        good = [l for l, q in res.items() if q.get('sq_on_carrier') and not q.get('sq_on_noise') and not q.get('noise_edges_4s')]
        lines += ['', 'Squelch levels that open on the carrier, stay shut on noise and do not chatter: **%s**' % (', '.join(map(str, good)) or 'none') + ' (at this distance and power).']
    S.done('noise', res, lines)


def t_scan(S):
    A, rows = S.args, []
    S.prepare_rx()
    lo, hi, step = A.freq - A.scan_span / 2, A.freq + A.scan_span / 2, A.scan_step
    passes = A.scan_passes
    if S.tx:
        S.prepare_tx(); S.tx.power('low')
    per = {}
    for p in range(passes):
        carrier = bool(S.tx) and p % 2 == 1
        if carrier:
            S.tx.tx_on(120); S.clock.sleep(0.5)
        for f, r in S.rx.scan(lo, hi, step):
            rows.append((p, carrier, round(f, 4), r))
            per.setdefault((carrier, round(f, 4)), []).append(r)
        if carrier:
            S.tx.tx_off()
    S.rx.tune(A.freq)
    S.csv('scan', ['pass', 'carrier_on', 'freq_mhz', 'rssi'], rows)
    quiet = {f: statistics.fmean(v) for (c, f), v in per.items() if not c}
    res = {'span': [lo, hi, step], 'passes': passes, 'quiet_floor': stats(list(quiet.values())),
           'quiet_profile': {('%.4f' % f): round(v, 1) for f, v in sorted(quiet.items())}}
    lines = ['%d channels, %s to %s MHz in %g kHz, %d passes%s' % (len(quiet), lo, hi, step, passes, ', carrier on %s in the odd passes' % A.freq if S.tx else ''),
             'quiet floor across the segment: median %s, sd %s, min %s, max %s' % (res['quiet_floor']['median'], res['quiet_floor']['sd'], res['quiet_floor']['min'], res['quiet_floor']['max'])]
    hot = sorted(quiet.items(), key=lambda kv: -kv[1])[:5]
    lines.append('hottest quiet channels: ' + ', '.join('%.4f=%.0f' % kv for kv in hot))
    if S.tx:
        on = {f: statistics.fmean(v) for (c, f), v in per.items() if c}
        sel = []
        for f in sorted(on):
            off = round((f - A.freq) * 1000)
            sel.append((off, round(on[f] - quiet.get(f, 0), 1)))
        res['selectivity_khz_offset_to_rise'] = sel
        lines += ['', 'carrier rise over quiet by offset (kHz): ' + ', '.join('%+d:%+.0f' % s for s in sel if abs(s[0]) <= 75)]
        leak = [s for s in sel if abs(s[0]) >= step and s[1] > 10]
        if leak:
            lines.append('adjacent channels that rise more than 10 with the carrier on: %s — at this distance the front end sees the carrier off-channel (desense or overload); the hunt page\'s scan would show the fox on several channels' % ', '.join('%+d' % s[0] for s in leak))
    S.done('scan', res, lines)


def t_sq(S):
    A, res, rows = S.args, {}, []
    S.prepare_rx()
    if not S.wire_ok():
        S.done('sq', {'skipped': 'no SQ wire (sq is off; pass --sq-wire to declare it)'}, ['skipped: no SQ wire'])
        return
    S.rx.events()
    S.clock.sleep(A.sq_idle)
    now, lvl, edges = S.rx.events()
    res['idle'] = {'seconds': A.sq_idle, 'edges': len(edges), 'level_after': lvl}
    for ms, on in edges:
        rows.append(('idle', ms, int(on), None))
    lines = ['idle %d s at squelch %d: %d spontaneous edges, level %s' % (A.sq_idle, A.rx_squelch, len(edges), lvl)]
    if S.tx:
        S.prepare_tx(); S.tx.power('low')
        # host-timed: the console round trip (tens of ms) is in these numbers; `sqtiming` is the precise version
        S.rx.events()
        offs = []
        for i in range(A.sq_cycles):
            t_on = S.host_ms(); S.tx.tx_on(4); S.clock.sleep(2.0)
            t_off = S.host_ms(); S.tx.tx_off(); S.clock.sleep(2.0)
            offs.append((t_on, t_off))
        now2, lvl2, edges = S.rx.events()
        tomap = S.tick_map(now2)
        for ms, on in edges:
            rows.append(('cycles', ms, int(on), round(tomap(ms), 1)))
        rises = [tomap(ms) for ms, on in edges if on]
        falls = [tomap(ms) for ms, on in edges if not on]
        att = [min((r - t_on for r in rises if r >= t_on - 50), default=None) for t_on, _ in offs]
        rel = [min((f - t_off for f in falls if f >= t_off - 50), default=None) for _, t_off in offs]
        res['cycles'] = {'n': A.sq_cycles, 'edges': len(edges), 'attack_host_ms': stats([a for a in att if a is not None]),
                         'release_host_ms': stats([r for r in rel if r is not None]), 'extra_edges': len(edges) - 2 * A.sq_cycles}
        lines += ['%d carrier cycles (2 s on, 2 s off): %d edges (%+d beyond one pair per cycle — chatter at the edges if positive)' % (A.sq_cycles, len(edges), res['cycles']['extra_edges']),
                  'host-timed attack %s ms, release %s ms (median; includes the console round trip of the `tx on`/`tx off` command — see sqtiming for the fox-timed numbers)' % (
                      res['cycles']['attack_host_ms'].get('median'), res['cycles']['release_host_ms'].get('median'))]
    S.csv('sq', ['phase', 'fox_ms', 'carrier', 'host_ms_est'], rows)
    S.done('sq', res, lines)


def t_sqtiming(S):
    A, rows, res = S.args, [], {}
    S.prepare_rx(); S.prepare_tx(); S.tx.power(A.tx_power)
    if not S.wire_ok():
        S.done('sqtiming', {'skipped': 'no SQ wire'}, ['skipped: no SQ wire on the RX fox']); return
    widths = [tuple(int(x) for x in w.split('/')) for w in A.pulses.split(',')]
    lines = ['TX `keytest %d on off` at power %s; RX squelch levels %s; pulse widths %s' % (A.pulse_n, A.tx_power, A.squelch, A.pulses), '',
             '| squelch | on/off ms | on periods | on median | on err | off median | off err | spread | missing | extra | max wpm |', '|---|---|---|---|---|---|---|---|---|---|---|']
    for level in A.squelch_levels:
        S.rx.squelch(level); S.clock.sleep(0.3)
        best = None
        for on, off in widths:
            S.rx.events()
            reply = S.tx.keytest(A.pulse_n, on, off)
            S.clock.sleep(0.5)
            now, lvl, edges = S.rx.events()
            ons, offs, skipped = periods(edges, on, off)
            so, sf = stats(ons), stats(offs)
            spread = (so['max'] - so['min']) if so['n'] else None
            on_err = round(so['mean'] - on, 1) if so['n'] else None
            off_err = round(sf['mean'] - off, 1) if sf['n'] else None
            missing = A.pulse_n - so['n']
            extra = max(0, len(edges) - 2 * A.pulse_n)
            min_dit = max(40, 3 * spread, abs(on_err) * 2) if so['n'] else None
            max_wpm = int(1200 / min_dit) if min_dit else None
            if so['n'] == A.pulse_n and extra == 0:
                best = (on, max_wpm)
            cell = {'on': on, 'off': off, 'reply': reply, 'edges': len(edges), 'on_periods': so, 'off_periods': sf, 'on_err': on_err, 'off_err': off_err,
                    'spread': spread, 'missing': missing, 'extra_edges': extra, 'skipped': skipped, 'max_wpm': max_wpm, 'raw_edges': edges}
            res.setdefault(str(level), {})['%d/%d' % (on, off)] = cell
            rows.append((level, on, off, so['n'], so.get('median'), on_err, sf.get('median'), off_err, spread, missing, extra, max_wpm))
            lines.append('| %d | %d/%d | %d | %s | %s | %s | %s | %s | %d | %d | %s |' % (level, on, off, so['n'], so.get('median'), on_err, sf.get('median'), off_err, spread, missing, extra, max_wpm))
        res[str(level)]['shortest_clean_pulse_ms'] = best[0] if best else None
    S.csv('sqtiming', ['squelch', 'sent_on_ms', 'sent_off_ms', 'on_periods', 'on_median', 'on_err', 'off_median', 'off_err', 'spread', 'missing', 'extra_edges', 'max_wpm'], rows)
    edge_rows = [(lvl, k, ms, int(on)) for lvl, cells in res.items() for k, c in cells.items() if isinstance(c, dict) for ms, on in c['raw_edges']]
    S.csv('sqtiming-edges', ['squelch', 'pulse', 'fox_ms', 'carrier'], edge_rows)
    lines += ['', 'on err = how much longer the squelch stayed open than the carrier was on (open delay − close delay); spread = max − min of the on periods; max wpm from a dit of max(40 ms, 3 × spread, 2 × |on err|).',
              'missing = pulses the squelch never opened for (shorter than its attack); extra = edges beyond two per pulse (chatter).']
    for lvl in A.squelch_levels:
        b = res[str(lvl)]['shortest_clean_pulse_ms']
        lines.append('- squelch %d: shortest pulse seen cleanly (every pulse, no chatter): **%s ms**' % (lvl, b if b else 'none of the widths tried'))
    S.done('sqtiming', res, lines)


def t_morse(S):
    A, rows, res = S.args, [], {}
    S.prepare_rx(); S.prepare_tx(); S.tx.power(A.tx_power)
    if not S.wire_ok():
        S.done('morse', {'skipped': 'no SQ wire'}, ['skipped: no SQ wire on the RX fox']); return
    if S.rx.build < (0, 6, 0):
        S.done('morse', {'skipped': 'RX firmware < 0.6.0'}, ['skipped: the RX fox needs firmware 0.6.0 for `decode`']); return
    text = A.morse_text.upper()
    lines = ['TX `morse %s` at power %s; RX `decode on` fresh each run' % (text, A.tx_power), '',
             '| squelch | keying | wpm | decoded | decoder wpm | char accuracy | air s |', '|---|---|---|---|---|---|---|']
    modes = A.keying.split(',')
    for level in A.squelch_levels:
        S.rx.squelch(level)
        for mode in modes:
            S.tx.keying(mode)
            for wpm in A.wpm_list:
                S.tx.wpm(wpm)
                S.rx.decode(True)
                air = len(text) * 12 / wpm + 3          # a character is ~10 dit units, a dit is 1.2/wpm s, plus key-up/down
                reply = S.tx.morse(text, timeout=air + 10)
                S.clock.sleep(3.5)                      # the burst gap, so the fox closes the burst
                now, dwpm, bursts = S.rx.decoded()
                got = ' '.join(b[1].strip() for b in bursts).strip()
                acc = round(100 * (1 - levenshtein(text, got) / max(len(text), len(got), 1)), 1)
                S.rx.decode(False)
                res.setdefault(str(level), {}).setdefault(mode, {})[str(wpm)] = {'sent': text, 'got': got, 'bursts': bursts, 'decoder_wpm': dwpm, 'accuracy_pct': acc, 'reply': reply}
                rows.append((level, mode, wpm, text, got, dwpm, acc, reply))
                lines.append('| %d | %s | %d | `%s` | %s | **%s%%** | %s |' % (level, mode, wpm, got or '—', dwpm, acc, reply.replace('sent ', '')))
                S.say('  morse sq%d %s %d wpm → %s%% (%s)' % (level, mode, wpm, acc, got))
    S.tx.keying('tone')
    S.csv('morse', ['squelch', 'keying', 'wpm', 'sent', 'decoded', 'decoder_wpm', 'accuracy_pct', 'reply'], rows)
    lines += ['', 'Accuracy is 1 − edit distance / length. Where it drops is the usable speed for carrier-keyed Morse at that squelch level; compare with the max wpm sqtiming predicts.']
    S.done('morse', res, lines)


def t_beacon(S):
    A, rows, res = S.args, [], {}
    S.prepare_rx(); S.prepare_tx(); S.tx.power(A.tx_power)
    wire = S.wire_ok()
    S.tx.con.cmd('wpm 12'); S.tx.con.cmd('foxmsg FOX'); S.tx.con.cmd('foxdelay %d' % A.beacon_delay)
    mode = A.keying.split(',')[0]
    S.tx.keying(mode)
    decode = wire and S.rx.build >= (0, 6, 0) and mode != 'tone'
    if wire:
        S.rx.events()
    if decode:
        S.rx.decode(True)
    S.tx.con.cmd('fox start')
    t_start = S.host_ms()
    # one cycle ≈ air time of "<call> FOX" at 12 wpm (about 10 s with the lead-in) + delay
    cycle_s = A.beacon_delay + 12
    vals_rows = []
    capture_rssi(S, cycle_s * A.beacon_cycles, 'beacon', vals_rows)
    S.tx.con.cmd('fox stop'); S.tx.keying('tone')
    edges, tomap = [], None
    if wire:
        now, lvl, edges = S.rx.events(); tomap = S.tick_map(now)
    bursts = []
    if decode:
        _, dwpm, bursts = S.rx.decoded(); S.rx.decode(False)
    r = [v[3] for v in vals_rows]
    # split readings into "carrier" and "quiet" by the SQ edges when we have them, else by a threshold between the two modes
    if edges:
        spans, cur = [], None
        for ms, on in edges:
            if on and cur is None: cur = ms
            elif not on and cur is not None: spans.append([cur, ms]); cur = None
        # carrier-keyed Morse shows every element as a span: elements less than 2 s apart are one burst
        on_spans = []
        for a, b in spans:
            if on_spans and a - on_spans[-1][1] < 2000: on_spans[-1][1] = b
            else: on_spans.append([a, b])
        res['elements_seen'] = len(spans)
        def in_burst(host_ms):
            return any(tomap(a) - 150 <= host_ms <= tomap(b) + 150 for a, b in on_spans)
        hot = [v[3] for v in vals_rows if in_burst(v[1])]
        cold = [v[3] for v in vals_rows if not in_burst(v[1])]
        starts = [a for a, _ in on_spans]
        period = stats([y - x for x, y in zip(starts, starts[1:])])
        res['from_edges'] = {'bursts_seen': len(on_spans), 'burst_len_ms': stats([b - a for a, b in on_spans]), 'period_ms': period, 'edges': len(edges)}
    else:
        thr = (max(r) + min(r)) / 2 if r else 0
        hot = [v for v in r if v >= thr]; cold = [v for v in r if v < thr]
    res.update({'cycles_requested': A.beacon_cycles, 'readings': len(r), 'rssi_in_burst': stats(hot), 'rssi_between': stats(cold), 'decoded': bursts})
    S.csv('beacon', ['condition', 'host_ms', 'fox_ms', 'rssi'], vals_rows)
    if edges:
        S.csv('beacon-edges', ['fox_ms', 'carrier'], [(ms, int(on)) for ms, on in edges])
    lines = ['%d cycles of the demo beacon (12 wpm, "<call> FOX", delay %d s), %d RSSI readings' % (A.beacon_cycles, A.beacon_delay, len(r)),
             'RSSI in bursts: median %s (n=%s); between: median %s (n=%s)' % (res['rssi_in_burst'].get('median'), res['rssi_in_burst'].get('n'), res['rssi_between'].get('median'), res['rssi_between'].get('n'))]
    if 'from_edges' in res:
        fe = res['from_edges']
        exp = (fe['burst_len_ms'].get('median') or 0) + A.beacon_delay * 1000
        lines.append('SQ wire: %d bursts (%d keyed elements), burst length median %s ms, period median %s ms (burst + foxdelay = %d ms)' % (fe['bursts_seen'], res['elements_seen'], fe['burst_len_ms'].get('median'), fe['period_ms'].get('median'), exp))
    if bursts:
        lines.append('decoded on the fox: ' + ' · '.join('`%s`' % b[1].strip() for b in bursts))
    S.done('beacon', res, lines)


def t_drift(S):
    A, rows = S.args, []
    S.prepare_rx()
    end = S.clock.now() + A.drift_seconds
    every = A.drift_every
    means = []
    while S.clock.now() < end:
        h0 = S.host_ms()
        b = S.rx.rssi_burst(10)
        vals = [r for _, r in b]
        m = statistics.fmean(vals)
        means.append((round(h0 / 1000, 1), round(m, 2), round(statistics.pstdev(vals), 2), min(vals), max(vals)))
        for fox_ms, r in b:
            rows.append((round(h0 + fox_ms, 1), fox_ms, r))
        S.clock.sleep(every)
    S.csv('drift', ['host_ms', 'fox_ms', 'rssi'], rows)
    S.csv('drift-minute', ['host_s', 'mean', 'sd', 'min', 'max'], means)
    ms = [m[1] for m in means]
    n = len(ms)
    res = {'seconds': A.drift_seconds, 'samples': n, 'mean_of_means': stats(ms), 'first_minute': round(statistics.fmean(ms[:max(1, n // 10)]), 2) if n else None,
           'last_minute': round(statistics.fmean(ms[-max(1, n // 10):]), 2) if n else None}
    res['drift'] = round(res['last_minute'] - res['first_minute'], 2) if n else None
    S.done('drift', res, ['%d s, a 10-reading burst every %g s: mean %s → %s (drift %s), sd of the burst means %s' % (
        A.drift_seconds, every, res['first_minute'], res['last_minute'], res['drift'], res['mean_of_means'].get('sd'))])


RUN = {'probe': t_probe, 'latency': t_latency, 'rssi': t_rssi, 'noise': t_noise, 'scan': t_scan, 'sq': t_sq,
       'sqtiming': t_sqtiming, 'morse': t_morse, 'beacon': t_beacon, 'drift': t_drift}


# ---------------------------------------------------------------------------- main
def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('tests', nargs='*', default=['probe'], help='measurements to run, in order; `all` for every one the foxes allow')
    p.add_argument('--list', action='store_true', help='list the serial ports, marking the ones that look like a fox, and exit')
    p.add_argument('--rx', help='serial port of the receiving fox (COM5, /dev/ttyACM0)')
    p.add_argument('--tx', help='serial port of the transmitting fox (TX build, callsign set)')
    p.add_argument('--sim', action='store_true', help='run against the firmware simulator (tests/firmware/sim.py) instead of ports')
    p.add_argument('--sim-latency', type=int, default=35, help='simulated squelch open/close delay, ms (default 35)')
    p.add_argument('--out', help='session folder (default foxdiag-<timestamp>)')
    p.add_argument('--note', help='free text saved with the session: distance, antennas, dummy loads, which fox is which')
    p.add_argument('--freq', type=float, default=146.565, help='test frequency, MHz (default 146.565)')
    p.add_argument('--rx-squelch', type=int, default=3, help='RX squelch for the tests that do not sweep it (default 3)')
    p.add_argument('--sq-wire', action='store_true', help='declare the SQ wire on the RX fox (`sq on`) if it is not already')
    p.add_argument('--tx-power', default='low', choices=['low', 'high'], help='TX power for sqtiming/morse/beacon (default low)')
    p.add_argument('--seconds', type=int, default=60, help='rssi capture length, s (default 60)')
    p.add_argument('--latency-n', type=int, default=30, help='round trips per command in latency (default 30)')
    p.add_argument('--scan-span', type=float, default=0.4, help='scan width around --freq, MHz (default 0.4)')
    p.add_argument('--scan-step', type=float, default=12.5, help='scan step, kHz (default 12.5)')
    p.add_argument('--scan-passes', type=int, default=4, help='scan passes; odd ones have the carrier on (default 4)')
    p.add_argument('--sq-idle', type=int, default=60, help='sq: idle seconds to count chatter (default 60)')
    p.add_argument('--sq-cycles', type=int, default=5, help='sq: host-timed carrier cycles (default 5)')
    p.add_argument('--squelch', default='1,3,5', help='sqtiming/morse: squelch levels to sweep (default 1,3,5)')
    p.add_argument('--pulses', default='400/400,200/200,100/100,60/60,40/40', help='sqtiming: on/off ms pulse widths (default 400/400,…,40/40)')
    p.add_argument('--pulse-n', type=int, default=10, help='sqtiming: pulses per train (default 10)')
    p.add_argument('--wpm', default='8,10,12,15,18,20,25', help='morse: speeds to try (default 8,10,12,15,18,20,25)')
    p.add_argument('--keying', default='carrier', help='morse/beacon: keying modes, comma-separated (carrier, both)')
    p.add_argument('--morse-text', default='PARIS PARIS W1AW FOX', help='morse: text sent (default "PARIS PARIS W1AW FOX")')
    p.add_argument('--beacon-cycles', type=int, default=3)
    p.add_argument('--beacon-delay', type=int, default=20, help='beacon: foxdelay seconds (default 20)')
    p.add_argument('--drift-seconds', type=int, default=600)
    p.add_argument('--drift-every', type=float, default=5.0)
    a = p.parse_args(argv)
    if a.list:
        return list_ports()
    a.squelch_levels = [int(x) for x in a.squelch.split(',')]
    a.wpm_list = [int(x) for x in a.wpm.split(',')]
    tests = TESTS[:] if 'all' in a.tests else a.tests
    bad = [t for t in tests if t not in RUN]
    if bad:
        sys.exit('unknown test(s): %s — choose from %s' % (', '.join(bad), ', '.join(TESTS)))

    S = Session(a)
    S.say('foxdiag %s → %s' % (VERSION, S.dir))
    stopped, failed = False, []
    try:
        S.connect()
        if not a.sim:
            S.say('about %.0f min with the default options; Ctrl-C stops early and keeps what is finished' % max(1, sum(TYPICAL_S[t] for t in tests) / 60))
        for i, t in enumerate(tests, 1):
            if t in NEEDS_TX and not S.tx:
                S.say('%s: skipped (needs a TX fox on --tx)' % t); S.done(t, {'skipped': 'no TX fox'}, ['skipped: no TX fox']); continue
            S.say('== %s (%d of %d)' % (t, i, len(tests)))
            t0 = S.clock.now()
            try:
                RUN[t](S)
            except ConsoleError as e:
                failed.append(t)
                S.say('%s: FAILED — %s' % (t, e)); S.done(t, {'error': str(e)}, ['**failed**: %s' % e])
                for f in (S.rx, S.tx):
                    if f:
                        try: f.con.open(timeout=5)
                        except ConsoleError: pass
            S.summary.setdefault('elapsed_s', {})[t] = round(S.clock.now() - t0, 1)
    except KeyboardInterrupt:
        stopped = True
        S.summary['stopped_early'] = True
        S.report += ['**stopped early** with Ctrl-C: the measurements above are complete, the rest were not taken', '']
        S.say('\nstopping: unkeying the transmitter and closing the ports')
    finally:
        S.close()
    S.say(('stopped early: ' if stopped else 'done: ') + ' %s/REPORT.md' % S.dir)
    if failed:
        S.say('failed: ' + ', '.join(failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
