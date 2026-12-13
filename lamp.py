"""LED desk lamp production-line domain model and simulation."""

from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Deque, Dict, Optional


class Quality(Enum):
    OK = auto()
    DEFECTIVE = auto()


class LampType(Enum):
    STANDARD = "Standard Lamp"
    PREMIUM = "Premium Lamp"
    PRO = "Professional Lamp"


COMPONENT_NAMES = ("base", "led_module", "arm", "shade")


@dataclass
class Component:
    name: str
    serial: int
    quality: Quality = Quality.OK
    variant: str = ""
    machine: str = ""
    timestamp: float = field(default_factory=time.time)


@dataclass
class DeskLamp:
    serial: int
    lamp_type: LampType
    components: Dict[str, Component] = field(default_factory=dict)
    quality: Quality = Quality.OK
    packaged: bool = False
    order_number: int = 0
    order_name: str = ""
    timestamp: float = field(default_factory=time.time)

    def is_complete(self) -> bool:
        return all(self.components.get(name) is not None for name in COMPONENT_NAMES)


class Station(ABC):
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


class ComponentMaker(Station):
    def __init__(self, component_name: str, defect_rate: float,
                 variant: str = "", machine_id: str = ""):
        super().__init__(f"Make {component_name}", defect_rate)
        self.component_name = component_name
        self.variant = variant
        self.machine_id = machine_id or f"MKR-{component_name.upper()}-1"
        self._counter = 0

    def process(self, _ignored=None) -> Component:
        self._counter += 1
        self.processed += 1
        return Component(
            name=self.component_name,
            serial=self._counter,
            quality=self._maybe_defect(),
            variant=self.variant,
            machine=self.machine_id,
        )


class QualityControl(Station):
    def process(self, item: Component) -> Optional[Component]:
        self.processed += 1
        if item.quality is Quality.DEFECTIVE:
            self.rejected += 1
            return None
        return item


class AssemblyStation(Station):
    def __init__(self, defect_rate: float = 0.015):
        super().__init__("Assembly", defect_rate)
        self._counter = 0

    def process(self, parts: Dict[str, Component], lamp_type: LampType,
                order_number: int = 0, order_name: str = "") -> DeskLamp:
        self._counter += 1
        self.processed += 1
        return DeskLamp(
            serial=self._counter,
            lamp_type=lamp_type,
            components=parts,
            quality=self._maybe_defect(),
            order_number=order_number,
            order_name=order_name,
        )


class FinalInspection(Station):
    def process(self, lamp: DeskLamp) -> Optional[DeskLamp]:
        self.processed += 1
        if not lamp.is_complete():
            self.rejected += 1
            return None
        if lamp.quality is Quality.DEFECTIVE:
            self.rejected += 1
            return None
        return lamp


class ElectricalTest(Station):
    def __init__(self, defect_rate: float = 0.025):
        super().__init__("Electrical Test", defect_rate)

    def process(self, lamp: DeskLamp) -> Optional[DeskLamp]:
        self.processed += 1
        if self._maybe_defect() is Quality.DEFECTIVE:
            self.rejected += 1
            return None
        return lamp


class Packaging(Station):
    def process(self, lamp: DeskLamp) -> DeskLamp:
        self.processed += 1
        lamp.packaged = True
        return lamp


class ProductionLine:
    COMPONENT_NAMES = COMPONENT_NAMES

    def __init__(self, lamp_type: LampType = LampType.STANDARD,
                 order_number: int = 0, order_name: str = "",
                 part_variants: Optional[Dict[str, str]] = None,
                 defect_multipliers: Optional[Dict[str, float]] = None):
        self.lamp_type = lamp_type
        self.order_number = order_number
        self.order_name = order_name or lamp_type.value
        part_variants = part_variants or {}
        defect_multipliers = defect_multipliers or {}
        base_rates = {"base": 0.035, "led_module": 0.06,
                      "arm": 0.04, "shade": 0.035}
        self.makers = {
            name: ComponentMaker(
                name,
                base_rates[name] * defect_multipliers.get(name, 1.0),
                variant=part_variants.get(name, ""),
                machine_id=f"MKR-{name.upper()}-{order_number or 1}",
            )
            for name in COMPONENT_NAMES
        }
        self.qcs = {name: QualityControl(f"QC {name}") for name in COMPONENT_NAMES}
        self.bins: Dict[str, Deque[Component]] = {
            name: deque() for name in COMPONENT_NAMES
        }
        self.assembly = AssemblyStation()
        self.final_qc = FinalInspection("Final QC")
        self.electrical_test = ElectricalTest()
        self.packaging = Packaging("Packaging")
        self.shipped = []

    def refill_bins(self) -> None:
        for name in COMPONENT_NAMES:
            while not self.bins[name]:
                raw = self.makers[name].process()
                inspected = self.qcs[name].process(raw)
                if inspected is not None:
                    self.bins[name].append(inspected)

    def assemble_one(self) -> Optional[DeskLamp]:
        parts = {name: self.bins[name].popleft() for name in COMPONENT_NAMES}
        lamp = self.assembly.process(
            parts, self.lamp_type, self.order_number, self.order_name
        )
        lamp = self.final_qc.process(lamp)
        if lamp is None:
            return None
        lamp = self.electrical_test.process(lamp)
        if lamp is None:
            return None
        return self.packaging.process(lamp)
