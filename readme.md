# midiklip

Klipper extras for playing music through passive PWM buzzers on a 3D printer. Supports single buzzer beeps and built-in songs, or dual buzzer MIDI playback with melody and bass tracks playing simultaneously and in sync.

---

## Hardware

Connect one or two passive piezo buzzers to free GPIO pins on your printer MCU. **Passive buzzers only** — active buzzers ignore PWM frequency and won't work.

---

## Installation

```bash
cp klippy/extras/buzzer.py ~/klipper/klippy/extras/
cp klippy/extras/buzzer_ensemble.py ~/klipper/klippy/extras/
~/klippy-env/bin/pip install mido
```

Add config to `printer.cfg` and restart Klipper.

---

## Configuration

### Single buzzer

```ini
[buzzer]
pin: PB13
volume: 0.5          # 0.01–0.5
song_dir: ~/printer_data/config/songs
```

### Dual buzzer

```ini
[buzzer melody]
pin: PB13
volume: 0.1

[buzzer bass]
pin: PB14
volume: 0.1

[buzzer_ensemble]
melody: melody
bass: bass
song_dir: ~/printer_data/config/songs
volume: 0.1          # overrides both buzzer volumes if set
gap: 0.08            # silence between notes as fraction of note duration (0.0–0.5)
melody_program: 0    # MIDI program number for melody track (optional)
bass_program: 5      # MIDI program number for bass track (optional)
```

### Auto-play on startup

```ini
[delayed_gcode startup_tune]
initial_duration: 2
gcode:
    PLAY_SONG SONG=nokia
```

The 2 second delay gives the MCU time to connect.

---

## Commands

### Single buzzer

| Command | Description |
|---------|-------------|
| `BEEP [FREQ=1000] [DUR=200] [VOLUME=0.5]` | Play a single tone |
| `PLAY_SONG SONG=<name>` | Play a built-in or MIDI song |
| `STOP_SONG` | Stop playback |
| `SET_VOLUME VOLUME=0.3` | Set volume (melody buzzer only) |
| `LIST_SONGS` | List available songs |

Built-in songs: `doom`, `mario`, `imperial`, `zelda`, `nokia`

### Ensemble (dual buzzer)

| Command | Description |
|---------|-------------|
| `PLAY_MIDI SONG=<name> [options]` | Play MIDI on both buzzers |
| `STOP_MIDI` | Stop MIDI playback |
| `LIST_MIDI` | List available MIDI songs |
| `SET_MIDI_VOLUME VOLUME=0.1` | Set volume on both buzzers |
| `PLAY_NOTE NOTE=A4 [BUZZER=melody\|bass] [DUR=200]` | Play a single note |
| `DEBUG_MIDI SONG=<name> [MELODY_PROG=N] [BASS_PROG=N]` | Show first 10 notes of each track |
| `RELOAD_SONGS` | Rescan song directory without restarting Klipper |

#### PLAY_MIDI options

| Option | Description |
|--------|-------------|
| `SONG=<name>` | Song name (filename without extension, spaces → underscores) |
| `MELODY_PROG=N` | Override melody track by MIDI program number |
| `BASS_PROG=N` | Override bass track by MIDI program number |
| `MIRROR=1` | Play melody track on both buzzers in unison |
| `VOLUME=0.1` | Set volume before playing |
| `GAP=0.08` | Silence fraction between notes — increase to reduce harshness |

---

## MIDI files

Drop `.mid` or `.midi` files into `song_dir`. Filenames become song names — spaces replaced with underscores, lowercased:

`billie-jean.mid` → `PLAY_MIDI SONG=billie_jean`

Use `RELOAD_SONGS` to pick up new files without restarting Klipper.

### Track selection

By default the two tracks with the most notes are selected, then assigned by average pitch (higher = melody, lower = bass). Override with `melody_program` / `bass_program` in config or `MELODY_PROG` / `BASS_PROG` per command.

Polyphonic tracks are rendered monophonically — when multiple notes sound simultaneously the highest pitch wins.

### Identifying tracks in a MIDI file

```bash
~/klippy-env/bin/python - <<'EOF'
import mido, sys
mid = mido.MidiFile(sys.argv[1])
for i, t in enumerate(mid.tracks):
    progs = [m.program for m in t if m.type == 'program_change']
    notes = sum(1 for m in t if m.type == 'note_on' and m.velocity > 0)
    print(f"Track {i}: {t.name!r}  program={progs}  notes={notes}")
EOF ~/printer_data/config/songs/mysong.mid
```

Common MIDI program numbers:

| Program | Instrument |
|---------|-----------|
| 0 | Acoustic Grand Piano |
| 4 | Electric Piano 1 |
| 5 | Electric Piano 2 |
| 25 | Acoustic Guitar |
| 33 | Electric Bass |
| 40 | Violin |

---

## Toolhead choreography

`PLAY_MIDI` and `PLAY_SONG` are non-blocking — music starts on a background thread and the macro continues immediately. Use `M400` to wait for the toolhead to arrive before starting music, and `G4 P<ms>` for timed delays.

Speed formula: `F = (distance_mm / seconds) * 60`

```ini
[gcode_macro DANCE]
gcode:
    G90
    G1 X50 Y50 F3000    ; move to start position
    M400                ; wait until position reached
    PLAY_MIDI SONG=billie_jean
    G4 P4000            ; wait 4 seconds (intro)
    G1 X100 F1500       ; slide right over 4s
    G4 P4000
    G1 X0 F1500         ; slide left over 4s
    STOP_MIDI
```

Note: G-code and audio timing run independently. They stay close for short choreography but will drift over a full song.

---

## Writing songs in Python

Songs can be hardcoded directly in `buzzer.py` as Python functions returning a list of `(freq_hz, play_ms, rest_ms)` tuples.

### Using the _song() helper

```python
def _build_mysong():
    raw = [
        ("E5", 8), ("D5", 8), ("C5", 4), ("R", 4),
    ]
    return _song(120, raw, N)

SONGS["mysong"] = _build_mysong
```

```python
_song(tempo, raw_notes, note_map, gap=0.08)
```

| Parameter | Description |
|-----------|-------------|
| `tempo` | BPM |
| `raw_notes` | List of `(note_name, divider)` tuples |
| `note_map` | Use the global `N` dict |
| `gap` | Silence fraction between notes (default 0.08) |

### Note names

Format: `NOTE + OCTAVE` — e.g. `E5`, `C4`, `AS3`

- Natural notes: `C D E F G A B`
- Sharps (append S): `CS DS FS GS AS`
- No flats — use enharmonic sharp (Bb = AS, Eb = DS)
- Rest: `R`
- Octaves: 2–6

### Dividers

| Divider | Note | At 120 BPM |
|---------|------|-----------|
| `1` | Whole | 2000ms |
| `2` | Half | 1000ms |
| `4` | Quarter | 500ms |
| `8` | Eighth | 250ms |
| `16` | Sixteenth | 125ms |
| `-4` | Dotted quarter | 750ms |
| `-8` | Dotted eighth | 375ms |

Negative divider = dotted note (1.5× duration).

### Raw tuples (no helper)

```python
def _build_mysong():
    return [
        (440, 200, 20),   # A4, 200ms note, 20ms gap
        (494, 200, 20),   # B4
        (523, 400, 40),   # C5 held longer
        (0,   200,  0),   # rest 200ms
    ]
```

---

## Timing limits

Both buzzer tracks are driven from a single thread with a merged event timeline — no inter-thread drift. Absolute wall-clock timing self-corrects sleep inaccuracy between notes.

At 150 BPM:
| Note | Duration | Works? |
|------|----------|--------|
| 8th | 200ms | ✓ |
| 16th | 100ms | ✓ |
| 32nd | 50ms | ✓ |
| 64th | 25ms | marginal |

---

## Tips

- Sweet spot for melody is C4–C6 (262–1047 Hz) — buzzers get harsh below C4 and shrill above C6
- Increase `gap` (try 0.1–0.25) if playback sounds harsh or buzzy
- Short punchy songs work better than long melodic ones on a piezo
- Use `DEBUG_MIDI` to inspect what notes are being assigned to each buzzer before playing
- If a MIDI sounds wrong, the track selection heuristic may be picking the wrong tracks — use `MELODY_PROG` / `BASS_PROG` to specify explicitly
