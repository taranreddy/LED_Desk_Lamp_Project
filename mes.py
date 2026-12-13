"""MES state, production counters, rejection history, and lamp genealogy."""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
from typing import Dict, List

from prod import BedsideLamp
from work_orders import WorkOrder


class LineStatus(Enum):
    IDLE = "Idle"
    RUNNING = "Running"
    DONE = "Done"
    STOPPED = "Stopped"


@dataclass
class LineData:
    order_number: int = 0
    name: str = ""
    target: int = 0
    produced: int = 0
    rejected: int = 0
    status: LineStatus = LineStatus.IDLE
    parts: Dict[str, str] = field(default_factory=dict)

    def yield_pct(self) -> float:
        total = self.produced + self.rejected
        return round(self.produced * 100.0 / total, 1) if total else 0.0

    def target_met(self) -> bool:
        return self.target > 0 and self.produced >= self.target


@dataclass(frozen=True)
class RejectionRecord:
    order_number: int
    order_name: str
    item: str
    station: str
    reason: str
    timestamp: float


class MES:
    """Thread-safe in-memory production record for the current app session."""

    def __init__(self) -> None:
        self.lines: Dict[int, LineData] = {}
        self.genealogy: List[BedsideLamp] = []
        self.rejections: List[RejectionRecord] = []
        self._archived_orders: List[dict] = []
        self._lock = threading.RLock()

    def configure(self, work_orders: List[WorkOrder]) -> None:
        with self._lock:
            for data in self.lines.values():
                if data.produced or data.rejected or data.status is not LineStatus.IDLE:
                    self._archived_orders.append(self._order_snapshot(data))
            self.lines = {
                order.order_number: LineData(
                    order_number=order.order_number,
                    name=order.name,
                    target=order.quantity,
                    parts=dict(order.parts),
                )
                for order in work_orders
            }

    def set_target(self, order_number: int, target: int) -> None:
        with self._lock:
            self.lines[order_number].target = target

    def reset_line(self, order_number: int) -> None:
        with self._lock:
            data = self.lines[order_number]
            data.produced = 0
            data.rejected = 0
            data.status = LineStatus.IDLE

    def record_produced(self, order_number: int) -> bool:
        with self._lock:
            data = self.lines[order_number]
            data.produced += 1
            if data.target_met():
                data.status = LineStatus.DONE
                return True
            return False

    def record_rejected(self, order_number: int, item: str,
                        station: str, reason: str) -> None:
        with self._lock:
            data = self.lines[order_number]
            data.rejected += 1
            self.rejections.append(RejectionRecord(
                order_number=order_number,
                order_name=data.name,
                item=item,
                station=station,
                reason=reason,
                timestamp=time.time(),
            ))

    def set_status(self, order_number: int, status: LineStatus) -> None:
        with self._lock:
            self.lines[order_number].status = status

    def record_genealogy(self, lamp: BedsideLamp) -> None:
        with self._lock:
            self.genealogy.append(lamp)

    def data(self, order_number: int) -> LineData:
        with self._lock:
            data = self.lines[order_number]
            return replace(data, parts=dict(data.parts))

    @staticmethod
    def _order_snapshot(data: LineData) -> dict:
        return {
            "order_number": data.order_number,
            "name": data.name,
            "target": data.target,
            "produced": data.produced,
            "rejected": data.rejected,
            "yield_pct": data.yield_pct(),
            "status": data.status.value,
            "parts": dict(data.parts),
        }

    def report_snapshot(self) -> dict:
        with self._lock:
            orders = list(self._archived_orders)
            orders.extend(self._order_snapshot(data) for data in self.lines.values())
            total_produced = sum(order["produced"] for order in orders)
            total_rejected = sum(order["rejected"] for order in orders)
            genealogy = []
            for lamp in self.genealogy:
                components = []
                for name, component in lamp.components.items():
                    components.append({
                        "name": name,
                        "serial": component.serial,
                        "variant": component.variant,
                        "machine": component.machine,
                        "timestamp": component.timestamp,
                    })
                genealogy.append({
                    "serial": lamp.serial,
                    "order_number": lamp.order_number,
                    "order_name": lamp.order_name,
                    "timestamp": lamp.timestamp,
                    "components": components,
                })
            return {
                "generated_at": time.time(),
                "total_target": sum(order["target"] for order in orders),
                "total_produced": total_produced,
                "total_rejected": total_rejected,
                "yield_pct": round(
                    total_produced * 100.0 / (total_produced + total_rejected), 1
                ) if total_produced + total_rejected else 0.0,
                "orders": orders,
                "rejections": [asdict(record) for record in self.rejections],
                "genealogy": genealogy,
            }
