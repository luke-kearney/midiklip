# midiklip2.py - Klipper extra for N-voice buzzer MIDI ensemble, using a
# rolling lookahead scheduler instead of midiklip.py's real-time pacing.
#
# Copyright (C) 2026  Luke Kearney
#
# This file may be distributed under the terms of the GNU GPLv3 license.
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Place in ~/klipper/klippy/extras/midiklip2.py
#
# Alongside variant of midiklip.py for A/B testing — pairs with buzzer2.py
# (not buzzer.py). Uses _V2-suffixed gcode commands and a [midiklip2]
# config section so both versions can be loaded and tested side by side.
# See buzzer2.py's header comment for why this scheduling approach exists
# and what the window/STOP_MIDI_V2 latency tradeoff is.
#
# Config: define any number of [buzzer2 name] sections (see buzzer2.py),
# each with a `program` set to the MIDI program number it should play.
# midiklip2 auto-discovers every buzzer2 with a program configured and
# uses it as a voice. buzzer2 sections must appear before [midiklip2] in
# the config file.
#
#   [buzzer2 lead]
#   pin: PB13
#   program: 0
#
#   [buzzer2 pad]
#   pin: PB14
#   program: 5
#
#   [midiklip2]
#   #song_dir: ~/printer_data/config/songs
#   #window: 0.75
#
# Commands:
#   PLAY_MIDI_V2 SONG=<name>
#   STOP_MIDI_V2
#   LIST_MIDI_V2

import threading
import time
import logging
import os

NOTE_FREQS = {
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

def _midi_note_to_hz(note):
    return 440.0 * (2.0 ** ((note - 69) / 12.0))

def _get_midi_tempo(mid):
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'set_tempo':
                return msg.tempo
    return 500000

def _track_to_notes(track, ticks_per_beat, tempo, gap=0.08):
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
    active    = set()
    segments  = []
    seg_start = 0
    seg_note  = None

    for (tick, note, etype, _cur_tempo) in events:
        if etype == 'on':
            active.add(note)
        else:
            active.discard(note)
        new_dominant = max(active) if active else None
        if new_dominant != seg_note:
            if tick > seg_start:
                segments.append((seg_start, tick, seg_note))
            seg_start = tick
            seg_note  = new_dominant

    notes_out = []
    for (start, end, note) in segments:
        dur_ms = ticks_to_ms(end - start)
        if dur_ms <= 5:
            continue
        if note is None:
            notes_out.append((0, dur_ms, 0))
        else:
            notes_out.append((_midi_note_to_hz(note),
                              dur_ms * (1.0 - gap), dur_ms * gap))
    return notes_out

def _get_track_program(track):
    for msg in track:
        if msg.type == 'program_change':
            return msg.program
    return None

def _load_midi_multi(path, voices, gap=0.08):
    """
    voices: list of (name, program) tuples.
    Returns dict: name -> notes list. A voice whose program doesn't match
    any track in this file gets an empty list.
    """
    try:
        import mido
    except ImportError:
        raise RuntimeError(
            "mido not installed. Run: ~/klippy-env/bin/pip install mido")

    mid   = mido.MidiFile(path)
    tempo = _get_midi_tempo(mid)

    tracks_info = []
    for track in mid.tracks:
        notes = [m.note for m in track if m.type == 'note_on' and m.velocity > 0]
        if notes:
            tracks_info.append((_get_track_program(track), track))

    if not tracks_info:
        raise RuntimeError("No note events found in MIDI file")

    used = set()
    result = {}
    for name, program in voices:
        track = None
        for idx, (prog, t) in enumerate(tracks_info):
            if idx in used:
                continue
            if prog == program:
                track = t
                used.add(idx)
                break
        if track is None:
            logging.warning("MIDIKLIP2: voice '%s' (program %s) has no "
                            "matching track in this file — staying silent",
                            name, program)
            result[name] = []
        else:
            result[name] = _track_to_notes(track, mid.ticks_per_beat, tempo, gap)

    logging.info("MIDIKLIP2: loaded — %s",
                 ", ".join("%s=%d notes" % (n, len(notes))
                           for n, notes in result.items()))
    return result

def _notes_to_toggles(notes, volume):
    """Render a note list into (abs_time_s, level_bool) toggle events."""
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

class Midiklip2:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()

        self._voices = {}  # name -> BuzzerPin2, only those with program set
        for full_name, obj in self.printer.lookup_objects(module='buzzer2'):
            if getattr(obj, 'program', None) is None:
                continue
            name = full_name.split(' ', 1)[1] if ' ' in full_name else full_name
            self._voices[name] = obj
        if not self._voices:
            raise config.error(
                "midiklip2: no [buzzer2 name] sections with `program` set "
                "were found. Define buzzer2 voices before [midiklip2].")

        song_dir = config.get("song_dir",
                              os.path.expanduser("~/printer_data/config/songs"))
        self._song_dir   = os.path.expanduser(song_dir)
        self._gap        = config.getfloat("gap", 0.08, minval=0.0, maxval=0.5)
        self._window     = config.getfloat("window", 0.75, minval=0.1, maxval=3.0)
        self._feed_interval = config.getfloat("feed_interval", 0.1,
                                              minval=0.01, maxval=1.0)
        volume = config.getfloat("volume", None, minval=0.01, maxval=0.5)
        if volume is not None:
            for pin in self._voices.values():
                pin._volume = volume
        self._midi_paths = {}
        self._stop_event = threading.Event()
        self._play_thread = None
        self._load_midi_songs()

        gcode = self.printer.lookup_object('gcode')
        gcode.register_command('PLAY_MIDI_V2', self.cmd_PLAY_MIDI,
            desc="PLAY_MIDI_V2 SONG=<name> [MIRROR=1] [VOLUME=0.5] [GAP=0.08]")
        gcode.register_command('STOP_MIDI_V2', self.cmd_STOP_MIDI,
            desc="Stop MIDI playback (V2)")
        gcode.register_command('LIST_MIDI_V2', self.cmd_LIST_MIDI,
            desc="List available MIDI songs (V2)")
        gcode.register_command('DEBUG_MIDI_V2', self.cmd_DEBUG_MIDI,
            desc="DEBUG_MIDI_V2 SONG=<name> — dump first 10 notes of each voice")
        gcode.register_command('RELOAD_SONGS_V2', self.cmd_RELOAD_SONGS,
            desc="Rescan song_dir for new MIDI files (V2)")
        gcode.register_command('PLAY_NOTE_V2', self.cmd_PLAY_NOTE,
            desc="PLAY_NOTE_V2 NOTE=A4 BUZZER=<name> [DUR=200]")
        gcode.register_command('SET_MIDI_VOLUME_V2', self.cmd_SET_VOLUME,
            desc="SET_MIDI_VOLUME_V2 VOLUME=0.1 — set volume on all voices")

    def _load_midi_songs(self):
        if not os.path.isdir(self._song_dir):
            logging.info("MIDIKLIP2: song_dir %s not found", self._song_dir)
            return
        for fname in os.listdir(self._song_dir):
            if fname.lower().endswith(('.mid', '.midi')):
                name = os.path.splitext(fname)[0].lower().replace(' ', '_')
                self._midi_paths[name] = os.path.join(self._song_dir, fname)
                logging.info("MIDIKLIP2: registered '%s'", name)

    def cmd_RELOAD_SONGS(self, gcmd):
        self._midi_paths.clear()
        self._load_midi_songs()
        gcmd.respond_info("Songs reloaded: %s"
                          % (", ".join(sorted(self._midi_paths)) or "(none)"))

    def cmd_PLAY_NOTE(self, gcmd):
        note   = gcmd.get('NOTE', '').upper().replace('#', 'S')
        buzzer = gcmd.get('BUZZER')
        dur    = gcmd.get_int('DUR', 200, minval=1, maxval=10000)
        if note not in NOTE_FREQS:
            raise gcmd.error(
                "Unknown note '%s'. Use format like A4, CS3, DS5. "
                "Sharps: use S (CS4) not # (C#4)." % note)
        pin = self._voices.get(buzzer)
        if pin is None:
            raise gcmd.error(
                "Unknown buzzer '%s'. Configured voices: %s"
                % (buzzer, ", ".join(sorted(self._voices)) or "(none)"))
        freq = NOTE_FREQS[note]
        pin.start_thread([(freq, dur * (1.0 - self._gap), dur * self._gap)])

    def cmd_SET_VOLUME(self, gcmd):
        volume = gcmd.get_float('VOLUME', 0.1, minval=0.01, maxval=0.5)
        for pin in self._voices.values():
            pin._volume = volume
        gcmd.respond_info("Volume set to %.2f on all voices" % volume)

    def _load(self, name, gap=None):
        voices = [(n, pin.program) for n, pin in self._voices.items()]
        return _load_midi_multi(self._midi_paths[name], voices,
                                gap=gap if gap is not None else self._gap)

    def cmd_PLAY_MIDI(self, gcmd):
        name   = gcmd.get('SONG', '').lower()
        mirror = gcmd.get_int('MIRROR', 0, minval=0, maxval=1)
        volume = gcmd.get_float('VOLUME', None, minval=0.01, maxval=0.5)
        gap    = gcmd.get_float('GAP', self._gap, minval=0.0, maxval=0.5)
        if name not in self._midi_paths:
            raise gcmd.error(
                "Unknown MIDI song '%s'. Use LIST_MIDI_V2." % name)

        if volume is not None:
            for pin in self._voices.values():
                pin._volume = volume

        notes_by_voice = self._load(name, gap)

        if mirror:
            lead_notes = next(iter(notes_by_voice.values()), [])
            notes_by_voice = {n: lead_notes for n in notes_by_voice}

        self._stop_event.set()
        for pin in self._voices.values():
            pin.stop()
        time.sleep(0.05)
        self._stop_event.clear()

        toggles_by_voice = {n: _notes_to_toggles(notes, self._voices[n]._volume)
                            for n, notes in notes_by_voice.items()}
        self._start_play_thread(toggles_by_voice)

        if mirror:
            gcmd.respond_info("Playing: %s  (mirrored, %d notes, %d voices)"
                              % (name, len(lead_notes), len(notes_by_voice)))
        else:
            gcmd.respond_info("Playing: %s  (%s)" % (name,
                ", ".join("%s=%d" % (n, len(notes))
                          for n, notes in notes_by_voice.items())))

    def _start_play_thread(self, toggles_by_voice):
        self._stop_event.set()
        if self._play_thread and self._play_thread.is_alive():
            self._play_thread.join(timeout=1.0)
        self._stop_event.clear()
        self._play_thread = threading.Thread(
            target=self._play_voices,
            args=(toggles_by_voice,),
            daemon=True)
        self._play_thread.start()

    def _play_voices(self, toggles_by_voice):
        try:
            playback_start = self.reactor.monotonic()
            print_time0 = {}
            idx = {}
            total = {}
            for name in toggles_by_voice:
                pin = self._voices[name]
                print_time0[name] = pin._mcu.estimated_print_time(playback_start) \
                                    + self._window
                idx[name] = 0
                total[name] = len(toggles_by_voice[name])

            while not self._stop_event.is_set() and \
                  any(idx[n] < total[n] for n in toggles_by_voice):
                elapsed = self.reactor.monotonic() - playback_start
                horizon = elapsed + self._window
                for name, toggles in toggles_by_voice.items():
                    pin = self._voices[name]
                    while idx[name] < total[name] and toggles[idx[name]][0] <= horizon:
                        abs_t, level = toggles[idx[name]]
                        clock = pin._mcu.print_time_to_clock(print_time0[name] + abs_t)
                        on_ticks = pin._cycle_ticks if level else 0
                        pin._queue_out_cmd.send([pin._oid, clock, on_ticks])
                        idx[name] += 1
                time.sleep(self._feed_interval)
        except Exception as e:
            logging.exception("MIDIKLIP2: exception in playback: %s", e)
        finally:
            for pin in self._voices.values():
                pin.silence()

    def cmd_STOP_MIDI(self, gcmd):
        self._stop_event.set()
        for pin in self._voices.values():
            pin.stop()
        gcmd.respond_info("Stopped")

    def cmd_LIST_MIDI(self, gcmd):
        if self._midi_paths:
            gcmd.respond_info("MIDI songs: " + ", ".join(sorted(self._midi_paths)))
        else:
            gcmd.respond_info("No MIDI files found in %s" % self._song_dir)

    def cmd_DEBUG_MIDI(self, gcmd):
        name = gcmd.get('SONG', '').lower()
        if name not in self._midi_paths:
            raise gcmd.error("Unknown song '%s'" % name)
        notes_by_voice = self._load(name)
        def fmt(notes):
            lines = []
            for (freq, play_ms, rest_ms) in notes[:10]:
                if freq == 0:
                    lines.append("  REST %.0fms" % (play_ms + rest_ms))
                else:
                    lines.append("  %.0fHz  play=%.0fms rest=%.0fms" % (freq, play_ms, rest_ms))
            return "\n".join(lines)
        msg = "\n\n".join(
            "%s (program %s, %d notes total):\n%s"
            % (n, self._voices[n].program, len(notes), fmt(notes))
            for n, notes in notes_by_voice.items())
        gcmd.respond_info(msg)

def load_config(config):
    return Midiklip2(config)
