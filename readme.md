# buzzer.py Song Building Guide

## Overview

Songs are Python functions added to `buzzer.py` that return a list of `(freq_hz, play_ms, rest_ms)` tuples. Each tuple is one note. The helper function `_song()` builds this list from a human-readable note/duration format.

---

## Adding a Song

### Step 1 — Write the builder function

```python
def _build_mysong():
    raw = [
        ("E5", 8), ("D5", 8), ("C5", 4), ("R", 4),
        # ... more notes
    ]
    return _song(120, raw, N)
```

### Step 2 — Register it in the SONGS dict

```python
SONGS = {
    "doom":    _build_doom,
    "mario":   _build_mario,
    "mysong":  _build_mysong,   # <-- add this
}
```

### Step 3 — Play it

```
PLAY_SONG SONG=mysong
```

---

## _song() Helper

```python
_song(tempo, raw_notes, note_map, gap=0.08)
```

| Parameter  | Description |
|------------|-------------|
| `tempo`    | BPM (beats per minute). 120 = moderate, 200 = fast, 240+ = very fast |
| `raw_notes`| List of `(note_name, divider)` tuples — see below |
| `note_map` | Use the global `N` dict (already defined in buzzer.py) |
| `gap`      | Fraction of note duration used as silence between notes. Default 0.08 (8%). Increase for more staccato, decrease for more legato. |

---

## Note Names

Format: `"<NOTE><OCTAVE>"` — e.g. `"E5"`, `"AS3"`, `"C4"`

### Natural notes
`C`, `D`, `E`, `F`, `G`, `A`, `B`

### Sharps (append S)
`CS`, `DS`, `FS`, `GS`, `AS`

There are no flats — use the enharmonic sharp equivalent (e.g. Bb = AS, Eb = DS).

### Octaves available: 2 through 6

| Octave | Range         | Character        |
|--------|---------------|------------------|
| 2      | E2–B2 (82–123 Hz)  | Very low, rumbly |
| 3      | C3–B3 (131–247 Hz) | Low              |
| 4      | C4–B4 (262–494 Hz) | Mid (middle C is C4) |
| 5      | C5–B5 (523–988 Hz) | High             |
| 6      | C6–A6 (1047–1760 Hz) | Very high, shrill |

### Full note map (name → Hz)

```
E2=82   F2=87   FS2=93  G2=98   GS2=104
A2=110  AS2=117 B2=123
C3=131  CS3=139 D3=147  DS3=156 E3=165
F3=175  FS3=185 G3=196  GS3=208 A3=220
AS3=233 B3=247
C4=262  CS4=277 D4=294  DS4=311 E4=330
F4=349  FS4=370 G4=392  GS4=415 A4=440
AS4=466 B4=494
C5=523  CS5=554 D5=587  DS5=622 E5=659
F5=698  FS5=740 G5=784  GS5=831 A5=880
AS5=932 B5=988
C6=1047 CS6=1109 D6=1175 DS6=1245 E6=1319
F6=1397 FS6=1480 G6=1568 GS6=1661 A6=1760
```

### Rest
`"R"` — silence for the full duration of the note slot.

---

## Dividers (Note Durations)

The divider is the denominator of the note value relative to a whole note.

| Divider | Note type      | At 120 BPM |
|---------|----------------|------------|
| `1`     | Whole note     | 2000 ms    |
| `2`     | Half note      | 1000 ms    |
| `4`     | Quarter note   | 500 ms     |
| `8`     | Eighth note    | 250 ms     |
| `16`    | Sixteenth note | 125 ms     |
| `32`    | 32nd note      | 62 ms      |

### Dotted notes — use negative divider

A dotted note lasts 1.5× the normal duration.

| Divider | Note type           | At 120 BPM |
|---------|---------------------|------------|
| `-2`    | Dotted half         | 1500 ms    |
| `-4`    | Dotted quarter      | 750 ms     |
| `-8`    | Dotted eighth       | 375 ms     |
| `-16`   | Dotted sixteenth    | 187 ms     |

---

## Tempo Guide

| Tempo | Feel          | Example songs       |
|-------|---------------|---------------------|
| 60    | Very slow     | Ballads             |
| 80    | Slow          | —                   |
| 100   | Moderate      | Imperial March      |
| 120   | Standard      | Most pop/rock       |
| 160   | Upbeat        | Nokia ringtone      |
| 200   | Fast          | Mario theme         |
| 240+  | Very fast     | Doom E1M1           |

---

## Hardcoded Notes (alternative)

If you don't want to use the tempo/divider system, you can return raw tuples directly:

```python
def _build_mysong():
    return [
        (440,  200, 20),   # A4 for 200ms, 20ms gap
        (494,  200, 20),   # B4
        (523,  400, 40),   # C5 held longer
        (0,    200,  0),   # rest 200ms
    ]
```

Format: `(frequency_hz, play_duration_ms, rest_duration_ms)`
- `frequency_hz`: 0 = rest, otherwise any value from the note map above
- `play_duration_ms`: how long the note sounds
- `rest_duration_ms`: silence after the note before the next one starts

---

## Example — Full Song

```python
def _build_ode_to_joy():
    raw = [
        ("E4",4),("E4",4),("F4",4),("G4",4),
        ("G4",4),("F4",4),("E4",4),("D4",4),
        ("C4",4),("C4",4),("D4",4),("E4",4),
        ("E4",-4),("D4",8),("D4",2),
        ("E4",4),("E4",4),("F4",4),("G4",4),
        ("G4",4),("F4",4),("E4",4),("D4",4),
        ("C4",4),("C4",4),("D4",4),("E4",4),
        ("D4",-4),("C4",8),("C4",2),
    ]
    return _song(120, raw, N)
```

---

## Tips

- Notes below E2 (82 Hz) may not be audible on small piezos
- Notes above A6 (1760 Hz) get very shrill
- Sweet spot for melody is C4–C6
- Doom uses very low notes (E2 range) for its characteristic sound — may be quiet on small buzzers
- The 25ms silence between notes (from the cycle-change guard) adds slight latency per note, so very fast songs (32nd notes at high tempo) may blur together
- If a song sounds too slow, increase the tempo value; each 10 BPM increment is roughly proportional