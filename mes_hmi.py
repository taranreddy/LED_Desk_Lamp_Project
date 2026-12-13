"""Tkinter MES HMI and production controller for the LED desk-lamp line."""

from __future__ import annotations

import queue
import random
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from lamp import ProductionLine, LampType, DeskLamp, Quality
from mes import MES, LineStatus
from metrics import InfluxPublisher
from work_orders import (
    WorkOrder, COMPONENT_NAMES, PART_CATALOG, DEFAULT_PARTS,
    load_presets, save_preset, default_work_orders,
)

BG = "#17202a"
PANEL = "#263238"
HEADER = "#102027"
ACCENT = "#29b6f6"
GREEN = "#66bb6a"
RED = "#ef5350"
AMBER = "#ffb74d"
FG = "#eceff1"
DIM = "#90a4ae"
COMP_COLORS = {
    "base": "#42a5f5",
    "led_module": "#ffeb3b",
    "arm": "#ab47bc",
    "shade": "#26a69a",
    "lamp": "#ffca28",
}

EVT_ASSEMBLED = "assembled"
EVT_REJECTED = "rejected"
EVT_STAGE = "stage"
EVT_STATUS = "status"
EVT_STOPPED = "stopped"
STEP_DELAY = 0.35
MAX_ORDERS = 6


class InstrumentedLine(ProductionLine):
    def __init__(self, work_order: WorkOrder, event_queue, stop_event, mes, metrics):
        super().__init__(
            lamp_type=LampType.STANDARD,
            order_number=work_order.order_number,
            order_name=work_order.name,
            part_variants=work_order.parts,
            defect_multipliers=work_order.multipliers(),
        )
        self.target = work_order.quantity
        self.queue = event_queue
        self.stop = stop_event
        self.mes = mes
        self.metrics = metrics

    def stage(self, key: str, component: str) -> None:
        if not self.stop.is_set():
            self.queue.put({"type": EVT_STAGE, "order": self.order_number,
                            "stage": key, "component": component})
            time.sleep(STEP_DELAY)

    def refill_bins(self) -> None:
        for name in COMPONENT_NAMES:
            while not self.bins[name]:
                if self.stop.is_set():
                    return
                self.stage(f"make_{name}", name)
                raw = self.makers[name].process()
                self.stage(f"qc_{name}", name)
                inspected = self.qcs[name].process(raw)
                if inspected is None:
                    self.mes.record_rejected(self.order_number)
                    self.queue.put({
                        "type": EVT_REJECTED, "order": self.order_number,
                        "order_name": self.order_name, "item": f"{name} #{raw.serial}",
                        "station": f"QC - {name}", "reason": "Defective component",
                    })
                    self.metrics.write("lamp_rejection",
                                       {"count": 1}, {"order": str(self.order_number),
                                                       "reason": "defective_component"})
                else:
                    self.stage(f"bin_{name}", name)
                    self.bins[name].append(inspected)

    def assemble_one(self):
        if self.stop.is_set():
            return None
        self.stage("assembly", "lamp")
        parts = {name: self.bins[name].popleft() for name in COMPONENT_NAMES}
        lamp = self.assembly.process(parts, LampType.STANDARD,
                                     self.order_number, self.order_name)

        self.stage("final_qc", "lamp")
        lamp = self.final_qc.process(lamp)
        if lamp is None:
            return self.reject(lamp, "Final QC", "Incomplete or assembly defect")

        self.stage("electrical_test", "lamp")
        lamp = self.electrical_test.process(lamp)
        if lamp is None:
            return self.reject(lamp, "Electrical Test", "Electrical test failed")

        self.stage("packaging", "lamp")
        lamp = self.packaging.process(lamp)
        self.stage("shipped", "lamp")

        self.mes.record_genealogy(lamp)
        target_met = self.mes.record_produced(self.order_number)
        self.metrics.write("lamp_production",
                           {"produced": 1, "rejected": self.mes.data(self.order_number).rejected},
                           {"order": str(self.order_number), "lamp": lamp.order_name})
        self.queue.put({"type": EVT_ASSEMBLED, "order": self.order_number, "lamp": lamp})
        return lamp, target_met

    def reject(self, lamp, station: str, reason: str):
        self.mes.record_rejected(self.order_number)
        serial = getattr(lamp, "serial", "unknown")
        self.queue.put({
            "type": EVT_REJECTED, "order": self.order_number,
            "order_name": self.order_name, "item": f"Lamp #{serial}",
            "station": station, "reason": reason,
        })
        self.metrics.write("lamp_rejection", {"count": 1},
                           {"order": str(self.order_number), "reason": reason.replace(" ", "_")})
        return None

    def run_until_done(self) -> None:
        self.mes.set_status(self.order_number, LineStatus.RUNNING)
        self.queue.put({"type": EVT_STATUS, "order": self.order_number,
                        "msg": "Running"})
        shipped = 0
        while not self.stop.is_set() and shipped < self.target:
            self.refill_bins()
            if self.stop.is_set():
                break
            result = self.assemble_one()
            if result is not None:
                _, target_met = result
                shipped += 1
                if target_met:
                    break

        if shipped >= self.target:
            status = LineStatus.DONE
        else:
            status = LineStatus.STOPPED
        self.mes.set_status(self.order_number, status)
        self.queue.put({"type": EVT_STATUS, "order": self.order_number,
                        "msg": f"{status.value} - {shipped} shipped"})
        self.queue.put({"type": EVT_STOPPED, "order": self.order_number})


class OrderDialog(tk.Toplevel):
    def __init__(self, parent, work_orders, callback):
        super().__init__(parent)
        self.title("Configure LED Lamp Work Orders")
        self.configure(bg=BG)
        self.transient(parent)
        self.grab_set()
        self.callback = callback
        self.rows = []
        tk.Label(self, text="LED LAMP WORK ORDER SETUP", bg=BG, fg=ACCENT,
                 font=("Courier New", 12, "bold")).pack(pady=10)
        count_row = tk.Frame(self, bg=BG)
        count_row.pack()
        tk.Label(count_row, text="Number of work orders:", bg=BG, fg=FG).pack(side="left")
        self.count = tk.StringVar(value=str(len(work_orders)))
        tk.Spinbox(count_row, from_=1, to=MAX_ORDERS, textvariable=self.count,
                   width=5, command=self.resize).pack(side="left", padx=5)
        tk.Button(count_row, text="Apply Count", command=self.resize,
                  bg=ACCENT, fg="#000", relief="flat").pack(side="left")

        self.frame = tk.Frame(self, bg=BG, padx=12)
        self.frame.pack(pady=8)
        for index, order in enumerate(work_orders):
            self.add_row(order, index)

        buttons = tk.Frame(self, bg=BG, pady=10)
        buttons.pack()
        tk.Button(buttons, text="Apply", command=self.apply,
                  bg=GREEN, fg="#000", width=10).pack(side="left", padx=5)
        tk.Button(buttons, text="Cancel", command=self.destroy,
                  bg=RED, fg="#fff", width=10).pack(side="left", padx=5)

    def add_row(self, order, index):
        row = tk.Frame(self.frame, bg=PANEL, pady=5)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=f"{index + 1}", bg=PANEL, fg=DIM, width=3).grid(row=0, column=0)
        name = tk.StringVar(value=order.name)
        tk.Entry(row, textvariable=name, width=16).grid(row=0, column=1, padx=3)
        qty = tk.StringVar(value=str(order.quantity))
        tk.Entry(row, textvariable=qty, width=5).grid(row=0, column=2, padx=3)
        parts = {}
        column = 3
        for component in COMPONENT_NAMES:
            var = tk.StringVar(value=order.part(component))
            ttk.Combobox(row, textvariable=var, values=list(PART_CATALOG[component]),
                         state="readonly", width=20).grid(row=0, column=column, padx=2)
            parts[component] = var
            column += 1
        preset = tk.StringVar()
        preset_box = ttk.Combobox(row, textvariable=preset,
                                  values=sorted(load_presets()), width=14)
        preset_box.grid(row=0, column=column, padx=3)
        tk.Button(row, text="Load", command=lambda p=preset, v=parts:
                  self.load_preset(p.get(), v), bg=ACCENT, relief="flat").grid(
                      row=0, column=column + 1, padx=3)
        self.rows.append((row, name, qty, parts))

    def load_preset(self, name, vars):
        preset = load_presets().get(name)
        if preset:
            for component, var in vars.items():
                var.set(preset[component])

    def resize(self):
        try:
            count = max(1, min(MAX_ORDERS, int(self.count.get())))
        except ValueError:
            count = len(self.rows)
        self.count.set(str(count))
        while len(self.rows) > count:
            self.rows.pop()[0].destroy()
        while len(self.rows) < count:
            index = len(self.rows)
            self.add_row(WorkOrder(index + 1, f"Order {index + 1}", 10),
                         index)

    def apply(self):
        orders = []
        for index, (_, name, qty, parts) in enumerate(self.rows, start=1):
            try:
                quantity = int(qty.get())
                if quantity <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid quantity",
                                     f"Order #{index} needs a positive quantity.",
                                     parent=self)
                return
            orders.append(WorkOrder(index, name.get().strip() or f"Order {index}",
                                    quantity, {key: var.get() for key, var in parts.items()}))
        self.callback(orders)
        self.destroy()


class ProductionPanel(tk.LabelFrame):
    def __init__(self, parent, start, stop):
        super().__init__(parent, text=" LED DESK-LAMP PRODUCTION LINE ",
                         bg=BG, fg=ACCENT, font=("Courier New", 11, "bold"),
                         padx=8, pady=6)
        self.start_callback = start
        self.stop_callback = stop
        self.active = None
        self.stage_items = {}
        self.build()

    def build(self):
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x")
        tk.Label(header, text="Current Order:", bg=BG, fg=FG,
                 font=("Courier New", 9, "bold")).pack(side="left")
        self.current = tk.StringVar(value="Idle")
        tk.Label(header, textvariable=self.current, bg=BG, fg=ACCENT,
                 font=("Courier New", 9, "bold")).pack(side="left", padx=5)
        self.parts = tk.StringVar(value="")
        tk.Label(self, textvariable=self.parts, bg=BG, fg=DIM,
                 font=("Courier New", 8)).pack(anchor="w")

        canvas = tk.Canvas(self, width=650, height=168, bg=PANEL,
                           highlightthickness=0)
        canvas.pack(pady=5)
        self.canvas = canvas
        lane_y = {"base": 24, "led_module": 60, "arm": 96, "shade": 132}
        center = 78
        xs = {"make": 50, "qc": 145, "bin": 240, "assembly": 345,
              "final": 425, "test": 505, "pack": 555, "ship": 615}
        abbrev = {"base": "BASE", "led_module": "LED", "arm": "ARM", "shade": "SHADE"}

        def box(x, y, label, key):
            rect = canvas.create_rectangle(x-26, y-12, x+26, y+12,
                                           fill=PANEL, outline=DIM)
            text = canvas.create_text(x, y, text=label, fill=DIM,
                                      font=("Courier New", 7, "bold"))
            self.stage_items[key] = (rect, text)

        def arrow(x1, y1, x2, y2):
            canvas.create_line(x1, y1, x2, y2, fill=DIM,
                               arrow=tk.LAST, arrowshape=(5, 7, 3))

        for name, y in lane_y.items():
            box(xs["make"], y, f"MAKE\n{abbrev[name]}", f"make_{name}")
            box(xs["qc"], y, f"QC\n{abbrev[name]}", f"qc_{name}")
            box(xs["bin"], y, f"BIN\n{abbrev[name]}", f"bin_{name}")
            arrow(xs["make"] + 26, y, xs["qc"] - 26, y)
            arrow(xs["qc"] + 26, y, xs["bin"] - 26, y)
            arrow(xs["bin"] + 26, y, xs["assembly"] - 26, center)

        box(xs["assembly"], center, "ASSM", "assembly")
        box(xs["final"], center, "FINAL\nQC", "final_qc")
        box(xs["test"], center, "TEST", "electrical_test")
        box(xs["pack"], center, "PACK", "packaging")
        box(xs["ship"], center, "SHIP", "shipped")
        arrow(xs["assembly"] + 26, center, xs["final"] - 26, center)
        arrow(xs["final"] + 26, center, xs["test"] - 26, center)
        arrow(xs["test"] + 26, center, xs["pack"] - 26, center)
        arrow(xs["pack"] + 26, center, xs["ship"] - 26, center)

        stats = tk.Frame(self, bg=PANEL)
        stats.pack(fill="x", pady=4)
        self.status = tk.StringVar(value="Idle")
        self.progress = tk.StringVar(value="Produced: 0 / 0")
        self.rejected = tk.StringVar(value="Rejected: 0")
        self.yield_value = tk.StringVar(value="Yield: 0.0 %")
        for var, color in ((self.status, AMBER), (self.progress, GREEN),
                           (self.rejected, RED), (self.yield_value, ACCENT)):
            tk.Label(stats, textvariable=var, bg=PANEL, fg=color,
                     font=("Courier New", 9), padx=8).pack(side="left")

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(pady=5)
        self.start_button = tk.Button(buttons, text="START", command=self.start_callback,
                                      bg=GREEN, fg="#000", width=12)
        self.start_button.pack(side="left", padx=5)
        self.stop_button = tk.Button(buttons, text="STOP", command=self.stop_callback,
                                     bg=RED, fg="#fff", width=12, state="disabled")
        self.stop_button.pack(side="left", padx=5)

    def begin_order(self, order):
        self.current.set(f"{order.name} (Order #{order.order_number})")
        self.parts.set(order.parts_summary())
        self.progress.set(f"Produced: 0 / {order.quantity}")
        self.rejected.set("Rejected: 0")
        self.status.set("Running")
        self.reset_pipeline()

    def reset_pipeline(self):
        for rect, text in self.stage_items.values():
            self.canvas.itemconfig(rect, fill=PANEL, outline=DIM)
            self.canvas.itemconfig(text, fill=DIM)
        self.active = None

    def highlight(self, stage, component):
        if self.active in self.stage_items:
            rect, text = self.stage_items[self.active]
            self.canvas.itemconfig(rect, fill=PANEL, outline=DIM)
            self.canvas.itemconfig(text, fill=DIM)
        self.active = stage
        if stage in self.stage_items:
            rect, text = self.stage_items[stage]
            color = COMP_COLORS.get(component, ACCENT)
            self.canvas.itemconfig(rect, fill=color, outline=color)
            self.canvas.itemconfig(text, fill="#111")

    def refresh(self, data):
        self.status.set(data.status.value)
        self.progress.set(f"Produced: {data.produced} / {data.target}")
        self.rejected.set(f"Rejected: {data.rejected}")
        self.yield_value.set(f"Yield: {data.yield_pct()} %")

    def set_buttons(self, start, stop):
        self.start_button.config(state="normal" if start else "disabled")
        self.stop_button.config(state="normal" if stop else "disabled")


class MesHMI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LED Desk Lamp MES")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.mes = MES()
        self.queue = queue.Queue()
        self.metrics = InfluxPublisher()
        self.work_orders = default_work_orders()
        self.mes.configure(self.work_orders)
        self.pending = list(self.work_orders)
        self.current = None
        self.stop_event = threading.Event()
        self.thread = None
        self.build_ui()
        self.poll()

    def build_ui(self):
        header = tk.Frame(self, bg=HEADER, pady=10)
        header.pack(fill="x")
        tk.Label(header, text="LED DESK-LAMP MES - Manufacturing Execution System",
                 bg=HEADER, fg=ACCENT, font=("Courier New", 14, "bold")).pack()
        toolbar = tk.Frame(self, bg=PANEL, pady=8, padx=12)
        toolbar.pack(fill="x")
        tk.Button(toolbar, text="Configure Work Orders",
                  command=self.open_dialog, bg=ACCENT, fg="#000",
                  font=("Courier New", 9, "bold"), relief="flat").pack(side="left")
        self.queue_label = tk.StringVar()
        tk.Label(toolbar, textvariable=self.queue_label, bg=PANEL, fg=DIM,
                 font=("Courier New", 9)).pack(side="left", padx=12)
        body = tk.Frame(self, bg=BG, padx=12, pady=8)
        body.pack(fill="x")
        self.panel = ProductionPanel(body, self.start_queue, self.stop_queue)
        self.panel.pack(fill="x")

        logs = tk.Frame(self, bg=BG, padx=12, pady=8)
        logs.pack(fill="both", expand=True)
        tk.Label(logs, text="NG LOG - REJECTED ITEMS", bg=BG, fg=DIM,
                 font=("Courier New", 9, "bold")).pack(anchor="w")
        columns = ("Order", "Name", "Item", "Station", "Reason")
        self.log = ttk.Treeview(logs, columns=columns, show="headings", height=6)
        widths = (60, 150, 150, 150, 220)
        for column, width in zip(columns, widths):
            self.log.heading(column, text=column)
            self.log.column(column, width=width)
        self.log.pack(fill="x")

        genealogy = tk.Frame(self, bg=BG, padx=12, pady=8)
        genealogy.pack(fill="both", expand=True)
        tk.Label(genealogy, text="GENEALOGY - LAMP COMPONENT TRACEABILITY",
                 bg=BG, fg=DIM, font=("Courier New", 9, "bold")).pack(anchor="w")
        columns = ("Variant", "Machine", "Timestamp")
        self.tree = ttk.Treeview(genealogy, columns=columns, show="tree headings", height=7)
        self.tree.heading("#0", text="Lamp / Component")
        self.tree.column("#0", width=240)
        for column, width in zip(columns, (220, 160, 120)):
            self.tree.heading(column, text=column)
            self.tree.column(column, width=width)
        self.tree.pack(fill="x")
        self.update_queue_label()
        self.panel.set_buttons(bool(self.pending), False)

    def open_dialog(self):
        if self.current is not None:
            messagebox.showwarning("Line active",
                                   "Stop the line before reconfiguring work orders.")
            return
        OrderDialog(self, self.work_orders, self.apply_orders)

    def apply_orders(self, orders):
        self.work_orders = orders
        self.mes.configure(orders)
        self.pending = list(orders)
        self.current = None
        self.panel.current.set("Idle")
        self.panel.reset_pipeline()
        self.panel.set_buttons(bool(self.pending), False)
        self.update_queue_label()

    def update_queue_label(self):
        self.queue_label.set(f"Queue: {len(self.pending)} order(s) pending")

    def start_queue(self):
        if self.current is not None or not self.pending:
            return
        self.launch_next()

    def launch_next(self):
        if not self.pending:
            self.current = None
            self.panel.current.set("Queue complete")
            self.panel.set_buttons(False, False)
            self.update_queue_label()
            return
        order = self.pending.pop(0)
        self.current = order
        self.mes.reset_line(order.order_number)
        self.mes.set_target(order.order_number, order.quantity)
        self.stop_event = threading.Event()
        self.panel.begin_order(order)
        self.panel.set_buttons(False, True)
        self.update_queue_label()
        line = InstrumentedLine(order, self.queue, self.stop_event,
                                self.mes, self.metrics)
        random.seed(42)
        self.thread = threading.Thread(target=line.run_until_done, daemon=True)
        self.thread.start()

    def stop_queue(self):
        self.stop_event.set()
        self.panel.set_buttons(False, False)

    def insert_genealogy(self, lamp: DeskLamp):
        timestamp = time.strftime("%H:%M:%S", time.localtime(lamp.timestamp))
        parent = self.tree.insert("", 0, text=f"Lamp #{lamp.serial} - {lamp.order_name}",
                                  values=("ASSEMBLY", "ASM-1", timestamp), open=True)
        for name in COMPONENT_NAMES:
            component = lamp.components.get(name)
            if component:
                component_time = time.strftime("%H:%M:%S",
                                               time.localtime(component.timestamp))
                self.tree.insert(parent, "end", text=f"  {name.replace('_', ' ').title()}",
                                 values=(component.variant or "-", component.machine,
                                         component_time))

    def poll(self):
        try:
            while True:
                event = self.queue.get_nowait()
                event_type = event["type"]
                order_number = event.get("order")
                current = self.current is not None and self.current.order_number == order_number

                if event_type == EVT_STAGE and current:
                    self.panel.highlight(event["stage"], event["component"])
                elif event_type == EVT_STATUS and current:
                    self.panel.status.set(event["msg"])
                    self.panel.refresh(self.mes.data(order_number))
                elif event_type == EVT_ASSEMBLED:
                    if current:
                        self.panel.refresh(self.mes.data(order_number))
                    self.insert_genealogy(event["lamp"])
                elif event_type == EVT_REJECTED:
                    if current:
                        self.panel.refresh(self.mes.data(order_number))
                    self.log.insert("", "end", values=(order_number,
                        event["order_name"], event["item"], event["station"],
                        event["reason"]))
                    self.log.yview_moveto(1)
                elif event_type == EVT_STOPPED:
                    status = self.mes.data(order_number).status
                    self.current = None
                    self.panel.reset_pipeline()
                    if status == LineStatus.DONE:
                        self.launch_next()
                    else:
                        self.panel.set_buttons(bool(self.pending), False)
                        self.update_queue_label()
        except queue.Empty:
            pass
        self.after(50, self.poll)


if __name__ == "__main__":
    MesHMI().mainloop()
