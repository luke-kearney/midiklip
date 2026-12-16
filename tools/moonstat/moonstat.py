#!/usr/bin/env python3
# Copyright (C) 2026  Luke Kearney
#
# This file may be distributed under the terms of the GNU GPLv3 license.
# SPDX-License-Identifier: GPL-3.0-or-later
"""
moonstat - a terminal UI for watching Moonraker/Klipper MCU bus stats,
temperatures, and motor status, plus a gcode console, in the spirit of
htop/gitui.

Usage:
    pip install -r requirements.txt
    python moonstat.py [--host 127.0.0.1] [--port 7125]

Connects to Moonraker's websocket JSON-RPC API and shows:
  - Live MCU bus stats (bytes_write, bytes_retransmit, srtt, rttvar,
    ready_bytes, upcoming_bytes, mcu_awake, freq) and system load/memory —
    the fields Fluidd/Mainsail's UI doesn't surface.
  - Temps: every heater/temperature_sensor/fan object found via
    printer.objects.list, discovered dynamically (not hardcoded to a
    specific config).
  - Motors: toolhead position/homed axes, live velocity (motion_report),
    and per-stepper enable state (stepper_enable).
  - A gcode console: type a command and press Enter to send it via
    printer.gcode.script; responses stream in from notify_gcode_response.

Keys: q to quit. Type in the input box and press Enter to send gcode.
"""

import argparse
import asyncio
import itertools
import json
from collections import deque

import websockets
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (DataTable, Footer, Header, Input, OptionList,
                             RichLog, Sparkline, Static)

# Common temperature/fan-speed suggestions offered after "set <device> ".
HEATER_VALUE_SUGGESTIONS = ["off", "0", "60", "100", "120", "150", "190",
                            "200", "210", "230", "245", "260"]
FAN_VALUE_SUGGESTIONS = ["on", "off", "0", "25", "50", "75", "100", "127",
                         "200", "255"]
HOME_AXIS_SUGGESTIONS = ["all", "x", "y", "z"]

# (label, path) — path is a tuple of keys to walk into self._stats.
BUS_STAT_FIELDS = [
    ("mcu_awake",        ("mcu", "last_stats", "mcu_awake")),
    ("bytes_write",      ("mcu", "last_stats", "bytes_write")),
    ("bytes_read",       ("mcu", "last_stats", "bytes_read")),
    ("bytes_retransmit", ("mcu", "last_stats", "bytes_retransmit")),
    ("bytes_invalid",    ("mcu", "last_stats", "bytes_invalid")),
    ("srtt",             ("mcu", "last_stats", "srtt")),
    ("rttvar",           ("mcu", "last_stats", "rttvar")),
    ("rto",              ("mcu", "last_stats", "rto")),
    ("ready_bytes",      ("mcu", "last_stats", "ready_bytes")),
    ("upcoming_bytes",   ("mcu", "last_stats", "upcoming_bytes")),
    ("freq",             ("mcu", "last_stats", "freq")),
    ("sysload",          ("system_stats", "sysload")),
    ("memavail",         ("system_stats", "memavail")),
]

# Metrics worth trending over time as sparklines, beyond their raw value.
# bytes_write/bytes_retransmit are cumulative counters since MCU connect, so
# they're graphed as a per-tick delta (i.e. recent rate); the rest are
# already instantaneous gauges and graphed as-is.
# (label, path, is_counter)
LOAD_GRAPH_FIELDS = [
    ("bytes_write",      ("mcu", "last_stats", "bytes_write"),      True),
    ("bytes_retransmit", ("mcu", "last_stats", "bytes_retransmit"), True),
    ("ready_bytes",      ("mcu", "last_stats", "ready_bytes"),      False),
    ("upcoming_bytes",   ("mcu", "last_stats", "upcoming_bytes"),   False),
    ("srtt",             ("mcu", "last_stats", "srtt"),             False),
    ("sysload",          ("system_stats", "sysload"),               False),
]
LOAD_HISTORY_LEN = 120

HEATER_PREFIXES = ("extruder", "heater_bed", "heater_generic ")
FAN_PREFIXES    = ("fan", "heater_fan ", "controller_fan ",
                  "fan_generic ", "temperature_fan ")
TEMP_SENSOR_PREFIX = "temperature_sensor "


def _get_path(stats, path, default="-"):
    obj = stats
    for key in path:
        if not isinstance(obj, dict) or key not in obj:
            return default
        obj = obj[key]
    return obj


class MoonrakerClient:
    """Minimal JSON-RPC client for Moonraker's websocket API."""

    def __init__(self, uri):
        self.uri = uri
        self.ws = None
        self._id_counter = itertools.count(1)
        self._pending = {}
        self.on_notification = None  # callback(method, params)

    async def connect(self):
        self.ws = await websockets.connect(self.uri, max_size=None)
        asyncio.create_task(self._reader())

    async def _reader(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if "id" in msg and msg["id"] in self._pending:
                fut = self._pending.pop(msg["id"])
                if not fut.done():
                    fut.set_result(msg.get("result"))
            elif "method" in msg and self.on_notification:
                self.on_notification(msg["method"], msg.get("params"))

    async def call(self, method, params=None):
        req_id = next(self._id_counter)
        fut = asyncio.get_event_loop().create_future()
        self._pending[req_id] = fut
        payload = {"jsonrpc": "2.0", "method": method, "id": req_id}
        if params is not None:
            payload["params"] = params
        await self.ws.send(json.dumps(payload))
        return await fut

    async def list_objects(self):
        result = await self.call("printer.objects.list")
        return (result or {}).get("objects", [])

    async def subscribe(self, objects):
        return await self.call("printer.objects.subscribe", {"objects": objects})

    async def gcode_script(self, script):
        return await self.call("printer.gcode.script", {"script": script})


class MoonstatApp(App):
    CSS = """
    #panels { height: 38%; }
    #stats { border: round green; width: 1fr; }
    #temps { border: round yellow; width: 1fr; }
    #motors { border: round magenta; width: 1fr; }
    #load { height: 22%; border: round red; }
    .load-row { height: 3; }
    .load-label { width: 20; content-align: right middle; padding-right: 1; }
    .load-spark { width: 1fr; }
    .load-rate { width: 14; content-align: right middle; padding-left: 1; }
    #console { height: 40%; border: round cyan; }
    #suggestions { height: auto; max-height: 6; border: round white; }
    """
    BINDINGS = [("q", "quit", "Quit")]

    def __init__(self, host, port):
        super().__init__()
        self.host = host
        self.port = port
        self.client = None
        self._stats = {}
        self._heater_names = []
        self._fan_names = []
        self._temp_sensor_names = []
        self._load_history = {label: deque([0.0] * LOAD_HISTORY_LEN,
                                            maxlen=LOAD_HISTORY_LEN)
                              for label, _, _ in LOAD_GRAPH_FIELDS}
        self._load_prev_counter = {}
        self._load_prev_time = None
        self._cmd_history = []
        self._cmd_history_pos = None
        self._cmd_draft = ""
        self._suggestions = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical():
            with Horizontal(id="panels"):
                yield DataTable(id="stats")
                yield DataTable(id="temps")
                yield DataTable(id="motors")
            with Vertical(id="load"):
                for label, _, is_counter in LOAD_GRAPH_FIELDS:
                    with Horizontal(classes="load-row"):
                        yield Static(label, classes="load-label",
                                     id="load-label-%s" % label)
                        yield Sparkline([], classes="load-spark",
                                        id="load-spark-%s" % label)
                        if is_counter:
                            yield Static("-", classes="load-rate",
                                         id="load-rate-%s" % label)
            with Vertical(id="console"):
                yield RichLog(id="log", wrap=True, highlight=False, markup=True)
                yield OptionList(id="suggestions")
                yield Input(placeholder='Type gcode, or "set <device> <value>"…',
                           id="cmd")
        yield Footer()

    async def on_mount(self) -> None:
        stats_table = self.query_one("#stats", DataTable)
        stats_table.add_columns("Bus stat", "Value")
        for label, _ in BUS_STAT_FIELDS:
            stats_table.add_row(label, "-")

        self.query_one("#temps", DataTable).add_columns("Heater/Sensor/Fan", "Value")
        self.query_one("#motors", DataTable).add_columns("Motor", "Value")

        self.query_one("#suggestions", OptionList).display = False
        self.set_focus(self.query_one("#cmd", Input))
        asyncio.create_task(self._connect())

    async def _connect(self):
        log = self.query_one("#log", RichLog)
        uri = "ws://%s:%d/websocket" % (self.host, self.port)
        log.write("Connecting to %s ..." % uri)
        self.client = MoonrakerClient(uri)
        self.client.on_notification = self._on_notification
        try:
            await self.client.connect()
        except Exception as e:
            log.write("[red]Connection failed: %s[/red]" % e)
            return
        log.write("[green]Connected.[/green]")

        try:
            all_objects = await self.client.list_objects()
        except Exception as e:
            log.write("[red]printer.objects.list failed: %s[/red]" % e)
            all_objects = []

        self._heater_names = [n for n in all_objects
                              if n.startswith(HEATER_PREFIXES)]
        self._fan_names = [n for n in all_objects
                           if n.startswith(FAN_PREFIXES)]
        self._temp_sensor_names = [n for n in all_objects
                                   if n.startswith(TEMP_SENSOR_PREFIX)]

        subscribe_objects = {"mcu": None, "system_stats": None,
                             "toolhead": None, "motion_report": None,
                             "stepper_enable": None}
        for name in self._heater_names + self._temp_sensor_names + self._fan_names:
            subscribe_objects[name] = None

        try:
            initial = await self.client.subscribe(subscribe_objects)
            if initial and "status" in initial:
                for section, fields in initial["status"].items():
                    self._stats.setdefault(section, {}).update(fields)
                self._refresh_all(set(initial["status"].keys()),
                                  initial.get("eventtime"))
            else:
                self._refresh_all()
        except Exception as e:
            log.write("[red]Subscribe failed: %s[/red]" % e)

    def _on_notification(self, method, params):
        if method == "notify_gcode_response":
            text = params[0] if params else ""
            self._append_log(text)
        elif method == "notify_status_update":
            status = params[0] if params else {}
            eventtime = params[1] if params and len(params) > 1 else None
            for section, fields in status.items():
                self._stats.setdefault(section, {}).update(fields)
            self._refresh_all(set(status.keys()), eventtime)

    def _append_log(self, text):
        self.query_one("#log", RichLog).write(text)

    def _refresh_all(self, updated_sections=None, eventtime=None):
        self._refresh_bus_table()
        self._refresh_temps_table()
        self._refresh_motors_table()
        self._refresh_load_graphs(updated_sections, eventtime)

    def _refresh_load_graphs(self, updated_sections=None, eventtime=None):
        # Moonraker only includes sections that actually changed in a given
        # notify_status_update; if `updated_sections` is given, skip fields
        # whose section wasn't part of *this* message instead of treating
        # the unchanged cached value as a fresh (zero-delta) sample — that
        # was producing a spurious flicker down to 0 between real samples.
        for label, path, is_counter in LOAD_GRAPH_FIELDS:
            section = path[0]
            if updated_sections is not None and section not in updated_sections:
                continue
            value = _get_path(self._stats, path, default=None)
            if value is None:
                continue
            if is_counter:
                prev_value, prev_time = self._load_prev_counter.get(label, (None, None))
                self._load_prev_counter[label] = (value, eventtime)
                delta = max(0.0, value - prev_value) if prev_value is not None else 0.0
                self._load_history[label].append(delta)
                dt = (eventtime - prev_time) if (eventtime is not None
                                                  and prev_time is not None) else None
                if dt and dt > 0:
                    mbps = (delta * 8 / 1_000_000) / dt
                    rate = self.query_one("#load-rate-%s" % label, Static)
                    rate.update("%.3f Mb/s" % mbps)
            else:
                self._load_history[label].append(float(value))
            spark = self.query_one("#load-spark-%s" % label, Sparkline)
            spark.data = list(self._load_history[label])

    def _refresh_bus_table(self):
        table = self.query_one("#stats", DataTable)
        table.clear()
        for label, path in BUS_STAT_FIELDS:
            table.add_row(label, str(_get_path(self._stats, path)))

    def _refresh_temps_table(self):
        table = self.query_one("#temps", DataTable)
        table.clear()
        for name in self._heater_names:
            obj = self._stats.get(name, {})
            temp   = obj.get("temperature", "-")
            target = obj.get("target", "-")
            power  = obj.get("power", "-")
            table.add_row(name, "%s / target %s (power %s)" % (temp, target, power))
        for name in self._temp_sensor_names:
            obj = self._stats.get(name, {})
            table.add_row(name, str(obj.get("temperature", "-")))
        for name in self._fan_names:
            obj = self._stats.get(name, {})
            table.add_row(name, "speed %s" % obj.get("speed", "-"))

    def _refresh_motors_table(self):
        table = self.query_one("#motors", DataTable)
        table.clear()
        toolhead = self._stats.get("toolhead", {})
        table.add_row("position", str(toolhead.get("position", "-")))
        table.add_row("homed_axes", str(toolhead.get("homed_axes", "-")))

        motion = self._stats.get("motion_report", {})
        table.add_row("live_velocity", str(motion.get("live_velocity", "-")))
        table.add_row("live_extruder_velocity",
                      str(motion.get("live_extruder_velocity", "-")))

        steppers = self._stats.get("stepper_enable", {}).get("steppers", {})
        for name, enabled in steppers.items():
            table.add_row(name, "enabled" if enabled else "disabled")

    def _device_aliases(self):
        """Map short friendly device names -> (full_object_name, category).

        category is "heater" or "fan". E.g. "bed" -> ("heater_bed", "heater"),
        "fan" -> ("fan", "fan"), "chamber" -> ("heater_generic chamber", "heater").
        """
        aliases = {}
        for name in self._heater_names:
            if name == "heater_bed":
                alias = "bed"
            elif " " in name:
                alias = name.split(" ", 1)[1]
            else:
                alias = name
            aliases[alias.lower()] = (name, "heater")
        for name in self._fan_names:
            alias = name.split(" ", 1)[1] if " " in name else name
            aliases[alias.lower()] = (name, "fan")
        return aliases

    def _shorthand_prefix(self, value):
        """If value starts with a recognized shorthand keyword + space,
        return (keyword, prefix_len); else (None, 0)."""
        lowered = value.lower()
        for keyword in ("set ", "home "):
            if lowered.startswith(keyword):
                return keyword.strip(), len(keyword)
        return None, 0

    def _suggestions_for(self, value):
        """Return completion candidates for the current console input text."""
        keyword, prefix_len = self._shorthand_prefix(value)
        if keyword is None:
            return []
        rest_parts = value[prefix_len:].split(" ")
        if keyword == "home":
            if len(rest_parts) == 1:
                prefix = rest_parts[0].lower()
                return [c for c in HOME_AXIS_SUGGESTIONS if c.startswith(prefix)]
            return []
        # "set"
        aliases = self._device_aliases()
        if len(rest_parts) == 1:
            prefix = rest_parts[0].lower()
            return sorted(a for a in aliases if a.startswith(prefix))
        if len(rest_parts) == 2:
            entry = aliases.get(rest_parts[0].lower())
            if entry is None:
                return []
            _, category = entry
            prefix = rest_parts[1].lower()
            pool = HEATER_VALUE_SUGGESTIONS if category == "heater" else FAN_VALUE_SUGGESTIONS
            return [c for c in pool if c.startswith(prefix)]
        return []

    def _refresh_suggestions(self, value):
        self._suggestions = self._suggestions_for(value)
        option_list = self.query_one("#suggestions", OptionList)
        option_list.clear_options()
        if self._suggestions:
            option_list.add_options(self._suggestions)
            option_list.highlighted = 0
            option_list.display = True
        else:
            option_list.display = False

    def _accept_top_suggestion(self, cmd_input):
        if not self._suggestions:
            return
        keyword, prefix_len = self._shorthand_prefix(cmd_input.value)
        if keyword is None:
            return
        choice = self._suggestions[0]
        rest_parts = cmd_input.value[prefix_len:].split(" ")
        rest_parts[-1] = choice
        new_value = keyword + " " + " ".join(rest_parts) + " "
        cmd_input.value = new_value
        cmd_input.cursor_position = len(new_value)
        self._refresh_suggestions(new_value)

    def _translate_shorthand(self, cmd):
        """Translate "set <device> <value>" or "home <all/x/y/z>" into real
        Klipper gcode, or return None if cmd doesn't match a recognized
        shorthand (caller should then send cmd through unchanged as raw
        gcode)."""
        tokens = cmd.split()
        if len(tokens) == 2 and tokens[0].lower() == "home":
            axis = tokens[1].lower()
            if axis == "all":
                return "G28"
            if axis in ("x", "y", "z"):
                return "G28 %s" % axis.upper()
            return None
        if len(tokens) != 3 or tokens[0].lower() != "set":
            return None
        _, alias, value = tokens
        entry = self._device_aliases().get(alias.lower())
        if entry is None:
            return None
        full_name, category = entry
        if category == "heater":
            if value.lower() == "off":
                target = 0.0
            else:
                try:
                    target = float(value)
                except ValueError:
                    return None
            if full_name == "extruder":
                return "M104 S%g" % target
            if full_name.startswith("extruder"):
                return "M104 T%s S%g" % (full_name[len("extruder"):], target)
            if full_name == "heater_bed":
                return "M140 S%g" % target
            return "SET_HEATER_TEMPERATURE HEATER=%s TARGET=%g" % (full_name, target)
        # fan
        if value.lower() == "on":
            speed = 1.0
        elif value.lower() == "off":
            speed = 0.0
        else:
            try:
                num = float(value)
            except ValueError:
                return None
            speed = num / 255.0 if num > 1 else num
        if full_name == "fan":
            return "M106 S%d" % round(speed * 255) if speed > 0 else "M107"
        return "SET_FAN_SPEED FAN=%s SPEED=%.3f" % (full_name, speed)

    async def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "cmd":
            return
        self._refresh_suggestions(event.value)

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        cmd = event.value.strip()
        event.input.value = ""
        self._cmd_history_pos = None
        self._cmd_draft = ""
        self._refresh_suggestions("")
        if not cmd or self.client is None:
            return
        if not self._cmd_history or self._cmd_history[-1] != cmd:
            self._cmd_history.append(cmd)
        log = self.query_one("#log", RichLog)
        translated = self._translate_shorthand(cmd)
        gcode = translated if translated is not None else cmd
        if translated is not None:
            log.write("[bold]>>> %s[/bold]  [dim](%s)[/dim]" % (cmd, translated))
        else:
            log.write("[bold]>>> %s[/bold]" % cmd)
        try:
            await self.client.gcode_script(gcode)
        except Exception as e:
            log.write("[red]Error: %s[/red]" % e)

    def on_key(self, event) -> None:
        cmd_input = self.query_one("#cmd", Input)
        if self.focused is not cmd_input:
            return
        if event.key == "tab" and self._suggestions:
            event.stop()
            event.prevent_default()
            self._accept_top_suggestion(cmd_input)
            return
        if event.key not in ("up", "down"):
            return
        event.stop()
        event.prevent_default()
        if not self._cmd_history:
            return
        if event.key == "up":
            if self._cmd_history_pos is None:
                self._cmd_draft = cmd_input.value
                self._cmd_history_pos = len(self._cmd_history) - 1
            elif self._cmd_history_pos > 0:
                self._cmd_history_pos -= 1
            cmd_input.value = self._cmd_history[self._cmd_history_pos]
            cmd_input.cursor_position = len(cmd_input.value)
        else:  # down
            if self._cmd_history_pos is None:
                return
            if self._cmd_history_pos >= len(self._cmd_history) - 1:
                self._cmd_history_pos = None
                cmd_input.value = self._cmd_draft
            else:
                self._cmd_history_pos += 1
                cmd_input.value = self._cmd_history[self._cmd_history_pos]
            cmd_input.cursor_position = len(cmd_input.value)
        self._refresh_suggestions(cmd_input.value)


def main():
    parser = argparse.ArgumentParser(
        description="Live Moonraker MCU/bus stats, temps, motors + console TUI")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Moonraker host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7125,
                        help="Moonraker port (default 7125)")
    args = parser.parse_args()
    MoonstatApp(args.host, args.port).run()


if __name__ == "__main__":
    main()
