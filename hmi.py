"""Tkinter HMI and MES for an LED bedside-lamp production line."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Dict, List, Optional

from mes import LineStatus, MES
from prod import COMPONENT_NAMES, BedsideLamp, Component, ProductionLine
from reporting import create_production_report
from work_orders import (
    PART_CATALOG,
    DEFAULT_PARTS,
    WorkOrder,
    default_work_orders,
    load_presets,
    save_preset,
)

BG = "#f3f6f2"
CARD = "#ffffff"
SURFACE = "#edf3ef"
HEADER = "#173c35"
INK = "#1e302b"
MUTED = "#65766f"
TEAL = "#147d72"
TEAL_DARK = "#147344"
GREEN = "#198754"
AMBER = "#93620b"
RED = "#c74350"
MINT = "#e4ece7"
LINE = "#d9e4dd"
FONT = ("Segoe UI", 10)

COMPONENT_COLORS = {
    "base": "#bdd8ef",
    "stem": "#ddc9e8",
    "led_module": "#f4e1a1",
    "shade": "#b9dfd0",
    "lamp": "#f6d29b",
}
CANVAS_WIDTH, CANVAS_HEIGHT = 960, 180
BOX_HALF_WIDTH, BOX_HALF_HEIGHT = 38, 14
LANE_Y = {"base": 26, "stem": 69, "led_module": 112, "shade": 155}
CENTER_Y = 90
STATION_X = {
    "make": 70,
    "qc": 180,
    "bin": 290,
    "assembly": 420,
    "final_qc": 540,
    "electrical_test": 660,
    "packaging": 780,
    "shipped": 900,
}

EVENT_STAGE = "stage"
EVENT_REJECT = "reject"
EVENT_SHIPPED = "shipped"
EVENT_FINISHED = "finished"


def _when(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")


class InstrumentedLine(ProductionLine):
    """Production line that reports live events and genealogy to the MES."""

    def __init__(
        self,
        work_order: WorkOrder,
        event_queue: queue.Queue,
        stop_event: threading.Event,
        mes: MES,
    ):
        self.work_order = work_order
        self.event_queue = event_queue
        self.stop_event = stop_event
        self.mes = mes
        self.order_produced = 0
        super().__init__(
            order_number=work_order.order_number,
            order_name=work_order.name,
            part_variants=work_order.parts,
            defect_multipliers=work_order.multipliers(),
        )

    def _stage(self, stage: str, message: str) -> None:
        self.event_queue.put(
            (EVENT_STAGE, self.work_order.order_number, stage, message)
        )
        if not stage.startswith("bin_"):
            self.stop_event.wait(0.08)

    def _reject(
        self, item: str, station: str, reason: str
    ) -> None:
        self.mes.record_rejected(
            self.work_order.order_number, item, station, reason
        )
        rejection = self.mes.rejections[-1]
        self.event_queue.put((EVENT_REJECT, rejection))

    def _refill_bins(self) -> None:
        for name in COMPONENT_NAMES:
            while not self.bins[name] and not self.stop_event.is_set():
                self._stage(f"make_{name}", f"Manufacturing {name.replace('_', ' ')}")
                if self.stop_event.is_set():
                    return
                part = self.makers[name].process()
                self._stage(f"qc_{name}", f"Inspecting {name.replace('_', ' ')}")
                if self.stop_event.is_set():
                    return
                inspected = self.qcs[name].process(part)
                if inspected is None:
                    self._reject(
                        name.replace("_", " ").title(),
                        self.qcs[name].name,
                        "Component failed quality inspection",
                    )
                else:
                    self.bins[name].append(inspected)
                    self._stage(f"bin_{name}", f"{name.replace('_', ' ').title()} ready")

    def _assemble_one(self) -> Optional[BedsideLamp]:
        if self.stop_event.is_set():
            return None
        parts: Dict[str, Component] = {
            name: self.bins[name].popleft() for name in COMPONENT_NAMES
        }
        self._stage("assembly", "Assembling lamp components")
        if self.stop_event.is_set():
            return None
        lamp = self.assembly.process(
            parts, self.work_order.order_number, self.work_order.name
        )

        self._stage("final_qc", "Inspecting completed lamp")
        if self.stop_event.is_set():
            return None
        lamp = self.final_qc.process(lamp)
        if lamp is None:
            self._reject(
                "Bedside lamp", self.final_qc.name, "Failed final visual inspection"
            )
            return None

        self._stage("electrical_test", "Testing LED and electrical operation")
        if self.stop_event.is_set():
            return None
        lamp = self.electrical_test.process(lamp)
        if lamp is None:
            self._reject(
                "Bedside lamp", self.electrical_test.name, "LED electrical test failed"
            )
            return None

        self._stage("packaging", "Packaging bedside lamp")
        if self.stop_event.is_set():
            return None
        lamp = self.packaging.process(lamp)
        self.mes.record_genealogy(lamp)
        self.mes.record_produced(self.work_order.order_number)
        self.order_produced += 1
        self.event_queue.put((EVENT_SHIPPED, self.work_order.order_number, lamp))
        self._stage("shipped", "Lamp packaged and shipped")
        return lamp

    def run_until_done(self) -> None:
        self.mes.set_status(self.work_order.order_number, LineStatus.RUNNING)
        while (
            self.order_produced < self.work_order.quantity
            and not self.stop_event.is_set()
        ):
            self._refill_bins()
            if self.stop_event.is_set():
                break
            lamp = self._assemble_one()
            if lamp is not None:
                self.shipped.append(lamp)
        status = "Stopped" if self.stop_event.is_set() else "Done"
        self.mes.set_status(
            self.work_order.order_number,
            LineStatus.STOPPED if self.stop_event.is_set() else LineStatus.DONE,
        )
        self.event_queue.put((EVENT_FINISHED, self.work_order.order_number, status))


class WorkOrderDialog(tk.Toplevel):
    """Configure a short queued sequence of lamp work orders."""

    def __init__(
        self, parent: tk.Misc, initial_orders: List[WorkOrder], on_apply
    ):
        super().__init__(parent)
        self.title("Work orders and recipes")
        self.configure(bg=BG)
        self.geometry("1180x590")
        self.minsize(1000, 520)
        self.transient(parent)
        self.grab_set()
        self.on_apply = on_apply
        self.rows: List[dict] = []
        self.recipe_var = tk.StringVar()
        self._build()
        for order in initial_orders:
            self._add_row(order)

    def _build(self) -> None:
        outer = tk.Frame(self, bg=BG, padx=20, pady=18)
        outer.pack(fill="both", expand=True)
        tk.Label(
            outer,
            text="Configure the production queue",
            bg=BG,
            fg=INK,
            font=("Segoe UI", 17, "bold"),
        ).pack(anchor="w")
        tk.Label(
            outer,
            text="Choose lamp part variants and batch targets. Orders run in sequence.",
            bg=BG,
            fg=MUTED,
            font=FONT,
        ).pack(anchor="w", pady=(3, 14))

        recipe_bar = tk.Frame(outer, bg=BG)
        recipe_bar.pack(fill="x", pady=(0, 12))
        tk.Label(recipe_bar, text="Saved recipe", bg=BG, fg=INK, font=FONT).pack(
            side="left", padx=(0, 8)
        )
        self.recipe_box = ttk.Combobox(
            recipe_bar, textvariable=self.recipe_var, state="readonly", width=28
        )
        self.recipe_box.pack(side="left")
        tk.Button(
            recipe_bar,
            text="Load recipe",
            command=self._load_recipe,
            bg=MINT,
            fg=TEAL_DARK,
            relief="flat",
            padx=12,
        ).pack(side="left", padx=8)
        tk.Button(
            recipe_bar,
            text="Save current recipe",
            command=self._save_recipe,
            bg=MINT,
            fg=TEAL_DARK,
            relief="flat",
            padx=12,
        ).pack(side="left")
        tk.Button(
            recipe_bar,
            text="+ Add work order",
            command=self._add_row,
            bg=TEAL,
            fg="white",
            relief="flat",
            padx=12,
        ).pack(side="right")

        table = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        table.pack(fill="both", expand=True)
        headers = ["Order name", "Target", "Base", "Stem", "LED module", "Shade", ""]
        widths = [19, 9, 17, 17, 19, 17, 4]
        for column, (header, width) in enumerate(zip(headers, widths)):
            table.grid_columnconfigure(column, minsize=width * 7)
            tk.Label(
                table,
                text=header,
                bg=MINT,
                fg=INK,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
                padx=8,
                pady=9,
            ).grid(row=0, column=column, sticky="nsew")
        self.table = table

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(14, 0))
        tk.Label(
            footer,
            text="Recipe files are stored locally in the project folder.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left")
        tk.Button(
            footer,
            text="Cancel",
            command=self.destroy,
            bg=CARD,
            fg=INK,
            relief="solid",
            bd=1,
            padx=18,
            pady=8,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            footer,
            text="Apply work orders",
            command=self._apply,
            bg=TEAL,
            fg="white",
            activebackground=TEAL_DARK,
            relief="flat",
            padx=18,
            pady=8,
        ).pack(side="right")
        self._refresh_recipe_names()

    def _add_row(self, order: Optional[WorkOrder] = None) -> None:
        if len(self.rows) >= 6:
            messagebox.showwarning(
                "Work order limit", "The production queue supports up to six orders.", parent=self
            )
            return
        number = len(self.rows) + 1
        parts = order.parts if order else {}
        row = {
            "name": tk.StringVar(value=order.name if order else f"Batch {number}"),
            "quantity": tk.StringVar(value=str(order.quantity if order else 10)),
            "parts": {
                name: tk.StringVar(value=parts.get(name, DEFAULT_PARTS[name]))
                for name in COMPONENT_NAMES
            },
        }
        self.rows.append(row)
        self._render_row(row, len(self.rows))

    def _render_row(self, row: dict, row_number: int) -> None:
        tk.Entry(
            self.table, textvariable=row["name"], width=19, relief="solid", bd=1
        ).grid(row=row_number, column=0, padx=6, pady=6, sticky="ew")
        tk.Entry(
            self.table, textvariable=row["quantity"], width=8, relief="solid", bd=1
        ).grid(row=row_number, column=1, padx=6, pady=6, sticky="ew")
        for column, name in enumerate(COMPONENT_NAMES, start=2):
            ttk.Combobox(
                self.table,
                textvariable=row["parts"][name],
                values=tuple(PART_CATALOG[name]),
                state="readonly",
                width=16,
            ).grid(row=row_number, column=column, padx=6, pady=6, sticky="ew")
        tk.Button(
            self.table,
            text="×",
            command=lambda entry=row: self._remove_row(entry),
            bg=CARD,
            fg=RED,
            relief="flat",
            font=("Segoe UI", 12, "bold"),
        ).grid(row=row_number, column=6, padx=4)

    def _remove_row(self, row: dict) -> None:
        if len(self.rows) <= 1:
            messagebox.showwarning(
                "At least one order", "Keep at least one work order in the queue.", parent=self
            )
            return
        self.rows.remove(row)
        self._redraw_rows()

    def _redraw_rows(self) -> None:
        for child in self.table.winfo_children():
            if int(child.grid_info().get("row", 0)) > 0:
                child.destroy()
        for index, row in enumerate(self.rows, start=1):
            self._render_row(row, index)

    def _refresh_recipe_names(self) -> None:
        try:
            presets = load_presets()
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not read recipes", str(exc), parent=self)
            presets = {}
        self.recipe_box["values"] = sorted(presets)
        if presets and not self.recipe_var.get():
            self.recipe_var.set(sorted(presets)[0])

    def _load_recipe(self) -> None:
        name = self.recipe_var.get()
        if not name:
            messagebox.showinfo("Select a recipe", "Choose a saved recipe to load.", parent=self)
            return
        try:
            parts = load_presets().get(name)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not load recipe", str(exc), parent=self)
            return
        if parts is None:
            messagebox.showerror("Recipe not found", f"Could not load recipe: {name}", parent=self)
            return
        for row in self.rows:
            for component in COMPONENT_NAMES:
                row["parts"][component].set(parts.get(component, ""))

    def _save_recipe(self) -> None:
        name = simpledialog.askstring("Save recipe", "Recipe name:", parent=self)
        if not name:
            return
        try:
            if not self.rows:
                raise ValueError("Add at least one work order before saving a recipe.")
            parts = {
                component: self.rows[0]["parts"][component].get()
                for component in COMPONENT_NAMES
            }
            save_preset(name.strip(), parts)
            self._refresh_recipe_names()
            self.recipe_var.set(name.strip())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not save recipe", str(exc), parent=self)

    def _get_orders(self) -> List[WorkOrder]:
        orders = []
        for number, row in enumerate(self.rows, start=1):
            name = row["name"].get().strip()
            try:
                quantity = int(row["quantity"].get())
            except ValueError as exc:
                raise ValueError(f"Order {number}: target must be a whole number.") from exc
            if not name:
                raise ValueError(f"Order {number}: enter a work-order name.")
            if quantity <= 0:
                raise ValueError(f"Order {number}: target must be greater than zero.")
            for component in COMPONENT_NAMES:
                if row["parts"][component].get() not in PART_CATALOG[component]:
                    raise ValueError(
                        f"Order {number}: choose a valid {component.replace('_', ' ')} variant."
                    )
            orders.append(
                WorkOrder(
                    order_number=number,
                    name=name,
                    quantity=quantity,
                    parts={key: row["parts"][key].get() for key in COMPONENT_NAMES},
                )
            )
        if not orders:
            raise ValueError("Add at least one work order.")
        return orders

    def _apply(self) -> None:
        try:
            orders = self._get_orders()
        except ValueError as exc:
            messagebox.showerror("Check work orders", str(exc), parent=self)
            return
        self.on_apply(orders)
        self.destroy()


class ProductionPanel(tk.Frame):
    """Production counters, line controls, and animated component pipeline."""

    def __init__(
        self, parent: tk.Misc, on_start, on_stop, on_configure, on_report, on_status
    ):
        super().__init__(parent, bg=BG)
        self.on_start = on_start
        self.on_stop = on_stop
        self.on_configure = on_configure
        self.on_report = on_report
        self.on_status = on_status
        self.total = 0
        self.order: Optional[WorkOrder] = None
        self._active_stage: Optional[str] = None
        self._stage_items: Dict[str, tuple] = {}
        self.count_var = tk.StringVar(value="0")
        self.reject_var = tk.StringVar(value="0")
        self.order_var = tk.StringVar(value="No active work order")
        self.stage_message_var = tk.StringVar(value="Configure a work order to begin.")
        self.next_var = tk.StringVar(value="No queued orders")
        self.yield_var = tk.StringVar(value="—")
        self._build()

    def _build(self) -> None:
        controls = tk.Frame(self, bg=BG)
        controls.pack(fill="x", pady=(0, 14))
        self._counter_tile("Packaged lamps", self.count_var, GREEN, controls, 0)
        self._counter_tile("Rejected items", self.reject_var, RED, controls, 1)

        buttons = tk.Frame(
            controls,
            bg=CARD,
            padx=14,
            pady=12,
            highlightbackground=LINE,
            highlightthickness=1,
        )
        buttons.grid(row=0, column=2, padx=(4, 0), sticky="nsew")
        controls.grid_columnconfigure(0, weight=1, uniform="metric")
        controls.grid_columnconfigure(1, weight=1, uniform="metric")
        controls.grid_columnconfigure(2, weight=2)
        tk.Label(
            buttons,
            text="LINE CONTROLS",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 7))
        self.start_button = tk.Button(
            buttons,
            text="▶  Start production",
            command=self.on_start,
            bg=GREEN,
            fg="white",
            activebackground=TEAL_DARK,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
        )
        self.start_button.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(0, 6))
        self.stop_button = tk.Button(
            buttons,
            text="■  Stop line",
            command=self.on_stop,
            bg="#f8e9eb",
            fg=RED,
            activebackground="#f0d9dc",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
            state="disabled",
        )
        self.stop_button.grid(row=1, column=1, sticky="ew", pady=(0, 6))
        tk.Button(
            buttons,
            text="Work orders & recipes",
            command=self.on_configure,
            bg=SURFACE,
            fg=INK,
            activebackground=MINT,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
        ).grid(row=2, column=0, sticky="ew", padx=(0, 6))
        tk.Button(
            buttons,
            text="Export report PDF",
            command=self.on_report,
            bg=TEAL,
            fg="white",
            activebackground=TEAL_DARK,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=8,
            pady=7,
            cursor="hand2",
        ).grid(row=2, column=1, sticky="ew")
        buttons.grid_columnconfigure(0, weight=1)
        buttons.grid_columnconfigure(1, weight=1)

        details = tk.Frame(
            self, bg=CARD, padx=16, pady=10,
            highlightbackground=LINE, highlightthickness=1,
        )
        details.pack(fill="x", pady=(0, 14))
        self.order_title = tk.Label(
            details,
            textvariable=self.order_var,
            bg=CARD,
            fg=INK,
            font=("Segoe UI", 11, "bold"),
        )
        self.order_title.pack(side="left")
        tk.Label(
            details,
            textvariable=self.stage_message_var,
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=12)
        self.progress = ttk.Progressbar(
            details,
            length=140,
            mode="determinate",
            style="Lamp.Horizontal.TProgressbar",
        )
        self.progress.pack(side="left", padx=(6, 12))
        tk.Label(
            details, text="UP NEXT", bg=CARD, fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right", padx=(8, 0))
        tk.Label(
            details, textvariable=self.next_var, bg=CARD, fg=INK,
            font=("Segoe UI", 9),
        ).pack(side="right")

        pipeline = tk.Frame(
            self, bg=CARD, padx=16, pady=14,
            highlightbackground=LINE, highlightthickness=1,
        )
        pipeline.pack(fill="x", pady=(0, 14))
        pipeline_heading = tk.Frame(pipeline, bg=CARD)
        pipeline_heading.pack(fill="x", pady=(0, 10))
        tk.Label(
            pipeline_heading, text="Production line", bg=CARD, fg=INK,
            font=("Segoe UI", 12, "bold"),
        ).pack(side="left")
        tk.Label(
            pipeline_heading,
            text="COMPONENT MAKE & QC  →  ASSEMBLY  →  TEST  →  PACK",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")
        self._build_pipeline(pipeline)

    def _counter_tile(
        self, label: str, variable: tk.StringVar, color: str,
        parent: tk.Frame, column: int
    ) -> None:
        tile = tk.Frame(
            parent, bg=CARD, padx=14, pady=12,
            highlightbackground=LINE, highlightthickness=1,
        )
        tile.grid(row=0, column=column, padx=(0, 10), sticky="nsew")
        tk.Frame(tile, bg=color, width=4).pack(
            side="left", fill="y", padx=(0, 12)
        )
        details = tk.Frame(tile, bg=CARD)
        details.pack(side="left", fill="both", expand=True)
        tk.Label(
            details, text=label.upper(), bg=CARD, fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            details, textvariable=variable, bg=CARD, fg=color,
            font=("Segoe UI", 26, "bold"),
        ).pack(anchor="w", pady=(3, 0))

    def _build_pipeline(self, parent: tk.Frame) -> None:
        self.canvas = tk.Canvas(
            parent,
            bg=SURFACE,
            width=CANVAS_WIDTH,
            height=CANVAS_HEIGHT,
            highlightthickness=0,
        )
        self.canvas.pack(fill="x", padx=8, pady=(0, 10))
        abbreviations = {
            "base": "BASE",
            "stem": "STEM",
            "led_module": "LED",
            "shade": "SHADE",
        }

        def box(x: int, y: int, label: str, key: str) -> None:
            rectangle = self.canvas.create_rectangle(
                x - BOX_HALF_WIDTH,
                y - BOX_HALF_HEIGHT,
                x + BOX_HALF_WIDTH,
                y + BOX_HALF_HEIGHT,
                fill=CARD,
                outline=LINE,
                width=1,
            )
            text = self.canvas.create_text(
                x,
                y,
                text=label,
                fill=MUTED,
                font=("Segoe UI", 8, "bold"),
                justify="center",
            )
            self._stage_items[key] = (rectangle, text)

        def arrow(x1: int, y1: int, x2: int, y2: int) -> None:
            self.canvas.create_line(
                x1,
                y1,
                x2,
                y2,
                fill="#a9bbb2",
                width=1.5,
                arrow=tk.LAST,
                arrowshape=(5, 7, 3),
            )

        for component, y in LANE_Y.items():
            abbreviation = abbreviations[component]
            x_make, x_qc, x_bin = (
                STATION_X["make"], STATION_X["qc"], STATION_X["bin"]
            )
            box(x_make, y, f"MAKE\n{abbreviation}", f"make_{component}")
            box(x_qc, y, f"QC\n{abbreviation}", f"qc_{component}")
            box(x_bin, y, f"BIN\n{abbreviation}", f"bin_{component}")
            arrow(x_make + BOX_HALF_WIDTH, y, x_qc - BOX_HALF_WIDTH, y)
            arrow(x_qc + BOX_HALF_WIDTH, y, x_bin - BOX_HALF_WIDTH, y)
            arrow(x_bin + BOX_HALF_WIDTH, y, STATION_X["assembly"] - BOX_HALF_WIDTH, CENTER_Y)

        box(STATION_X["assembly"], CENTER_Y, "ASSEMBLY", "assembly")
        box(STATION_X["final_qc"], CENTER_Y, "FINAL\nQC", "final_qc")
        box(STATION_X["electrical_test"], CENTER_Y, "ELECTRICAL\nTEST", "electrical_test")
        box(STATION_X["packaging"], CENTER_Y, "PACKAGING", "packaging")
        box(STATION_X["shipped"], CENTER_Y, "SHIPPED", "shipped")
        for first, second in (
            ("assembly", "final_qc"),
            ("final_qc", "electrical_test"),
            ("electrical_test", "packaging"),
            ("packaging", "shipped"),
        ):
            arrow(
                STATION_X[first] + BOX_HALF_WIDTH,
                CENTER_Y,
                STATION_X[second] - BOX_HALF_WIDTH,
                CENTER_Y,
            )

        legend = tk.Frame(parent, bg=CARD)
        legend.pack(fill="x", padx=8)
        for component, color in COMPONENT_COLORS.items():
            if component == "lamp":
                continue
            item = tk.Frame(legend, bg=CARD)
            item.pack(side="left", padx=(0, 18))
            tk.Canvas(
                item, width=11, height=11, bg=color, highlightthickness=0
            ).pack(side="left", padx=(0, 5))
            tk.Label(
                item,
                text=component.replace("_", " ").title(),
                bg=CARD,
                fg=MUTED,
                font=("Segoe UI", 8),
            ).pack(side="left")

    def _highlight_stage(self, stage: str, component: str) -> None:
        if self._active_stage in self._stage_items:
            rectangle, text = self._stage_items[self._active_stage]
            self.canvas.itemconfig(rectangle, fill=CARD, outline=LINE)
            self.canvas.itemconfig(text, fill=MUTED)
        self._active_stage = stage
        if stage in self._stage_items:
            color = COMPONENT_COLORS.get(component, TEAL)
            rectangle, text = self._stage_items[stage]
            self.canvas.itemconfig(rectangle, fill=color, outline=color)
            self.canvas.itemconfig(text, fill="#111111")

    def _reset_pipeline(self) -> None:
        for rectangle, text in self._stage_items.values():
            self.canvas.itemconfig(rectangle, fill=CARD, outline=LINE)
            self.canvas.itemconfig(text, fill=MUTED)
        self._active_stage = None

    def set_next(self, order: Optional[WorkOrder]) -> None:
        self.next_var.set(
            f"{order.name}  ·  target {order.quantity}"
            if order else "No queued orders"
        )

    def set_status(self, status: str, running: bool = False) -> None:
        if status.lower() == "running":
            self.on_status("RUNNING", GREEN, "#e5f3eb")
        elif status.lower() == "stopping":
            self.on_status("STOPPING", AMBER, "#fff3de")
        elif status.lower() == "done":
            self.on_status("DONE", TEAL, MINT)
        elif status.lower() == "stopped":
            self.on_status("STOPPED", AMBER, "#fff3de")
        else:
            self.on_status("IDLE", AMBER, "#fff3de")
        self.start_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")

    def begin_order(self, order: WorkOrder) -> None:
        self.order = order
        self.total = order.quantity
        self.order_var.set(f"Order {order.order_number}: {order.name}")
        self.stage_message_var.set("Preparing work order")
        self.progress.configure(maximum=order.quantity, value=0)
        self.update_counts(0, 0)
        self._reset_pipeline()
        self.set_status("Running", running=True)

    def update_counts(self, produced: int, rejected: int) -> None:
        self.count_var.set(str(produced))
        self.reject_var.set(str(rejected))
        inspected = produced + rejected
        self.yield_var.set(f"{produced / inspected:.0%}" if inspected else "—")
        self.progress.configure(value=min(produced, self.total))
        self.order_var.set(
            f"Order {self.order.order_number}: {self.order.name}"
            f"  ·  {produced}/{self.total} packaged  ·  yield {self.yield_var.get()}"
            if self.order else "No active work order"
        )

    def update_stage(self, stage: str, message: str) -> None:
        self.stage_message_var.set(message)
        component = "lamp"
        for prefix in ("make_", "qc_", "bin_"):
            if stage.startswith(prefix):
                component = stage[len(prefix):]
                break
        self._highlight_stage(stage, component)

    def set_idle(
        self, message: str = "Ready to produce", clear_metrics: bool = False
    ) -> None:
        self.order = None
        self.total = 0
        self.order_var.set(message)
        self.stage_message_var.set("Waiting for the next work order")
        if clear_metrics:
            self.count_var.set("0")
            self.reject_var.set("0")
            self.yield_var.set("—")
        self.progress.configure(value=0)
        self.set_status("Idle")
        self._reset_pipeline()


class MesHMI(tk.Tk):
    """Sage-and-teal HMI for queued production, MES tracking and PDF reporting."""

    def __init__(self):
        super().__init__()
        self.title("LED Bedside Lamp | Production MES")
        self.geometry("1120x900")
        self.minsize(1000, 780)
        self.configure(bg=BG)
        self.option_add("*Font", FONT)
        self.mes = MES()
        self.work_orders = default_work_orders()
        self._next_order_number = max(
            order.order_number for order in self.work_orders
        ) + 1
        self.pending_orders: List[WorkOrder] = list(self.work_orders)
        self.current_order: Optional[WorkOrder] = None
        self.active_line: Optional[InstrumentedLine] = None
        self.worker: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self._build()
        self._configure_mes()
        self._update_queue_summary()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._poll_events)

    def _set_status(self, text: str, color: str, background: str) -> None:
        self._status_var.set(text)
        self._status_badge.configure(fg=color, bg=background)

    def _build(self) -> None:
        header = tk.Frame(self, bg=HEADER, padx=28, pady=18)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=HEADER)
        brand.pack(side="left", fill="x", expand=True)
        tk.Label(
            brand,
            text="LED BEDSIDE LAMP",
            bg=HEADER,
            fg="white",
            font=("Segoe UI", 19, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand,
            text="MANUFACTURING  /  PRODUCTION CONTROL",
            bg=HEADER,
            fg="#a9c5bb",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(3, 0))
        self._status_var = tk.StringVar(value="IDLE")
        self._status_badge = tk.Label(
            header,
            textvariable=self._status_var,
            bg="#e8f2ed",
            fg=AMBER,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=8,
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
            intro,
            text="Production overview",
            bg=BG,
            fg=INK,
            font=("Segoe UI", 14, "bold"),
        ).pack(side="left", anchor="w")
        self.summary_var = tk.StringVar()
        tk.Label(
            intro,
            textvariable=self.summary_var,
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")
        tk.Label(
            content,
            text="Four components in, tested bedside lamps out.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 12))

        self.panel = ProductionPanel(
            content,
            self._start_queue,
            self._stop_current,
            self._configure_orders,
            self._export_report,
            self._set_status,
        )
        self.panel.pack(fill="x")

        tabs = ttk.Notebook(content, style="Lamp.TNotebook")
        tabs.pack(fill="both", expand=True, pady=(0, 10))
        log_tab = tk.Frame(tabs, bg=CARD)
        genealogy_tab = tk.Frame(tabs, bg=CARD)
        tabs.add(log_tab, text="  Quality & rejection log  ")
        tabs.add(genealogy_tab, text="  Product genealogy  ")
        self._build_log(log_tab)
        self._build_genealogy(genealogy_tab)
        self.session_var = tk.StringVar(
            value="Session total: 0 packaged  ·  0 rejected"
        )
        tk.Label(
            content,
            textvariable=self.session_var,
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="e")
        self._style_tabs()

    def _style_tabs(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Lamp.Treeview",
            background=SURFACE,
            foreground=INK,
            fieldbackground=SURFACE,
            rowheight=30,
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Lamp.Treeview.Heading",
            background=MINT,
            foreground=MUTED,
            font=("Segoe UI", 9, "bold"),
            padding=(8, 8),
            relief="flat",
        )
        style.map(
            "Lamp.Treeview",
            background=[("selected", "#d9eee6")],
            foreground=[("selected", INK)],
        )
        style.configure(
            "Lamp.TNotebook",
            background=BG,
            borderwidth=0,
        )
        style.configure(
            "Lamp.TNotebook.Tab",
            background=MINT,
            foreground=INK,
            padding=(14, 8),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Lamp.TNotebook.Tab",
            background=[("selected", CARD)],
            foreground=[("selected", TEAL_DARK)],
        )
        style.configure(
            "Lamp.Horizontal.TProgressbar",
            troughcolor=SURFACE,
            background=TEAL,
            bordercolor=LINE,
            lightcolor=TEAL,
            darkcolor=TEAL,
        )

    def _build_log(self, parent: tk.Frame) -> None:
        frame = tk.Frame(parent, bg=CARD, padx=14, pady=12)
        frame.pack(fill="both", expand=True)
        columns = ("time", "order", "item", "station", "reason")
        self.log_tree = ttk.Treeview(
            frame, columns=columns, show="headings",
            style="Lamp.Treeview", height=8,
        )
        headings = {
            "time": ("Time", 155),
            "order": ("Work order", 160),
            "item": ("Item", 145),
            "station": ("Station", 165),
            "reason": ("Outcome / reason", 390),
        }
        for key, (title, width) in headings.items():
            self.log_tree.heading(key, text=title)
            self.log_tree.column(key, width=width, anchor="w")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.log_tree.yview)
        self.log_tree.configure(yscrollcommand=scrollbar.set)
        self.log_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _build_genealogy(self, parent: tk.Frame) -> None:
        frame = tk.Frame(parent, bg=CARD, padx=14, pady=12)
        frame.pack(fill="both", expand=True)
        columns = ("lamp", "order", "part", "variant", "serial", "machine", "time")
        self.genealogy_tree = ttk.Treeview(
            frame, columns=columns, show="headings",
            style="Lamp.Treeview", height=8,
        )
        headings = {
            "lamp": ("Lamp serial", 105),
            "order": ("Work order", 165),
            "part": ("Component", 125),
            "variant": ("Variant", 140),
            "serial": ("Part serial", 100),
            "machine": ("Machine", 150),
            "time": ("Manufactured", 160),
        }
        for key, (title, width) in headings.items():
            self.genealogy_tree.heading(key, text=title)
            self.genealogy_tree.column(key, width=width, anchor="w")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.genealogy_tree.yview)
        self.genealogy_tree.configure(yscrollcommand=scrollbar.set)
        self.genealogy_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _configure_mes(self) -> None:
        self.mes.configure(self.work_orders)

    def _configure_orders(self) -> None:
        if self.current_order is not None:
            messagebox.showwarning(
                "Production is running",
                "Stop the active work order before changing the queue.",
                parent=self,
            )
            return
        WorkOrderDialog(self, self.work_orders, self._apply_orders)

    def _apply_orders(self, orders: List[WorkOrder]) -> None:
        for order in orders:
            order.order_number = self._next_order_number
            self._next_order_number += 1
        self.work_orders = orders
        self.pending_orders = list(orders)
        self.current_order = None
        self.active_line = None
        self._configure_mes()
        self.panel.set_idle(
            "Work orders configured — ready to start", clear_metrics=True
        )
        self._update_queue_summary()

    def _update_queue_summary(self) -> None:
        upcoming = self.pending_orders[0] if self.pending_orders else None
        self.panel.set_next(upcoming)
        if self.current_order:
            status = f"ACTIVE: {self.current_order.name}"
        elif upcoming:
            status = f"READY: {len(self.pending_orders)} order(s) queued"
        else:
            status = "QUEUE COMPLETE — configure another batch to continue"
        self.summary_var.set(status)
        snapshot = self.mes.report_snapshot()
        self.session_var.set(
            f"Session total: {snapshot['total_produced']} packaged · "
            f"{snapshot['total_rejected']} rejected"
        )

    def _start_queue(self) -> None:
        if self.current_order is not None:
            return
        if not self.pending_orders:
            messagebox.showinfo(
                "No work orders", "Configure at least one work order first.", parent=self
            )
            return
        self._launch_next()

    def _launch_next(self) -> None:
        if not self.pending_orders:
            self.active_line = None
            self.current_order = None
            self.panel.set_idle("Production queue complete")
            self.panel.set_status("Done")
            self.panel.start_button.configure(state="disabled")
            self._update_queue_summary()
            return
        order = self.pending_orders.pop(0)
        self.current_order = order
        self.stop_event = threading.Event()
        self.active_line = InstrumentedLine(
            order, self.events, self.stop_event, self.mes
        )
        self.panel.begin_order(order)
        self.panel.set_status("Running", running=True)
        self._update_queue_summary()
        line = self.active_line
        self.worker = threading.Thread(target=line.run_until_done, daemon=True)
        self.worker.start()

    def _stop_current(self) -> None:
        if self.current_order is not None:
            self.stop_event.set()
            self.panel.set_status("Stopping", running=True)

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _handle_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == EVENT_STAGE:
            number, stage, message = event[1], event[2], event[3]
            if self.current_order and self.current_order.order_number == number:
                self.panel.update_stage(stage, message)
        elif kind == EVENT_REJECT:
            rejection = event[1]
            self.log_tree.insert(
                "",
                "end",
                values=(
                    _when(rejection.timestamp),
                    f"{rejection.order_number}: {rejection.order_name}",
                    rejection.item,
                    rejection.station,
                    rejection.reason,
                ),
            )
            if self.current_order and self.current_order.order_number == rejection.order_number:
                counters = self.mes.data(rejection.order_number)
                self.panel.update_counts(counters.produced, counters.rejected)
            self._update_queue_summary()
        elif kind == EVENT_SHIPPED:
            lamp = event[2]
            self._insert_genealogy(lamp)
            if self.current_order and self.current_order.order_number == lamp.order_number:
                counters = self.mes.data(lamp.order_number)
                self.panel.update_counts(counters.produced, counters.rejected)
                self.panel.update_stage("shipped", "Lamp packaged and shipped")
            self._update_queue_summary()
        elif kind == EVENT_FINISHED:
            _, number, status = event
            if self.current_order and self.current_order.order_number == number:
                self.panel.set_status(status)
                self.current_order = None
                self.active_line = None
                self._update_queue_summary()
                if status == "Done":
                    self.after(550, self._launch_next)
                elif not self.pending_orders:
                    self.panel.start_button.configure(state="disabled")

    def _insert_genealogy(self, lamp: BedsideLamp) -> None:
        for component in lamp.components.values():
            self.genealogy_tree.insert(
                "",
                "end",
                values=(
                    f"L{lamp.order_number}-{lamp.serial:05d}",
                    f"{lamp.order_number}: {lamp.order_name}",
                    component.name.replace("_", " ").title(),
                    component.variant or "Standard",
                    f"{component.name[:3].upper()}-{component.serial:05d}",
                    component.machine,
                    _when(component.timestamp),
                ),
            )

    def _export_report(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save production report",
            defaultextension=".pdf",
            initialfile="led_bedside_lamp_production_report.pdf",
            filetypes=(("PDF document", "*.pdf"),),
        )
        if not path:
            return
        try:
            create_production_report(self.mes.report_snapshot(), path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Report export failed", str(exc), parent=self)
            return
        messagebox.showinfo(
            "Report exported",
            f"Production report saved successfully:\n{path}\n\n"
            "The report covers this application session.",
            parent=self,
        )

    def _close(self) -> None:
        self.stop_event.set()
        self.destroy()


if __name__ == "__main__":
    MesHMI().mainloop()
