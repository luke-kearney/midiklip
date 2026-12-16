# Experimental: lookahead scheduler

> ⚠️ **Untested on real hardware.** Use the main `buzzer.py` / `midiklip.py`
> unless you're helping test this. Reports (good or bad) are welcome as issues.

`buzzer2.py` and `midiklip2.py` are an alternative to the main extras. They
schedule playback a different way, aiming to fix fast notes (8ths, 16ths)
breaking up while a print is running.

## How it differs

The main extras send each note to the MCU as it's due: one PWM cycle-length
command for the pitch and one duty command for the volume. The MCU won't
accept a new cycle length while an earlier command is still waiting to fire,
so the gap between notes can't be shorter than `schedule_offset`. Raising the
offset to survive host lag slows down the fastest notes you can play.

These versions set the PWM cycle once at connect, then render every note as
individual high/low pin edges, computed for the whole song up front. A
background thread keeps the MCU fed `window` seconds ahead of playback.

| | Main | Experimental |
|---|---|---|
| MCU commands per note | 2 | ~2 per wave cycle (~176 for 200 ms of A4) |
| Fastest note | limited by `schedule_offset` | limited by the note's own pitch |
| Survives host stalls of | `schedule_offset` | `window` (default 0.75 s) |
| Stop latency | immediate | up to `window` |

## Known risks

- **MCU queue size:** a 0.75 s window holds about 1,500 pending edges per
  voice on the MCU. Small MCUs may run out. Try a smaller `window` first.
- **Bandwidth:** several voices can need tens of KB/s. USB is likely fine;
  a UART-connected MCU may not keep up.
- **End of song / stop:** the final silence command is scheduled ahead of
  edges that are already queued, which may misbehave.
- **Host CPU:** thousands of sends per second from Python while printing.

Watch the `Stats` lines in `klippy.log` (`bytes_retransmit`,
`upcoming_bytes`) while testing.

## Installing alongside the main extras

Everything uses separate names (`[buzzer2]`, `[midiklip2]` and `_V2`
commands), so both versions can be installed at once and compared.

```bash
cp experimental/klippy/extras/buzzer2.py ~/klipper/klippy/extras/
cp experimental/klippy/extras/midiklip2.py ~/klipper/klippy/extras/
```

```ini
[buzzer2 lead]
pin: PB13
program: 0
#window: 0.75          # lookahead in seconds
#feed_interval: 0.1    # how often the MCU is topped up

[midiklip2]
song_dir: ~/printer_data/config/songs
```

Commands mirror the main ones with a `_V2` suffix: `PLAY_MIDI_V2`,
`STOP_MIDI_V2`, `BEEP_V2`, `PLAY_SONG_V2` and so on. See the header comments
in each file for the full list.
