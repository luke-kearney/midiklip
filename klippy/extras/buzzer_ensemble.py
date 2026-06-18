# buzzer_ensemble.py - Klipper extra for dual buzzer MIDI ensemble
# Place in ~/klipper/klippy/extras/buzzer_ensemble.py
#
# Config (dual buzzer):
#   [buzzer_ensemble]
#   melody: melody
#   bass: bass          # optional — omit if only one buzzer
#   #song_dir: ~/printer_data/config/songs
#
# Config (single buzzer):
#   [buzzer_ensemble]
#   melody: melody
#   #song_dir: ~/printer_data/config/songs
#
# Commands:
#   PLAY_MIDI SONG=<name>
#   STOP_MIDI
#   LIST_MIDI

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
    # Replay events tracking the highest (dominant) active note at each moment.
    # Emit a segment whenever the dominant note changes.
    active    = set()
    segments  = []   # (start_tick, end_tick, note_or_None)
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
    """Return the first program number in a track, or None if absent."""
    for msg in track:
        if msg.type == 'program_change':
            return msg.program
    return None

def _load_midi_dual(path, gap=0.08, melody_program=None, bass_program=None):
    try:
        import mido
    except ImportError:
        raise RuntimeError(
            "mido not installed. Run: ~/klippy-env/bin/pip install mido")
    mid   = mido.MidiFile(path)
    tempo = _get_midi_tempo(mid)

    # Build scored list: (note_count, avg_pitch, program, track)
    scored = []
    for track in mid.tracks:
        notes = [m.note for m in track if m.type == 'note_on' and m.velocity > 0]
        if notes:
            program = _get_track_program(track)
            scored.append((len(notes), sum(notes) / len(notes), program, track))

    if not scored:
        raise RuntimeError("No note events found in MIDI file")

    if melody_program is not None or bass_program is not None:
        # Select tracks by MIDI program number
        def find_track(prog, fallback):
            matches = [t for (_, _, p, t) in scored if p == prog]
            if matches:
                return matches[0]
            available = sorted(set(p for (_, _, p, _) in scored))
            logging.warning("BUZZER_ENSEMBLE: program %d not found, "
                            "falling back to program %s", prog, available)
            return fallback
        heuristic_top = sorted(scored, key=lambda x: x[0], reverse=True)
        melody_track = find_track(melody_program, heuristic_top[0][3]) \
                       if melody_program is not None else heuristic_top[0][3]
        bass_track   = find_track(bass_program, heuristic_top[1][3] if len(heuristic_top) > 1 else None) \
                       if bass_program   is not None else None
    else:
        # Heuristic: top 2 by note count, assign by average pitch
        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:2]
        if len(top) == 1:
            melody_track, bass_track = top[0][3], None
        else:
            if top[0][1] >= top[1][1]:
                melody_track, bass_track = top[0][3], top[1][3]
            else:
                melody_track, bass_track = top[1][3], top[0][3]

    melody_notes = _track_to_notes(melody_track, mid.ticks_per_beat, tempo, gap)
    bass_notes   = _track_to_notes(bass_track,   mid.ticks_per_beat, tempo, gap) \
                   if bass_track else []
    logging.info("BUZZER_ENSEMBLE: melody %d notes, bass %d notes",
                 len(melody_notes), len(bass_notes))
    return melody_notes, bass_notes

class BuzzerEnsemble:
    def __init__(self, config):
        self.printer = config.get_printer()
        melody_name  = config.get('melody')
        bass_name    = config.get('bass', None)  # optional

        self._melody = self.printer.lookup_object('buzzer ' + melody_name)
        self._bass   = self.printer.lookup_object('buzzer ' + bass_name) \
                       if bass_name else None

        song_dir = config.get("song_dir",
                              os.path.expanduser("~/printer_data/config/songs"))
        self._song_dir        = os.path.expanduser(song_dir)
        self._melody_program  = config.getint("melody_program", None,
                                              minval=0, maxval=127)
        self._bass_program    = config.getint("bass_program",   None,
                                              minval=0, maxval=127)
        self._gap             = config.getfloat("gap", 0.08, minval=0.0, maxval=0.5)
        volume = config.getfloat("volume", None, minval=0.01, maxval=0.5)
        if volume is not None:
            self._melody._volume = volume
            if self._bass:
                self._bass._volume = volume
        self._midi_paths  = {}
        self._stop_event  = threading.Event()
        self._dual_thread = None
        self._load_midi_songs()

        gcode = self.printer.lookup_object('gcode')
        gcode.register_command('PLAY_MIDI', self.cmd_PLAY_MIDI,
            desc="PLAY_MIDI SONG=<name> [MELODY_PROG=N] [BASS_PROG=N] [MIRROR=1] [VOLUME=0.5] [GAP=0.08]")
        gcode.register_command('STOP_MIDI', self.cmd_STOP_MIDI,
            desc="Stop MIDI playback")
        gcode.register_command('LIST_MIDI', self.cmd_LIST_MIDI,
            desc="List available MIDI songs")
        gcode.register_command('DEBUG_MIDI', self.cmd_DEBUG_MIDI,
            desc="DEBUG_MIDI SONG=<name> — dump first 10 notes of each track")
        gcode.register_command('RELOAD_SONGS', self.cmd_RELOAD_SONGS,
            desc="Rescan song_dir for new MIDI files")
        gcode.register_command('PLAY_NOTE', self.cmd_PLAY_NOTE,
            desc="PLAY_NOTE NOTE=A4 [BUZZER=melody|bass] [DUR=200]")
        gcode.register_command('SET_MIDI_VOLUME', self.cmd_SET_VOLUME,
            desc="SET_MIDI_VOLUME VOLUME=0.1 — set volume on both buzzers")

    def _load_midi_songs(self):
        if not os.path.isdir(self._song_dir):
            logging.info("BUZZER_ENSEMBLE: song_dir %s not found", self._song_dir)
            return
        for fname in os.listdir(self._song_dir):
            if fname.lower().endswith(('.mid', '.midi')):
                name = os.path.splitext(fname)[0].lower().replace(' ', '_')
                self._midi_paths[name] = os.path.join(self._song_dir, fname)
                logging.info("BUZZER_ENSEMBLE: registered '%s'", name)

    def cmd_RELOAD_SONGS(self, gcmd):
        self._midi_paths.clear()
        self._load_midi_songs()
        gcmd.respond_info("Songs reloaded: %s"
                          % ", ".join(sorted(self._midi_paths)) or "(none)")

    def cmd_PLAY_NOTE(self, gcmd):
        note   = gcmd.get('NOTE', '').upper().replace('#', 'S')
        buzzer = gcmd.get('BUZZER', 'melody').lower()
        dur    = gcmd.get_int('DUR', 200, minval=1, maxval=10000)
        if note not in NOTE_FREQS:
            raise gcmd.error(
                "Unknown note '%s'. Use format like A4, CS3, DS5. "
                "Sharps: use S (CS4) not # (C#4)." % note)
        if buzzer == 'bass':
            pin = self._bass
            if pin is None:
                raise gcmd.error("No bass buzzer configured")
        else:
            pin = self._melody
        freq = NOTE_FREQS[note]
        pin.start_thread([(freq, dur * (1.0 - self._gap), dur * self._gap)])

    def cmd_SET_VOLUME(self, gcmd):
        volume = gcmd.get_float('VOLUME', 0.1, minval=0.01, maxval=0.5)
        self._melody._volume = volume
        if self._bass:
            self._bass._volume = volume
        gcmd.respond_info("Volume set to %.2f on both buzzers" % volume)

    def _load(self, name, melody_program, bass_program, gap=None):
        return _load_midi_dual(self._midi_paths[name],
                               melody_program=melody_program,
                               bass_program=bass_program,
                               gap=gap if gap is not None else self._gap)

    def _resolve_programs(self, gcmd):
        """Return (melody_program, bass_program) from command args or config."""
        mp = gcmd.get_int('MELODY_PROG', -1, minval=-1, maxval=127)
        bp = gcmd.get_int('BASS_PROG',   -1, minval=-1, maxval=127)
        return (mp if mp >= 0 else self._melody_program,
                bp if bp >= 0 else self._bass_program)

    def cmd_PLAY_MIDI(self, gcmd):
        name   = gcmd.get('SONG', '').lower()
        mirror = gcmd.get_int('MIRROR', 0, minval=0, maxval=1)
        volume = gcmd.get_float('VOLUME', None, minval=0.01, maxval=0.5)
        gap    = gcmd.get_float('GAP', self._gap, minval=0.0, maxval=0.5)
        if name not in self._midi_paths:
            raise gcmd.error(
                "Unknown MIDI song '%s'. Use LIST_MIDI." % name)

        if volume is not None:
            self._melody._volume = volume
            if self._bass:
                self._bass._volume = volume

        melody_program, bass_program = self._resolve_programs(gcmd)
        melody_notes, bass_notes = self._load(name, melody_program, bass_program, gap)

        self._stop_event.set()
        self._melody.stop()
        if self._bass:
            self._bass.stop()
        time.sleep(0.05)
        self._stop_event.clear()

        if self._bass and (mirror or bass_notes):
            b_notes = melody_notes if mirror else bass_notes
            self._start_dual_thread(melody_notes, b_notes)
            if mirror:
                gcmd.respond_info("Playing: %s  (mirrored, %d notes)"
                                  % (name, len(melody_notes)))
            else:
                gcmd.respond_info("Playing: %s  (melody %d, bass %d notes)"
                                  % (name, len(melody_notes), len(bass_notes)))
        else:
            self._melody.start_thread(melody_notes, self._stop_event)
            gcmd.respond_info("Playing: %s  (%d notes, single buzzer)"
                              % (name, len(melody_notes)))

    def _start_dual_thread(self, melody_notes, bass_notes):
        self._stop_event.set()
        if self._dual_thread and self._dual_thread.is_alive():
            self._dual_thread.join(timeout=1.0)
        self._stop_event.clear()
        self._dual_thread = threading.Thread(
            target=self._play_dual,
            args=(melody_notes, bass_notes),
            daemon=True)
        self._dual_thread.start()

    def _play_dual(self, melody_notes, bass_notes):
        # Build a merged event list: (abs_ms, pin, freq, 'on'|'off')
        events = []
        for pin, notes in ((self._melody, melody_notes), (self._bass, bass_notes)):
            t = 0.0
            for (freq, play_ms, rest_ms) in notes:
                events.append((t, pin, freq))
                t += play_ms
                events.append((t, pin, 0))
                t += rest_ms
        events.sort(key=lambda x: x[0])
        try:
            start = time.monotonic()
            for (t_ms, pin, freq) in events:
                if self._stop_event.is_set():
                    break
                sleep_for = start + t_ms / 1000.0 - time.monotonic()
                if sleep_for > 0:
                    time.sleep(sleep_for)
                if freq > 0:
                    pin.set_note(freq)
                else:
                    pin.silence()
        except Exception as e:
            logging.exception("BUZZER_ENSEMBLE: exception in dual playback: %s", e)
        finally:
            self._melody.silence()
            self._bass.silence()

    def cmd_STOP_MIDI(self, gcmd):
        self._stop_event.set()
        self._melody.stop()
        if self._bass:
            self._bass.stop()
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
        melody_program, bass_program = self._resolve_programs(gcmd)
        melody_notes, bass_notes = self._load(name, melody_program, bass_program)
        def fmt(notes):
            lines = []
            for (freq, play_ms, rest_ms) in notes[:10]:
                if freq == 0:
                    lines.append("  REST %.0fms" % (play_ms + rest_ms))
                else:
                    lines.append("  %.0fHz  play=%.0fms rest=%.0fms" % (freq, play_ms, rest_ms))
            return "\n".join(lines)
        gcmd.respond_info(
            "MELODY (%d notes total):\n%s\n\nBASS (%d notes total):\n%s"
            % (len(melody_notes), fmt(melody_notes), len(bass_notes), fmt(bass_notes))
        )

def load_config(config):
    return BuzzerEnsemble(config)