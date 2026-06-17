# buzzer.py - Klipper extra for buzzer song playback
# Place in ~/klipper/klippy/extras/buzzer.py
#
# Config:
#   [buzzer]
#   pin: PB13
#   #volume: 0.5
#   #song_dir: ~/printer_data/config/songs
#
# Commands:
#   BEEP [FREQ=1000] [DUR=200] [VOLUME=0.5]
#   PLAY_SONG SONG=<name>
#   STOP_SONG
#   SET_VOLUME VOLUME=0.5
#   LIST_SONGS

import threading
import time
import logging
import os

# ---------------------------------------------------------------------------
# Song library  -- (freq_hz, play_ms, rest_ms)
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
# MIDI loader
# ---------------------------------------------------------------------------

def _midi_note_to_hz(note):
    """Convert MIDI note number to frequency in Hz."""
    return 440.0 * (2.0 ** ((note - 69) / 12.0))

def _load_midi(path, gap=0.08):
    """
    Load a MIDI file and return a list of (freq_hz, play_ms, rest_ms) tuples.
    Picks the track with the most note events as the melody track.
    For simultaneous notes (chords), plays the highest pitch.
    """
    try:
        import mido
    except ImportError:
        raise RuntimeError(
            "mido not installed. Run: pip install mido --break-system-packages")

    mid = mido.MidiFile(path)

    # Find tempo (default 120 BPM = 500000 us/beat)
    tempo = 500000
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'set_tempo':
                tempo = msg.tempo
                break

    ticks_per_beat = mid.ticks_per_beat

    def ticks_to_ms(ticks):
        return (ticks * tempo) / (ticks_per_beat * 1000.0)

    # Merge all tracks into a flat event list with absolute times
    # Pick track with most note_on events as melody, fall back to merged
    best_track = None
    best_count = 0
    for track in mid.tracks:
        count = sum(1 for m in track if m.type == 'note_on' and m.velocity > 0)
        if count > best_count:
            best_count = count
            best_track = track

    if best_track is None:
        raise RuntimeError("No note events found in MIDI file")

    # Build absolute-time event list from best track
    events = []  # (abs_tick, note, velocity)
    abs_tick = 0
    for msg in best_track:
        abs_tick += msg.time
        if msg.type == 'set_tempo':
            tempo = msg.tempo
        if msg.type == 'note_on' and msg.velocity > 0:
            events.append((abs_tick, msg.note, msg.velocity, 'on'))
        elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
            events.append((abs_tick, msg.note, 0, 'off'))

    if not events:
        raise RuntimeError("No playable notes found in MIDI file")

    # Convert to (freq, play_ms, rest_ms) sequence
    # Track active notes at each moment, emit highest pitch
    notes_out = []
    active = {}  # note -> start_tick
    prev_tick = 0

    for (tick, note, vel, etype) in events:
        if etype == 'on':
            # Gap since last event
            gap_ticks = tick - prev_tick
            if gap_ticks > 0 and not active:
                # Silence period
                notes_out.append((0, ticks_to_ms(gap_ticks), 0))
            active[note] = tick
            prev_tick = tick
        elif etype == 'off' and note in active:
            start_tick = active.pop(note)
            dur_ticks  = tick - start_tick
            dur_ms     = ticks_to_ms(dur_ticks)
            if dur_ms > 5:  # skip tiny artifacts
                freq      = _midi_note_to_hz(note)
                play_ms   = dur_ms * (1.0 - gap)
                rest_ms   = dur_ms * gap
                notes_out.append((freq, play_ms, rest_ms))
            prev_tick = tick

    logging.info("BUZZER: loaded MIDI %s -> %d notes", path, len(notes_out))
    return notes_out

# ---------------------------------------------------------------------------
# Klipper extra
# ---------------------------------------------------------------------------

class Buzzer:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()

        ppins = self.printer.lookup_object('pins')
        self._mcu_pin = ppins.setup_pin('digital_out', config.get('pin'))
        self._mcu_pin.setup_max_duration(0.)
        self._mcu_pin.setup_start_value(0, 0)

        self._mcu           = None
        self._set_cycle_cmd = None
        self._queue_out_cmd = None
        self._mcu_freq      = None
        self._oid           = None

        self._stop_event = threading.Event()
        self._thread     = None
        self._volume     = config.getfloat("volume", 0.5, minval=0.01, maxval=0.5)

        # Song directory for MIDI files
        song_dir = config.get("song_dir",
                              os.path.expanduser("~/printer_data/config/songs"))
        self._song_dir = os.path.expanduser(song_dir)

        # Merged song registry: builtin + MIDI files found at startup
        self._songs = dict(SONGS)
        self._load_midi_songs()

        self.printer.register_event_handler("klippy:connect", self._handle_connect)
        self.printer.register_event_handler("klippy:shutdown", self._handle_shutdown)

        gcode = self.printer.lookup_object('gcode')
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

    def _load_midi_songs(self):
        """Scan song_dir for .mid files and register them as lazy loaders."""
        if not os.path.isdir(self._song_dir):
            logging.info("BUZZER: song_dir %s not found, skipping MIDI scan",
                         self._song_dir)
            return
        for fname in os.listdir(self._song_dir):
            if fname.lower().endswith('.mid') or fname.lower().endswith('.midi'):
                name = os.path.splitext(fname)[0].lower().replace(' ', '_')
                path = os.path.join(self._song_dir, fname)
                # Register a closure that loads on demand
                def make_loader(p):
                    def loader():
                        return _load_midi(p)
                    return loader
                self._songs[name] = make_loader(path)
                logging.info("BUZZER: registered MIDI song '%s' from %s", name, path)

    def _handle_connect(self):
        self._mcu      = self._mcu_pin.get_mcu()
        self._mcu_freq = self._mcu.get_constant_float('CLOCK_FREQ')
        self._oid      = self._mcu_pin._oid
        self._set_cycle_cmd = self._mcu.lookup_command(
            "set_digital_out_pwm_cycle oid=%c cycle_ticks=%u")
        self._queue_out_cmd = self._mcu.lookup_command(
            "queue_digital_out oid=%c clock=%u on_ticks=%u")
        logging.info("BUZZER: connected, oid=%s mcu_freq=%s songs=%s",
                     self._oid, self._mcu_freq, list(self._songs.keys()))

    def _get_clock(self, offset=0.010):
        curtime = self.reactor.monotonic()
        return self._mcu.print_time_to_clock(
            self._mcu.estimated_print_time(curtime) + offset)

    def _set_note(self, freq):
        if self._set_cycle_cmd is None:
            return
        if freq > 0:
            cycle_ticks = int(self._mcu_freq / freq)
            on_ticks    = int(cycle_ticks * self._volume)
            self._queue_out_cmd.send([self._oid, self._get_clock(), 0])
            time.sleep(0.025)
            self._set_cycle_cmd.send([self._oid, cycle_ticks])
            self._queue_out_cmd.send([self._oid, self._get_clock(), on_ticks])
        else:
            self._silence()

    def _silence(self):
        if self._queue_out_cmd is None:
            return
        self._queue_out_cmd.send([self._oid, self._get_clock(), 0])

    def _play_notes(self, notes):
        logging.info("BUZZER: playing %d notes", len(notes))
        try:
            for (freq, play_ms, rest_ms) in notes:
                if self._stop_event.is_set():
                    break
                self._set_note(freq)
                time.sleep(play_ms / 1000.0)
                if freq > 0:
                    self._silence()
                if rest_ms > 0 and not self._stop_event.is_set():
                    time.sleep(rest_ms / 1000.0)
            self._silence()
        except Exception as e:
            logging.exception("BUZZER: exception: %s", e)

    def _handle_shutdown(self):
        self._stop_event.set()

    def _start_thread(self, notes):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._play_notes, args=(notes,), daemon=True)
        self._thread.start()

    def cmd_BEEP(self, gcmd):
        freq = gcmd.get_int('FREQ',   1000, minval=20,   maxval=20000)
        dur  = gcmd.get_int('DUR',    200,  minval=1,    maxval=10000)
        vol  = gcmd.get_float('VOLUME', self._volume, minval=0.01, maxval=0.5)
        self._volume = vol
        self._start_thread([(freq, dur * 0.9, dur * 0.1)])

    def cmd_SET_VOLUME(self, gcmd):
        self._volume = gcmd.get_float('VOLUME', 0.5, minval=0.01, maxval=0.5)
        gcmd.respond_info("Buzzer volume: %.2f" % self._volume)

    def cmd_PLAY_SONG(self, gcmd):
        name = gcmd.get('SONG', '').lower()
        if name not in self._songs:
            raise gcmd.error("Unknown song '%s'. Use LIST_SONGS to see available." % name)
        notes = self._songs[name]()
        self._start_thread(notes)
        gcmd.respond_info("Playing: %s (%d notes)" % (name, len(notes)))

    def cmd_STOP_SONG(self, gcmd):
        self._stop_event.set()
        self._silence()
        gcmd.respond_info("Stopped")

    def cmd_LIST_SONGS(self, gcmd):
        builtin = [k for k in self._songs if k in SONGS]
        midi    = [k for k in self._songs if k not in SONGS]
        msg = "Built-in: %s" % ", ".join(sorted(builtin))
        if midi:
            msg += "\nMIDI: %s" % ", ".join(sorted(midi))
        gcmd.respond_info(msg)

def load_config(config):
    return Buzzer(config)