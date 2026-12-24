# code.py -- fox-hunt-web firmware (CircuitPython)
# SPDX-License-Identifier: GPL-3.0-only
#
# SAVE TO THE BOARD AS code.py (that exact name auto-runs at boot).
#
# Turns the DEF CON 34 fox (Seeed XIAO ESP32-C3 + NiceRF SA868) into a
# host-controlled receiver. The board boots with the SA868 in RECEIVE and
# holds it there; this build never drives PTT low.
#
# The USB serial console becomes a command shell with a "ch>" prompt, one
# command per line, so the browser page talks to it with the same framing
# it uses for the tinySA. Type `help` from any serial terminal.
#
# One firmware for every fox: the fitted SA868 band (VHF, UHF or dual) is
# a setting the page sets once with `band`, kept in the chip's NVM across
# reboots. The callsign is kept the same way for the TX-capable build.
#
# Hardware and pin map: HamRadioVillage/dc34fox (GPL-3.0). The SA868 AT
# command set is from the NiceRF SA868 datasheet. Ctrl+C in Thonny still
# drops to the REPL; the page never sends it.

import sys
import time
import board
import busio
import digitalio
import pwmio
import supervisor

# ---------------------------------------------------------------- TX gate
# False: receive-only build. Nothing in this file can drive PTT low, the
# transmit commands answer with an error, and no license is needed.
# True: the transmit commands exist. They still refuse until a real
# callsign is stored (`callsign`) and the session is armed (`tx arm`),
# every key-down has a timer, and the board boots in receive either way.
# You need an amateur radio license to set this to True and key an antenna.
TX_ENABLED = False

try:
    import microcontroller
    NVM = microcontroller.nvm
except (ImportError, AttributeError):
    NVM = None

FW_NAME = "foxhunt"
FW_VERSION = "0.6.3"
BOARD_NAME = "xiao-esp32c3"

# ---------------------------------------------------------------- pin map
# Same pins as the dc34fox firmware. Nothing here is configurable on
# purpose: this build targets exactly one board.
PTT_Pin = board.D3          # GPIO05  low = TX, high = RX  (held high)
PD_Pin  = board.D4          # GPIO06  high = module awake
HL_Pin  = board.D5          # GPIO07  low = low power (irrelevant in RX)
RX_Pin  = board.D7          # GPIO20  UART in from the SA868
TX_Pin  = board.D6          # GPIO21  UART out to the SA868
MIC_Pin = board.D1          # GPIO03  audio into the module (unused in RX)
LED_Pin = board.D10         # status LED
SQ_Pin  = board.D2          # GPIO04  optional wire from the SA868's SQ pad (pin 1): low = carrier

# SA868 AF_OUT (module pin 3) is not routed on the fox PCB. Audio for the
# page comes from a wire on that pad to a USB sound card, not from here.
# SA868 SQ (pin 1, squelch detect, low when a carrier opens the squelch) is
# not routed either; a wire from that pad to D2 lets this firmware time
# carrier edges itself (`events`). Off until `sq on` is stored, so a fox
# without the wire never reads a floating pin.

# ---------------------------------------------------------------- bands
# The three SA868 variants NiceRF sells. Which one is fitted cannot be
# read back from the module, so it is a setting (see `band`).
BANDS = {
    "vhf":  ((134, 174),),           # MHz
    "uhf":  ((400, 480),),
    "dual": ((134, 174), (400, 480)),
}
BAND_CODES = {"vhf": 1, "uhf": 2, "dual": 3}
# Frequencies are whole numbers of 100 Hz (433.9000 MHz is 4339000), the last digit the module takes. A float on this
# board has 5.5 digits: 433.9 would come out, and go to the module, as 433.8999.
BAND_DEFAULT_FREQ = {"vhf": 1465650, "uhf": 4339000, "dual": 1465650}

RSSI_BURST_MAX = 200        # readings per `rssi N`
RSSI_BURST_PERIOD_MS = 100  # ~10 Hz; the UART round trip is ~30 ms
SCAN_MAX_CHANNELS = 128
SCAN_SETTLE_MS = 60         # after a retune, before reading RSSI

TX_KEY_DEFAULT_S = 10       # `tx on` with no argument
TX_KEY_MAX_S = 120          # hard cap on any key-down (an SSTV Martin M1 frame is 114 s)
BLE_AVAILABLE = False       # a BLE UART console is planned; this build reads USB only
TX_MORSE_MAX = 64           # characters per `morse`
TX_PTT_LEAD_MS = 750        # key-up to first tone (the dc34fox value)

# ---------------------------------------------------------------- NVM
# Byte layout, all optional (the magic byte guards each field):
#   0: 0xF0 magic   1: band code
#   8: 0xF1 magic   9: callsign length   10..25: callsign (ASCII)
NVM_BAND_AT, NVM_BAND_MAGIC = 0, 0xF0
NVM_CALL_AT, NVM_CALL_MAGIC, NVM_CALL_MAX = 8, 0xF1, 16
NVM_SQ_AT, NVM_SQ_MAGIC = 28, 0xF2       # 28: magic  29: 1 = SQ wire present
NVM_KEYING_AT, NVM_KEYING_MAGIC = 30, 0xF3   # 30: magic  31: 0 tone / 1 carrier / 2 both
NVM_INPUTS_AT, NVM_INPUTS_MAGIC = 32, 0xF4   # 32: magic  33: 0 usb / 1 ble / 2 both
KEYING_MODES = ("tone", "carrier", "both")
INPUT_MODES = ("usb", "ble", "both")
CALLSIGN_PLACEHOLDER = "N0CALL"


def nvm_read_band():
    try:
        if NVM and NVM[NVM_BAND_AT] == NVM_BAND_MAGIC:
            for k, v in BAND_CODES.items():
                if v == NVM[NVM_BAND_AT + 1]:
                    return k
    except Exception:
        pass
    return None


def nvm_write_band(name):
    try:
        if NVM:
            NVM[NVM_BAND_AT:NVM_BAND_AT + 2] = bytes((NVM_BAND_MAGIC, BAND_CODES[name]))
            return True
    except Exception:
        pass
    return False


def nvm_read_callsign():
    try:
        if NVM and NVM[NVM_CALL_AT] == NVM_CALL_MAGIC:
            n = NVM[NVM_CALL_AT + 1]
            if 0 < n <= NVM_CALL_MAX:
                return bytes(NVM[NVM_CALL_AT + 2:NVM_CALL_AT + 2 + n]).decode("ascii")
    except Exception:
        pass
    return CALLSIGN_PLACEHOLDER


def nvm_write_callsign(cs):
    try:
        if NVM:
            b = cs.encode("ascii")
            NVM[NVM_CALL_AT:NVM_CALL_AT + 2 + len(b)] = bytes((NVM_CALL_MAGIC, len(b))) + b
            return True
    except Exception:
        pass
    return False


def nvm_read_sq():
    try:
        return bool(NVM and NVM[NVM_SQ_AT] == NVM_SQ_MAGIC and NVM[NVM_SQ_AT + 1] == 1)
    except Exception:
        return False


def nvm_write_sq(on):
    try:
        if NVM:
            NVM[NVM_SQ_AT:NVM_SQ_AT + 2] = bytes((NVM_SQ_MAGIC, 1 if on else 0))
            return True
    except Exception:
        pass
    return False


def nvm_read_choice(at, magic, choices, default):
    try:
        if NVM and NVM[at] == magic and NVM[at + 1] < len(choices):
            return choices[NVM[at + 1]]
    except Exception:
        pass
    return default


def nvm_write_choice(at, magic, choices, value):
    try:
        if NVM:
            NVM[at:at + 2] = bytes((magic, choices.index(value)))
            return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------- state
state = {
    "band": nvm_read_band(),    # None until the page (or a terminal) sets it
    "callsign": nvm_read_callsign(),
    "freq": 1465650,            # 100 Hz units
    "on_freq": None,            # the last frequency the module confirmed; the transmitter is refused on any other
    "bw": 1,                    # 0 = 12.5 kHz, 1 = 25 kHz
    "squelch": 3,               # 0-8
    "volume": 5,                # 1-8
    "rssi_cmd": "AT+RSSI?",     # settled at boot (SA818-style "RSSI?" fallback)
    "module_version": "",
    "connected": False,
    # transmit (only meaningful when TX_ENABLED)
    "armed": False,
    "keyed_until": 0,           # ticks_ms when the current key-down ends; 0 = unkeyed
    "power": "low",             # HL pin: low (~25 dBm) or high (~2 W)
    "wpm": 12,
    "tone": 800,
    "foxmsg": "FOX",            # sent as "<callsign> <foxmsg>" each cycle
    "foxdelay": 30,             # seconds between cycles
    "fox_running": False,
    "fox_sending": False,       # a cycle's Morse has begun and its end has not been noted yet
    "fox_next": 0,
    "fox_cycles": 0,
    # the SQ wire
    "mic": "pwm",               # pwm: D1 drives the SA868 MIC with the tone generator; line: D1 is released so a sound card can drive MIC_IN
    "keying": nvm_read_choice(NVM_KEYING_AT, NVM_KEYING_MAGIC, KEYING_MODES, "tone"),
    #   tone: PTT held for the whole text, the tone keys the elements (an audio-tone fox)
    #   carrier: PTT keyed per element, no tone (a bare-carrier fox; the RX fox decodes it from its SQ pin)
    #   both: PTT per element with the tone on during marks (handheld listeners hear beeps, the SQ pin sees edges)
    "inputs": nvm_read_choice(NVM_INPUTS_AT, NVM_INPUTS_MAGIC, INPUT_MODES, "usb"),   # which consoles are read; ble is reserved for a build that has it
    "sq_on": nvm_read_sq(),
    "sq_level": None,           # True = carrier (pin low), updated by the main loop
    "sq_events": [],            # [(ticks_ms, 1|0)] edges since the last `events`, newest last
    "decode": False,            # Morse from the SQ edges (rx_step) when on
}
SQ_EVENTS_MAX = 128
if state["band"]:
    state["freq"] = BAND_DEFAULT_FREQ[state["band"]]


def module_name():
    return "sa868-" + (state["band"] or "unset")


def band_ranges():
    return BANDS.get(state["band"], ())


def band_text():
    return " ".join("%g-%g" % r for r in band_ranges()) + " MHz" if band_ranges() else "unset"


# ---------------------------------------------------------------- helpers
def parse_fixed(text, places):
    """A decimal number as a whole count of its `places`-th digit: parse_fixed("433.9", 4) is 4339000. ValueError if it is not one."""
    whole, dot, frac = text.partition(".")
    if not (whole + frac).isdigit():
        raise ValueError(text)
    frac = (frac + "0" * (places + 1))[:places + 1]
    return int(whole or "0") * 10 ** places + (int(frac) + 5) // 10


def mhz(f):
    return "%d.%04d" % (f // 10000, f % 10000)


def init_pin(pin, value):
    p = digitalio.DigitalInOut(pin)
    p.direction = digitalio.Direction.OUTPUT
    p.value = value
    return p


_TICKS_PERIOD = 1 << 29             # supervisor.ticks_ms() wraps here (about 6.2 days)
_tick_last = 0
_tick_base = 0


def ms():
    """Milliseconds since boot that never wrap, so every deadline is a plain compare."""
    global _tick_last, _tick_base
    t = supervisor.ticks_ms()
    if t < _tick_last:
        _tick_base += _TICKS_PERIOD
    _tick_last = t
    return _tick_base + t


def delay(ms_):
    """Sleep `ms_`, sampling the SQ wire every few ms on the way (sq_poll is a no-op without the wire) and keeping
    the key-down deadline: a command that waits must not hold the carrier past its time."""
    end = ms() + ms_
    while True:
        left = end - ms()
        if left <= 0:
            break
        time.sleep(min(left, 4) / 1000)
        sq_poll()
        if state["keyed_until"] and ms() >= state["keyed_until"]:
            unkey()


def in_band(f):
    for lo, hi in band_ranges():
        if lo * 10000 <= f <= hi * 10000:
            return True
    return False


# ---------------------------------------------------------------- SA868
# One UART, 9600 8N1. Every AT command gets one reply line ending in
# \r\n. Replies arrive within a few tens of ms.

def module_cmd(cmd, timeout_ms=400):
    """Send one line to the SA868, return its reply line ('' on timeout)."""
    while uart.in_waiting:           # drop anything stale
        uart.read(uart.in_waiting)
    uart.write(bytes(cmd + "\r\n", "ascii"))
    t0 = ms()
    buf = b""
    while (ms() - t0) < timeout_ms:
        if uart.in_waiting:
            buf += uart.read(uart.in_waiting)
            if b"\n" in buf:
                break
        else:
            delay(2)
    try:
        return buf.decode("ascii").strip()
    except UnicodeError:
        return ""


def module_set_group():
    """Program bandwidth, frequency (RX = TX, no tones), squelch."""
    f = state["freq"]
    r = module_cmd("AT+DMOSETGROUP=%d,%s,%s,0000,%d,0000"
                   % (state["bw"], mhz(f), mhz(f), state["squelch"]))
    state["on_freq"] = f if r.startswith("+DMOSETGROUP:0") else None
    return r


def module_set_volume():
    return module_cmd("AT+DMOSETVOLUME=%d" % state["volume"])


def module_rssi():
    """Return the RSSI byte (0-255) or -1 if the module did not answer."""
    r = module_cmd(state["rssi_cmd"], timeout_ms=300)
    if r.startswith("RSSI="):
        try:
            return int(r[5:])
        except ValueError:
            return -1
    return -1


def module_connect():
    """Handshake and settle which RSSI spelling this module speaks."""
    ok = False
    for _ in range(3):
        if module_cmd("AT+DMOCONNECT", timeout_ms=600).startswith("+DMOCONNECT"):
            ok = True
            break
        delay(200)
    state["connected"] = ok
    if not ok:
        return False
    v = module_cmd("AT+VERSION", timeout_ms=400)
    state["module_version"] = v if v else "unknown"
    # SA868 datasheet: AT+RSSI?  Older SA818 firmware: RSSI?
    if not module_cmd("AT+RSSI?").startswith("RSSI="):
        if module_cmd("RSSI?").startswith("RSSI="):
            state["rssi_cmd"] = "RSSI?"
    if state["band"]:
        module_set_group()
    module_set_volume()
    return True


# ---------------------------------------------------------------- transmit
MORSE_MAP = {
    'A': ".-", 'B': "-...", 'C': "-.-.", 'D': "-..", 'E': ".", 'F': "..-.",
    'G': "--.", 'H': "....", 'I': "..", 'J': ".---", 'K': "-.-", 'L': ".-..",
    'M': "--", 'N': "-.", 'O': "---", 'P': ".--.", 'Q': "--.-", 'R': ".-.",
    'S': "...", 'T': "-", 'U': "..-", 'V': "...-", 'W': ".--", 'X': "-..-",
    'Y': "-.--", 'Z': "--..", '0': "-----", '1': ".----", '2': "..---",
    '3': "...--", '4': "....-", '5': ".....", '6': "-....", '7': "--...",
    '8': "---..", '9': "----.", '/': "-..-.", '?': "..--..", '=': "-...-",
}

sound_pwm = None


def tone_on(freq):
    """PWM square wave into the SA868's MIC pin (the dc34fox method)."""
    global mic, sound_pwm
    freq = int(freq)
    if mic:
        mic.deinit()
        mic = None
    if not sound_pwm:
        sound_pwm = pwmio.PWMOut(MIC_Pin, frequency=freq, variable_frequency=True)
        sound_pwm.duty_cycle = 65535 // 2
    else:
        sound_pwm.frequency = freq


def tone_off():
    """Release the PWM and give D1 back to the plain low output. Safe to call when no tone is on."""
    global mic, sound_pwm
    if sound_pwm:
        sound_pwm.deinit()
        sound_pwm = None
    if mic is None:                 # tone_on() released it; claim it again (claiming twice raises)
        mic = init_pin(MIC_Pin, False)


def key(seconds, ptt_low=True):
    """Arm the key-down deadline for up to `seconds` and (unless told not to) drive PTT low. The main loop unkeys at the deadline."""
    global mic
    seconds = max(0.1, min(float(seconds), TX_KEY_MAX_S))
    state["keyed_until"] = ms() + int(seconds * 1000)
    if state["mic"] == "line" and mic is not None:
        mic.deinit()                # hi-Z: the sound card on the MIC_IN pad is the modulation
        mic = None
    if ptt_low:
        ptt.value = False


def unkey():
    """PTT high first, whatever else fails; then the tone path, then the Morse machine."""
    ptt.value = True
    state["keyed_until"] = 0
    morse_abort()
    try:
        tone_off()
    except Exception:
        pass


def keyed():
    return state["keyed_until"] != 0


def keyed_left_s():
    return max(0, state["keyed_until"] - ms()) / 1000 if keyed() else 0


def tx_allowed():
    """Reason the transmitter may not be used right now, or '' if it may."""
    if not TX_ENABLED:
        return "transmit commands are not enabled in this firmware build (TX_ENABLED is False)"
    if state["callsign"] == CALLSIGN_PLACEHOLDER:
        return "no callsign stored; set one with `callsign` first"
    if not state["armed"]:
        return "not armed; send `tx arm` first"
    if not state["band"]:
        return "module band not set; send `band vhf|uhf|dual` first"
    if not state["connected"]:
        return "the SA868 did not answer its handshake"
    if state["on_freq"] != state["freq"]:
        module_set_group()          # a reply was lost, or `at` moved it: never key on a frequency this board does not know
        if state["on_freq"] != state["freq"]:
            return "the module did not confirm %s MHz; tune again" % mhz(state["freq"])
    return ""


# The Morse sender is a small state machine, stepped by morse_step(). The
# beacon steps it from the main loop, so the shell keeps answering `info`,
# `tx` and `fox` while a cycle is on the air (the page polls those once a
# second) and a stop command ends the cycle at the next element. The
# `morse` and `tone` commands step it locally until it finishes.
morse = {"elems": [], "i": 0, "next_at": 0, "on": False, "active": False, "result": ""}


def morse_plan(text):
    """[(tone_on, ms), ...] for `text` at the current WPM, without the PTT lead and tail."""
    unit = 60000 / (state["wpm"] * 50)
    elems = []
    first_word = True
    for word in text.upper().split():
        chars = [MORSE_MAP[c] for c in word if c in MORSE_MAP]
        if not chars:
            continue
        if not first_word:
            elems.append((False, unit * 4))
        first_word = False
        for ch in chars:
            for mark in ch:
                elems.append((True, unit if mark == '.' else unit * 3))
                elems.append((False, unit))
            elems.append((False, unit * 2))
    return elems


def morse_start(text, keydown_s):
    """Key up and begin sending `text`; morse_step() does the rest."""
    morse["elems"] = [(False, TX_PTT_LEAD_MS)] + morse_plan(text) + [(False, 200)]
    morse["i"] = 0
    morse["on"] = False
    morse["active"] = True
    morse["result"] = ""
    key(keydown_s, ptt_low=(state["keying"] == "tone"))   # carrier modes: the deadline is set, PTT waits for the first mark
    morse["next_at"] = ms()


def morse_step():
    """Advance the sender if its current element has elapsed. Unkeys itself at the end."""
    if not morse["active"]:
        return
    if not keyed():                 # the deadline (or a stop) took PTT away: finish quietly
        morse_finish("aborted")
        return
    if ms() < morse["next_at"]:
        return
    if morse["i"] >= len(morse["elems"]):
        morse_finish("sent")
        return
    on, dur = morse["elems"][morse["i"]]
    morse["i"] += 1
    mode = state["keying"]
    if on and not morse["on"]:
        if mode != "tone":
            ptt.value = False           # carrier on for this element
        if mode != "carrier":
            tone_on(state["tone"])
    elif not on and morse["on"]:
        if mode != "carrier":
            tone_off()
        if mode != "tone":
            ptt.value = True            # carrier off for the gap
    morse["on"] = on
    # from the last element, not from now: a few ms late each time adds up to seconds over a long message
    late = ms() - morse["next_at"]
    morse["next_at"] = (morse["next_at"] if late < 100 else ms()) + int(dur + 0.5)    # ints: a float cannot hold ms()


def morse_finish(result):
    morse["active"] = False
    morse["on"] = False
    morse["result"] = result
    if keyed():
        ptt.value = True
        state["keyed_until"] = 0
    tone_off()


def morse_abort():
    """Called by unkey(): stop sending without touching PTT (unkey already did)."""
    if morse["active"]:
        morse["active"] = False
        morse["on"] = False
        morse["result"] = "aborted"


def too_long(text):
    """True (and prints the error) when `text` would not fit in one key-down at this speed."""
    s = morse_seconds(text) + 2
    if s <= TX_KEY_MAX_S:
        return False
    out("error: %d s on the air at %d wpm is longer than the %d s key-down limit; shorten it or raise `wpm`" % (s, state["wpm"], TX_KEY_MAX_S))
    return True


def send_morse(text, keydown_s):
    """Blocking form for the `morse` command: step until done. A keypress from a human aborts."""
    morse_start(text, keydown_s)
    while morse["active"]:
        morse_step()
        if supervisor.runtime.serial_bytes_available:
            unkey()
            break
        delay(2)
    return morse["result"]


def morse_seconds(text):
    """Air time of `text` at the current WPM, plus lead and tail, in seconds."""
    unit = 60.0 / (state["wpm"] * 50)
    units = 0
    for word in text.upper().split():
        for c in word:
            for mark in MORSE_MAP.get(c, ""):
                units += (1 if mark == '.' else 3) + 1
            units += 2
        units += 4
    return units * unit + (TX_PTT_LEAD_MS + 200) / 1000


def fox_cycle():
    """Begin one beacon cycle: callsign + message in Morse. The main loop steps it and schedules the next."""
    text = "%s %s" % (state["callsign"], state["foxmsg"])
    morse_start(text, morse_seconds(text) + 2)
    state["fox_sending"] = True
    led.value = True


def fox_cycle_done():
    """Called by the main loop when a cycle's Morse has finished."""
    state["fox_sending"] = False
    if morse["result"] == "sent":
        state["fox_cycles"] += 1
    state["fox_next"] = ms() + state["foxdelay"] * 1000
    led.value = state["connected"]


# ---------------------------------------------------------------- SQ wire
sq = None


def sq_setup():
    """Pull-up input on D2 when the wire is declared present; released otherwise."""
    global sq
    if state["sq_on"] and sq is None:
        sq = digitalio.DigitalInOut(SQ_Pin)
        sq.direction = digitalio.Direction.INPUT
        sq.pull = digitalio.Pull.UP
        state["sq_level"] = not sq.value
    elif not state["sq_on"] and sq is not None:
        sq.deinit()
        sq = None
        state["sq_level"] = None
        state["sq_events"] = []


def sq_poll():
    """Called every main-loop pass and inside every wait: records carrier edges and steps the Morse decoder."""
    if sq is None:
        return
    now = ms()
    level = not sq.value            # low = carrier
    if level != state["sq_level"]:
        state["sq_level"] = level
        state["sq_events"].append((now, 1 if level else 0))
        if len(state["sq_events"]) > SQ_EVENTS_MAX:
            state["sq_events"].pop(0)
    if state["decode"]:
        rx_step(level, now)


# ---------------------------------------------------------------- Morse from the SQ pin
# The receive side of a carrier-keyed fox: the squelch pin's on/off is the
# element stream. Same rules as the page's decoder (CwTiming): a mark is held
# until the gap after it is longer than a dropout, the dit clock follows the
# sender, nothing in Morse is longer than eight elements. Decoded text is
# kept per burst and fetched with `decoded`; nothing is printed unasked.
MORSE_DECODE = {}
for _k, _v in MORSE_MAP.items():
    MORSE_DECODE[_v] = _k
rx = {"last": 0, "on": False, "dit": 100.0, "mark": 0.0, "space": 0.0, "pending": 0.0, "space_before": 0.0,
      "symbol": [], "overflow": False, "flushed_char": True, "flushed_word": True, "char_at": 0,
      "marks": [], "bursts": [], "cur": None, "dirty": []}
RX_MARKS_WINDOW = 6                 # recent mark lengths: with dits and dahs both present the shorter is the dit
RX_BURST_GAP_MS = 3000
RX_BURSTS_MAX = 20


def rx_reset(fresh=False):
    """Back to idle between elements; `fresh` also forgets the bursts and the sender's speed (a new decode session)."""
    rx["last"] = 0
    rx["on"] = False
    rx["mark"] = rx["space"] = rx["pending"] = rx["space_before"] = 0.0
    rx["symbol"] = []
    rx["overflow"] = False
    rx["flushed_char"] = rx["flushed_word"] = True
    rx["cur"] = None
    if fresh:
        rx["dit"] = 100.0
        rx["marks"] = []
        rx["bursts"] = []
        rx["dirty"] = []


def rx_emit(ch, now, started=None):
    """Append `ch` to the current burst (ended at `now`); a new burst starts at `started`, the key-up of its first character."""
    cur = rx["cur"]
    if cur is None or now - cur[1] > RX_BURST_GAP_MS:
        if ch == " ":
            return
        cur = [started if started is not None else now, now, ""]
        rx["bursts"].append(cur)
        if len(rx["bursts"]) > RX_BURSTS_MAX:
            rx["bursts"].pop(0)
        rx["cur"] = cur
    if ch == " " and (not cur[2] or cur[2].endswith(" ")):
        return
    cur[2] += ch
    cur[1] = now
    if cur not in rx["dirty"]:
        rx["dirty"].append(cur)


def rx_commit_mark():
    if not rx["pending"] or rx["space"] < max(10.0, rx["dit"] * 0.3):
        return
    mark = rx["pending"]
    rx["pending"] = 0.0
    if mark < max(10.0, rx["dit"] * 0.4):
        # a spike of noise, not an element: the gap it interrupted continues as if it had not happened
        rx["space"] += mark + rx["space_before"]
        rx["space_before"] = 0.0
        return
    is_dit = mark < rx["dit"] * 2
    if not rx["overflow"]:
        rx["symbol"].append(mark)       # classified at the character gap, with the dit estimate as it stands then
    if len(rx["symbol"]) > 8:             # nothing in Morse is that long: noise until the next character gap
        rx["symbol"] = []
        rx["overflow"] = True
    r = mark / rx["dit"]
    if (0.4 < r < 1.6) or (2 < r < 4.5):
        rx["dit"] = max(30.0, min(300.0, rx["dit"] * 0.75 + (mark if is_dit else mark / 3) * 0.25))
    # the ratio rule above drifts with the sender but cannot tell a slow dit from a fast dah; the
    # recent marks can: when two lengths are present, the shorter is the dit, whatever the clock said
    marks = rx["marks"]
    marks.append(mark)
    if len(marks) > RX_MARKS_WINDOW:
        marks.pop(0)
    lo, hi = min(marks), max(marks)
    if hi >= lo * 2.2:
        rx["dit"] = max(30.0, min(300.0, rx["dit"] * 0.5 + (lo + hi / 3) * 0.25))


def rx_spaces(now):
    """Character and word gaps. Emitted text is stamped with the end of the last mark, not the sample time."""
    if rx["on"]:
        return
    ended = now - int(rx["space"])
    if not rx["flushed_char"] and rx["space"] >= rx["dit"] * 2.5:
        rx["flushed_char"] = True
        if rx["overflow"]:
            rx["overflow"] = False
            rx["symbol"] = []
        elif rx["symbol"]:
            sym = "".join("." if m < rx["dit"] * 2 else "-" for m in rx["symbol"])
            ch = MORSE_DECODE.get(sym, "?")
            rx["symbol"] = []
            rx_emit(ch, ended, rx["char_at"])
    if not rx["flushed_word"] and rx["space"] >= rx["dit"] * 6:
        rx["flushed_word"] = True
        rx_emit(" ", ended)


def rx_step(on, now):
    """One sample of the SQ pin at `now`. The time since the last sample belongs to the level seen then, so
    feeding the decoder only at the edges (as `events` records them) is exact, and dense polling is no worse."""
    dt = now - rx["last"] if rx["last"] else 0      # ms() never wraps, so a long quiet is just a long space
    rx["last"] = now
    if rx["on"]:
        rx["mark"] += dt
    else:
        rx["space"] += dt
        rx_commit_mark()
        rx_spaces(now)
    if on == rx["on"]:
        return
    if on:
        if rx["pending"]:           # a dropout inside a mark: glue the halves
            rx["mark"] = rx["pending"] + rx["space"]
            rx["pending"] = 0.0
            rx["space"] = 0.0
            rx["on"] = True
            return
        rx["space_before"] = rx["space"]
        rx["space"] = 0.0
        rx["mark"] = 0.0
        if rx["flushed_char"]:
            rx["char_at"] = now     # the first mark of a character: a burst that starts here is stamped here
        rx["flushed_char"] = rx["flushed_word"] = False
    else:
        rx["pending"] = rx["mark"]
        rx["mark"] = 0.0
        rx["space"] = 0.0
    rx["on"] = on


def cmd_decode(args):
    """decode -> on|off. decode on|off: Morse from the SQ wire's carrier edges (needs `sq on`)."""
    if not args:
        out("on" if state["decode"] else "off")
        return
    w = args[0].lower()
    if w not in ("on", "off"):
        out("usage: decode on|off")
        return
    if w == "on" and not state["sq_on"]:
        out("error: the SQ wire is not enabled; send `sq on` first")
        return
    state["decode"] = (w == "on")
    rx_reset(fresh=(w == "on"))
    out(w)


def cmd_decoded(args):
    """decoded -> 'now {ticks} {wpm}' then one '{start_ticks} {text}' line per burst changed since the last call."""
    if not state["decode"]:
        out("error: decoding is off; send `decode on`")
        return
    out("now %d %d" % (ms(), int(round(1200.0 / rx["dit"]))))
    for b in rx["dirty"]:
        out("%d %s" % (b[0], b[2]))
    rx["dirty"] = []


# ---------------------------------------------------------------- shell
PROMPT = "ch> "


def out(line=""):
    sys.stdout.write(line + "\r\n")


def prompt():
    sys.stdout.write(PROMPT)


_inbuf = ""


def read_command():
    """Non-blocking: return a complete line (without EOL) or None."""
    global _inbuf
    while supervisor.runtime.serial_bytes_available:
        c = sys.stdin.read(1)
        if c == "\r" or c == "\n":
            if _inbuf == "" and c == "\n":
                continue            # a lone \n, or the \n of a pair that arrived late
            line = _inbuf
            _inbuf = ""
            if c == "\r" and supervisor.runtime.serial_bytes_available:
                c2 = sys.stdin.read(1)
                if c2 != "\n":
                    _inbuf = c2     # not a pair: keep the byte for the next line
            # the \n of a \r\n pair is swallowed here, not left in the buffer: the
            # burst, scan and Morse loops treat any pending byte as "stop"
            return line
        if c in ("\x08", "\x7f"):   # backspace for humans in a terminal
            _inbuf = _inbuf[:-1]
            continue
        if len(_inbuf) < 120:
            _inbuf += c
    return None


# ---------------------------------------------------------------- commands
# Each handler gets the argument list and prints its reply. The shell
# prints the echo before and the prompt after. A handler that refuses
# prints a line starting with "usage:" or "error:" so the page can tell.

def need_band():
    """True (and prints the error) when no band has been set yet."""
    if state["band"]:
        return False
    out("error: module band not set; send `band vhf|uhf|dual` first")
    return True


def cmd_version(args):
    out("%s %s %s %s" % (FW_NAME, FW_VERSION, BOARD_NAME, module_name()))


def cmd_info(args):
    if not state["connected"]:
        module_connect()            # a module that was slow to power up gets another chance
    out("firmware: %s %s" % (FW_NAME, FW_VERSION))
    out("board: %s" % BOARD_NAME)
    out("module: %s %s" % (module_name(), "connected" if state["connected"] else "NOT RESPONDING"))
    out("module_version: %s" % state["module_version"])
    out("band: %s" % (state["band"] or "unset"))
    out("bands: %s" % band_text())
    out("callsign: %s" % state["callsign"])
    out("freq: %s" % mhz(state["freq"]))
    out("bw: %d" % state["bw"])
    out("squelch: %d" % state["squelch"])
    out("volume: %d" % state["volume"])
    out("rssi_cmd: %s" % state["rssi_cmd"])
    out("nvm: %s" % ("yes" if NVM else "no"))
    out("mic: %s" % state["mic"])
    out("keying: %s" % state["keying"])
    out("inputs: %s" % state["inputs"])
    out("decode: %s" % ("on" if state["decode"] else "off"))
    out("sq: %s" % ("on %s" % ("carrier" if state["sq_level"] else "quiet") if state["sq_on"] else "off"))
    out("ptt: %s" % ("TX keyed %.1f s left" % keyed_left_s() if keyed() else "rx"))
    out("tx: %s" % ("available" if TX_ENABLED else "disabled"))
    out("armed: %s" % ("yes" if state["armed"] else "no"))
    out("power: %s" % state["power"])
    out("wpm: %d" % state["wpm"])
    out("tone: %d" % state["tone"])
    out("foxmsg: %s" % state["foxmsg"])
    out("foxdelay: %d" % state["foxdelay"])
    out("fox: %s (%d cycles)" % ("running" if state["fox_running"] else "stopped", state["fox_cycles"]))


def cmd_help(args):
    out("commands: version info help band callsign tune rssi scan squelch bw volume at rx led sq events decode decoded inputs mic keying")
    if TX_ENABLED:
        out("transmit: tx arm|disarm|on [s]|off  tone {Hz} {ms}  morse {text}  power low|high  wpm {n}  foxmsg {text}  foxdelay {s}  fox start|stop  keying tone|carrier|both  keytest {n} {on_ms} {off_ms}")
    else:
        out("transmit: disabled in this build (TX_ENABLED is False)")


def cmd_band(args):
    """band -> current. band vhf|uhf|dual -> set and persist."""
    if not args:
        out(state["band"] or "unset")
        return
    name = args[0].lower()
    if name not in BANDS:
        out("usage: band vhf|uhf|dual")
        return
    if beacon_refuse():
        return
    if keyed():
        out("error: keyed; send `tx off` first")
        return
    changed = name != state["band"]
    state["band"] = name
    if changed or not in_band(state["freq"]):
        state["freq"] = BAND_DEFAULT_FREQ[name]
    persisted = nvm_write_band(name)
    if state["connected"]:
        module_set_group()
    out("%s%s" % (name, "" if persisted else " (not persisted: no nvm)"))


def cmd_callsign(args):
    """callsign -> current. callsign {CALL} -> set and persist (A-Z 0-9 /)."""
    if not args:
        out(state["callsign"])
        return
    cs = args[0].upper()
    if len(cs) > NVM_CALL_MAX or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/" for c in cs):
        out("usage: callsign {A-Z 0-9 /, up to %d}" % NVM_CALL_MAX)
        return
    if not (any(c in "0123456789" for c in cs) and any(c not in "0123456789/" for c in cs)):
        out("usage: callsign with at least a letter and a digit")
        return
    state["callsign"] = cs
    persisted = nvm_write_callsign(cs)
    out("%s%s" % (cs, "" if persisted else " (not persisted: no nvm)"))


def beacon_refuse():
    """True (and prints the error) while the beacon runs: between two cycles it is not keyed, but it is not idle either."""
    if not state["fox_running"]:
        return False
    out("error: beacon running; send `fox stop` first")
    return True


def cmd_tune(args):
    if not args:
        out(mhz(state["freq"]))
        return
    if need_band():
        return
    try:
        f = parse_fixed(args[0], 4)
    except ValueError:
        out("usage: tune {MHz}")
        return
    if not in_band(f):
        out("error: %s MHz is outside %s" % (mhz(f), band_text()))
        return
    if beacon_refuse():
        return
    if keyed():
        out("error: keyed; send `tx off` first")
        return
    was = state["freq"]
    state["freq"] = f
    r = module_set_group()
    if r.startswith("+DMOSETGROUP:0"):
        out(mhz(f))
    else:
        state["freq"] = was             # the module did not take it: say, and program, where it was
        module_set_group()
        out("error: module replied '%s'" % r)


def cmd_rssi(args):
    """rssi -> one reading. rssi N -> N lines of 'ms rssi' at ~10 Hz."""
    n = 1
    if args:
        try:
            n = int(args[0])
        except ValueError:
            out("usage: rssi [count]")
            return
        if n < 1 or n > RSSI_BURST_MAX:
            out("usage: rssi [1..%d]" % RSSI_BURST_MAX)
            return
    if keyed():
        out("error: keyed; there is nothing to hear")
        return
    if n == 1:
        out("%d" % module_rssi())
        return
    t0 = ms()
    for i in range(n):
        tick = ms()
        out("%d %d" % (tick - t0, module_rssi()))
        spent = ms() - tick
        if spent < RSSI_BURST_PERIOD_MS:
            delay(RSSI_BURST_PERIOD_MS - spent)
        if supervisor.runtime.serial_bytes_available:
            break                   # any keypress stops a burst


def cmd_scan(args):
    """scan {start} {stop} {step_kHz} -> one 'freq rssi' line per channel."""
    if len(args) != 3:
        out("usage: scan {start_MHz} {stop_MHz} {step_kHz}")
        return
    if need_band():
        return
    try:
        start, stop, step = parse_fixed(args[0], 4), parse_fixed(args[1], 4), parse_fixed(args[2], 2)     # step in 10 Hz: 6.25 kHz is a raster too
    except ValueError:
        out("usage: scan {start_MHz} {stop_MHz} {step_kHz}")
        return
    if step <= 0 or stop < start:
        out("usage: start <= stop, step > 0")
        return
    if not (in_band(start) and in_band(stop)):
        out("error: range is outside %s" % band_text())
        return
    if beacon_refuse():
        return
    if keyed():
        out("error: keyed; send `tx off` first")
        return
    count = ((stop - start) * 20 + step) // (2 * step) + 1
    if count > SCAN_MAX_CHANNELS:
        out("error: %d channels; the limit is %d" % (count, SCAN_MAX_CHANNELS))
        return
    keep = state["freq"]
    for i in range(count):
        f = start + (i * step + 5) // 10
        state["freq"] = f
        module_set_group()
        delay(SCAN_SETTLE_MS)
        out("%s %d" % (mhz(f), module_rssi()))
        if supervisor.runtime.serial_bytes_available:
            break
    state["freq"] = keep
    if not module_set_group().startswith("+DMOSETGROUP:0"):
        module_set_group()          # a lost reply must not leave the receiver on the last channel scanned


def _int_setting(args, key, lo, hi, name):
    if not args:
        out("%d" % state[key])
        return False
    try:
        v = int(args[0])
    except ValueError:
        out("usage: %s {%d..%d}" % (name, lo, hi))
        return False
    if v < lo or v > hi:
        out("usage: %s {%d..%d}" % (name, lo, hi))
        return False
    state[key] = v
    return True


def _group_reply(key, r):
    out("%d" % state[key] if r.startswith("+DMOSETGROUP:0") else "error: module replied '%s'" % r)


def cmd_squelch(args):
    if _int_setting(args, "squelch", 0, 8, "squelch"):
        _group_reply("squelch", module_set_group())


def cmd_bw(args):
    if _int_setting(args, "bw", 0, 1, "bw"):
        _group_reply("bw", module_set_group())


def cmd_volume(args):
    if _int_setting(args, "volume", 1, 8, "volume"):
        r = module_set_volume()
        out("%d" % state["volume"] if r.startswith("+DMOSETVOLUME:0") else "error: module replied '%s'" % r)


def cmd_at(args):
    """at {raw AT command} -> the module's reply line, for the console."""
    if not args:
        out("usage: at {AT+...}")
        return
    r = module_cmd(" ".join(args), timeout_ms=1500)
    if "SETGROUP" in args[0].upper():
        state["on_freq"] = None     # the module may have moved: programmed again before anything is keyed
    out(r if r else "(no reply)")


def cmd_rx(args):
    """Back to receive: stops the beacon, unkeys, re-asserts PTT high and PD high."""
    state["fox_running"] = False
    unkey()
    pd.value = True
    out("rx")


def cmd_led(args):
    if not args or args[0] not in ("on", "off"):
        out("usage: led on|off")
        return
    led.value = args[0] == "on"
    out(args[0])


def tx_refuse():
    why = tx_allowed()
    if why:
        out("error: " + why)
    return bool(why)


def cmd_tx(args):
    """tx -> status. tx arm|disarm. tx on [s] / tx off."""
    if not args:
        if not TX_ENABLED:
            out("disabled")
        elif keyed():
            out("on %.1f" % keyed_left_s())
        else:
            out("armed" if state["armed"] else "off")
        return
    w = args[0].lower()
    if not TX_ENABLED:
        out("error: transmit commands are not enabled in this firmware build (TX_ENABLED is False)")
        return
    if w == "arm":
        if state["callsign"] == CALLSIGN_PLACEHOLDER:
            out("error: no callsign stored; set one with `callsign` first")
            return
        state["armed"] = True
        out("armed")
    elif w == "disarm":
        state["armed"] = False
        state["fox_running"] = False
        unkey()
        out("off")
    elif w == "on":
        if tx_refuse():
            return
        secs = TX_KEY_DEFAULT_S
        if len(args) > 1:
            try:
                secs = float(args[1])
            except ValueError:
                out("usage: tx on [seconds]")
                return
        if secs > TX_KEY_MAX_S:
            out("usage: tx on [1..%d]" % TX_KEY_MAX_S)
            return
        key(secs)
        out("on %.1f" % keyed_left_s())
    elif w == "off":
        state["fox_running"] = False    # off is off: a beacon does not come back by itself
        unkey()
        out("off")
    else:
        out("usage: tx [arm|disarm|on [s]|off]")


def cmd_tone(args):
    """tone {Hz} {ms}: key, send one tone, unkey. For checking the audio path."""
    if state["mic"] == "line":
        out("error: mic is in line mode; send `mic pwm` for tones")
        return
    if len(args) != 2:
        out("usage: tone {Hz} {ms}")
        return
    try:
        hz, dur = int(args[0]), int(args[1])
    except ValueError:
        out("usage: tone {Hz} {ms}")
        return
    if not (300 <= hz <= 3000) or not (10 <= dur <= 5000):
        out("usage: tone {300..3000} {10..5000}")
        return
    if tx_refuse():
        return
    key(TX_PTT_LEAD_MS / 1000 + dur / 1000 + 0.5)
    delay(TX_PTT_LEAD_MS)
    tone_on(hz)
    delay(dur)
    tone_off()
    delay(100)
    unkey()
    out("sent %d Hz %d ms" % (hz, dur))


def cmd_keytest(args):
    """keytest {count} {on_ms} {off_ms}: key a bare carrier count times (on, then off), for timing the other fox's squelch."""
    if len(args) != 3:
        out("usage: keytest {count 1..50} {on_ms 20..2000} {off_ms 20..2000}")
        return
    try:
        n, on_ms, off_ms = int(args[0]), int(args[1]), int(args[2])
    except ValueError:
        out("usage: keytest {count 1..50} {on_ms 20..2000} {off_ms 20..2000}")
        return
    if not (1 <= n <= 50 and 20 <= on_ms <= 2000 and 20 <= off_ms <= 2000):
        out("usage: keytest {count 1..50} {on_ms 20..2000} {off_ms 20..2000}")
        return
    if n * (on_ms + off_ms) > (TX_KEY_MAX_S - 1) * 1000:
        out("error: %d x (%d + %d) ms is longer than the %d s key-down limit" % (n, on_ms, off_ms, TX_KEY_MAX_S))
        return
    if tx_refuse():
        return
    key(n * (on_ms + off_ms) / 1000.0 + 1, ptt_low=False)   # the deadline only; the pattern starts with PTT high
    delay(300)
    t0 = ms()
    for i in range(n):
        ptt.value = False
        delay(on_ms)
        ptt.value = True
        delay(off_ms)
        if not keyed() or ms() >= state["keyed_until"]:    # the deadline is the board's, not the pattern's
            unkey()
            out("aborted after %d: key-down limit" % (i + 1))
            return
        if supervisor.runtime.serial_bytes_available:
            unkey()
            out("aborted after %d" % (i + 1))
            return
    unkey()
    out("sent %d x (%d on, %d off) in %d ms" % (n, on_ms, off_ms, ms() - t0))


def cmd_keying(args):
    """keying -> mode. keying tone|carrier|both (persisted): how Morse is put on the air."""
    if not args:
        out(state["keying"])
        return
    w = args[0].lower()
    if w not in KEYING_MODES:
        out("usage: keying tone|carrier|both")
        return
    if keyed():
        out("error: keyed; send `tx off` first")
        return
    state["keying"] = w
    persisted = nvm_write_choice(NVM_KEYING_AT, NVM_KEYING_MAGIC, KEYING_MODES, w)
    out("%s%s" % (w, "" if persisted else " (not persisted: no nvm)"))


def cmd_inputs(args):
    """inputs -> mode. inputs usb|ble|both (persisted): which consoles the fox reads. ble needs a build that has it."""
    if not args:
        out("%s%s" % (state["inputs"], "" if BLE_AVAILABLE or state["inputs"] == "usb" else " (ble not in this build: usb is read)"))
        return
    w = args[0].lower()
    if w not in INPUT_MODES:
        out("usage: inputs usb|ble|both")
        return
    state["inputs"] = w
    persisted = nvm_write_choice(NVM_INPUTS_AT, NVM_INPUTS_MAGIC, INPUT_MODES, w)
    out("%s%s%s" % (w, "" if persisted else " (not persisted: no nvm)", "" if BLE_AVAILABLE or w == "usb" else " (ble not in this build: usb is read)"))


def cmd_morse(args):
    """morse {text}: key, send the text in Morse at `wpm`, unkey."""
    if state["mic"] == "line" and state["keying"] != "carrier":
        out("error: mic is in line mode; send `mic pwm` for Morse (or `keying carrier`)")
        return
    if not args:
        out("usage: morse {text}")
        return
    text = " ".join(args)
    if len(text) > TX_MORSE_MAX:
        out("usage: morse text up to %d characters" % TX_MORSE_MAX)
        return
    if tx_refuse() or too_long(text):
        return
    out("%s %.1f" % (send_morse(text, morse_seconds(text) + 2), morse_seconds(text)))


def cmd_power(args):
    if not args:
        out(state["power"])
        return
    w = args[0].lower()
    if w not in ("low", "high"):
        out("usage: power low|high")
        return
    if not TX_ENABLED:
        out("error: transmit commands are not enabled in this firmware build (TX_ENABLED is False)")
        return
    state["power"] = w
    hl.value = (w == "high")
    out(w)


def cmd_wpm(args):
    if _int_setting(args, "wpm", 5, 35, "wpm"):
        out("%d" % state["wpm"])


def cmd_foxmsg(args):
    if not args:
        out(state["foxmsg"])
        return
    text = " ".join(args).upper()
    if len(text) > 40 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?= " for c in text):
        out("usage: foxmsg {A-Z 0-9 / ? = and spaces, up to 40}")
        return
    state["foxmsg"] = text
    out(text)


def cmd_foxdelay(args):
    if _int_setting(args, "foxdelay", 5, 600, "foxdelay"):
        out("%d" % state["foxdelay"])


def cmd_fox(args):
    """fox -> status. fox start|stop: the beacon loop, run by the main loop."""
    if not args:
        out("%s %d %d" % ("running" if state["fox_running"] else "stopped", state["fox_cycles"], max(0, state["fox_next"] - ms()) // 1000 if state["fox_running"] else 0))
        return
    w = args[0].lower()
    if w == "start":
        if tx_refuse():
            return
        if state["mic"] == "line" and state["keying"] != "carrier":
            out("error: mic is in line mode; send `mic pwm` for the beacon (or `keying carrier`)")
            return
        if too_long(state["callsign"] + " " + state["foxmsg"]):
            return
        state["fox_running"] = True
        state["fox_cycles"] = 0
        state["fox_next"] = ms()            # first cycle right away
        out("running")
    elif w == "stop":
        state["fox_running"] = False
        unkey()
        out("stopped %d" % state["fox_cycles"])
    else:
        out("usage: fox [start|stop]")


def cmd_mic(args):
    """mic -> pwm|line. mic pwm: D1 makes the tones. mic line: D1 floats while keyed; a sound card drives MIC_IN (SSTV from the page)."""
    if not args:
        out(state["mic"])
        return
    w = args[0].lower()
    if w not in ("pwm", "line"):
        out("usage: mic pwm|line")
        return
    if keyed():
        out("error: keyed; send `tx off` first")
        return
    state["mic"] = w
    out(w)


def cmd_sq(args):
    """sq -> level. sq on|off -> declare the wire present (persisted)."""
    if not args:
        out("off" if not state["sq_on"] else ("carrier" if state["sq_level"] else "quiet"))
        return
    w = args[0].lower()
    if w not in ("on", "off"):
        out("usage: sq on|off")
        return
    state["sq_on"] = (w == "on")
    persisted = nvm_write_sq(state["sq_on"])
    sq_setup()
    out("%s%s" % (w, "" if persisted else " (not persisted: no nvm)"))


def cmd_events(args):
    """events -> 'now {ticks} carrier|quiet' then one '{ticks} 1|0' line per carrier edge since the last call."""
    if not state["sq_on"]:
        out("error: the SQ wire is not enabled; send `sq on` once it is soldered to D2")
        return
    out("now %d %s" % (ms(), "carrier" if state["sq_level"] else "quiet"))
    for t, lvl in state["sq_events"]:
        out("%d %d" % (t, lvl))
    state["sq_events"] = []


COMMANDS = {
    "version": cmd_version,
    "info": cmd_info,
    "help": cmd_help,
    "band": cmd_band,
    "callsign": cmd_callsign,
    "tune": cmd_tune,
    "rssi": cmd_rssi,
    "scan": cmd_scan,
    "squelch": cmd_squelch,
    "bw": cmd_bw,
    "volume": cmd_volume,
    "at": cmd_at,
    "rx": cmd_rx,
    "led": cmd_led,
    "sq": cmd_sq,
    "mic": cmd_mic,
    "keying": cmd_keying,
    "inputs": cmd_inputs,
    "decode": cmd_decode,
    "decoded": cmd_decoded,
    "keytest": cmd_keytest,
    "events": cmd_events,
    # transmit: all refused unless TX_ENABLED, a callsign is stored, and `tx arm` was sent
    "tx": cmd_tx,
    "tone": cmd_tone,
    "morse": cmd_morse,
    "power": cmd_power,
    "wpm": cmd_wpm,
    "foxmsg": cmd_foxmsg,
    "foxdelay": cmd_foxdelay,
    "fox": cmd_fox,
}


def dispatch(line):
    words = line.strip().split()
    if not words:
        return
    name = words[0].lower()
    handler = COMMANDS.get(name)
    if handler is None:
        out("%s?" % name)             # the tinySA's "unknown command" shape
        return
    handler(words[1:])


# ---------------------------------------------------------------- setup
uart = busio.UART(TX_Pin, RX_Pin, baudrate=9600, timeout=0.05)

ptt = init_pin(PTT_Pin, True)       # RX, and it stays that way
pd = init_pin(PD_Pin, True)
hl = init_pin(HL_Pin, False)
mic = init_pin(MIC_Pin, False)
led = init_pin(LED_Pin, False)

delay(800)                          # module power-up
module_connect()
sq_setup()

out("")
out("%s %s %s %s" % (FW_NAME, FW_VERSION, BOARD_NAME, module_name()))
if not state["connected"]:
    out("** SA868 did not answer the handshake; check the module power **")
elif not state["band"]:
    out("SA868 ready; module band not set yet (band vhf|uhf|dual)")
else:
    out("SA868 ready, receiving on %s MHz (%s)" % (mhz(state["freq"]), state["band"]))
if TX_ENABLED:
    out("transmit enabled: boots in receive; `callsign`, then `tx arm`, before any TX command")
else:
    out("receive only: PTT is held high. type help.")
prompt()

led.value = state["connected"]      # steady LED = module answered

# ---------------------------------------------------------------- loop
while True:
    sq_poll()
    # key-down deadline: nothing stays keyed past its timer, whatever the host does
    if keyed() and ms() >= state["keyed_until"]:
        unkey()
    # the beacon's Morse is stepped from here, so the shell answers during a cycle
    try:
        if morse["active"]:
            morse_step()
    except Exception as e:          # e.g. the tone generator could not be claimed: off the air, and the shell stays up
        state["fox_running"] = False
        unkey()
        out("error: transmit stopped: %s" % e)
    if state["fox_sending"] and not morse["active"]:
        fox_cycle_done()                # sent, or cut off by the deadline: either way the pause comes next
    elif not morse["active"] and state["fox_running"] and not keyed() and ms() >= state["fox_next"]:
        if tx_allowed():
            state["fox_running"] = False
        else:
            fox_cycle()
    line = read_command()
    if line is None:
        delay(5)
        continue
    out(line)                       # echo, as the console framing expects
    try:
        dispatch(line)
    except Exception as e:          # keep the shell alive
        out("error: %s" % e)
    prompt()
