#!/usr/bin/env python3
# Copyright (C) 2026  Luke Kearney
#
# This file may be distributed under the terms of the GNU GPLv3 license.
# SPDX-License-Identifier: GPL-3.0-or-later
"""
MIDI → Klipper buzzer note tuple converter
Usage: python tools/midi2song.py yourfile.mid

Outputs a _build_<songname>() function ready to paste into your Klipper extras script.
Requires: pip install mido
"""

import sys
import os
import mido

# ---------------------------------------------------------------------------
# Note name lookup — maps MIDI note number → your N{} key
# MIDI middle C = 60 = C4
# ---------------------------------------------------------------------------
MIDI_TO_NAME = {}
NOTE_NAMES = ["C", "CS", "D", "DS", "E", "F", "FS", "G", "GS", "A", "AS", "B"]
for midi_num in range(128):
    octave = (midi_num // 12) - 1
    name = NOTE_NAMES[midi_num % 12]
    key = f"{name}{octave}"
    MIDI_TO_NAME[midi_num] = key

# Your defined note range — warn if a note falls outside it
DEFINED_NOTES = {
    "E2","F2","FS2","G2","GS2","A2","AS2","B2",
    "C3","CS3","D3","DS3","E3","F3","FS3","G3","GS3","A3","AS3","B3",
    "C4","CS4","D4","DS4","E4","F4","FS4","G4","GS4","A4","AS4","B4",
    "C5","CS5","D5","DS5","E5","F5","FS5","G5","GS5","A5","AS5","B5",
    "C6","CS6","D6","DS6","E6","F6","FS6","G6","GS6","A6",
}

# ---------------------------------------------------------------------------
# Duration mapping
# We snap durations to standard note values, with dotted support.
# The Mario format uses:  positive int = plain note,  negative int = dotted note
#   4  = quarter,  8 = eighth,  16 = sixteenth, etc.
# ---------------------------------------------------------------------------
# Fractions of a whole note
DURATIONS = [
    (1,    1),   # whole
    (1,    2),   # half
    (1,    4),   # quarter
    (1,    8),   # eighth
    (1,   16),   # sixteenth
    (1,   32),   # thirty-second
    # dotted equivalents (3/2 of above)
    (3,    4),   # dotted half
    (3,    8),   # dotted quarter
    (3,   16),   # dotted eighth
    (3,   32),   # dotted sixteenth
]

def ticks_to_duration_tuple(ticks, tpb):
    """
    Convert a tick count to (duration_int, is_dotted).
    duration_int matches the Mario convention denominator (4=quarter, 8=eighth, etc.)
    Returns the closest match within 15% tolerance, else None.
    """
    whole_ticks = tpb * 4  # ticks per whole note
    frac = ticks / whole_ticks  # fraction of a whole note

    best = None
    best_err = float("inf")

    for num, den in DURATIONS:
        target = num / den
        err = abs(frac - target) / target
        if err < best_err:
            best_err = err
            best = (num, den)

    if best_err > 0.15:
        return None  # too far from any standard value

    num, den = best
    is_dotted = (num == 3)
    return den, is_dotted


def pick_melody_track(mid):
    """
    Pick the track most likely to be the melody:
    - Prefers tracks with the most note events
    - Among ties, prefers the one with the highest average pitch
    """
    best_track = None
    best_score = (-1, -1)

    for i, track in enumerate(mid.tracks):
        notes = [m for m in track if m.type == "note_on" and m.velocity > 0]
        if not notes:
            continue
        count = len(notes)
        avg_pitch = sum(m.note for m in notes) / count
        score = (count, avg_pitch)
        if score > best_score:
            best_score = score
            best_track = (i, track)

    return best_track


def extract_notes(track, tpb):
    """
    Walk through track messages and build a flat list of (note_name, duration_tuple).
    Handles rests (gaps between notes) and note durations.
    """
    events = []  # (abs_tick, type, note, velocity)
    abs_tick = 0
    for msg in track:
        abs_tick += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            events.append((abs_tick, "on", msg.note))
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            events.append((abs_tick, "off", msg.note))

    if not events:
        return []

    # Build segments: note-on tick → note-off tick, with rests for gaps
    active = {}  # note → on_tick
    segments = []  # (start_tick, end_tick, note or None for rest)

    cursor = 0
    on_events = [(t, n) for t, typ, n in events if typ == "on"]
    off_events = {n: [] for _, typ, n in events if typ == "off"}
    for t, typ, n in events:
        if typ == "off":
            off_events[n].append(t)

    # Pair on/off
    note_spans = []
    seen_off = {n: 0 for n in off_events}
    for t, n in sorted(on_events):
        offs = off_events.get(n, [])
        idx = seen_off.get(n, 0)
        valid_offs = [o for o in offs if o > t]
        if valid_offs:
            off_t = min(valid_offs)
            note_spans.append((t, off_t, n))
            seen_off[n] = idx + 1

    note_spans.sort()

    # Insert rests for gaps
    result = []
    cursor = note_spans[0][0] if note_spans else 0

    for start, end, note in note_spans:
        gap = start - cursor
        if gap > 0:
            result.append((gap, None))  # rest
        duration = end - start
        if duration > 0:
            result.append((duration, note))
        cursor = end

    return result


def format_note(midi_note, ticks, tpb, out_of_range):
    name = MIDI_TO_NAME.get(midi_note, f"?{midi_note}")
    if name not in DEFINED_NOTES:
        out_of_range.add(name)
    dur = ticks_to_duration_tuple(ticks, tpb)
    if dur is None:
        return None
    den, dotted = dur
    dur_val = -den if dotted else den
    return f'("{name}", {dur_val})'


def format_rest(ticks, tpb):
    dur = ticks_to_duration_tuple(ticks, tpb)
    if dur is None:
        return None
    den, dotted = dur
    dur_val = -den if dotted else den
    return f'("R", {dur_val})'


def convert(midi_path):
    mid = mido.MidiFile(midi_path)
    tpb = mid.ticks_per_beat

    # Detect tempo (use first set_tempo message, default 120 BPM)
    bpm = 120
    for track in mid.tracks:
        for msg in track:
            if msg.type == "set_tempo":
                bpm = round(mido.tempo2bpm(msg.tempo))
                break
        else:
            continue
        break

    result = pick_melody_track(mid)
    if result is None:
        print("No note data found in MIDI.")
        sys.exit(1)

    track_idx, track = result
    print(f"# Using track {track_idx}: '{track.name}' | BPM: {bpm} | TPB: {tpb}")

    segments = extract_notes(track, tpb)

    out_of_range = set()
    tuples = []
    skipped = 0

    for ticks, note in segments:
        if note is None:
            t = format_rest(ticks, tpb)
        else:
            t = format_note(note, ticks, tpb, out_of_range)
        if t is None:
            skipped += 1
            continue
        tuples.append(t)

    # Build function name from filename
    stem = os.path.splitext(os.path.basename(midi_path))[0]
    func_name = stem.lower().replace(" ", "_").replace("-", "_")

    # Format output with 8 tuples per line
    lines = []
    for i in range(0, len(tuples), 8):
        chunk = tuples[i:i+8]
        lines.append("        " + ", ".join(chunk) + ",")

    print()
    print(f"def _build_{func_name}():")
    print(f"    raw = [")
    for line in lines:
        print(line)
    print(f"    ]")
    print(f"    return _song({bpm}, raw, N)")

    if out_of_range:
        print(f"\n# WARNING: These notes are outside your N dict: {sorted(out_of_range)}")
        print("# Consider transposing the MIDI up/down an octave if many notes are missing.")
    if skipped:
        print(f"# NOTE: {skipped} segments skipped (duration didn't snap to a standard value).")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python tools/midi2song.py <file.mid>")
        sys.exit(1)
    try:
        import mido
    except ImportError:
        print("mido not found. Run: pip install mido")
        sys.exit(1)
    convert(sys.argv[1])