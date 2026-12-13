"""Backend simulation for a wooden table production line."""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Deque, Dict, List, Optional


class Quality(Enum):
    OK = auto()
    DEFECTIVE = auto()


COMPONENT_NAMES = ("tabletop", "leg_set", "apron_set", "hardware_kit")


@dataclass
class Component:
    name: str
    serial: int
    quality: Quality = Quality.OK


@dataclass
class Table:
    serial: int
    components: Dict[str, Component] = field(default_factory=dict)
    quality: Quality = Quality.OK
    finished: bool = False
    packaged: bool = False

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
    def __init__(self, component_name: str, defect_rate: float = 0.04):
        super().__init__(f"Make {component_name}", defect_rate)
        self.component_name = component_name
        self._counter = 0

    def process(self, _ignored=None) -> Component:
        self._counter += 1
        self.processed += 1
        part = Component(
            name=self.component_name,
            serial=self._counter,
            quality=self._maybe_defect(),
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

    def process(self, parts: Dict[str, Component]) -> Table:
        self._counter += 1
        self.processed += 1
        table = Table(
            serial=self._counter,
            components=parts,
            quality=self._maybe_defect(),
        )
        self.log(f"assembled table #{table.serial} -> {table.quality.name}")
        return table


class FinalInspection(Station):
    def process(self, table: Table) -> Optional[Table]:
        self.processed += 1
        if not table.is_complete():
            self.rejected += 1
            self.log(f"REJECT table #{table.serial}: missing component")
            return None
        if table.quality is Quality.DEFECTIVE:
            self.rejected += 1
            self.log(f"REJECT table #{table.serial}: assembly defect")
            return None
        self.log(f"PASS table #{table.serial}")
        return table


class FinishInspection(Station):
    """Checks the simulated wood-finish quality before packaging."""

    def __init__(self, defect_rate: float = 0.025):
        super().__init__("Finish Inspection", defect_rate)

    def process(self, table: Table) -> Optional[Table]:
        self.processed += 1
        if self._maybe_defect() is Quality.DEFECTIVE:
            self.rejected += 1
            self.log(f"REJECT table #{table.serial}: finish defect")
            return None
        table.finished = True
        self.log(f"PASS table #{table.serial}: finish cured")
        return table


class Packaging(Station):
    def __init__(self):
        super().__init__("Packaging")

    def process(self, table: Table) -> Table:
        self.processed += 1
        table.packaged = True
        self.log(f"packed table #{table.serial}")
        return table


class ProductionLine:
    """Make table components, inspect, assemble, finish, and package tables."""

    COMPONENT_NAMES = COMPONENT_NAMES

    def __init__(self):
        self.makers = {
            name: ComponentMaker(name, defect_rate={
                "tabletop": 0.035,
                "leg_set": 0.04,
                "apron_set": 0.03,
                "hardware_kit": 0.02,
            }[name])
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
        self.finish_inspection = FinishInspection()
        self.packaging = Packaging()
        self.shipped: List[Table] = []

    def _refill_bins(self) -> None:
        for name in COMPONENT_NAMES:
            while not self.bins[name]:
                part = self.makers[name].process()
                inspected = self.qcs[name].process(part)
                if inspected is not None:
                    self.bins[name].append(inspected)

    def _assemble_one(self) -> Optional[Table]:
        parts = {name: self.bins[name].popleft() for name in COMPONENT_NAMES}
        table = self.assembly.process(parts)
        table = self.final_qc.process(table)
        if table is None:
            return None
        table = self.finish_inspection.process(table)
        if table is None:
            return None
        return self.packaging.process(table)

    def produce_one(self) -> Optional[Table]:
        """Attempt one table using the same component/QC/assembly flow as run()."""
        self._refill_bins()
        table = self._assemble_one()
        if table is not None:
            self.shipped.append(table)
        return table

    def run(self, target: int) -> None:
        if target <= 0:
            raise ValueError("Production target must be a positive integer.")
        print(f"\n=== Starting wooden-table production: target = {target} ===\n")
        while len(self.shipped) < target:
            self.produce_one()
        self._report()

    def _report(self) -> None:
        print("\n=== Production report ===")
        stations: List[Station] = [
            *self.makers.values(),
            *self.qcs.values(),
            self.assembly,
            self.final_qc,
            self.finish_inspection,
            self.packaging,
        ]
        for station in stations:
            print(
                f"{station.name:<20} processed={station.processed:<4} "
                f"rejected={station.rejected}"
            )
        print(f"\nPackaged wooden tables: {len(self.shipped)}")


if __name__ == "__main__":
    random.seed(42)
    ProductionLine().run(target=5)
