# buzzer.py - Klipper extra for PWM buzzer with song playback and MIDI support
# Place in ~/klipper/klippy/extras/buzzer.py
#
# Single buzzer config:
#   [buzzer]
#   pin: PB13
#   #volume: 0.5
#   #song_dir: ~/printer_data/config/songs
#
# Dual buzzer config:
#   [buzzer melody]
#   pin: PB13
#
#   [buzzer bass]
#   pin: PB14
#
#   [buzzer_ensemble]
#   melody: melody
#   bass: bass
#   #song_dir: ~/printer_data/config/songs
#
# Single buzzer commands:
#   BEEP [FREQ=1000] [DUR=200] [VOLUME=0.5]
#   PLAY_SONG SONG=<name>
#   STOP_SONG
#   SET_VOLUME VOLUME=0.5
#   LIST_SONGS
#
# Ensemble commands:
#   PLAY_MIDI SONG=<name>
#   STOP_MIDI
#   LIST_MIDI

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
            # Gap/rest before this note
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

def _load_midi_dual(path, gap=0.08):
    """
    Load MIDI, pick two busiest tracks.
    Returns (melody_notes, bass_notes).
    Higher average pitch = melody, lower = bass.
    If only one track has notes, bass gets an empty list.
    """
    try:
        import mido
    except ImportError:
        raise RuntimeError(
            "mido not installed. Run: ~/klippy-env/bin/pip install mido")

    mid   = mido.MidiFile(path)
    tempo = _get_midi_tempo(mid)

    # Score tracks by note count
    scored = []
    for track in mid.tracks:
        notes = [m.note for m in track if m.type == 'note_on' and m.velocity > 0]
        if notes:
            avg_pitch = sum(notes) / len(notes)
            scored.append((len(notes), avg_pitch, track))

    if not scored:
        raise RuntimeError("No note events found in MIDI file")

    # Sort by note count descending, take top 2
    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:2]

    if len(top) == 1:
        # Only one track — melody gets it, bass is empty
        melody_track = top[0][2]
        bass_track   = None
    else:
        # Assign by average pitch: higher = melody, lower = bass
        if top[0][1] >= top[1][1]:
            melody_track, bass_track = top[0][2], top[1][2]
        else:
            melody_track, bass_track = top[1][2], top[0][2]

    melody_notes = _track_to_notes(melody_track, mid.ticks_per_beat, tempo, gap)
    bass_notes   = _track_to_notes(bass_track,   mid.ticks_per_beat, tempo, gap) \
                   if bass_track else []

    logging.info("BUZZER: MIDI dual load — melody %d notes, bass %d notes",
                 len(melody_notes), len(bass_notes))
    return melody_notes, bass_notes

# ---------------------------------------------------------------------------
# BuzzerPin — low-level pin driver (one per physical buzzer)
# ---------------------------------------------------------------------------

class BuzzerPin:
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
        self._mcu_freq      = None
        self._oid           = None
        self._volume        = config.getfloat("volume", 0.5, minval=0.01, maxval=0.5)

        self._stop_event = threading.Event()
        self._thread     = None
        self._last_queue_send_time = 0.0

        self._songs = dict(SONGS)
        song_dir = config.get("song_dir",
                              os.path.expanduser("~/printer_data/config/songs"))
        self._song_dir = os.path.expanduser(song_dir)
        self._load_midi_songs()

        self.printer.register_event_handler("klippy:connect", self._handle_connect)
        self.printer.register_event_handler("klippy:shutdown", self._handle_shutdown)

        gcode = self.printer.lookup_object('gcode')
        # Only register these commands once (first instance wins)
        try:
            gcode.register_command('BEEP',       self.cmd_BEEP,
                desc="BEEP [FREQ=1000] [DUR=200] [VOLUME=0.5]")
            gcode.register_command('PLAY_SONG',  self.cmd_PLAY_SONG,
                desc="PLAY_SONG SONG=<name>")
            gcode.register_command('STOP_SONG',  self.cmd_STOP_SONG,
                desc="Stop currently playing song")
            gcode.register_command('SET_VOLUME', self.cmd_SET_VOLUME,
                desc="SET_VOLUME VOLUME=0.5")
            gcode.register_command('LIST_SONGS', self.cmd_LIST_SONGS,
                desc="List available songs")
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
        self._mcu_freq = self._mcu.get_constant_float('CLOCK_FREQ')
        self._oid      = self._mcu_pin._oid
        self._set_cycle_cmd = self._mcu.lookup_command(
            "set_digital_out_pwm_cycle oid=%c cycle_ticks=%u")
        self._queue_out_cmd = self._mcu.lookup_command(
            "queue_digital_out oid=%c clock=%u on_ticks=%u")
        logging.info("BUZZER %s: connected oid=%s", self._pin_name, self._oid)

    def _handle_shutdown(self):
        self._stop_event.set()

    def _get_clock(self, offset=0.010):
        curtime = self.reactor.monotonic()
        return self._mcu.print_time_to_clock(
            self._mcu.estimated_print_time(curtime) + offset)

    def set_note(self, freq):
        if self._set_cycle_cmd is None:
            return
        if freq > 0:
            cycle_ticks = int(self._mcu_freq / freq)
            on_ticks    = int(cycle_ticks * self._volume)
            # set_digital_out_pwm_cycle fails if a queue_digital_out is still
            # pending on the MCU (clock offset is 10ms), so wait out the gap.
            elapsed = time.monotonic() - self._last_queue_send_time
            if elapsed < 0.011:
                time.sleep(0.011 - elapsed)
            self._set_cycle_cmd.send([self._oid, cycle_ticks])
            self._queue_out_cmd.send([self._oid, self._get_clock(), on_ticks])
            self._last_queue_send_time = time.monotonic()
        else:
            self.silence()

    def silence(self):
        if self._queue_out_cmd is None:
            return
        self._queue_out_cmd.send([self._oid, self._get_clock(), 0])
        self._last_queue_send_time = time.monotonic()

    def play_notes(self, notes, stop_event, barrier=None):
        """Play note list. Optional barrier for synchronized start."""
        try:
            if barrier:
                logging.info("BUZZER %s: waiting at barrier", self._oid)
                barrier.wait()
                logging.info("BUZZER %s: barrier released, starting %d notes", self._oid, len(notes))
            start_time = time.monotonic()
            cursor_ms  = 0.0
            for i, (freq, play_ms, rest_ms) in enumerate(notes):
                if stop_event.is_set():
                    logging.info("BUZZER %s: stop_event set at note %d", self._oid, i)
                    break
                if i < 3:
                    logging.info("BUZZER %s: note %d freq=%.0f play=%.0f", self._oid, i, freq, play_ms)
                self.set_note(freq)
                cursor_ms += play_ms
                sleep_for = start_time + cursor_ms / 1000.0 - time.monotonic()
                if sleep_for > 0:
                    time.sleep(sleep_for)
                if freq > 0:
                    self.silence()
                cursor_ms += rest_ms
                if rest_ms > 0 and not stop_event.is_set():
                    sleep_for = start_time + cursor_ms / 1000.0 - time.monotonic()
                    if sleep_for > 0:
                        time.sleep(sleep_for)
            self.silence()
            logging.info("BUZZER %s: finished", self._oid)
        except Exception as e:
            logging.exception("BUZZER %s: exception: %s", self._oid, e)

    def start_thread(self, notes, stop_event=None, barrier=None):
        if stop_event is None:
            stop_event = self._stop_event
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._stop_event.clear()
        logging.info("BUZZER %s: starting thread %d notes stop_event_id=%s",
                     self._pin_name, len(notes), id(stop_event))
        self._thread = threading.Thread(
            target=self.play_notes,
            args=(notes, stop_event, barrier),
            daemon=True)
        self._thread.start()
        return self._thread

    def stop(self):
        self._stop_event.set()
        self.silence()

    # --- gcode commands (only used when this is a plain [buzzer] section) ---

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
            raise gcmd.error("Unknown song '%s'. Use LIST_SONGS." % name)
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
# BuzzerEnsemble — coordinates two BuzzerPin instances for dual MIDI playback
# ---------------------------------------------------------------------------

class BuzzerEnsemble:
    def __init__(self, config):
        self.printer  = config.get_printer()
        melody_name   = config.get('melody')
        bass_name     = config.get('bass')

        self._melody  = self.printer.lookup_object('buzzer ' + melody_name)
        self._bass    = self.printer.lookup_object('buzzer ' + bass_name)

        song_dir = config.get("song_dir",
                              os.path.expanduser("~/printer_data/config/songs"))
        self._song_dir = os.path.expanduser(song_dir)
        self._midi_songs = {}
        self._load_midi_songs()

        self._stop_event = threading.Event()

        gcode = self.printer.lookup_object('gcode')
        gcode.register_command('PLAY_MIDI', self.cmd_PLAY_MIDI,
            desc="PLAY_MIDI SONG=<name>  play MIDI on both buzzers")
        gcode.register_command('STOP_MIDI', self.cmd_STOP_MIDI,
            desc="Stop MIDI playback on both buzzers")
        gcode.register_command('LIST_MIDI', self.cmd_LIST_MIDI,
            desc="List available MIDI songs for ensemble playback")

    def _load_midi_songs(self):
        if not os.path.isdir(self._song_dir):
            logging.info("BUZZER_ENSEMBLE: song_dir %s not found", self._song_dir)
            return
        for fname in os.listdir(self._song_dir):
            if fname.lower().endswith(('.mid', '.midi')):
                name = os.path.splitext(fname)[0].lower().replace(' ', '_')
                path = os.path.join(self._song_dir, fname)
                def make_loader(p):
                    def loader():
                        return _load_midi_dual(p)
                    return loader
                self._midi_songs[name] = make_loader(path)
                logging.info("BUZZER_ENSEMBLE: registered '%s'", name)

    def cmd_PLAY_MIDI(self, gcmd):
        name = gcmd.get('SONG', '').lower()
        if name not in self._midi_songs:
            raise gcmd.error(
                "Unknown MIDI song '%s'. Use LIST_MIDI." % name)

        melody_notes, bass_notes = self._midi_songs[name]()

        # Stop anything currently playing
        self._stop_event.set()
        self._melody.stop()
        self._bass.stop()
        time.sleep(0.05)
        self._stop_event.clear()

        # Barrier ensures both threads start simultaneously
        barrier = threading.Barrier(2)

        self._melody.start_thread(melody_notes, self._stop_event, barrier)
        self._bass.start_thread(bass_notes,   self._stop_event, barrier)

        gcmd.respond_info(
            "Playing MIDI: %s  (melody %d notes, bass %d notes)"
            % (name, len(melody_notes), len(bass_notes)))

    def cmd_STOP_MIDI(self, gcmd):
        self._stop_event.set()
        self._melody.stop()
        self._bass.stop()
        gcmd.respond_info("MIDI stopped")

    def cmd_LIST_MIDI(self, gcmd):
        if self._midi_songs:
            gcmd.respond_info("MIDI songs: " + ", ".join(sorted(self._midi_songs)))
        else:
            gcmd.respond_info(
                "No MIDI files found in %s" % self._song_dir)

# ---------------------------------------------------------------------------
# Klipper load hooks
# ---------------------------------------------------------------------------

def load_config(config):
    return BuzzerPin(config)

def load_config_prefix(config):
    return BuzzerPin(config)

def load_config_ensemble(config):
    return BuzzerEnsemble(config)