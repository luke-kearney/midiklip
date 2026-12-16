# Contributing to midiklip

Thanks for your interest! midiklip is a set of Klipper extras that play music through passive buzzers on a 3D printer. Bug fixes, features, docs, songs and hardware reports are all welcome.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Project Layout](#project-layout)
- [Testing a Change](#testing-a-change)
- [How to Contribute](#how-to-contribute)
- [Coding Conventions](#coding-conventions)
- [Git Commit Conventions](#git-commit-conventions)
- [Review Checklist](#review-checklist)

---

## Prerequisites

- A printer running [Klipper](https://www.klipper3d.org/) (Moonraker optional, needed for `tools/moonstat`)
- [`mido`](https://mido.readthedocs.io/) in Klipper's Python environment: `~/klippy-env/bin/pip install mido`
- One or more **passive** piezo buzzers on free MCU GPIO pins

There's no way to run the extras without Klipper, so most changes need testing on a real printer.

---

## Project Layout

```
klippy/extras/
├── buzzer.py        # [buzzer] pin driver, BEEP / PLAY_SONG, built-in songs
└── midiklip.py      # [midiklip] multi-voice MIDI playback across buzzers
experimental/        # alternative scheduler, not yet proven on hardware
midiklip.py          # standalone MIDI → song tuple converter
midi/                # sample MIDI files
tools/moonstat/      # terminal UI for Moonraker/MCU bus stats
```

Changes to the main extras should keep working for existing `printer.cfg` files. If a config option or command has to change, say so in the PR and update the README.

---

## Testing a Change

1. Copy the changed files into `~/klipper/klippy/extras/` and restart Klipper (`FIRMWARE_RESTART` or restart the service).
2. **Test with the printer idle first.** A scheduling bug can shut down the MCU, which ends any print in progress.
3. Check `~/printer_data/logs/klippy.log` for exceptions and `Timer too close` shutdowns.
4. For timing changes, also test **during a print** (where the host is busiest) and with fast passages (16th notes at 150 BPM or faster).
5. `tools/moonstat` shows MCU bus stats live, which helps when a change sends more commands to the MCU.

In the PR, say what you tested on: MCU board, host (Pi model etc.), number of voices, and whether it was idle or printing.

---

## How to Contribute

1. **Open an issue first** for significant changes, so the design can be discussed before you write code.
2. **Branch from `master`** with a descriptive name: `fix/stop-midi-latency`, `feat/tempo-scaling`.
3. **One logical change per commit.** Don't bundle unrelated work.
4. **Open a PR** against `master` with a summary of what changed and why, plus how you tested it. Reference related issues.
5. **Go through the review checklist** below before asking for review.

### Adding songs

- MIDI files in `midi/` should be ones you have the right to share (public domain, your own arrangement, or an explicit free licence). Say where a file came from in the PR.
- Built-in songs in `buzzer.py` should be short; the `_song()` helper is documented in the README.

---

## Coding Conventions

Follow the style of Klipper's own extras, so the files feel at home in `klippy/extras/`.

- **Python 3**, 4-space indents, lines ≤ 80 chars where reasonable.
- **Header comment** at the top of each extra: what it does, where to place it, an example config and the commands it registers. Keep it in sync with the README.
- **Config:** read options with `config.getfloat()` / `config.getint()` and give `minval` / `maxval` so bad values fail at startup, not mid-song.
- **G-code commands:** `UPPER_SNAKE` names, registered with a `desc=` that shows the parameters. Raise `gcmd.error()` for bad input; never let an exception escape a command handler.
- **Logging:** use `logging` with an upper-case prefix of the module name (`BUZZER`, `MIDIKLIP`). Log at start, stop and on errors, not on every note.
- **Threads:** playback runs on a background thread. Stop it through a `threading.Event`, and make sure the pin is silenced on every exit path (`finally`).
- **MCU timing:** never schedule a clock in the past. Comment anything that relies on MCU firmware behaviour (e.g. when a command may or may not be sent).
- **Naming:** classes `PascalCase`, functions and variables `snake_case`, module-private helpers and attributes prefixed with `_`.

---

## Git Commit Conventions

**Format:**

```
<verb>: <subject — ≤72 chars in total, lowercase, imperative, no trailing period>

<body — wrap at 72 chars, explain what changed and why>
```

**Example:**

```
fix: silence buzzer when playback thread raises

- Move pin.silence() into a finally block so an exception mid-song
  no longer leaves the buzzer stuck on
```

**Guidelines:**
- Verb: one of `add`, `fix`, `update`, `remove`, `refactor`, `docs`, `test`, `ci`, `chore`, lowercase, followed by `: `
- Subject: what the change does, lowercase, imperative, no trailing period
- Keep the subject ≤ 50 chars where you can; 72 is the hard limit
- Body: bullet points starting with `-`, each describing one logical change
- Reference GitHub issues where relevant (e.g. `Closes #12`)

---

## Review Checklist

Before submitting, check:

- [ ] Tested on a printer while idle, and during a print for timing changes
- [ ] No `Timer too close` or other MCU shutdowns in `klippy.log`
- [ ] Buzzer is silent after the song ends, after `STOP_*`, and after an error
- [ ] New config options have sensible defaults and `minval` / `maxval`
- [ ] Existing `printer.cfg` files still work, or the PR says what changes
- [ ] README and the file's header comment updated for new options or commands
- [ ] `python -m compileall klippy experimental tools midiklip.py` passes (CI runs this)

By contributing, you agree that your contributions are licensed under the [GNU GPLv3](LICENSE), the same licence as Klipper. New `.py` files should start with the same copyright and `SPDX-License-Identifier: GPL-3.0-or-later` header as the existing ones.
