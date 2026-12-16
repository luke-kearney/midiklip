# buzzer2.py - Klipper extra for PWM buzzer with song playback and MIDI
# support, using a rolling lookahead scheduler instead of buzzer.py's
# real-time per-note pacing.
#
# Copyright (C) 2026  Luke Kearney
#
# This file may be distributed under the terms of the GNU GPLv3 license.
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Place in ~/klipper/klippy/extras/buzzer2.py
#
# This is an alongside variant of buzzer.py for A/B testing. It uses
# different gcode command names (suffixed _V2) and a different config
# section prefix (buzzer2) so both can be loaded and tested side by side
# without colliding.
#
# Why this exists: buzzer.py schedules one note at a time in real time —
# each note's MCU command is computed as "now + schedule_offset", and the
# next note can't be queued until the previous one's scheduled clock has
# actually passed (an MCU/firmware rule: set_digital_out_pwm_cycle fails
# while a queue_digital_out is still pending). That couples note speed to
# schedule_offset: raising the offset for safety against host CPU jitter
# directly breaks fast (8th/16th note) playback.
#
# buzzer2.py avoids the coupling by setting the PWM cycle length exactly
# once (at connect) and never touching it again. Every note is instead
# rendered as a literal sequence of on/off level toggles (manual square-wave
# bit-banging via queue_digital_out, which has no "pending" restriction —
# only set_digital_out_pwm_cycle does). All of those toggles for the whole
# song are precomputed up front, then fed to the MCU `window` seconds ahead
# of real playback time by a background thread. This means:
#   - Per-toggle spacing is governed by the note's own frequency, not by a
#     safety buffer, so fast notes work regardless of window size.
#   - Robustness against host scheduling jitter scales with `window` (the
#     MCU always has up to `window` seconds of already-queued future
#     events, so a delayed feeder thread has that much slack).
#   - STOP_MIDI_V2 / STOP_SONG_V2 latency is bounded by `window`, since
#     already-queued toggles can't be cancelled and will keep firing until
#     the lookahead buffer drains.
# The tradeoff: many more MCU commands (roughly 2x the number of half
# cycles per note, e.g. ~176 for a 200ms note at 440Hz) instead of 2 per
# note. This is the same mechanism Klipper already uses at much higher
# volume for stepper pulses, but it's worth confirming your USB/serial
# bandwidth and MCU command queue keep up — watch the `Stats` lines in
# klippy.log (bytes_write, bytes_retransmit, ready_bytes/upcoming_bytes)
# during testing.
#
# Single buzzer config:
#   [buzzer2]
#   pin: PB13
#   #volume: 0.5
#   #song_dir: ~/printer_data/config/songs
#   #window: 0.75            # lookahead window in seconds (0.5-1.0 typical)
#
# Multi-voice config (pair with midiklip2.py for ensemble playback):
#   [buzzer2 lead]
#   pin: PB13
#   program: 0
#
#   [buzzer2 bass]
#   pin: PB14
#   program: 33
#
#   [midiklip2]
#   #song_dir: ~/printer_data/config/songs
#
# Single buzzer commands:
#   BEEP_V2 [FREQ=1000] [DUR=200] [VOLUME=0.5]
#   PLAY_SONG_V2 SONG=<name>
#   STOP_SONG_V2
#   SET_VOLUME_V2 VOLUME=0.5
#   LIST_SONGS_V2

import threading
import time
import logging
import os

# ---------------------------------------------------------------------------
# Song library
# ---------------------------------------------------------------------------

def _wholenote(tempo):
    return (60000.0 * 4) / tempo

def _ms(tempo, divider):
    wn = _wholenote(tempo)
    if divider > 0:
        return wn / divider
    else:
        return (wn / abs(divider)) * 1.5

def _song(tempo, raw_notes, note_map, gap=0.08):
    result = []
    for (name, div) in raw_notes:
        freq = note_map.get(name, 0)
        dur  = _ms(tempo, div)
        if freq == 0:
            result.append((0, dur, 0))
        else:
            result.append((freq, dur * (1.0 - gap), dur * gap))
    return result

N = {
    "R":    0,
    "E2":  82,  "F2":  87,  "FS2": 93,  "G2":  98,  "GS2": 104,
    "A2":  110, "AS2": 117, "B2":  123,
    "C3":  131, "CS3": 139, "D3":  147, "DS3": 156, "E3":  165,
    "F3":  175, "FS3": 185, "G3":  196, "GS3": 208, "A3":  220,
    "AS3": 233, "B3":  247,
    "C4":  262, "CS4": 277, "D4":  294, "DS4": 311, "E4":  330,
    "F4":  349, "FS4": 370, "G4":  392, "GS4": 415, "A4":  440,
    "AS4": 466, "B4":  494,
    "C5":  523, "CS5": 554, "D5":  587, "DS5": 622, "E5":  659,
    "F5":  698, "FS5": 740, "G5":  784, "GS5": 831, "A5":  880,
    "AS5": 932, "B5":  988,
    "C6": 1047, "CS6":1109, "D6": 1175, "DS6":1245, "E6": 1319,
    "F6": 1397, "FS6":1480, "G6": 1568, "GS6":1661, "A6": 1760,
}

def _build_doom():
    raw = [
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",8),("E2",8),("E2",8),("B2",8),("C3",8),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",-2),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",8),("E2",8),("E2",8),("B2",8),("C3",8),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",-2),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",8),("E2",8),("E2",8),("B2",8),("C3",8),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",-2),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("C3",8),("E2",8),("E2",8),("AS2",8),("E2",8),("E2",8),("B2",8),("C3",8),
        ("E2",8),("E2",8),("E3",8),("E2",8),("E2",8),("D3",8),("E2",8),("E2",8),
        ("FS3",-16),("D3",-16),("B2",-16),("A3",-16),("FS3",-16),("B2",-16),
        ("D3",-16),("FS3",-16),("A3",-16),("FS3",-16),("D3",-16),("B2",-16),
    ]
    return _song(240, raw, N)

def _build_mario():
    raw = [
        ("E5",8),("E5",8),("R",8),("E5",8),("R",8),("C5",8),("E5",8),("R",8),
        ("G5",4),("R",4),("G4",4),("R",4),
        ("C5",-4),("G4",8),("R",4),("E4",-4),
        ("A4",8),("R",8),("B4",8),("R",8),("AS4",8),("A4",8),
        ("R",8),("G4",-8),("E5",-8),("G5",-8),
        ("A5",4),("F5",8),("G5",8),("R",8),("E5",4),
        ("C5",8),("D5",8),("B4",-4),
    ]
    return _song(200, raw, N)

def _build_imperial():
    raw = [
        ("R",8),("F3",4),("F3",4),("F3",4),("C4",-8),("R",16),
        ("A4",4),("A4",4),("A4",4),("F4",-8),("R",16),
        ("C5",4),("C5",4),("C5",4),("F5",2),("C5",2),
        ("A5",4),("F5",8),("C5",8),("A4",2),
        ("C5",4),("C5",4),("C5",4),("F5",2),("C5",2),
        ("A5",4),("F5",8),("C5",8),("A4",2),
    ]
    return _song(100, raw, N)

def _build_zelda_item():
    return [
        (392,  55,  5), (494,  55,  5), (587,  55,  5), (784,  55,  5),
        (698, 110, 10), (587, 110, 10), (880, 220, 30), (698, 110, 10),
        (1047, 440, 50),
    ]

def _build_nokia():
    raw = [
        ("E5",8),("D5",8),("FS4",4),("GS4",4),
        ("CS5",8),("B4",8),("D4",4),("E4",4),
        ("B4",8),("A4",8),("CS4",4),("E4",4),
        ("A4",2),
    ]
    return _song(180, raw, N)

SONGS = {
    "doom":     _build_doom,
    "mario":    _build_mario,
    "imperial": _build_imperial,
    "zelda":    _build_zelda_item,
    "nokia":    _build_nokia,
}

# ---------------------------------------------------------------------------
# MIDI loader - single track
# ---------------------------------------------------------------------------

def _midi_note_to_hz(note):
    return 440.0 * (2.0 ** ((note - 69) / 12.0))

def _get_midi_tempo(mid):
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'set_tempo':
                return msg.tempo
    return 500000  # default 120 BPM

def _track_to_notes(track, ticks_per_beat, tempo, gap=0.08):
    """Convert a single MIDI track to (freq, play_ms, rest_ms) list."""
    def ticks_to_ms(ticks):
        return (ticks * tempo) / (ticks_per_beat * 1000.0)

    events = []
    abs_tick = 0
    current_tempo = tempo
    for msg in track:
        abs_tick += msg.time
        if msg.type == 'set_tempo':
            current_tempo = msg.tempo
        if msg.type == 'note_on' and msg.velocity > 0:
            events.append((abs_tick, msg.note, 'on', current_tempo))
        elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
            events.append((abs_tick, msg.note, 'off', current_tempo))

    notes_out = []
    active = {}   # note -> (start_tick, tempo_at_start)
    prev_end_tick = 0

    for (tick, note, etype, cur_tempo) in events:
        if etype == 'on':
            active[note] = (tick, cur_tempo)
        elif etype == 'off' and note in active:
            start_tick, start_tempo = active.pop(note)
            if start_tick > prev_end_tick:
                rest_ticks = start_tick - prev_end_tick
                notes_out.append((0, ticks_to_ms(rest_ticks), 0))
            dur_ms = ticks_to_ms(tick - start_tick)
            if dur_ms > 5:
                freq = _midi_note_to_hz(note)
                notes_out.append((freq, dur_ms * (1.0 - gap), dur_ms * gap))
            prev_end_tick = tick

    return notes_out

def _load_midi_single(path, gap=0.08):
    """Load MIDI, pick busiest track, return single note list."""
    try:
        import mido
    except ImportError:
        raise RuntimeError(
            "mido not installed. Run: ~/klippy-env/bin/pip install mido")

    mid  = mido.MidiFile(path)
    tempo = _get_midi_tempo(mid)

    best_track = max(
        mid.tracks,
        key=lambda t: sum(1 for m in t if m.type == 'note_on' and m.velocity > 0),
        default=None
    )
    if best_track is None:
        raise RuntimeError("No note events found in MIDI file")

    return _track_to_notes(best_track, mid.ticks_per_beat, tempo, gap)

# ---------------------------------------------------------------------------
# Note rendering — convert (freq, play_ms, rest_ms) tuples into a flat list
# of (abs_time_s, level) toggle events, manually bit-banging each note's
# square wave instead of relying on the MCU's PWM auto-repeat.
# ---------------------------------------------------------------------------

def _notes_to_toggles(notes, volume):
    """Render a note list into (abs_time_s, level_bool) toggle events.
    volume controls the on-duty fraction of each cycle (0.01-0.99)."""
    duty = max(0.01, min(0.99, volume))
    events = []
    last_level = None
    t = 0.0

    def emit(at, level):
        nonlocal last_level
        if level != last_level:
            events.append((at, level))
            last_level = level

    for (freq, play_ms, rest_ms) in notes:
        end_t = t + play_ms / 1000.0
        if freq > 0:
            period  = 1.0 / freq
            on_dur  = period * duty
            off_dur = period - on_dur
            cur = t
            while cur < end_t - 1e-9:
                emit(cur, True)
                cur = min(cur + on_dur, end_t)
                if cur >= end_t - 1e-9:
                    break
                emit(cur, False)
                cur = min(cur + off_dur, end_t)
            emit(end_t, False)
        else:
            emit(t, False)
        t = end_t
        if rest_ms > 0:
            emit(t, False)
            t += rest_ms / 1000.0

    return events

# ---------------------------------------------------------------------------
# BuzzerPin2 — low-level pin driver using rolling-window scheduling
# ---------------------------------------------------------------------------

class BuzzerPin2:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()

        self._pin_name  = config.get('pin')
        ppins = self.printer.lookup_object('pins')
        self._mcu_pin = ppins.setup_pin('digital_out', self._pin_name)
        self._mcu_pin.setup_max_duration(0.)
        self._mcu_pin.setup_start_value(0, 0)

        self._mcu           = None
        self._set_cycle_cmd = None
        self._queue_out_cmd = None
        self._cycle_ticks   = None   # set once at connect, never changed again
        self._oid           = None
        self._volume        = config.getfloat("volume", 0.5, minval=0.01, maxval=0.5)
        self.program        = config.getint("program", None, minval=0, maxval=127)
        self._window        = config.getfloat("window", 0.75, minval=0.1, maxval=3.0)
        self._feed_interval = config.getfloat("feed_interval", 0.1,
                                              minval=0.01, maxval=1.0)

        self._stop_event = threading.Event()
        self._thread     = None

        self._songs = dict(SONGS)
        song_dir = config.get("song_dir",
                              os.path.expanduser("~/printer_data/config/songs"))
        self._song_dir = os.path.expanduser(song_dir)
        self._load_midi_songs()

        self.printer.register_event_handler("klippy:connect", self._handle_connect)
        self.printer.register_event_handler("klippy:shutdown", self._handle_shutdown)

        gcode = self.printer.lookup_object('gcode')
        try:
            gcode.register_command('BEEP_V2',       self.cmd_BEEP,
                desc="BEEP_V2 [FREQ=1000] [DUR=200] [VOLUME=0.5]")
            gcode.register_command('PLAY_SONG_V2',  self.cmd_PLAY_SONG,
                desc="PLAY_SONG_V2 SONG=<name>")
            gcode.register_command('STOP_SONG_V2',  self.cmd_STOP_SONG,
                desc="Stop currently playing song (V2)")
            gcode.register_command('SET_VOLUME_V2', self.cmd_SET_VOLUME,
                desc="SET_VOLUME_V2 VOLUME=0.5")
            gcode.register_command('LIST_SONGS_V2', self.cmd_LIST_SONGS,
                desc="List available songs (V2)")
        except Exception:
            pass  # already registered by another instance

    def _load_midi_songs(self):
        if not os.path.isdir(self._song_dir):
            return
        for fname in os.listdir(self._song_dir):
            if fname.lower().endswith(('.mid', '.midi')):
                name = os.path.splitext(fname)[0].lower().replace(' ', '_')
                path = os.path.join(self._song_dir, fname)
                def make_loader(p):
                    def loader():
                        return _load_midi_single(p)
                    return loader
                self._songs[name] = make_loader(path)

    def _handle_connect(self):
        self._mcu      = self._mcu_pin.get_mcu()
        mcu_freq        = self._mcu.get_constant_float('CLOCK_FREQ')
        self._oid      = self._mcu_pin._oid
        self._set_cycle_cmd = self._mcu.lookup_command(
            "set_digital_out_pwm_cycle oid=%c cycle_ticks=%u")
        self._queue_out_cmd = self._mcu.lookup_command(
            "queue_digital_out oid=%c clock=%u on_ticks=%u")
        # Fixed cycle length, set once. on_ticks will only ever be 0 (fully
        # low) or self._cycle_ticks (fully high) from here on — we never
        # call set_digital_out_pwm_cycle again, so the "pending toggle"
        # restriction on that command never applies, and queue_digital_out
        # toggles can be queued arbitrarily far ahead without waiting.
        self._cycle_ticks = max(2, int(mcu_freq / 1000))
        self._set_cycle_cmd.send([self._oid, self._cycle_ticks])
        logging.info("BUZZER2 %s: connected oid=%s cycle_ticks=%s",
                     self._pin_name, self._oid, self._cycle_ticks)

    def _handle_shutdown(self):
        self._stop_event.set()

    def silence(self):
        if self._queue_out_cmd is None or self._mcu is None:
            return
        clock = self._mcu.print_time_to_clock(
            self._mcu.estimated_print_time(self.reactor.monotonic()) + 0.05)
        self._queue_out_cmd.send([self._oid, clock, 0])

    def play_notes(self, notes, stop_event, barrier=None):
        """Render notes and feed toggles to the MCU `window` seconds ahead
        of real playback time, refilling every feed_interval."""
        try:
            if self._queue_out_cmd is None or self._mcu is None:
                return
            toggles = _notes_to_toggles(notes, self._volume)
            if barrier:
                barrier.wait()
            playback_start = self.reactor.monotonic()
            print_time0 = self._mcu.estimated_print_time(playback_start) \
                          + self._window
            idx = 0
            total = len(toggles)
            while idx < total and not stop_event.is_set():
                elapsed = self.reactor.monotonic() - playback_start
                horizon = elapsed + self._window
                while idx < total and toggles[idx][0] <= horizon:
                    abs_t, level = toggles[idx]
                    clock = self._mcu.print_time_to_clock(print_time0 + abs_t)
                    on_ticks = self._cycle_ticks if level else 0
                    self._queue_out_cmd.send([self._oid, clock, on_ticks])
                    idx += 1
                if idx >= total:
                    break
                time.sleep(self._feed_interval)
            logging.info("BUZZER2 %s: %s (queued %d/%d toggles)",
                        self._oid,
                        "stopped" if stop_event.is_set() else "finished",
                        idx, total)
        except Exception as e:
            logging.exception("BUZZER2 %s: exception: %s", self._oid, e)

    def start_thread(self, notes, stop_event=None, barrier=None):
        if stop_event is None:
            stop_event = self._stop_event
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self.play_notes,
            args=(notes, stop_event, barrier),
            daemon=True)
        self._thread.start()
        return self._thread

    def stop(self):
        # Already-queued toggles within the lookahead window can't be
        # cancelled — they'll keep firing for up to `window` seconds.
        self._stop_event.set()
        self.silence()

    # --- gcode commands (only used when this is a plain [buzzer2] section) ---

    def cmd_BEEP(self, gcmd):
        freq = gcmd.get_int('FREQ',   1000, minval=20,   maxval=20000)
        dur  = gcmd.get_int('DUR',    200,  minval=1,    maxval=10000)
        vol  = gcmd.get_float('VOLUME', self._volume, minval=0.01, maxval=0.5)
        self._volume = vol
        self.start_thread([(freq, dur * 0.9, dur * 0.1)])

    def cmd_SET_VOLUME(self, gcmd):
        self._volume = gcmd.get_float('VOLUME', 0.5, minval=0.01, maxval=0.5)
        gcmd.respond_info("Buzzer volume: %.2f" % self._volume)

    def cmd_PLAY_SONG(self, gcmd):
        name = gcmd.get('SONG', '').lower()
        if name not in self._songs:
            raise gcmd.error("Unknown song '%s'. Use LIST_SONGS_V2." % name)
        notes = self._songs[name]()
        self.start_thread(notes)
        gcmd.respond_info("Playing: %s (%d notes)" % (name, len(notes)))

    def cmd_STOP_SONG(self, gcmd):
        self.stop()
        gcmd.respond_info("Stopped")

    def cmd_LIST_SONGS(self, gcmd):
        builtin = sorted(k for k in self._songs if k in SONGS)
        midi    = sorted(k for k in self._songs if k not in SONGS)
        msg = "Built-in: %s" % ", ".join(builtin)
        if midi:
            msg += "\nMIDI: %s" % ", ".join(midi)
        gcmd.respond_info(msg)

# ---------------------------------------------------------------------------
# Klipper load hooks
# ---------------------------------------------------------------------------

def load_config(config):
    return BuzzerPin2(config)

def load_config_prefix(config):
    return BuzzerPin2(config)
