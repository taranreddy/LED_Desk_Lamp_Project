"""Work-order catalog, recipes, and persistence."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List


COMPONENT_NAMES = ("base", "led_module", "arm", "shade")

PART_CATALOG = {
    "base": {
        "Standard Metal Base": 1.0,
        "Heavy Premium Base": 0.5,
    },
    "led_module": {
        "Warm White LED": 1.0,
        "Dimmable LED": 0.6,
        "High-CRI LED": 0.3,
    },
    "arm": {
        "Fixed Arm": 1.0,
        "Adjustable Arm": 0.7,
        "Articulating Arm": 0.4,
    },
    "shade": {
        "Standard Shade": 1.0,
        "Wide Diffuser": 0.7,
        "Microprism Shade": 0.4,
    },
}

DEFAULT_PARTS = {
    "base": "Standard Metal Base",
    "led_module": "Warm White LED",
    "arm": "Fixed Arm",
    "shade": "Standard Shade",
}

PRESETS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lamp_presets.json")

BUILTIN_PRESETS = {
    "Study Lamp": dict(DEFAULT_PARTS),
    "Premium Lamp": {
        "base": "Heavy Premium Base",
        "led_module": "Dimmable LED",
        "arm": "Adjustable Arm",
        "shade": "Wide Diffuser",
    },
    "Professional Lamp": {
        "base": "Heavy Premium Base",
        "led_module": "High-CRI LED",
        "arm": "Articulating Arm",
        "shade": "Microprism Shade",
    },
}


@dataclass
class WorkOrder:
    order_number: int
    name: str
    quantity: int
    parts: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PARTS))

    def part(self, component: str) -> str:
        return self.parts.get(component, DEFAULT_PARTS[component])

    def multipliers(self) -> Dict[str, float]:
        return {
            component: PART_CATALOG[component].get(self.part(component), 1.0)
            for component in COMPONENT_NAMES
        }

    def parts_summary(self) -> str:
        return " | ".join(
            f"{component.replace('_', ' ').title()}: {self.part(component)}"
            for component in COMPONENT_NAMES
        )


def load_presets() -> Dict[str, Dict[str, str]]:
    presets = dict(BUILTIN_PRESETS)
    if os.path.exists(PRESETS_FILE):
        try:
            with open(PRESETS_FILE, "r", encoding="utf-8") as handle:
                saved = json.load(handle)
            if isinstance(saved, dict):
                presets.update(saved)
        except (OSError, json.JSONDecodeError):
            pass
    return presets


def save_preset(name: str, parts: Dict[str, str]) -> None:
    presets = load_presets()
    presets[name] = {component: parts.get(component, DEFAULT_PARTS[component])
                     for component in COMPONENT_NAMES}
    with open(PRESETS_FILE, "w", encoding="utf-8") as handle:
        json.dump(presets, handle, indent=2)


def default_work_orders() -> List[WorkOrder]:
    presets = load_presets()
    return [
        WorkOrder(1, "Study Lamp", 8, dict(presets["Study Lamp"])),
        WorkOrder(2, "Premium Lamp", 6, dict(presets["Premium Lamp"])),
        WorkOrder(3, "Professional Lamp", 4, dict(presets["Professional Lamp"])),
    ]
