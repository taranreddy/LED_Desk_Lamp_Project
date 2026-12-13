"""Bedside-lamp work orders, component variants, and saved recipes."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List


COMPONENT_NAMES = ("base", "stem", "led_module", "shade")

PART_CATALOG: Dict[str, Dict[str, float]] = {
    "base": {
        "Standard Weighted Base": 1.0,
        "Compact Bedside Base": 0.8,
        "Cast-Iron Stability Base": 0.55,
    },
    "stem": {
        "Fixed Stem": 1.0,
        "Adjustable Stem": 0.8,
        "Articulated Stem": 0.65,
    },
    "led_module": {
        "Warm White LED": 1.0,
        "Dimmable Warm LED": 0.7,
        "High-CRI LED": 0.6,
    },
    "shade": {
        "Fabric Shade": 1.0,
        "Frosted Diffuser": 0.65,
        "Focused Reading Shade": 0.7,
    },
}

DEFAULT_PARTS = {
    "base": "Standard Weighted Base",
    "stem": "Fixed Stem",
    "led_module": "Warm White LED",
    "shade": "Fabric Shade",
}

PRESETS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "lamp_presets.json"
)

_BUILTIN_PRESETS: Dict[str, Dict[str, str]] = {
    "Classic Bedside": dict(DEFAULT_PARTS),
    "Adjustable Reading": {
        "base": "Cast-Iron Stability Base",
        "stem": "Adjustable Stem",
        "led_module": "Dimmable Warm LED",
        "shade": "Focused Reading Shade",
    },
    "Soft Glow": {
        "base": "Compact Bedside Base",
        "stem": "Fixed Stem",
        "led_module": "Warm White LED",
        "shade": "Frosted Diffuser",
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

    def defect_multiplier(self, component: str) -> float:
        return PART_CATALOG[component].get(self.part(component), 1.0)

    def multipliers(self) -> Dict[str, float]:
        return {
            component: self.defect_multiplier(component)
            for component in COMPONENT_NAMES
        }

    def parts_summary(self) -> str:
        return "  |  ".join(
            f"{component.replace('_', ' ').title()}: {self.part(component)}"
            for component in COMPONENT_NAMES
        )


def load_presets() -> Dict[str, Dict[str, str]]:
    presets = {name: dict(parts) for name, parts in _BUILTIN_PRESETS.items()}
    if not os.path.exists(PRESETS_FILE):
        return presets

    with open(PRESETS_FILE, "r", encoding="utf-8") as handle:
        saved = json.load(handle)
    if not isinstance(saved, dict):
        raise ValueError(f"Preset file must contain a JSON object: {PRESETS_FILE}")

    for name, parts in saved.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(parts, dict):
            raise ValueError(f"Invalid recipe entry in {PRESETS_FILE}")
        presets[name] = {
            component: parts.get(component, DEFAULT_PARTS[component])
            for component in COMPONENT_NAMES
        }
    return presets


def save_preset(name: str, parts: Dict[str, str]) -> None:
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("Recipe name cannot be empty.")
    for component in COMPONENT_NAMES:
        if parts.get(component) not in PART_CATALOG[component]:
            raise ValueError(f"Choose a valid {component.replace('_', ' ')} variant.")

    presets = load_presets()
    presets[normalized_name] = {
        component: parts[component] for component in COMPONENT_NAMES
    }
    with open(PRESETS_FILE, "w", encoding="utf-8") as handle:
        json.dump(presets, handle, indent=2)


def default_work_orders() -> List[WorkOrder]:
    presets = load_presets()
    return [
        WorkOrder(1, "Classic Bedside", 8,
                  dict(presets["Classic Bedside"])),
        WorkOrder(2, "Adjustable Reading", 6,
                  dict(presets["Adjustable Reading"])),
        WorkOrder(3, "Soft Glow", 6, dict(presets["Soft Glow"])),
    ]
