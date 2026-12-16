# midiklip

Klipper extras for playing music through passive PWM buzzers on a 3D printer. Supports single buzzer beeps and built-in songs, or multi-voice MIDI ensemble playback across any number of buzzers, each assigned a MIDI program/track, playing simultaneously and in sync.

> ⚠️ **Use at your own risk.** midiklip is a hobby project provided as is,
> with no warranty and no guarantee of support. It runs inside Klipper and
> schedules commands on your printer's MCU: a timing fault can trigger an MCU
> shutdown (for example `Timer too close`), which stops the printer and ends
> any print in progress. Test songs while the printer is idle before using
> them during a print. The author accepts no responsibility for failed
> prints, damage to hardware, or any other loss. See [LICENSE](LICENSE).

**Status:** Maintained, not actively developed. It's been running on my
printer **since mid-2026** and does what I need. Bug reports and PRs are
welcome; new features depend on interest.

---

## Hardware

Connect one or more passive piezo buzzers to free GPIO pins on your printer MCU. **Passive buzzers only** — active buzzers ignore PWM frequency and won't work.

---

## Installation

```bash
cp klippy/extras/buzzer.py ~/klipper/klippy/extras/
cp klippy/extras/midiklip.py ~/klipper/klippy/extras/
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
schedule_offset_idle: 0.01      # used when no print is running
schedule_offset_printing: 0.03  # used while print_stats reports "printing"
#schedule_offset: 0.03          # uncomment to force one fixed value always
```

`schedule_offset_*` controls how far in the future each note's MCU command
is scheduled. By default this is dynamic — Klipper's `print_stats.state` is
checked on every note, so a buzzer uses the smaller `schedule_offset_idle`
margin (faster notes) when you're testing songs at the console with nothing
printing, and the larger `schedule_offset_printing` margin (more resilient
to host CPU jitter from active print motion) once a print starts. Set
`schedule_offset` explicitly to disable this and use one fixed value at all
times (matches the old behavior).

If you see `MCU 'mcu' shutdown: Timer too close` while playing a
song, the host was too slow getting a command to the MCU before its
scheduled time — raise this value (try 0.05–0.1) to give more buffer.

### Multi-voice ensemble

Define any number of `[buzzer name]` sections, each with a `program` (MIDI
program number) for the track it should play. `midiklip` auto-discovers
every buzzer with a `program` set and uses it as a voice — 2, 3, or more.
Buzzer sections must appear **before** `[midiklip]` in the config file.

```ini
[buzzer lead]
pin: PB13
volume: 0.1
program: 0           # MIDI program number this voice plays

[buzzer pad]
pin: PB14
volume: 0.1
program: 5

[buzzer bass]
pin: PB15
volume: 0.1
program: 33

[midiklip]
song_dir: ~/printer_data/config/songs
volume: 0.1          # overrides all voice volumes if set
gap: 0.08            # silence between notes as fraction of note duration (0.0–0.5)
```

If a song's MIDI file has no track matching a voice's `program`, that
voice just stays silent for that song — other voices still play.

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

### Ensemble (midiklip)

| Command | Description |
|---------|-------------|
| `PLAY_MIDI SONG=<name> [options]` | Play MIDI across all configured voices |
| `STOP_MIDI` | Stop MIDI playback |
| `LIST_MIDI` | List available MIDI songs |
| `SET_MIDI_VOLUME VOLUME=0.1` | Set volume on all voices |
| `PLAY_NOTE NOTE=A4 BUZZER=<name> [DUR=200]` | Play a single note on one voice |
| `DEBUG_MIDI SONG=<name>` | Show first 10 notes assigned to each voice |
| `RELOAD_SONGS` | Rescan song directory without restarting Klipper |

#### PLAY_MIDI options

| Option | Description |
|--------|-------------|
| `SONG=<name>` | Song name (filename without extension, spaces → underscores) |
| `MIRROR=1` | Play the same track on every voice in unison |
| `VOLUME=0.1` | Set volume before playing |
| `GAP=0.08` | Silence fraction between notes — increase to reduce harshness |

Each voice's track is selected by matching its `program` config value
against the MIDI file's track program numbers — set `program` per
`[buzzer name]` section, not per `PLAY_MIDI` call.

---

## MIDI files

Drop `.mid` or `.midi` files into `song_dir`. Filenames become song names — spaces replaced with underscores, lowercased:

`billie-jean.mid` → `PLAY_MIDI SONG=billie_jean`

Use `RELOAD_SONGS` to pick up new files without restarting Klipper.

### Track selection

Each voice's track is picked by matching its `program` (set in the voice's `[buzzer name]` section) against the MIDI file's track program numbers. If no track matches a voice's program, that voice stays silent for that song. Use `DEBUG_MIDI` to check what each voice would get assigned before playing.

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

To turn a MIDI file into a built-in song, run the converter on your computer
(needs `pip install mido`) and paste its output into `buzzer.py`:

```bash
python tools/midi2song.py mysong.mid
```

It picks one track, snaps note lengths to standard dividers and prints a
`_build_<name>()` function using the `_song()` helper below. Notes outside
the `N` table are reported so you can transpose.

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
- If a MIDI sounds wrong or a voice is silent, use `DEBUG_MIDI` to see which program numbers are present in the file and adjust each voice's `program` in config to match

---

## Experimental

An alternative scheduler that aims to fix fast notes breaking up during
prints lives in [`experimental/`](experimental/). It is untested on real
hardware; see its README before trying it.

---

## Contributing

Bug reports, hardware reports, songs and pull requests are welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[GNU GPLv3](LICENSE) © Luke Kearney, the same licence as Klipper. Provided as is, without warranty of any kind.
