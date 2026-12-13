"""Tkinter HMI for the wooden-table production line."""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import ttk

from prod import ProductionLine, Table
from telemetry import InfluxDBWriter
from thermal import (
    CURING_MIN_C,
    CURING_SETPOINT_C,
    FinishCuringOven,
)

BG = "#f3f6f2"
PANEL = "#ffffff"
SURFACE = "#edf3ef"
ACCENT = "#147d72"
GREEN = "#198754"
RED = "#c74350"
AMBER = "#93620b"
FG = "#1e302b"
FG_DIM = "#65766f"
HEADER = "#173c35"
BORDER = "#d9e4dd"
FONT = "Segoe UI"

COMP_COLORS = {
    "tabletop": "#c69b6d",
    "leg_set": "#bdd8ef",
    "apron_set": "#ddc9e8",
    "hardware_kit": "#f4e1a1",
    "table": "#f6d29b",
}

_CW, _CH = 960, 180
_BHW, _BHH = 38, 14
_LANE_Y = {"tabletop": 26, "leg_set": 69, "apron_set": 112, "hardware_kit": 155}
_CTR_Y = 90
_X_MAKE = 70
_X_QC = 180
_X_BIN = 290
_X_ASSM = 420
_X_FQC = 500
_X_FINISH = 580
_X_CURE = 660
_X_FINISH_QC = 740
_X_PACK = 820
_X_SHIP = 900

STEP_DELAY = 0.35
EVT_ASSEMBLED = "assembled"
EVT_REJECTED = "rejected"
EVT_STAGE = "stage"
EVT_STATUS = "status"
EVT_STOPPED = "stopped"
EVT_TEMP = "temperature"
EVT_FAULT = "thermal_fault"
EVT_RECOVERED = "thermal_recovered"
EVT_INFLUX_STATUS = "influx_status"


class ThermalController(threading.Thread):
    """Simulate finish-curing temperature and emit fault transitions."""

    def __init__(
        self, event_queue: queue.Queue, stop_event: threading.Event,
        heater_enabled: threading.Event
    ):
        super().__init__(daemon=True, name="FinishCuringController")
        self._queue = event_queue
        self._stop_event = stop_event
        self.heater_enabled = heater_enabled
        self.oven = FinishCuringOven()
        self._fault_active = False

    def run(self) -> None:
        while not self._stop_event.is_set():
            reading = self.oven.step(self.heater_enabled.is_set())
            if reading.fault and not self._fault_active:
                self._queue.put({
                    "type": EVT_FAULT,
                    "temperature": reading.temperature_c,
                })
            elif self._fault_active and not reading.fault:
                self._queue.put({
                    "type": EVT_RECOVERED,
                    "temperature": reading.temperature_c,
                })
            self._fault_active = reading.fault
            self._queue.put({
                "type": EVT_TEMP,
                "temperature": reading.temperature_c,
                "heater_output": reading.heater_output_pct,
                "heater_enabled": reading.heater_enabled,
                "fault": reading.fault,
            })
            if self._stop_event.wait(1.0):
                break


class InstrumentedLine(ProductionLine):
    """Production line that reports progress to the Tkinter event queue."""

    def __init__(self, event_queue: queue.Queue, stop_event: threading.Event):
        super().__init__()
        self._queue = event_queue
        self._stop = stop_event

    def _stage(self, stage: str, component: str) -> None:
        if not self._stop.is_set():
            self._queue.put({
                "type": EVT_STAGE,
                "stage": stage,
                "component": component,
            })
            time.sleep(STEP_DELAY)

    def _refill_bins(self) -> None:
        for name in self.COMPONENT_NAMES:
            while not self.bins[name]:
                if self._stop.is_set():
                    return
                self._stage(f"make_{name}", name)
                if self._stop.is_set():
                    return
                part = self.makers[name].process()
                self._stage(f"qc_{name}", name)
                if self._stop.is_set():
                    return
                inspected = self.qcs[name].process(part)
                if inspected is None:
                    self._queue.put({
                        "type": EVT_REJECTED,
                        "item": f"{name.replace('_', ' ').title()} #{part.serial}",
                        "station": f"QC - {name.replace('_', ' ').title()}",
                        "reason": "Defective component",
                    })
                else:
                    self._stage(f"bin_{name}", name)
                    self.bins[name].append(inspected)

    def _assemble_one(self) -> Table | None:
        if self._stop.is_set():
            return None

        self._stage("assembly", "table")
        if self._stop.is_set():
            return None
        parts = {
            name: self.bins[name].popleft() for name in self.COMPONENT_NAMES
        }
        table = self.assembly.process(parts)

        self._stage("final_qc", "table")
        if self._stop.is_set():
            return None
        inspected = self.final_qc.process(table)
        if inspected is None:
            self._queue.put({
                "type": EVT_REJECTED,
                "item": f"Table #{table.serial}",
                "station": "Final inspection",
                "reason": "Assembly defect",
            })
            return None

        self._stage("finishing", "table")
        if self._stop.is_set():
            return None
        self._stage("curing", "table")
        if self._stop.is_set():
            return None
        self._stage("finish_inspection", "table")
        if self._stop.is_set():
            return None
        finished = self.finish_inspection.process(inspected)
        if finished is None:
            self._queue.put({
                "type": EVT_REJECTED,
                "item": f"Table #{table.serial}",
                "station": "Finish inspection",
                "reason": "Finish did not meet quality requirements",
            })
            return None

        self._stage("packaging", "table")
        if self._stop.is_set():
            return None
        packaged = self.packaging.process(finished)
        self._queue.put({"type": EVT_ASSEMBLED, "serial": packaged.serial})
        self._stage("shipped", "table")
        return packaged

    def run_until_stopped(self) -> None:
        self._queue.put({"type": EVT_STATUS, "message": "● Running"})
        while not self._stop.is_set():
            self._refill_bins()
            if self._stop.is_set():
                break
            table = self._assemble_one()
            if table is not None:
                self.shipped.append(table)
        self._queue.put({
            "type": EVT_STATUS,
            "message": f"■ Stopped — {len(self.shipped)} tables packaged",
        })
        self._queue.put({"type": EVT_STOPPED})


class HMI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Table E10 | Production Control")
        self.configure(bg=BG)
        self.geometry("1120x900")
        self.minsize(1000, 780)

        self._queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._thermal_stop_event = threading.Event()
        self._heater_enabled = threading.Event()
        self._heater_enabled.set()
        self._thread: threading.Thread | None = None
        self._line_running = False
        self._assembled = 0
        self._rejected = 0
        self._active_stage: str | None = None
        self._stage_items: dict[str, tuple] = {}
        self._current_temp = CURING_SETPOINT_C
        self._thermal_fault = False
        self._temperature_recovered = False
        self._machine_state = "Standby"

        self._influx = InfluxDBWriter(self._queue, source="desktop-hmi")
        self._influx.start()
        self._build_ui()
        self._thermal_thread = ThermalController(
            self._queue, self._thermal_stop_event, self._heater_enabled
        )
        self._thermal_thread.start()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._poll()

    def _set_status(self, text: str, color: str, background: str) -> None:
        self._status_var.set(text)
        self._status_badge.configure(fg=color, bg=background)

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Table.Treeview",
            background=SURFACE,
            foreground=FG,
            fieldbackground=SURFACE,
            rowheight=30,
            borderwidth=0,
            font=(FONT, 9),
        )
        style.configure(
            "Table.Treeview.Heading",
            background="#e4ece7",
            foreground=FG_DIM,
            font=(FONT, 9, "bold"),
            padding=(8, 8),
            relief="flat",
        )
        style.map(
            "Table.Treeview",
            background=[("selected", "#d9eee6")],
            foreground=[("selected", FG)],
        )

        header = tk.Frame(self, bg=HEADER, padx=28, pady=18)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=HEADER)
        brand.pack(side="left", fill="x", expand=True)
        tk.Label(
            brand, text="WOODEN TABLE  /  E10", bg=HEADER, fg="#ffffff",
            font=(FONT, 19, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand, text="TABLE PRODUCTION  /  FINISH CURING CONTROL",
            bg=HEADER, fg="#a9c5bb", font=(FONT, 9, "bold"),
        ).pack(anchor="w", pady=(3, 0))

        self._status_var = tk.StringVar(value="IDLE")
        self._status_badge = tk.Label(
            header, textvariable=self._status_var, bg="#e8f2ed", fg=AMBER,
            font=(FONT, 9, "bold"), padx=12, pady=8,
        )
        self._status_badge.pack(side="right", padx=(12, 14))
        icon = tk.Canvas(
            header, width=58, height=58, bg=HEADER, highlightthickness=0
        )
        icon.pack(side="right")
        icon.create_polygon(
            12, 19, 46, 19, 39, 7, 19, 7,
            fill="#f3c96b", outline="#f3c96b",
        )
        icon.create_line(29, 19, 29, 45, fill="#f3c96b", width=4)
        icon.create_oval(17, 44, 41, 51, fill="#f3c96b", outline="#f3c96b")
        icon.create_line(23, 25, 23, 39, fill="#ffe7a4", width=1)

        content = tk.Frame(self, bg=BG, padx=24, pady=18)
        content.pack(fill="both", expand=True)
        intro = tk.Frame(content, bg=BG)
        intro.pack(fill="x", pady=(0, 13))
        tk.Label(
            intro, text="Production overview", bg=BG, fg=FG,
            font=(FONT, 14, "bold"),
        ).pack(anchor="w")
        tk.Label(
            intro, text="Four furniture components in, finished wooden tables out.",
            bg=BG, fg=FG_DIM, font=(FONT, 9),
        ).pack(anchor="w", pady=(2, 0))

        controls = tk.Frame(content, bg=BG)
        controls.pack(fill="x", pady=(0, 14))
        self._assembled_var = tk.StringVar(value="0")
        self._rejected_var = tk.StringVar(value="0")
        self._counter_tile(
            "Tables packaged", self._assembled_var, GREEN, controls, 0
        )
        self._counter_tile(
            "Rejected parts / tables", self._rejected_var, RED, controls, 1
        )

        buttons = tk.Frame(
            controls, bg=PANEL, padx=14, pady=12,
            highlightbackground=BORDER, highlightthickness=1,
        )
        buttons.grid(row=0, column=2, padx=(14, 0), sticky="nsew")
        controls.grid_columnconfigure(0, weight=1, uniform="metric")
        controls.grid_columnconfigure(1, weight=1, uniform="metric")
        controls.grid_columnconfigure(2, weight=2)
        tk.Label(
            buttons, text="LINE CONTROLS", bg=PANEL, fg=FG_DIM,
            font=(FONT, 8, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 7))
        self._start_button = tk.Button(
            buttons,
            text="▶  Start production",
            command=self._start,
            bg=GREEN,
            fg="#ffffff",
            activebackground="#147344",
            font=(FONT, 10, "bold"),
            width=18,
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
        )
        self._start_button.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(0, 6))
        self._stop_button = tk.Button(
            buttons,
            text="■  Stop line",
            command=self._stop,
            bg="#f8e9eb",
            fg=RED,
            activebackground="#f0d9dc",
            font=(FONT, 10, "bold"),
            width=14,
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
            state="disabled",
        )
        self._stop_button.grid(row=1, column=1, sticky="ew", pady=(0, 6))
        self._heater_button = tk.Button(
            buttons,
            text="●  Heater ON",
            command=self._toggle_heater,
            bg=GREEN,
            fg="#ffffff",
            activebackground="#147344",
            font=(FONT, 9, "bold"),
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
        )
        self._heater_button.grid(row=2, column=0, sticky="ew", padx=(0, 6))
        self._reset_button = tk.Button(
            buttons,
            text="Reset oven alarm",
            command=self._reset_alarm,
            bg="#f8e9eb",
            fg=RED,
            activebackground="#f0d9dc",
            font=(FONT, 9, "bold"),
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
            state="disabled",
        )
        self._reset_button.grid(row=2, column=1, sticky="ew")
        buttons.grid_columnconfigure(0, weight=1)
        buttons.grid_columnconfigure(1, weight=1)

        self._build_thermal_panel(content)

        pipeline = tk.Frame(
            content, bg=PANEL, padx=16, pady=14,
            highlightbackground=BORDER, highlightthickness=1,
        )
        pipeline.pack(fill="x", pady=(0, 14))
        pipeline_heading = tk.Frame(pipeline, bg=PANEL)
        pipeline_heading.pack(fill="x", pady=(0, 10))
        tk.Label(
            pipeline_heading, text="Production line", bg=PANEL, fg=FG,
            font=(FONT, 12, "bold"),
        ).pack(side="left")
        tk.Label(
            pipeline_heading,
            text="PARTS  →  ASSEMBLY  →  FINISH  →  CURE  →  PACK",
            bg=PANEL, fg=FG_DIM, font=(FONT, 8, "bold"),
        ).pack(side="right")
        self._build_pipeline(pipeline)

        log_area = tk.Frame(
            content, bg=PANEL, padx=16, pady=14,
            highlightbackground=BORDER, highlightthickness=1,
        )
        log_area.pack(fill="both", expand=True)
        log_heading = tk.Frame(log_area, bg=PANEL)
        log_heading.pack(fill="x", pady=(0, 9))
        tk.Label(
            log_heading, text="Table quality & rejection log", bg=PANEL, fg=FG,
            font=(FONT, 12, "bold"),
        ).pack(side="left")
        tk.Label(
            log_heading, text="Defective table components and failed inspections.",
            bg=PANEL, fg=FG_DIM, font=(FONT, 9),
        ).pack(side="left", padx=12)

        columns = ("Item", "Station", "Reason")
        wrapper = tk.Frame(log_area, bg=PANEL)
        wrapper.pack(fill="both", expand=True)
        self._tree = ttk.Treeview(
            wrapper, columns=columns, show="headings",
            style="Table.Treeview", height=8,
        )
        for column, width in zip(columns, (230, 230, 460)):
            self._tree.heading(column, text=column)
            self._tree.column(column, width=width, anchor="w")
        scrollbar = ttk.Scrollbar(
            wrapper, orient="vertical", command=self._tree.yview
        )
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _counter_tile(self, label: str, variable: tk.StringVar,
                      color: str, parent: tk.Frame, column: int) -> None:
        tile = tk.Frame(
            parent, bg=PANEL, padx=14, pady=12,
            highlightbackground=BORDER, highlightthickness=1,
        )
        tile.grid(row=0, column=column, padx=(0, 10), sticky="nsew")
        tk.Frame(tile, bg=color, width=4).pack(side="left", fill="y", padx=(0, 12))
        details = tk.Frame(tile, bg=PANEL)
        details.pack(side="left", fill="both", expand=True)
        tk.Label(
            details, text=label.upper(), bg=PANEL, fg=FG_DIM,
            font=(FONT, 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            details, textvariable=variable, bg=PANEL, fg=color,
            font=(FONT, 26, "bold"),
        ).pack(anchor="w", pady=(3, 0))

    def _build_thermal_panel(self, parent: tk.Frame) -> None:
        panel = tk.Frame(
            parent, bg=PANEL, padx=16, pady=13,
            highlightbackground=BORDER, highlightthickness=1,
        )
        panel.pack(fill="x", pady=(0, 14))
        heading = tk.Frame(panel, bg=PANEL)
        heading.pack(fill="x", pady=(0, 10))
        tk.Label(
            heading, text="WOOD-FINISH CURING OVEN", bg=PANEL, fg=FG,
            font=(FONT, 11, "bold"),
        ).pack(side="left")
        self._influx_status_var = tk.StringVar(value="Connecting to InfluxDB…")
        self._influx_status_label = tk.Label(
            heading, textvariable=self._influx_status_var, bg=PANEL, fg=FG_DIM,
            font=(FONT, 8),
        )
        self._influx_status_label.pack(side="right", padx=(12, 0))
        tk.Button(
            heading, text="Open Grafana", command=self._open_grafana,
            bg="#e8f2ed", fg=HEADER, activebackground="#d9e8df",
            font=(FONT, 8, "bold"), relief="flat", padx=10, pady=5,
            cursor="hand2",
        ).pack(side="right")

        metrics = tk.Frame(panel, bg=PANEL)
        metrics.pack(fill="x")
        self._temperature_var = tk.StringVar(value=f"{self._current_temp:.1f} °C")
        self._heater_output_var = tk.StringVar(value="0%")
        self._heater_state_var = tk.StringVar(value="HEATER ON")
        self._pid_state_var = tk.StringVar(value="HOLDING SETPOINT")
        self._thermal_metric(metrics, "OVEN TEMPERATURE", self._temperature_var, ACCENT, 0)
        self._thermal_metric(
            metrics, "TARGET / MINIMUM",
            tk.StringVar(value=f"{CURING_SETPOINT_C:.0f}° / {CURING_MIN_C:.0f}°C"),
            HEADER, 1,
        )
        self._thermal_metric(metrics, "HEATER OUTPUT", self._heater_output_var, AMBER, 2)
        self._thermal_metric(metrics, "HEATER STATE", self._heater_state_var, GREEN, 3)
        self._thermal_metric(metrics, "PID STATUS", self._pid_state_var, ACCENT, 4)
        for column in range(5):
            metrics.grid_columnconfigure(column, weight=1, uniform="thermal")

        self._alarm_var = tk.StringVar(
            value="PID control active — finish temperature is monitored continuously."
        )
        self._alarm_frame = tk.Frame(panel, bg="#e5f3eb", padx=10, pady=7)
        self._alarm_frame.pack(fill="x", pady=(10, 0))
        self._alarm_label = tk.Label(
            self._alarm_frame, textvariable=self._alarm_var, bg="#e5f3eb",
            fg=GREEN, font=(FONT, 8, "bold"), anchor="w",
        )
        self._alarm_label.pack(fill="x")

    def _thermal_metric(
        self, parent: tk.Frame, title: str, value: tk.StringVar,
        color: str, column: int,
    ) -> None:
        tile = tk.Frame(
            parent, bg=SURFACE, padx=10, pady=8,
            highlightbackground=BORDER, highlightthickness=1,
        )
        tile.grid(row=0, column=column, padx=(0, 8), sticky="nsew")
        tk.Label(
            tile, text=title, bg=SURFACE, fg=FG_DIM,
            font=(FONT, 7, "bold"),
        ).pack(anchor="w")
        tk.Label(
            tile, textvariable=value, bg=SURFACE, fg=color,
            font=(FONT, 13, "bold"),
        ).pack(anchor="w", pady=(3, 0))

    def _open_grafana(self) -> None:
        opened = webbrowser.open("http://localhost:3000")
        if not opened:
            self._influx_status_var.set(
                "Could not open browser; Grafana is at http://localhost:3000."
            )
            self._influx_status_label.configure(fg=RED)

    def _toggle_heater(self) -> None:
        if self._heater_enabled.is_set():
            self._heater_enabled.clear()
            self._heater_button.configure(
                text="●  Heater OFF", bg=RED, activebackground="#a8323e"
            )
        else:
            self._heater_enabled.set()
            self._heater_button.configure(
                text="●  Heater ON", bg=GREEN, activebackground="#147344"
            )

    def _reset_alarm(self) -> None:
        if not self._temperature_recovered:
            return
        self._thermal_fault = False
        self._temperature_recovered = False
        self._machine_state = "Standby"
        self._alarm_frame.configure(bg="#e5f3eb")
        self._alarm_label.configure(bg="#e5f3eb", fg=GREEN)
        self._alarm_var.set("Oven alarm reset — finish temperature is safe.")
        self._reset_button.configure(state="disabled")
        self._set_status("READY", GREEN, "#e5f3eb")
        self._update_start_button()

    def _update_start_button(self) -> None:
        blocked = self._thermal_fault or self._current_temp < CURING_MIN_C
        self._start_button.configure(
            state="disabled" if blocked or self._line_running else "normal"
        )

    def _handle_temperature(self, event: dict) -> None:
        self._current_temp = event["temperature"]
        heater_output = event["heater_output"]
        self._temperature_var.set(f"{self._current_temp:.1f} °C")
        self._heater_output_var.set(f"{heater_output:.0f}%")
        self._heater_state_var.set(
            "HEATER ON" if event["heater_enabled"] else "HEATER OFF"
        )

        if self._thermal_fault:
            if self._temperature_recovered:
                self._alarm_var.set(
                    "Temperature recovered — reset the oven alarm to restart production."
                )
            else:
                self._alarm_var.set(
                    f"LOW-TEMPERATURE FAULT — {self._current_temp:.1f} °C; "
                    f"minimum is {CURING_MIN_C:.1f} °C."
                )
            self._pid_state_var.set("ALARM")
            self._alarm_frame.configure(bg="#fae8e9")
            self._alarm_label.configure(bg="#fae8e9", fg=RED)
        else:
            self._pid_state_var.set(
                "HOLDING SETPOINT"
                if abs(self._current_temp - CURING_SETPOINT_C) < 2
                else "HEATING TO TARGET"
            )
            self._alarm_var.set(
                "PID control active — finish temperature is monitored continuously."
            )
            self._alarm_frame.configure(bg="#e5f3eb")
            self._alarm_label.configure(bg="#e5f3eb", fg=GREEN)

        self._influx.push({
            "curing_temp_c": self._current_temp,
            "curing_setpoint_c": CURING_SETPOINT_C,
            "curing_min_c": CURING_MIN_C,
            "heater_output_pct": heater_output,
            "heater_on": int(event["heater_enabled"]),
            "fault": int(self._thermal_fault),
            "tables_total": self._assembled,
            "rejected_total": self._rejected,
            "state": self._machine_state,
        })
        self._update_start_button()

    def _build_pipeline(self, parent: tk.Frame) -> None:
        canvas = tk.Canvas(
            parent, bg=SURFACE, width=_CW, height=_CH, highlightthickness=0
        )
        canvas.pack(fill="x", padx=8, pady=(0, 10))
        self._canvas = canvas

        abbreviations = {
            "tabletop": "TOP",
            "leg_set": "LEGS",
            "apron_set": "APRON",
            "hardware_kit": "HARDWARE",
        }

        def box(x: int, y: int, label: str, key: str) -> None:
            rectangle = canvas.create_rectangle(
                x - _BHW, y - _BHH, x + _BHW, y + _BHH,
                fill=PANEL, outline=BORDER, width=1,
            )
            text = canvas.create_text(
                x, y, text=label, fill=FG_DIM,
                font=(FONT, 8, "bold"), justify="center",
            )
            self._stage_items[key] = (rectangle, text)

        def arrow(x1: int, y1: int, x2: int, y2: int) -> None:
            canvas.create_line(
                x1, y1, x2, y2, fill="#a9bbb2", width=1.5,
                arrow=tk.LAST, arrowshape=(5, 7, 3),
            )

        for component, y in _LANE_Y.items():
            abbreviation = abbreviations[component]
            box(_X_MAKE, y, f"MAKE\n{abbreviation}", f"make_{component}")
            box(_X_QC, y, f"QC\n{abbreviation}", f"qc_{component}")
            box(_X_BIN, y, f"BIN\n{abbreviation}", f"bin_{component}")
            arrow(_X_MAKE + _BHW, y, _X_QC - _BHW, y)
            arrow(_X_QC + _BHW, y, _X_BIN - _BHW, y)
            arrow(_X_BIN + _BHW, y, _X_ASSM - _BHW, _CTR_Y)

        box(_X_ASSM, _CTR_Y, "ASSEMBLY", "assembly")
        box(_X_FQC, _CTR_Y, "FINAL\nQC", "final_qc")
        box(_X_FINISH, _CTR_Y, "FINISHING", "finishing")
        box(_X_CURE, _CTR_Y, "CURING", "curing")
        box(_X_FINISH_QC, _CTR_Y, "FINISH\nQC", "finish_inspection")
        box(_X_PACK, _CTR_Y, "PACKAGING", "packaging")
        box(_X_SHIP, _CTR_Y, "SHIPPED", "shipped")
        arrow(_X_ASSM + _BHW, _CTR_Y, _X_FQC - _BHW, _CTR_Y)
        arrow(_X_FQC + _BHW, _CTR_Y, _X_FINISH - _BHW, _CTR_Y)
        arrow(_X_FINISH + _BHW, _CTR_Y, _X_CURE - _BHW, _CTR_Y)
        arrow(_X_CURE + _BHW, _CTR_Y, _X_FINISH_QC - _BHW, _CTR_Y)
        arrow(_X_FINISH_QC + _BHW, _CTR_Y, _X_PACK - _BHW, _CTR_Y)
        arrow(_X_PACK + _BHW, _CTR_Y, _X_SHIP - _BHW, _CTR_Y)

        legend = tk.Frame(parent, bg=PANEL)
        legend.pack(fill="x", padx=8)
        for component, color in COMP_COLORS.items():
            if component == "table":
                continue
            item = tk.Frame(legend, bg=PANEL)
            item.pack(side="left", padx=(0, 18))
            tk.Canvas(
                item, width=11, height=11, bg=color,
                highlightthickness=0,
            ).pack(side="left", padx=(0, 5))
            tk.Label(
                item, text=component.replace("_", " ").title(),
                bg=PANEL, fg=FG_DIM, font=(FONT, 8),
            ).pack(side="left")

    def _highlight_stage(self, stage: str, component: str) -> None:
        if self._active_stage in self._stage_items:
            rectangle, text = self._stage_items[self._active_stage]
            self._canvas.itemconfig(rectangle, fill=PANEL, outline=BORDER)
            self._canvas.itemconfig(text, fill=FG_DIM)
        self._active_stage = stage
        if stage in self._stage_items:
            color = COMP_COLORS.get(component, ACCENT)
            rectangle, text = self._stage_items[stage]
            self._canvas.itemconfig(rectangle, fill=color, outline=color)
            self._canvas.itemconfig(text, fill="#111111")

    def _reset_pipeline(self) -> None:
        for rectangle, text in self._stage_items.values():
            self._canvas.itemconfig(rectangle, fill=PANEL, outline=BORDER)
            self._canvas.itemconfig(text, fill=FG_DIM)
        self._active_stage = None

    def _start(self) -> None:
        if self._line_running or (self._thread and self._thread.is_alive()):
            return
        if self._thermal_fault or self._current_temp < CURING_MIN_C:
            return
        self._assembled = 0
        self._rejected = 0
        self._assembled_var.set("0")
        self._rejected_var.set("0")
        self._tree.delete(*self._tree.get_children())
        self._machine_state = "Productive"
        self._line_running = True
        self._set_status("RUNNING", GREEN, "#e5f3eb")
        self._reset_pipeline()

        self._stop_event.clear()
        line = InstrumentedLine(self._queue, self._stop_event)
        self._thread = threading.Thread(
            target=line.run_until_stopped, daemon=True
        )
        self._thread.start()
        self._start_button.config(state="disabled")
        self._stop_button.config(state="normal")

    def _stop(self) -> None:
        self._stop_event.set()
        self._machine_state = "Stopping"
        self._set_status("STOPPING", AMBER, "#fff3de")
        self._stop_button.config(state="disabled")

    def _close(self) -> None:
        self._stop_event.set()
        self._thermal_stop_event.set()
        self._influx.stop()
        self.destroy()

    def _poll(self) -> None:
        try:
            while True:
                event = self._queue.get_nowait()
                event_type = event["type"]
                if event_type == EVT_ASSEMBLED:
                    self._assembled += 1
                    self._assembled_var.set(str(self._assembled))
                elif event_type == EVT_REJECTED:
                    self._rejected += 1
                    self._rejected_var.set(str(self._rejected))
                    self._tree.insert(
                        "", "end",
                        values=(event["item"], event["station"], event["reason"]),
                    )
                    self._tree.yview_moveto(1.0)
                elif event_type == EVT_STAGE:
                    self._highlight_stage(event["stage"], event["component"])
                elif event_type == EVT_TEMP:
                    self._handle_temperature(event)
                elif event_type == EVT_FAULT:
                    self._thermal_fault = True
                    self._temperature_recovered = False
                    self._machine_state = "Fault"
                    self._stop_event.set()
                    self._reset_button.configure(state="disabled")
                    self._set_status("OVEN FAULT", RED, "#fae8e9")
                    self._tree.insert(
                        "", "end",
                        values=(
                            "Finish-curing oven", "Curing control",
                            f"Temperature below {CURING_MIN_C:.1f} °C minimum",
                        ),
                    )
                    self._tree.yview_moveto(1.0)
                    self._update_start_button()
                elif event_type == EVT_RECOVERED:
                    self._temperature_recovered = True
                    self._reset_button.configure(state="normal")
                elif event_type == EVT_INFLUX_STATUS:
                    self._influx_status_var.set(event["message"])
                    self._influx_status_label.configure(
                        fg=RED if event.get("error") else GREEN
                    )
                elif event_type == EVT_STATUS:
                    if "Running" in event["message"]:
                        if not self._thermal_fault:
                            self._set_status("RUNNING", GREEN, "#e5f3eb")
                    else:
                        if not self._thermal_fault:
                            self._machine_state = "Standby"
                            self._set_status("STOPPED", AMBER, "#fff3de")
                elif event_type == EVT_STOPPED:
                    self._reset_pipeline()
                    self._line_running = False
                    self._stop_button.config(state="disabled")
                    if not self._thermal_fault:
                        self._machine_state = "Standby"
                        self._set_status("STOPPED", AMBER, "#fff3de")
                    self._update_start_button()
        except queue.Empty:
            pass
        self.after(50, self._poll)


if __name__ == "__main__":
    HMI().mainloop()
