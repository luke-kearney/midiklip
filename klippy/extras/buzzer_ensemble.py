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
    notes_out = []
    active = {}
    prev_end_tick = 0
    for (tick, note, etype, cur_tempo) in events:
        if etype == 'on':
            active[note] = (tick, cur_tempo)
        elif etype == 'off' and note in active:
            start_tick, _ = active.pop(note)
            if start_tick > prev_end_tick:
                notes_out.append((0, ticks_to_ms(start_tick - prev_end_tick), 0))
            dur_ms = ticks_to_ms(tick - start_tick)
            if dur_ms > 5:
                notes_out.append((_midi_note_to_hz(note),
                                  dur_ms * (1.0 - gap), dur_ms * gap))
            prev_end_tick = tick
    return notes_out

def _load_midi_dual(path, gap=0.08):
    try:
        import mido
    except ImportError:
        raise RuntimeError(
            "mido not installed. Run: ~/klippy-env/bin/pip install mido")
    mid   = mido.MidiFile(path)
    tempo = _get_midi_tempo(mid)
    scored = []
    for track in mid.tracks:
        notes = [m.note for m in track if m.type == 'note_on' and m.velocity > 0]
        if notes:
            scored.append((len(notes), sum(notes) / len(notes), track))
    if not scored:
        raise RuntimeError("No note events found in MIDI file")
    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:2]
    if len(top) == 1:
        melody_track, bass_track = top[0][2], None
    else:
        if top[0][1] >= top[1][1]:
            melody_track, bass_track = top[0][2], top[1][2]
        else:
            melody_track, bass_track = top[1][2], top[0][2]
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
        self._song_dir   = os.path.expanduser(song_dir)
        self._midi_songs = {}
        self._stop_event = threading.Event()
        self._load_midi_songs()

        gcode = self.printer.lookup_object('gcode')
        gcode.register_command('PLAY_MIDI', self.cmd_PLAY_MIDI,
            desc="PLAY_MIDI SONG=<name>")
        gcode.register_command('STOP_MIDI', self.cmd_STOP_MIDI,
            desc="Stop MIDI playback")
        gcode.register_command('LIST_MIDI', self.cmd_LIST_MIDI,
            desc="List available MIDI songs")
        gcode.register_command('DEBUG_MIDI', self.cmd_DEBUG_MIDI,
            desc="DEBUG_MIDI SONG=<name> — dump first 10 notes of each track")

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
        name   = gcmd.get('SONG', '').lower()
        mirror = gcmd.get_int('MIRROR', 0, minval=0, maxval=1)
        if name not in self._midi_songs:
            raise gcmd.error(
                "Unknown MIDI song '%s'. Use LIST_MIDI." % name)

        melody_notes, bass_notes = self._midi_songs[name]()

        self._stop_event.set()
        self._melody.stop()
        if self._bass:
            self._bass.stop()
        time.sleep(0.05)
        self._stop_event.clear()

        if self._bass and mirror:
            barrier = threading.Barrier(2)
            self._melody.start_thread(melody_notes, self._stop_event, barrier)
            self._bass.start_thread(melody_notes,   self._stop_event, barrier)
            gcmd.respond_info(
                "Playing: %s  (mirrored, %d notes)"
                % (name, len(melody_notes)))
        elif self._bass and bass_notes:
            barrier = threading.Barrier(2)
            self._melody.start_thread(melody_notes, self._stop_event, barrier)
            self._bass.start_thread(bass_notes,     self._stop_event, barrier)
            gcmd.respond_info(
                "Playing: %s  (melody %d, bass %d notes)"
                % (name, len(melody_notes), len(bass_notes)))
        else:
            # Single buzzer — just play melody
            self._melody.start_thread(melody_notes, self._stop_event)
            gcmd.respond_info(
                "Playing: %s  (%d notes, single buzzer)"
                % (name, len(melody_notes)))

    def cmd_STOP_MIDI(self, gcmd):
        self._stop_event.set()
        self._melody.stop()
        if self._bass:
            self._bass.stop()
        gcmd.respond_info("Stopped")

    def cmd_LIST_MIDI(self, gcmd):
        if self._midi_songs:
            gcmd.respond_info("MIDI songs: " + ", ".join(sorted(self._midi_songs)))
        else:
            gcmd.respond_info("No MIDI files found in %s" % self._song_dir)

    def cmd_DEBUG_MIDI(self, gcmd):
        name = gcmd.get('SONG', '').lower()
        if name not in self._midi_songs:
            raise gcmd.error("Unknown song '%s'" % name)
        melody_notes, bass_notes = self._midi_songs[name]()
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