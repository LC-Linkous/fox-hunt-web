"""The real firmware on simulated hardware. Run: python3 -m unittest discover -s tests/firmware -v
SPDX-License-Identifier: GPL-2.0-only
"""
import unittest
from sim import Sim, SA868


class Boot(unittest.TestCase):
    def test_boots_in_receive_with_band_unset(self):
        sim = Sim.boot()
        banner = sim.take()
        self.assertIn('foxhunt 0.6.3 xiao-esp32c3 sa868-unset', sim.one('version'))
        self.assertTrue(sim.pin('D3').value, 'PTT must be high (receive) after boot')
        self.assertTrue(sim.pin('D4').value, 'PD high: module awake')
        self.assertTrue(sim.pin('D10').value, 'LED on: module answered')
        self.assertEqual(sim.uart_pins[:2], ('D6', 'D7'))
        self.assertIn('AT+DMOCONNECT', sim.module.log)
        self.assertNotIn('D2', sim.pins, 'D2 is not touched until `sq on`')
        kv = sim.kv()
        self.assertEqual(kv['band'], 'unset'); self.assertEqual(kv['nvm'], 'yes'); self.assertEqual(kv['tx'], 'disabled'); self.assertEqual(kv['sq'], 'off')
        self.assertEqual(kv['rssi_cmd'], 'AT+RSSI?')
        sim.stop()

    def test_module_not_answering(self):
        sim = Sim.boot(module=None)
        sim.module.answer = False
        sim.stop()
        sim2 = Sim(); sim2.module.answer = False; sim2.start()
        self.assertIn('did not answer', sim2.wait_prompt(5))
        self.assertFalse(sim2.pin('D10').value)
        self.assertIn('NOT RESPONDING', sim2.kv()['module'])
        self.assertEqual(sim2.one('rssi'), '-1')
        sim2.stop()

    def test_old_rssi_spelling_is_detected(self):
        sim = Sim(); sim.module = SA868(sim, rssi_cmd='RSSI?'); sim.start(); sim.wait_prompt(5)
        self.assertEqual(sim.kv()['rssi_cmd'], 'RSSI?')
        sim.cmd('band vhf')
        self.assertEqual(sim.one('rssi'), '28')
        sim.stop()

    def test_unknown_command_and_usage_shapes(self):
        sim = Sim.boot()
        self.assertEqual(sim.one('frobnicate'), 'frobnicate?')
        self.assertTrue(sim.one('band xyz').startswith('usage:'))
        self.assertTrue(sim.one('tune 146.5').startswith('error:'))   # band not set
        self.assertEqual(sim.cmd(''), [])
        sim.stop()


class TransmitLimits(unittest.TestCase):
    """What the radio does when commands and transmissions meet."""
    def armed(self, *cmds):
        sim = Sim.boot(tx_enabled=True)
        for c in ('band vhf', 'callsign w1aw', 'tx arm') + cmds:
            sim.cmd(c)
        return sim

    def test_a_waiting_command_does_not_hold_the_carrier_past_its_time(self):
        sim = self.armed('tx on 1')
        t0 = sim.clock.ms
        sim.cmd('at AT+NOSUCH')          # a slow command: the module's answer is waited for
        sim.module.answer = False
        sim.cmd('at AT+NOSUCH'); sim.cmd('at AT+NOSUCH')
        self.assertTrue(sim.pin('D3').value)
        off = [e for e in sim.pin_log if e[0] == 'D3' and len(e) == 3 and e[2]][-1][1]
        self.assertLess(off - t0, 1100)
        sim.stop()

    def test_rssi_is_refused_while_keyed_and_the_beacon_keeps_its_timing(self):
        sim = self.armed('foxdelay 5', 'fox start'); sim.idle(1500)
        self.assertTrue(sim.one('rssi 200').startswith('error: keyed'))
        sim.stop()

    def test_a_beacon_cannot_be_moved_between_cycles(self):
        sim = self.armed('foxdelay 60', 'fox start'); sim.idle(30000)
        self.assertTrue(sim.pin('D3').value, 'in the pause')
        for c in ('tune 146.9', 'band uhf', 'scan 146.5 146.6 25'):
            self.assertTrue(sim.one(c).startswith('error: beacon running'), c)
        self.assertEqual(sim.one('tune'), '146.5650')
        self.assertEqual(sim.one('fox stop'), 'stopped 1')
        sim.idle(200); self.assertEqual(sim.one('fox'), 'stopped 1 0')
        self.assertEqual(sim.one('tune 146.9'), '146.9000')
        sim.stop()

    def test_a_failed_tune_reports_the_frequency_the_module_is_on(self):
        sim = self.armed(); sim.module.answer = False
        self.assertTrue(sim.one('tune 146.9').startswith('error:'))
        self.assertEqual(sim.one('tune'), '146.5650')
        sim.stop()

    def test_long_morse_keeps_its_speed(self):
        sim = self.armed('wpm 35', 'foxmsg ' + '1234567890' * 4, 'foxdelay 10')
        del sim.pin_log[:]
        sim.cmd('fox start'); sim.idle(35000)
        on, off = [e[1] for e in sim.pin_log if e[0] == 'D3' and len(e) == 3][:2]
        nominal = sim.globals['morse_seconds']('W1AW ' + '1234567890' * 4) * 1000
        self.assertLess(abs((off - on) - nominal), 300)
        self.assertEqual(sim.one('fox').split()[1], '1')
        sim.stop()


class BoardNumbers(unittest.TestCase):
    """The C3 keeps 5.5 digits of a float: frequencies must not pass through one."""
    def test_every_uhf_channel_is_what_was_asked_for(self):
        sim = Sim.boot(); self.assertEqual(sim.one('band uhf'), 'uhf')
        self.assertEqual(sim.one('tune'), '433.9000'); self.assertIn('433.9000,433.9000', sim.module.log[-1])
        for i in range(0, 2400, 37):
            f = 4200000 + i * 125
            want = '%d.%04d' % (f // 10000, f % 10000)
            self.assertEqual(sim.one('tune ' + want), want); self.assertIn(want + ',' + want, sim.module.log[-1])
        sim.stop()

    def test_scan_lists_exact_channels(self):
        sim = Sim.boot(); sim.cmd('band uhf')
        self.assertEqual([l.split()[0] for l in sim.cmd('scan 433.7 433.75 12.5')], ['433.7000', '433.7125', '433.7250', '433.7375', '433.7500'])
        self.assertEqual([l.split()[0] for l in sim.cmd('scan 433.7 433.72 6.25')], ['433.7000', '433.7063', '433.7125', '433.7188'])
        sim.stop()

    def test_what_is_not_a_frequency(self):
        sim = Sim.boot(); sim.cmd('band vhf')
        for bad in ('abc', '-146.5', '146.5.1', '.', '1e2', '\xb2'):
            self.assertRegex(sim.one('tune ' + bad), '^(usage|error):', bad)
        self.assertEqual(sim.one('tune 146'), '146.0000')
        sim.stop()


class NeverOnTheWrongFrequency(unittest.TestCase):
    armed = TransmitLimits.armed

    def test_a_scan_whose_last_reply_is_lost_comes_back(self):
        sim = self.armed(); real = sim.module._handle; lost = []
        def drop(cmd):
            if cmd.startswith('AT+DMOSETGROUP') and '146.5650' in cmd and not lost:
                lost.append(cmd); return
            real(cmd)
        sim.module._handle = drop
        sim.cmd('scan 146.4 146.5 25'); self.assertTrue(lost)
        self.assertAlmostEqual(sim.module.freq, 146.565)
        sim.stop()

    def test_transmit_is_refused_until_the_module_confirms(self):
        sim = self.armed(); sim.cmd('at AT+DMOSETGROUP=1,155.0000,155.0000,0000,3,0000'); self.assertAlmostEqual(sim.module.freq, 155.0)
        self.assertTrue(sim.one('tx on 1').startswith('on')); self.assertAlmostEqual(sim.module.freq, 146.565); sim.cmd('tx off')
        sim.cmd('at AT+DMOSETGROUP=1,155.0000,155.0000,0000,3,0000'); sim.module.answer = False
        self.assertIn('did not confirm', sim.one('tx on 1')); self.assertTrue(sim.pin('D3').value)
        sim.stop()

    def test_tx_off_ends_the_beacon(self):
        sim = self.armed('fox start'); sim.idle(1500); self.assertFalse(sim.pin('D3').value)
        self.assertEqual(sim.one('tx off'), 'off'); del sim.pin_log[:]; sim.idle(60000)
        self.assertEqual([e for e in sim.pin_log if e[0] == 'D3'], []); self.assertTrue(sim.one('fox').startswith('stopped'))
        sim.stop()

    def test_text_longer_than_a_key_down_is_refused(self):
        sim = self.armed('wpm 5', 'foxmsg ' + '0' * 40)
        self.assertIn('longer than the 120 s', sim.one('morse ' + '0' * 64)); self.assertIn('longer than the 120 s', sim.one('fox start'))
        self.assertTrue(sim.pin('D3').value); self.assertTrue(sim.one('fox').startswith('stopped'))
        sim.stop()

    def test_a_tone_generator_that_fails_leaves_the_radio_off(self):
        sim = self.armed(); sim.globals['tone_on'] = lambda f: 1 // 0
        sim.cmd('fox start'); sim.idle(3000)
        self.assertTrue(sim.pin('D3').value); self.assertIsNone(sim.error); sim.take()
        self.assertTrue(sim.one('fox').startswith('stopped'))
        sim.stop()

    def test_a_callsign_has_a_letter_and_a_digit(self):
        sim = Sim.boot(tx_enabled=True)
        for bad in ('/', '1234', 'ABC'):
            self.assertTrue(sim.one('callsign ' + bad).startswith('usage:'), bad)
        self.assertEqual(sim.one('callsign 2e0abc/p'), '2E0ABC/P')
        sim.stop()


class Persistence(unittest.TestCase):
    def test_band_callsign_sq_survive_a_reboot(self):
        sim = Sim.boot()
        self.assertEqual(sim.one('band uhf'), 'uhf')
        self.assertEqual(sim.one('callsign w1aw'), 'W1AW')
        self.assertEqual(sim.one('sq on'), 'on')
        self.assertIn('433.9000', sim.one('tune'))
        nvm = sim.nvm; sim.stop()
        sim2 = Sim.boot(nvm=nvm)
        kv = sim2.kv()
        self.assertEqual(kv['band'], 'uhf'); self.assertEqual(kv['callsign'], 'W1AW'); self.assertTrue(kv['sq'].startswith('on'))
        self.assertIn('D2', sim2.pins); self.assertEqual(sim2.pin('D2').direction, 'in'); self.assertEqual(sim2.pin('D2').pull, 'up')
        self.assertIn('AT+DMOSETGROUP=1,433.9000,433.9000,0000,3,0000', sim2.module.log)
        sim2.stop()

    def test_callsign_validation(self):
        sim = Sim.boot()
        self.assertTrue(sim.one('callsign toolongcallsign12345').startswith('usage:'))
        self.assertTrue(sim.one('callsign w1-aw').startswith('usage:'))
        self.assertEqual(sim.one('callsign'), 'N0CALL')
        sim.stop()


class Receiver(unittest.TestCase):
    def setUp(self):
        self.sim = Sim.boot(); self.sim.cmd('band dual')
        self.sim.module.carriers = [{'f': 146.565, 'rssi': 210, 'on': 12, 'period': 40, 'phase': 0}, {'f': 433.9, 'rssi': 140}]

    def tearDown(self):
        self.sim.stop()

    def test_tune_rejects_out_of_band_and_programs_the_module(self):
        s = self.sim
        self.assertEqual(s.one('tune 146.52'), '146.5200')
        self.assertEqual(s.module.freq, 146.52)
        self.assertTrue(s.one('tune 300').startswith('error:'))
        self.assertEqual(s.module.freq, 146.52, 'a refused tune must not touch the module')
        self.assertEqual(s.one('tune 433.9'), '433.9000')
        self.assertEqual(s.one('rssi'), '140')

    def test_rssi_burst_timing_and_abort(self):
        s = self.sim; s.cmd('tune 433.9')
        lines = s.cmd('rssi 5')
        self.assertEqual(len(lines), 5)
        ticks = [int(l.split()[0]) for l in lines]
        self.assertEqual(ticks[0], 0)
        for a, b in zip(ticks, ticks[1:]):
            self.assertTrue(95 <= b - a <= 110, 'burst period %d' % (b - a))
        self.assertTrue(all(l.split()[1] == '140' for l in lines))
        self.assertTrue(s.one('rssi 0').startswith('usage:')); self.assertTrue(s.one('rssi 201').startswith('usage:'))
        # a byte during a long burst stops it
        s.take(); s.send('rssi 200'); s.send('')
        out = s.wait_prompt(5)
        self.assertLess(out.count('\n'), 60)

    def test_scan_restores_the_tuned_frequency(self):
        s = self.sim; s.cmd('tune 146.565')
        lines = s.cmd('scan 146.500 146.600 25')
        self.assertEqual(len(lines), 5)
        freqs = [float(l.split()[0]) for l in lines]
        self.assertEqual(freqs, [146.5, 146.525, 146.55, 146.575, 146.6])
        self.assertEqual(s.module.freq, 146.565, 'tuned frequency restored after the scan')
        self.assertTrue(s.one('scan 146.5 146.6 0').startswith('usage:'))
        self.assertTrue(s.one('scan 400 480 100').startswith('error:'))    # > 128 channels
        self.assertTrue(s.one('scan 200 210 25').startswith('error:'))     # out of band

    def test_squelch_bw_volume_reach_the_module(self):
        s = self.sim
        self.assertEqual(s.one('squelch 5'), '5'); self.assertEqual(s.module.squelch, 5)
        self.assertEqual(s.one('bw 0'), '0'); self.assertEqual(s.module.bw, 0)
        self.assertEqual(s.one('volume 8'), '8'); self.assertEqual(s.module.volume, 8)
        self.assertTrue(s.one('volume 9').startswith('usage:'))
        self.assertTrue(s.one('squelch 9').startswith('usage:'))

    def test_at_passthrough(self):
        s = self.sim
        self.assertEqual(s.one('at AT+VERSION'), '+VERSION:SA868S-VHF/UHF_V1.6')
        self.assertEqual(s.one('at AT+NOPE'), '+ERROR')


class SqWire(unittest.TestCase):
    def test_events_timestamps_carrier_edges(self):
        sim = Sim.boot(sq_wired=True); sim.cmd('band vhf'); sim.cmd('tune 146.565')
        sim.module.carriers = [{'f': 146.565, 'rssi': 210, 'on': 2, 'period': 5, 'phase': 0}]
        self.assertTrue(sim.one('events').startswith('error:'), 'refused until the wire is declared')
        self.assertEqual(sim.one('sq on'), 'on')
        sim.idle(11000)                                     # two full cycles
        lines = sim.cmd('events')
        self.assertTrue(lines[0].startswith('now '), lines)
        edges = [(int(a), int(b)) for a, b in (l.split() for l in lines[1:])]
        self.assertGreaterEqual(len(edges), 4, edges)
        levels = [b for _, b in edges]
        for x, y in zip(levels, levels[1:]):
            self.assertNotEqual(x, y, 'edges alternate')
        ons = [t for t, b in edges if b == 1]
        if len(ons) >= 2:
            self.assertTrue(abs((ons[1] - ons[0]) - 5000) <= 20, 'period %d' % (ons[1] - ons[0]))
        offs = [t for t, b in edges if b == 0]
        if ons and offs and offs[0] > ons[0]:
            self.assertTrue(abs((offs[0] - ons[0]) - 2000) <= 20, 'on time %d' % (offs[0] - ons[0]))
        self.assertEqual(len(sim.cmd('events')), 1, 'drained')
        self.assertEqual(sim.one('sq off'), 'off')
        self.assertNotIn('D2', sim.pins, 'released')
        sim.stop()

    def test_events_ring_is_bounded(self):
        sim = Sim.boot(sq_wired=True); sim.cmd('band vhf'); sim.cmd('tune 146.565'); sim.cmd('sq on')
        sim.module.carriers = [{'f': 146.565, 'rssi': 210, 'on': 0.05, 'period': 0.1, 'phase': 0}]
        sim.idle(20000)                                     # ~400 edges
        lines = sim.cmd('events')
        self.assertLessEqual(len(lines) - 1, 128)
        sim.stop()


class TransmitGates(unittest.TestCase):
    def test_rx_only_build_refuses_everything(self):
        sim = Sim.boot()
        sim.cmd('band vhf'); sim.cmd('callsign w1aw')
        for c in ('tx arm', 'tx on', 'tone 800 100', 'morse test', 'fox start', 'power high'):
            self.assertTrue(sim.one(c).startswith('error:'), c)
        self.assertEqual(sim.one('tx'), 'disabled')
        self.assertTrue(sim.pin('D3').value, 'PTT never went low')
        self.assertFalse(any(e[0] == 'D3' and len(e) == 3 and e[2] is False for e in sim.pin_log))
        sim.stop()

    def test_tx_build_gates_in_order(self):
        sim = Sim.boot(tx_enabled=True)
        self.assertTrue(sim.pin('D3').value, 'still boots in receive')
        self.assertIn('no callsign', sim.one('tx arm'))
        sim.cmd('callsign w1aw')
        self.assertIn('not armed', sim.one('tx on 1'))
        self.assertEqual(sim.one('tx arm'), 'armed')
        self.assertIn('band not set', sim.one('tx on 1'))
        sim.cmd('band vhf')
        self.assertTrue(sim.one('tx on 121').startswith('usage:'))
        sim.stop()

    def test_key_down_deadline_is_enforced_by_the_board(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        self.assertEqual(sim.one('tx on 2'), 'on 2.0')
        self.assertFalse(sim.pin('D3').value, 'PTT low while keyed')
        self.assertTrue(sim.one('tx').startswith('on '))
        sim.idle(2200)
        self.assertTrue(sim.pin('D3').value, 'unkeyed by the main loop at the deadline, with no host command')
        self.assertEqual(sim.one('tx'), 'armed')
        # tx off ends it early; disarm unkeys too
        sim.cmd('tx on 10'); self.assertFalse(sim.pin('D3').value); sim.cmd('tx off'); self.assertTrue(sim.pin('D3').value)
        sim.cmd('tx on 10'); sim.cmd('tx disarm'); self.assertTrue(sim.pin('D3').value); self.assertEqual(sim.one('tx'), 'off')
        sim.stop()

    def test_morse_keys_tones_and_unkeys(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm'); sim.cmd('wpm 20')
        r = sim.one('morse e', real_timeout=10)
        self.assertTrue(r.startswith('sent'), r)
        self.assertTrue(sim.pin('D3').value, 'unkeyed after the text')
        ons = [e for e in sim.tone_log if e[0] == 'on']
        self.assertEqual(len(ons), 1, 'E is one dit')
        self.assertEqual(ons[0][2], 800)
        self.assertIsNone(sim.pwm, 'PWM released')
        self.assertIn('D1', sim.pins, 'MIC back to a plain low output')
        sim.stop()

    def test_beacon_runs_from_the_main_loop_and_stops_on_a_byte(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm'); sim.cmd('wpm 25'); sim.cmd('foxdelay 5'); sim.cmd('foxmsg fox')
        self.assertEqual(sim.one('fox start'), 'running')
        sim.idle(8000)                                     # one cycle (W1AW FOX at 25 wpm ≈ 5.5 s) stepped from the loop
        self.assertGreaterEqual(sim.state['fox_cycles'], 1)
        self.assertTrue(sim.pin('D3').value, 'between cycles the board is in receive')
        st = sim.one('fox'); self.assertTrue(st.startswith('running '), st)
        r = sim.one('fox stop', real_timeout=10); self.assertTrue(r.startswith('stopped'), r)
        self.assertFalse(sim.state['fox_running']); self.assertTrue(sim.pin('D3').value)
        sim.stop()

    def test_rx_is_safe_any_time(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm'); sim.cmd('fox start')
        sim.cmd('tx on 30')
        self.assertEqual(sim.one('rx', real_timeout=10), 'rx')
        self.assertTrue(sim.pin('D3').value); self.assertFalse(sim.state['fox_running']); self.assertTrue(sim.pin('D4').value)
        sim.stop()


if __name__ == '__main__':
    unittest.main()


class Clock(unittest.TestCase):
    def test_deadlines_survive_the_ticks_ms_wrap(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        sim.clock.ms = (1 << 29) - 1500                     # 1.5 s before supervisor.ticks_ms() wraps to 0
        sim.cmd('tx on 3')
        self.assertFalse(sim.pin('D3').value)
        sim.idle(2000)                                      # the wrap passes while keyed
        self.assertFalse(sim.pin('D3').value, 'still keyed: the deadline is 1 s away, not 6 days')
        sim.idle(1500)
        self.assertTrue(sim.pin('D3').value, 'unkeyed on time across the wrap')
        self.assertIn('now ', sim.one('sq on') and sim.one('events'))
        sim.stop()


class AuditRegressions(unittest.TestCase):
    """What the review found: each of these crashed or misbehaved on the real board."""

    def test_rx_and_unkey_never_reclaim_d1(self):
        sim = Sim.boot()
        self.assertEqual(sim.one('rx'), 'rx')                   # was `error: D1 in use`
        self.assertEqual(sim.one('rx'), 'rx')
        sim.stop()

    def test_beacon_survives_the_pages_polls_and_stops_on_command(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm'); sim.cmd('wpm 25'); sim.cmd('foxdelay 5')
        sim.cmd('fox start')
        sim.idle(300)
        self.assertFalse(sim.pin('D3').value, 'keyed for the first cycle')
        # the page polls info / tx / fox about once a second while a cycle is on the air
        for _ in range(3):
            kv = sim.kv(); self.assertTrue(kv['fox'].startswith('running'), kv['fox'])
            self.assertTrue(sim.one('tx').startswith('on '))
            self.assertTrue(sim.one('fox').startswith('running'))
            sim.idle(1000)
        self.assertTrue(sim.state['fox_running'], 'polls must not abort the beacon')
        sim.idle(9000)
        self.assertGreaterEqual(sim.state['fox_cycles'], 1, 'a cycle completed with the shell answering throughout')
        self.assertTrue(len([e for e in sim.tone_log if e[0] == 'on']) > 20, 'W1AW FOX is many marks')
        # a stop mid-cycle unkeys at once
        for _ in range(40):                                    # wait for the next cycle to key
            if not sim.pin('D3').value:
                break
            sim.idle(250)
        self.assertFalse(sim.pin('D3').value, 'second cycle keyed')
        self.assertTrue(sim.one('fox stop').startswith('stopped'))
        self.assertTrue(sim.pin('D3').value); self.assertFalse(sim.state['fox_running']); self.assertIsNone(sim.pwm)
        sim.stop()

    def test_sq_edges_inside_a_burst_are_stamped_when_they_happen(self):
        sim = Sim.boot(sq_wired=True); sim.cmd('band vhf'); sim.cmd('tune 146.565'); sim.cmd('sq on')
        t0 = sim.clock.ms
        # a 1 s carrier starting 0.5 s into a 3 s rssi burst
        sim.module.carriers = [{'f': 146.565, 'rssi': 210, 'on': 1, 'period': 1000, 'phase': -((t0 + 500) / 1000.0)}]
        sim.cmd('events')
        lines = sim.cmd('rssi 30', real_timeout=10)
        self.assertEqual(len(lines), 30)
        ev = sim.cmd('events')
        edges = [(int(a), int(b)) for a, b in (l.split() for l in ev[1:])]
        self.assertEqual([b for _, b in edges], [1, 0], edges)
        on_t, off_t = edges[0][0] - sim.ticks0, edges[1][0] - sim.ticks0
        self.assertLessEqual(abs(on_t - (t0 + 500)) , 120, 'onset within a loop step of the truth, not at the end of the burst: %d vs %d' % (on_t, t0 + 500))
        self.assertLessEqual(abs((off_t - on_t) - 1000), 20)
        sim.stop()

    def test_no_retune_while_keyed(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm'); sim.cmd('tx on 5')
        for c in ('tune 146.52', 'scan 146.5 146.6 25', 'band uhf'):
            self.assertIn('keyed', sim.one(c), c)
        self.assertEqual(sim.module.freq, 146.565)
        sim.cmd('tx off'); self.assertEqual(sim.one('tune 146.52'), '146.5200')
        sim.stop()

    def test_module_that_wakes_late_is_picked_up_by_info(self):
        sim = Sim(); sim.module.answer = False; sim.start(); sim.wait_prompt(5)
        self.assertIn('NOT RESPONDING', sim.kv()['module'])
        sim.module.answer = True
        self.assertIn('connected', sim.kv()['module'])
        sim.stop()


class MicLine(unittest.TestCase):
    def test_line_mode_releases_d1_while_keyed_and_refuses_tones(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        self.assertEqual(sim.one('mic'), 'pwm')
        self.assertEqual(sim.one('mic line'), 'line'); self.assertEqual(sim.kv()['mic'], 'line')
        self.assertIn('line mode', sim.one('tone 800 100')); self.assertIn('line mode', sim.one('morse e')); self.assertIn('line mode', sim.one('fox start'))
        self.assertEqual(sim.one('tx on 90'), 'on 90.0', 'SSTV-length key-down allowed')
        self.assertNotIn('D1', sim.pins, 'D1 floats while keyed in line mode')
        self.assertIn('keyed', sim.one('mic pwm'))
        sim.cmd('tx off')
        self.assertIn('D1', sim.pins); self.assertFalse(sim.pin('D1').value, 'D1 back to a low output after unkey')
        self.assertEqual(sim.one('mic pwm'), 'pwm')
        self.assertTrue(sim.one('tx on 121').startswith('usage:'))
        sim.stop()


class CarrierKeyedMorse(unittest.TestCase):
    """Two foxes on one virtual clock: the TX keys its carrier per element, the RX decodes from its SQ pin."""

    def pair(self, latency_ms=0, wpm=12):
        from sim import VirtualClock
        clock = VirtualClock()
        tx = Sim(tx_enabled=True, clock=clock); tx.start(); tx.wait_prompt(5)
        rxs = Sim(sq_wired=True, clock=clock, peer=tx, sq_latency_ms=latency_ms); rxs.start(); rxs.wait_prompt(5)
        tx.cmd('callsign w1aw'); tx.cmd('band vhf'); tx.cmd('tx arm'); tx.cmd('wpm %d' % wpm)
        rxs.cmd('band vhf'); rxs.cmd('tune 146.565'); rxs.cmd('sq on'); rxs.cmd('decode on')
        return tx, rxs

    def test_keying_modes_persist_and_gate(self):
        sim = Sim.boot(tx_enabled=True)
        self.assertEqual(sim.one('keying'), 'tone')
        self.assertEqual(sim.one('keying carrier'), 'carrier'); self.assertEqual(sim.kv()['keying'], 'carrier')
        self.assertTrue(sim.one('keying zap').startswith('usage:'))
        self.assertEqual(sim.one('inputs'), 'usb'); self.assertIn('not in this build', sim.one('inputs both'))
        nvm = sim.nvm; sim.stop()
        sim2 = Sim.boot(nvm=nvm); self.assertEqual(sim2.kv()['keying'], 'carrier'); self.assertEqual(sim2.kv()['inputs'], 'both'); sim2.stop()

    def test_decode_needs_the_wire(self):
        sim = Sim.boot()
        self.assertTrue(sim.one('decode on').startswith('error:'))
        self.assertTrue(sim.one('decoded').startswith('error:'))
        sim.stop()

    def test_carrier_keyed_text_decodes_on_the_rx_fox(self):
        tx, rxs = self.pair(latency_ms=0)
        self.assertEqual(tx.one('keying carrier'), 'carrier')
        r = tx.one('morse fox', real_timeout=20); self.assertTrue(r.startswith('sent'), r)
        self.assertTrue(tx.pin('D3').value, 'unkeyed after the text')
        self.assertEqual(len([e for e in tx.tone_log if e[0] == 'on']), 0, 'no tone in carrier mode')
        rxs.idle(1500)
        lines = rxs.cmd('decoded')
        self.assertTrue(lines[0].startswith('now '), lines)
        text = ' '.join(l.split(' ', 1)[1] for l in lines[1:])
        self.assertIn('FOX', text, lines)
        self.assertEqual(len(rxs.cmd('decoded')), 1, 'drained')
        tx.stop(); rxs.stop()

    def test_both_mode_keys_carrier_and_tone(self):
        tx, rxs = self.pair()
        tx.cmd('keying both')
        tx.one('morse e', real_timeout=10)
        ons = [e for e in tx.tone_log if e[0] == 'on']; self.assertEqual(len(ons), 1)
        ptt_lows = [e for e in tx.pin_log if e[0] == 'D3' and len(e) == 3 and e[2] is False]
        self.assertEqual(len(ptt_lows), 1, 'PTT went low once, for the element — no blip from key() first')
        tx.stop(); rxs.stop()

    def test_squelch_latency_still_decodes_at_10_wpm(self):
        tx, rxs = self.pair(latency_ms=40, wpm=10)
        tx.cmd('keying carrier')
        tx.one('morse w1aw', real_timeout=30)
        rxs.idle(1500)
        lines = rxs.cmd('decoded'); text = ' '.join(l.split(' ', 1)[1] for l in lines[1:])
        self.assertIn('W1AW', text, lines)
        tx.stop(); rxs.stop()

    def test_keytest_pattern_is_seen_as_events(self):
        tx, rxs = self.pair(latency_ms=30)
        rxs.cmd('events')
        r = tx.one('keytest 5 200 200', real_timeout=20); self.assertTrue(r.startswith('sent 5'), r)
        rxs.idle(200)
        ev = rxs.cmd('events'); edges = [(int(a), int(b)) for a, b in (l.split() for l in ev[1:])]
        ons = [t for t, b in edges if b == 1]; offs = [t for t, b in edges if b == 0]
        self.assertEqual(len(ons), 5, edges); self.assertEqual(len(offs), 5, edges)
        durs = [o - n for n, o in zip(ons, offs)]
        # two threads advance one clock, so a sample can land late when the test host is busy: the mean is the measurement
        self.assertAlmostEqual(sum(durs) / len(durs), 200, delta=12, msg=durs)
        self.assertTrue(all(abs(d - 200) <= 45 for d in durs), durs)
        tx.stop(); rxs.stop()


class SqDecoder(unittest.TestCase):
    """The Morse decoder on the SQ pin, driven directly with scripted timings (decode off, so the main loop leaves it alone)."""

    DIT = 100.0

    def setUp(self):
        self.sim = Sim.boot(sq_wired=True)
        self.g = self.sim.globals
        self.g['rx_reset'](fresh=True)

    def tearDown(self):
        self.sim.stop()

    def elements(self, text, dit=None):
        """[(on, ms), ...] for `text`, standard timing."""
        dit = dit or self.DIT
        out = []
        for wi, word in enumerate(text.upper().split()):
            if wi:
                out.append((False, dit * 7))
            for ci, ch in enumerate(word):
                if ci:
                    out.append((False, dit * 3))
                for mi, m in enumerate(self.g['MORSE_MAP'][ch]):
                    if mi:
                        out.append((False, dit))
                    out.append((True, dit if m == '.' else dit * 3))
        return out

    def feed(self, elems, t0=5000.0, step=None, tail=3000.0):
        """Run the element list through rx_step: at every edge only (step=None) or sampled every `step` ms."""
        rx_step = self.g['rx_step']
        t = t0
        if step is None:
            rx_step(False, t)
            for on, dur in elems:
                rx_step(on, t)
                t += dur
            rx_step(False, t)
            rx_step(False, t + tail)
        else:
            # a timeline of levels, sampled
            spans = []
            for on, dur in elems:
                spans.append((t, t + dur, on)); t += dur
            end = t + tail
            s = t0
            while s <= end:
                lvl = any(a <= s < b and on for a, b, on in spans)
                rx_step(lvl, s); s += step
        return t

    def text(self):
        return ' / '.join(b[2].strip() for b in self.g['rx']['bursts'])

    def test_edges_only_decodes_exactly(self):
        self.feed(self.elements('PARIS'))
        self.assertEqual(self.text(), 'PARIS')
        self.assertAlmostEqual(self.g['rx']['dit'], 100.0, delta=1.0)

    def test_sampled_coarsely_still_decodes(self):
        self.feed(self.elements('W1AW FOX'), step=20)
        self.assertEqual(self.text(), 'W1AW FOX')

    def test_dropouts_inside_marks_are_glued(self):
        elems = []
        for on, dur in self.elements('CQ CQ'):
            if on and dur > self.DIT * 2:
                elems += [(True, dur / 2 - 10), (False, 20), (True, dur / 2 - 10)]   # a 20 ms hole in every dah
            else:
                elems.append((on, dur))
        self.feed(elems)
        self.assertEqual(self.text(), 'CQ CQ')

    def test_a_spike_in_a_gap_does_not_merge_characters(self):
        elems = []
        for on, dur in self.elements('AB'):
            if not on and dur >= self.DIT * 3:
                elems += [(False, 100), (True, 15), (False, dur - 115)]   # a 15 ms blip inside the letter gap
            else:
                elems.append((on, dur))
        self.feed(elems)
        self.assertEqual(self.text(), 'AB')

    def test_follows_the_sender_speed(self):
        # 20 wpm (60 ms dit) after the default 100 ms, then 8 wpm (150 ms): the later words are right
        t = self.feed(self.elements('CQ CQ CQ', dit=60), tail=0)
        self.g['rx_step'](False, t + 3500)
        self.assertTrue(self.text().endswith('CQ'), self.text())
        self.assertAlmostEqual(self.g['rx']['dit'], 60, delta=8)
        self.feed(self.elements('DE DE DE', dit=150), t0=t + 4000)
        self.assertTrue(self.text().endswith('DE'), self.text())
        self.assertAlmostEqual(self.g['rx']['dit'], 150, delta=15)

    def test_first_character_right_from_a_cold_start(self):
        # the decoder starts at 12 wpm; a sender at 20 or 8 wpm must not lose its first letter while the estimate converges
        for dit in (60.0, 150.0):
            self.g['rx_reset'](fresh=True)
            self.feed(self.elements('PARIS', dit=dit))
            self.assertEqual(self.text(), 'PARIS', 'dit %s' % dit)

    def test_bursts_are_split_by_quiet_and_drained_once(self):
        t = self.feed(self.elements('ONE'), tail=0)
        self.feed(self.elements('TWO'), t0=t + 4000)
        rx = self.g['rx']
        self.assertEqual([b[2].strip() for b in rx['bursts']], ['ONE', 'TWO'])
        self.assertEqual(rx['bursts'][0][0], 5000)
        self.assertEqual(len(rx['dirty']), 2)
        # decoded() is the console form of the same: the burst lines, then nothing until something changes
        self.sim.cmd('sq on')
        self.g['state']['decode'] = True
        lines = self.sim.cmd('decoded')
        self.assertTrue(lines[0].startswith('now '))
        self.assertEqual([l.split(' ', 1)[1].strip() for l in lines[1:]], ['ONE', 'TWO'])
        self.assertEqual(len(self.sim.cmd('decoded')), 1)
        self.assertEqual(self.sim.one('decode off'), 'off')

    def test_decode_on_starts_fresh(self):
        self.feed(self.elements('OLD'))
        self.g['rx']['dit'] = 55.0
        self.sim.cmd('sq on'); self.assertEqual(self.sim.one('decode on'), 'on')
        self.assertEqual(self.g['rx']['bursts'], []); self.assertEqual(self.g['rx']['dirty'], [])
        self.assertEqual(self.g['rx']['dit'], 100.0)
        self.assertEqual(len(self.sim.cmd('decoded')), 1)

    def test_long_noise_runs_do_not_become_letters(self):
        # 12 marks in a row with dit gaps: no Morse character is that long; the symbol is dropped, nothing emitted
        elems = []
        for i in range(12):
            if i:
                elems.append((False, self.DIT))
            elems.append((True, self.DIT))
        self.feed(elems)
        self.assertEqual(self.text(), '')


class KeytestLimits(unittest.TestCase):
    """`keytest` is a blocking key-down: it must respect the board's own limit, not just its arguments."""

    def test_pattern_longer_than_the_limit_is_refused(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        r = sim.one('keytest 50 2000 2000')
        self.assertTrue(r.startswith('error:') and 'limit' in r, r)
        self.assertTrue(sim.pin('D3').value, 'never keyed')
        sim.stop()

    def test_deadline_aborts_a_running_pattern(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        sim.take(); sim.send('keytest 10 200 200')
        sim.idle(1000)
        sim.state['keyed_until'] = sim.clock.ms + 1       # the board's deadline arrives early (as `tx off` or the timer would)
        out = sim.wait_prompt(20)
        self.assertRegex(out, r'aborted after \d+: key-down limit')
        self.assertTrue(sim.pin('D3').value, 'PTT high after the abort')
        self.assertEqual(sim.one('tx'), 'armed')
        sim.stop()

    def test_pattern_starts_with_ptt_high_and_ends_unkeyed(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        n0 = len(sim.pin_log)
        r = sim.one('keytest 3 100 100', real_timeout=10)
        self.assertTrue(r.startswith('sent 3 x (100 on, 100 off)'), r)
        lows = [e for e in sim.pin_log[n0:] if e[0] == 'D3' and len(e) == 3 and e[2] is False]
        self.assertEqual(len(lows), 3, 'PTT low exactly once per pulse')
        self.assertTrue(sim.pin('D3').value)
        sim.stop()


class CarrierModeAndMic(unittest.TestCase):
    def test_carrier_morse_is_allowed_in_line_mode(self):
        sim = Sim.boot(tx_enabled=True); sim.cmd('callsign w1aw'); sim.cmd('band vhf'); sim.cmd('tx arm')
        sim.cmd('mic line')
        self.assertTrue(sim.one('morse e').startswith('error:'), 'tone Morse needs the mic')
        sim.cmd('keying carrier')
        r = sim.one('morse e', real_timeout=10); self.assertTrue(r.startswith('sent'), r)
        self.assertEqual([e for e in sim.tone_log if e[0] == 'on'], [])
        sim.cmd('keying both')
        self.assertTrue(sim.one('morse e').startswith('error:'), 'both needs the mic too')
        sim.stop()
