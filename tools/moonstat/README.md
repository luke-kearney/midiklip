# moonstat

Terminal UI (htop/gitui-style) for watching live Moonraker/Klipper MCU bus
stats, temperatures, and motor status, plus a gcode console — surfaces the
bus-level fields Fluidd/Mainsail's UI doesn't show (`bytes_write`,
`bytes_retransmit`, `srtt`, `rttvar`, `ready_bytes`, `upcoming_bytes`,
`freq`, plus `sysload`/`memavail`).

Panels:
- **Bus stats** — MCU/system comms stats (the original purpose of this tool).
- **Temps** — every heater, `temperature_sensor`, and fan object found via
  `printer.objects.list`, discovered dynamically (not hardcoded to a
  specific printer's config).
- **Motors** — toolhead position/homed axes, live velocity (`motion_report`),
  and per-stepper enable state (`stepper_enable`).
- **Load** — rolling sparkline graphs (last 120 updates) for `bytes_write`
  and `bytes_retransmit` rate (per-tick delta, since the raw stats are
  cumulative counters since MCU connect), plus `ready_bytes`,
  `upcoming_bytes`, `srtt`, and `sysload` as live gauges. Lets you actually
  *see* a load spike (e.g. retransmit burst, ready_bytes queue backing up)
  instead of reading a single noisy number. The two counter rows also show
  a live Mb/s readout (delta bytes × 8 / delta eventtime from consecutive
  `notify_status_update` messages) next to the graph. Samples are only
  taken on updates that actually include the `mcu`/`system_stats` section
  (Moonraker omits unchanged sections from each push) — otherwise an
  unrelated update (e.g. toolhead position) would read the cached value
  as an unchanged-yet-"fresh" zero-delta sample and flicker the rate to 0.
- **Console** — type a gcode command and press Enter to send it via
  `printer.gcode.script`; responses stream in below. Up/Down arrow cycles
  through previously submitted commands (shell-style history), restoring
  whatever you were typing once you navigate back past the newest entry.
  Typing `set ` triggers a friendly shorthand mode: a popup suggests known
  device names (`bed`, `extruder`, `chamber`, `fan`, any other discovered
  heater/fan, narrowed as you type), then suggests sensible values (temps
  for heaters, `on`/`off`/0-255 for fans) for the second word — press Tab
  to accept the top suggestion. On submit, `set bed 120` / `set fan on` /
  etc. get translated to the real gcode (`M140 S120`, `M106 S255`, or
  `SET_HEATER_TEMPERATURE`/`SET_FAN_SPEED` for generically-named objects)
  before being sent, and the log shows both the shorthand and what was
  actually sent. `home all`/`home x`/`home y`/`home z` works the same way
  (suggests `all`/`x`/`y`/`z` after `home `, translates to `G28` or
  `G28 X`/`G28 Y`/`G28 Z`). Anything not matching a recognized shorthand
  shape is sent through unchanged as raw gcode, same as before.

## Usage

```bash
pip install -r requirements.txt
python moonstat.py --host <printer-ip-or-hostname> --port 7125
```

`q` to quit.

## Status / TODO

Written but **not yet run against a real Moonraker instance** — `textual`
and `websockets` aren't installed in the dev environment this was written
in, so only syntax was checked, not actual behavior. Before relying on it:

- [ ] `pip install -r requirements.txt` on a machine with network access to
      Moonraker and confirm it connects, the bus stats table populates
      (fixed in v2: was missing the nested `mcu.last_stats.<field>` path and
      the initial `subscribe()` snapshot, so most fields stayed `-`), and
      the Temps/Motors panels show your printer's actual heaters/fans/steppers.
- [ ] Verify `printer.objects.list` + `printer.objects.subscribe` field names
      match what your Klipper version actually exposes for `motion_report`/
      `stepper_enable` — these weren't checked against live docs.
- [ ] Confirm `DataTable.clear()` / `add_row()` per-tick redraw across three
      panels doesn't flicker too much at high update rates; if so, switch to
      per-cell updates instead of clear+repopulate.
- [ ] Decide if reconnect-on-disconnect is needed (currently connects once;
      if Moonraker restarts mid-session you'd need to quit and rerun).
- [ ] Optional: add print progress/state (print_stats/virtual_sdcard) if
      useful alongside temps/motors.
