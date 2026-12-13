"""Backend simulation for an LED bedside-lamp production line."""

from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Deque, Dict, List, Optional


class Quality(Enum):
    OK = auto()
    DEFECTIVE = auto()


COMPONENT_NAMES = ("base", "stem", "led_module", "shade")


@dataclass
class Component:
    name: str
    serial: int
    quality: Quality = Quality.OK
    variant: str = ""
    machine: str = ""
    timestamp: float = field(default_factory=time.time)


@dataclass
class BedsideLamp:
    serial: int
    components: Dict[str, Component] = field(default_factory=dict)
    quality: Quality = Quality.OK
    packaged: bool = False
    order_number: int = 0
    order_name: str = ""
    timestamp: float = field(default_factory=time.time)

    def is_complete(self) -> bool:
        return all(self.components.get(name) is not None for name in COMPONENT_NAMES)


class Station(ABC):
    """Common interface and quality-variation helper for line stations."""

    def __init__(self, name: str, defect_rate: float = 0.0):
        self.name = name
        self.defect_rate = defect_rate
        self.processed = 0
        self.rejected = 0

    @abstractmethod
    def process(self, item):
        ...

    def _maybe_defect(self) -> Quality:
        return Quality.DEFECTIVE if random.random() < self.defect_rate else Quality.OK

    def log(self, message: str) -> None:
        print(f"[{self.name:<20}] {message}")


class ComponentMaker(Station):
    def __init__(self, component_name: str, defect_rate: float = 0.04,
                 variant: str = "", machine_id: str = ""):
        super().__init__(f"Make {component_name}", defect_rate)
        self.component_name = component_name
        self.variant = variant
        self.machine_id = machine_id or f"MKR-{component_name.upper()}-1"
        self._counter = 0

    def process(self, _ignored=None) -> Component:
        self._counter += 1
        self.processed += 1
        part = Component(
            name=self.component_name,
            serial=self._counter,
            quality=self._maybe_defect(),
            variant=self.variant,
            machine=self.machine_id,
            timestamp=time.time(),
        )
        self.log(f"made {part.name} #{part.serial} -> {part.quality.name}")
        return part


class QualityControl(Station):
    def process(self, item: Component) -> Optional[Component]:
        self.processed += 1
        if item.quality is Quality.DEFECTIVE:
            self.rejected += 1
            self.log(f"REJECT {item.name} #{item.serial}: component defect")
            return None
        self.log(f"PASS {item.name} #{item.serial}")
        return item


class AssemblyStation(Station):
    def __init__(self, defect_rate: float = 0.02):
        super().__init__("Assembly", defect_rate)
        self._counter = 0

    def process(self, parts: Dict[str, Component], order_number: int = 0,
                order_name: str = "") -> BedsideLamp:
        self._counter += 1
        self.processed += 1
        lamp = BedsideLamp(
            serial=self._counter,
            components=parts,
            quality=self._maybe_defect(),
            order_number=order_number,
            order_name=order_name,
            timestamp=time.time(),
        )
        self.log(f"assembled lamp #{lamp.serial} -> {lamp.quality.name}")
        return lamp


class FinalInspection(Station):
    def process(self, lamp: BedsideLamp) -> Optional[BedsideLamp]:
        self.processed += 1
        if not lamp.is_complete():
            self.rejected += 1
            self.log(f"REJECT lamp #{lamp.serial}: missing component")
            return None
        if lamp.quality is Quality.DEFECTIVE:
            self.rejected += 1
            self.log(f"REJECT lamp #{lamp.serial}: assembly defect")
            return None
        self.log(f"PASS lamp #{lamp.serial}")
        return lamp


class ElectricalTest(Station):
    """Checks that the assembled LED lamp powers on safely."""

    def __init__(self, defect_rate: float = 0.02):
        super().__init__("Electrical Test", defect_rate)

    def process(self, lamp: BedsideLamp) -> Optional[BedsideLamp]:
        self.processed += 1
        if self._maybe_defect() is Quality.DEFECTIVE:
            self.rejected += 1
            self.log(f"REJECT lamp #{lamp.serial}: LED electrical test failed")
            return None
        self.log(f"PASS lamp #{lamp.serial}: LED powers on")
        return lamp


class Packaging(Station):
    def __init__(self):
        super().__init__("Packaging")

    def process(self, lamp: BedsideLamp) -> BedsideLamp:
        self.processed += 1
        lamp.packaged = True
        self.log(f"packed lamp #{lamp.serial}")
        return lamp


class ProductionLine:
    """Make components, inspect and assemble them, test and package lamps."""

    COMPONENT_NAMES = COMPONENT_NAMES

    def __init__(self, order_number: int = 0, order_name: str = "",
                 part_variants: Optional[Dict[str, str]] = None,
                 defect_multipliers: Optional[Dict[str, float]] = None):
        self.order_number = order_number
        self.order_name = order_name or "Bedside Lamp"
        part_variants = part_variants or {}
        defect_multipliers = defect_multipliers or {}
        base_rates = {
            "base": 0.03,
            "stem": 0.04,
            "led_module": 0.06,
            "shade": 0.035,
        }
        self.makers = {
            name: ComponentMaker(
                name,
                defect_rate=base_rates[name] * defect_multipliers.get(name, 1.0),
                variant=part_variants.get(name, ""),
                machine_id=f"MKR-{name.upper()}-{order_number or 1}",
            )
            for name in COMPONENT_NAMES
        }
        self.qcs = {
            name: QualityControl(f"QC {name}") for name in COMPONENT_NAMES
        }
        self.bins: Dict[str, Deque[Component]] = {
            name: deque() for name in COMPONENT_NAMES
        }
        self.assembly = AssemblyStation()
        self.final_qc = FinalInspection("Final Inspection")
        self.electrical_test = ElectricalTest()
        self.packaging = Packaging()
        self.shipped: List[BedsideLamp] = []

    def _refill_bins(self) -> None:
        for name in COMPONENT_NAMES:
            while not self.bins[name]:
                part = self.makers[name].process()
                inspected = self.qcs[name].process(part)
                if inspected is not None:
                    self.bins[name].append(inspected)

    def _assemble_one(self) -> Optional[BedsideLamp]:
        parts = {name: self.bins[name].popleft() for name in COMPONENT_NAMES}
        lamp = self.assembly.process(
            parts, self.order_number, self.order_name
        )
        lamp = self.final_qc.process(lamp)
        if lamp is None:
            return None
        lamp = self.electrical_test.process(lamp)
        if lamp is None:
            return None
        return self.packaging.process(lamp)

    def run(self, target: int) -> None:
        if target <= 0:
            raise ValueError("Production target must be a positive integer.")
        print(f"\n=== Starting LED bedside-lamp production: target = {target} ===\n")
        while len(self.shipped) < target:
            self._refill_bins()
            lamp = self._assemble_one()
            if lamp is not None:
                self.shipped.append(lamp)
        self._report()

    def _report(self) -> None:
        print("\n=== Production report ===")
        stations: List[Station] = [
            *self.makers.values(),
            *self.qcs.values(),
            self.assembly,
            self.final_qc,
            self.electrical_test,
            self.packaging,
        ]
        for station in stations:
            print(
                f"{station.name:<20} processed={station.processed:<4} "
                f"rejected={station.rejected}"
            )
        print(f"\nPackaged bedside lamps: {len(self.shipped)}")


if __name__ == "__main__":
    random.seed(42)
    ProductionLine().run(target=5)
