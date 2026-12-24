"""tools/foxdiag.py against the simulator: the whole run, every file it promises, and numbers that make sense."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, '..', '..', 'tools', 'foxdiag.py')


class FoxdiagSim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(prefix='foxdiag-')
        cls.proc = subprocess.run([sys.executable, TOOL, '--sim', 'all', '--out', cls.out, '--seconds', '10', '--sq-idle', '4',
                                   '--sq-cycles', '2', '--drift-seconds', '20', '--drift-every', '2', '--scan-passes', '2',
                                   '--beacon-cycles', '1', '--beacon-delay', '6', '--squelch', '3', '--pulses', '200/200,60/60',
                                   '--wpm', '12,20', '--latency-n', '5', '--sim-latency', '30', '--note', 'unit test'],
                                  capture_output=True, text=True, timeout=600)
        with open(os.path.join(cls.out, 'summary.json'), encoding='utf-8') as fh:
            cls.summary = json.load(fh)

    def test_runs_clean(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)
        self.assertNotIn('FAILED', self.proc.stdout)
        for name in ('REPORT.md', 'summary.json', 'console-rx.log', 'console-tx.log', 'latency.csv', 'rssi.csv', 'noise.csv',
                     'scan.csv', 'sq.csv', 'sqtiming.csv', 'sqtiming-edges.csv', 'morse.csv', 'beacon.csv', 'beacon-edges.csv', 'drift.csv'):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)
        self.assertEqual(set(self.summary['tests']), {'probe', 'latency', 'rssi', 'noise', 'scan', 'sq', 'sqtiming', 'morse', 'beacon', 'drift'})
        self.assertEqual(self.summary['notes'], 'unit test')

    def test_transcript_is_raw(self):
        with open(os.path.join(self.out, 'console-rx.log'), encoding='utf-8') as fh:
            log = fh.read()
        self.assertIn("> 'rssi 100'", log)
        self.assertIn("ch> ", log)

    def test_rssi_margin(self):
        r = self.summary['tests']['rssi']
        self.assertGreater(r['margin']['low_minus_quiet_median'], 100)
        self.assertGreater(r['quiet']['n'], 50)
        with open(os.path.join(self.out, 'rssi.csv'), encoding='utf-8') as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual({r['condition'] for r in rows}, {'quiet', 'carrier_low', 'carrier_high'})

    def test_sqtiming_sees_the_simulated_latency(self):
        cells = self.summary['tests']['sqtiming']['3']
        for k in ('200/200', '60/60'):
            c = cells[k]
            self.assertEqual(c['missing'], 0, c)
            self.assertEqual(c['extra_edges'], 0, c)
            self.assertLess(abs(c['on_err']), 15, c)      # a symmetric 30 ms delay stretches nothing
            self.assertGreaterEqual(c['max_wpm'], 12, c)
        self.assertEqual(cells['shortest_clean_pulse_ms'], 60)

    def test_morse_decodes(self):
        m = self.summary['tests']['morse']['3']['carrier']
        for wpm in ('12', '20'):
            self.assertEqual(m[wpm]['got'], 'PARIS PARIS W1AW FOX', m[wpm])
            self.assertGreaterEqual(m[wpm]['accuracy_pct'], 100)

    def test_beacon_split_by_edges(self):
        b = self.summary['tests']['beacon']
        self.assertGreaterEqual(b['from_edges']['bursts_seen'], 1)
        self.assertGreater(b['rssi_in_burst']['median'], b['rssi_between']['median'] + 100)
        self.assertEqual([t.strip() for _, t in b['decoded']][:1], ['W1AW FOX'])

    def test_noise_table(self):
        n = self.summary['tests']['noise']
        self.assertEqual(sorted(int(k) for k in n), list(range(9)))
        self.assertTrue(all(n[str(k)]['sq_on_carrier'] for k in range(9)))

    def test_latency_words(self):
        l = self.summary['tests']['latency']['round_trip_ms']
        self.assertIn('version', l); self.assertIn('rssi N', l)
        self.assertLess(l['version']['median'], l['rssi']['median'])
        self.assertGreater(self.summary['tests']['latency']['rssi_burst_50']['readings_per_s'], 8)


class FoxdiagStops(unittest.TestCase):
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('foxdiag', TOOL)
        self.fd = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.fd)
        self.out = tempfile.mkdtemp(prefix='foxdiag-')

    def summary(self):
        with open(os.path.join(self.out, 'summary.json'), encoding='utf-8') as fh:
            return json.load(fh)

    def test_ctrl_c_keeps_what_is_finished_and_unkeys(self):
        seen = {}

        def interrupted(S):
            S.prepare_tx(); S.tx.tx_on(30); seen['sim'] = S.sims['tx']
            raise KeyboardInterrupt
        self.fd.RUN['rssi'] = interrupted
        self.assertEqual(self.fd.main(['--sim', 'probe', 'rssi', 'drift', '--out', self.out]), 0)
        s = self.summary()
        self.assertTrue(s['stopped_early'])
        self.assertIn('probe', s['tests']); self.assertNotIn('drift', s['tests'])
        self.assertTrue(seen['sim'].pin('D3').value, 'PTT released')

    def test_a_lost_port_fails_the_test_not_the_run(self):
        def lost(S):
            def gone():
                raise OSError('device disconnected')
            read = S.rx.con.link.read
            S.rx.con.link.read = gone
            try:
                S.rx.rssi()
            finally:
                S.rx.con.link.read = read
        self.fd.RUN['rssi'] = lost
        self.assertEqual(self.fd.main(['--sim', 'rssi', 'probe', '--out', self.out]), 1, 'a script around it can tell')
        s = self.summary()
        self.assertIn('port lost', s['tests']['rssi']['error']); self.assertIn('version', s['tests']['probe']['rx'])

    def test_the_foxes_are_left_as_they_were_found(self):
        state = {}
        close = self.fd.Session.close
        def spy(S):
            foxes = [f for f in (S.tx, S.rx) if f]; closers = [f.con.close for f in foxes]
            for f, c in zip(foxes, closers):
                f.con.close = lambda f=f, c=c: (state.__setitem__(f.name, dict(f.refresh())), c())
            state['found'] = {k: dict(v) for k, v in S.found.items()}
            close(S)
        self.fd.Session.close = spy
        try:
            self.assertEqual(self.fd.main(['--sim', 'rssi', 'noise', 'morse', '--seconds', '12', '--wpm', '20', '--squelch', '5', '--freq', '146.6', '--out', self.out]), 0)
        finally:
            self.fd.Session.close = close
        for name in ('rx', 'tx'):
            for k in ('freq', 'squelch', 'wpm', 'keying', 'foxmsg', 'power', 'decode'):
                self.assertEqual(state[name].get(k), state['found'][name].get(k), '%s %s' % (name, k))
        self.assertEqual(state['tx']['armed'], 'no')
        r = self.summary()['tests']['rssi']['carrier_low']
        self.assertGreater(r['min'], 100, 'no reading labelled carrier was taken without one')


if __name__ == '__main__':
    unittest.main()
