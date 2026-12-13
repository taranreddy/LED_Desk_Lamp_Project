"""Tkinter HMI for the LED bedside-lamp production line."""

from __future__ import annotations

import queue
import random
import threading
import time
import tkinter as tk
from tkinter import ttk

from prod import ProductionLine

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
    "base": "#bdd8ef",
    "stem": "#ddc9e8",
    "led_module": "#f4e1a1",
    "shade": "#b9dfd0",
    "lamp": "#f6d29b",
}

_CW, _CH = 960, 180
_BHW, _BHH = 38, 14
_LANE_Y = {"base": 26, "stem": 69, "led_module": 112, "shade": 155}
_CTR_Y = 90
_X_MAKE = 70
_X_QC = 180
_X_BIN = 290
_X_ASSM = 420
_X_FQC = 540
_X_TEST = 660
_X_PACK = 780
_X_SHIP = 900

STEP_DELAY = 0.35
EVT_ASSEMBLED = "assembled"
EVT_REJECTED = "rejected"
EVT_STAGE = "stage"
EVT_STATUS = "status"
EVT_STOPPED = "stopped"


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
                part = self.makers[name].process()
                self._stage(f"qc_{name}", name)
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

    def _assemble_one(self):
        if self._stop.is_set():
            return None

        self._stage("assembly", "lamp")
        parts = {
            name: self.bins[name].popleft() for name in self.COMPONENT_NAMES
        }
        lamp = self.assembly.process(parts)

        self._stage("final_qc", "lamp")
        inspected = self.final_qc.process(lamp)
        if inspected is None:
            self._queue.put({
                "type": EVT_REJECTED,
                "item": f"Bedside lamp #{lamp.serial}",
                "station": "Final inspection",
                "reason": "Assembly defect",
            })
            return None

        self._stage("electrical_test", "lamp")
        tested = self.electrical_test.process(inspected)
        if tested is None:
            self._queue.put({
                "type": EVT_REJECTED,
                "item": f"Bedside lamp #{lamp.serial}",
                "station": "Electrical test",
                "reason": "LED module failed to power on",
            })
            return None

        self._stage("packaging", "lamp")
        packaged = self.packaging.process(tested)
        self._queue.put({"type": EVT_ASSEMBLED, "serial": packaged.serial})
        self._stage("shipped", "lamp")
        return packaged

    def run_until_stopped(self) -> None:
        self._queue.put({"type": EVT_STATUS, "message": "● Running"})
        while not self._stop.is_set():
            self._refill_bins()
            if self._stop.is_set():
                break
            lamp = self._assemble_one()
            if lamp is not None:
                self.shipped.append(lamp)
        self._queue.put({
            "type": EVT_STATUS,
            "message": f"■ Stopped — {len(self.shipped)} lamps packaged",
        })
        self._queue.put({"type": EVT_STOPPED})


class HMI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LED Bedside Lamp | Production Control")
        self.configure(bg=BG)
        self.geometry("1120x900")
        self.minsize(1000, 780)

        self._queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._assembled = 0
        self._rejected = 0
        self._active_stage: str | None = None
        self._stage_items: dict[str, tuple] = {}

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._poll()

    def _set_status(self, text: str, color: str, background: str) -> None:
        self._status_var.set(text)
        self._status_badge.configure(fg=color, bg=background)

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Lamp.Treeview",
            background=SURFACE,
            foreground=FG,
            fieldbackground=SURFACE,
            rowheight=30,
            borderwidth=0,
            font=(FONT, 9),
        )
        style.configure(
            "Lamp.Treeview.Heading",
            background="#e4ece7",
            foreground=FG_DIM,
            font=(FONT, 9, "bold"),
            padding=(8, 8),
            relief="flat",
        )
        style.map(
            "Lamp.Treeview",
            background=[("selected", "#d9eee6")],
            foreground=[("selected", FG)],
        )

        header = tk.Frame(self, bg=HEADER, padx=28, pady=18)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=HEADER)
        brand.pack(side="left", fill="x", expand=True)
        tk.Label(
            brand, text="LED BEDSIDE LAMP", bg=HEADER, fg="#ffffff",
            font=(FONT, 19, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand, text="MANUFACTURING  /  PRODUCTION CONTROL",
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
            intro, text="Four components in, tested bedside lamps out.",
            bg=BG, fg=FG_DIM, font=(FONT, 9),
        ).pack(anchor="w", pady=(2, 0))

        controls = tk.Frame(content, bg=BG)
        controls.pack(fill="x", pady=(0, 14))
        self._assembled_var = tk.StringVar(value="0")
        self._rejected_var = tk.StringVar(value="0")
        self._counter_tile(
            "Packaged lamps", self._assembled_var, GREEN, controls, 0
        )
        self._counter_tile(
            "Rejected items", self._rejected_var, RED, controls, 1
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
        ).pack(anchor="w", pady=(0, 7))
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
        self._start_button.pack(side="left", padx=(0, 8))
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
        self._stop_button.pack(side="left")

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
            text="COMPONENT MAKE & QC  →  ASSEMBLY  →  TEST  →  PACK",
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
            log_heading, text="Quality & rejection log", bg=PANEL, fg=FG,
            font=(FONT, 12, "bold"),
        ).pack(side="left")
        tk.Label(
            log_heading, text="Failed parts and inspection checks are listed here.",
            bg=PANEL, fg=FG_DIM, font=(FONT, 9),
        ).pack(side="left", padx=12)

        columns = ("Item", "Station", "Reason")
        wrapper = tk.Frame(log_area, bg=PANEL)
        wrapper.pack(fill="both", expand=True)
        self._tree = ttk.Treeview(
            wrapper, columns=columns, show="headings",
            style="Lamp.Treeview", height=8,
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

    def _build_pipeline(self, parent: tk.Frame) -> None:
        canvas = tk.Canvas(
            parent, bg=SURFACE, width=_CW, height=_CH, highlightthickness=0
        )
        canvas.pack(fill="x", padx=8, pady=(0, 10))
        self._canvas = canvas

        abbreviations = {
            "base": "BASE",
            "stem": "STEM",
            "led_module": "LED",
            "shade": "SHADE",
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
        box(_X_TEST, _CTR_Y, "ELECTRICAL\nTEST", "electrical_test")
        box(_X_PACK, _CTR_Y, "PACKAGING", "packaging")
        box(_X_SHIP, _CTR_Y, "SHIPPED", "shipped")
        arrow(_X_ASSM + _BHW, _CTR_Y, _X_FQC - _BHW, _CTR_Y)
        arrow(_X_FQC + _BHW, _CTR_Y, _X_TEST - _BHW, _CTR_Y)
        arrow(_X_TEST + _BHW, _CTR_Y, _X_PACK - _BHW, _CTR_Y)
        arrow(_X_PACK + _BHW, _CTR_Y, _X_SHIP - _BHW, _CTR_Y)

        legend = tk.Frame(parent, bg=PANEL)
        legend.pack(fill="x", padx=8)
        for component, color in COMP_COLORS.items():
            if component == "lamp":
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
        if self._thread and self._thread.is_alive():
            return
        self._assembled = 0
        self._rejected = 0
        self._assembled_var.set("0")
        self._rejected_var.set("0")
        self._tree.delete(*self._tree.get_children())
        self._set_status("RUNNING", GREEN, "#e5f3eb")
        self._reset_pipeline()

        self._stop_event.clear()
        random.seed(42)
        line = InstrumentedLine(self._queue, self._stop_event)
        self._thread = threading.Thread(
            target=line.run_until_stopped, daemon=True
        )
        self._thread.start()
        self._start_button.config(state="disabled")
        self._stop_button.config(state="normal")

    def _stop(self) -> None:
        self._stop_event.set()
        self._set_status("STOPPING", AMBER, "#fff3de")
        self._stop_button.config(state="disabled")

    def _close(self) -> None:
        self._stop_event.set()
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
                elif event_type == EVT_STATUS:
                    if "Running" in event["message"]:
                        self._set_status("RUNNING", GREEN, "#e5f3eb")
                    else:
                        self._set_status("STOPPED", AMBER, "#fff3de")
                elif event_type == EVT_STOPPED:
                    self._reset_pipeline()
                    self._start_button.config(state="normal")
                    self._stop_button.config(state="disabled")
        except queue.Empty:
            pass
        self.after(50, self._poll)


if __name__ == "__main__":
    HMI().mainloop()
