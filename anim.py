"""Create a GIF animation of the LED bedside-lamp production line."""

import random
from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.patches import Circle, FancyBboxPatch
import matplotlib.pyplot as plt

COMPONENTS = ("base", "stem", "led_module", "shade")
COLORS = {
    "base": "#3498db",
    "stem": "#8e6cc5",
    "led_module": "#f1c40f",
    "shade": "#2ecc71",
    "lamp": "#f39c12",
}
X_MAKER, X_QC, X_BIN = 1.5, 3.5, 5.5
X_ASSEMBLY, X_FINAL_QC = 7.6, 9.5
X_ELECTRICAL, X_PACKAGING, X_SHIPPED = 11.2, 13.0, 15.0
LANE_Y = {"base": 8, "stem": 6, "led_module": 4, "shade": 2}
LAMP_Y = 5
SPEED = 0.13
TOTAL_FRAMES = 260


def build_animation():
    random.seed(42)
    figure, axis = plt.subplots(figsize=(13, 5.5), dpi=80)
    axis.set_xlim(0, 16.3)
    axis.set_ylim(-1, 10)
    axis.set_aspect("equal")
    axis.axis("off")
    figure.patch.set_facecolor("#f7f9fc")
    axis.text(
        8.15, 9.5, "LED Bedside-Lamp Production Line",
        ha="center", fontsize=18, weight="bold", color="#222222",
    )

    def station(x, y, width, height, label, color):
        patch = FancyBboxPatch(
            (x - width / 2, y - height / 2), width, height,
            boxstyle="round,pad=0.04", facecolor=color,
            edgecolor="#333333", linewidth=1.2, zorder=2,
        )
        axis.add_patch(patch)
        axis.text(
            x, y, label, ha="center", va="center",
            fontsize=8, weight="bold", zorder=3,
        )

    for component in COMPONENTS:
        y = LANE_Y[component]
        station(X_MAKER, y, 1.4, 0.9, f"Make\n{component.replace('_', ' ')}", "#fff3cd")
        station(X_QC, y, 1.0, 0.9, "QC", "#cce5ff")
        station(X_BIN, y, 1.0, 0.9, "Bin", "#fffacd")
        axis.plot([X_MAKER + 0.7, X_BIN - 0.5], [y, y],
                  color="#bbbbbb", linewidth=1, zorder=1)
        axis.plot([X_BIN + 0.5, X_ASSEMBLY - 0.9], [y, LAMP_Y],
                  color="#bbbbbb", linewidth=1, zorder=1)

    station(X_ASSEMBLY, LAMP_Y, 1.8, 5.0, "Assembly", "#ffe4e1")
    station(X_FINAL_QC, LAMP_Y, 1.3, 0.9, "Final\nQC", "#cce5ff")
    station(X_ELECTRICAL, LAMP_Y, 1.5, 0.9, "Electrical\ntest", "#fff3cd")
    station(X_PACKAGING, LAMP_Y, 1.3, 0.9, "Pack", "#d4edda")
    station(X_SHIPPED, LAMP_Y, 1.6, 6.0, "Shipped", "#e8f5e9")

    stations = (
        (X_ASSEMBLY + 0.9, X_FINAL_QC - 0.65),
        (X_FINAL_QC + 0.65, X_ELECTRICAL - 0.75),
        (X_ELECTRICAL + 0.75, X_PACKAGING - 0.65),
        (X_PACKAGING + 0.65, X_SHIPPED - 0.8),
    )
    for start, end in stations:
        axis.plot([start, end], [LAMP_Y, LAMP_Y],
                  color="#bbbbbb", linewidth=1, zorder=1)

    counter = axis.text(
        8.15, -0.55, "", ha="center", fontsize=11, weight="bold"
    )
    bin_labels = {
        component: axis.text(
            X_BIN, LANE_Y[component] - 0.6, "",
            ha="center", fontsize=8, weight="bold",
        )
        for component in COMPONENTS
    }

    items = []
    bins = {component: 0 for component in COMPONENTS}
    spawn_timers = {
        component: random.randint(0, 15) for component in COMPONENTS
    }
    counters = {
        "made": {component: 0 for component in COMPONENTS},
        "rejected": 0,
        "shipped": 0,
    }
    in_flight_to_assembly = 0
    artists = []
    shipped_dots = []

    def spawn_components():
        for component in COMPONENTS:
            spawn_timers[component] -= 1
            if spawn_timers[component] <= 0:
                counters["made"][component] += 1
                items.append({
                    "type": component, "kind": "component",
                    "x": X_MAKER, "y": LANE_Y[component],
                    "defective": random.random() < 0.045,
                    "stage": "to_qc",
                })
                spawn_timers[component] = random.randint(22, 38)

    def step_components(to_remove):
        nonlocal in_flight_to_assembly
        for item in items:
            if item["kind"] != "component":
                continue
            stage = item["stage"]
            if stage == "to_qc":
                item["x"] += SPEED
                if item["x"] >= X_QC:
                    item["stage"] = "falling" if item["defective"] else "to_bin"
            elif stage == "to_bin":
                item["x"] += SPEED
                if item["x"] >= X_BIN:
                    bins[item["type"]] += 1
                    to_remove.append(item)
            elif stage == "falling":
                item["y"] -= SPEED * 1.4
                if item["y"] < -0.5:
                    counters["rejected"] += 1
                    to_remove.append(item)
            elif stage == "to_assembly":
                target_x, target_y = X_ASSEMBLY - 0.5, LAMP_Y
                dx, dy = target_x - item["x"], target_y - item["y"]
                distance = (dx * dx + dy * dy) ** 0.5
                if distance < SPEED:
                    in_flight_to_assembly += 1
                    to_remove.append(item)
                else:
                    item["x"] += SPEED * dx / distance
                    item["y"] += SPEED * dy / distance

    def step_lamps(to_remove):
        stages = {
            "to_final_qc": ("to_electrical", X_FINAL_QC),
            "to_electrical": ("to_packaging", X_ELECTRICAL),
            "to_packaging": ("to_shipped", X_PACKAGING),
            "to_shipped": ("done", X_SHIPPED),
        }
        for item in items:
            if item["kind"] != "lamp":
                continue
            stage = item["stage"]
            next_stage, target = stages[stage]
            item["x"] += SPEED
            if item["x"] < target:
                continue
            failed = (
                stage == "to_final_qc" and item["assembly_defect"]
            ) or (
                stage == "to_electrical" and item["electrical_defect"]
            )
            if failed:
                counters["rejected"] += 1
                to_remove.append(item)
            elif next_stage == "done":
                counters["shipped"] += 1
                index = counters["shipped"] - 1
                x = X_SHIPPED - 0.55 + (index % 4) * 0.32
                y = LAMP_Y - 2 + (index // 4) * 0.45
                dot = Circle(
                    (x, y), 0.12, facecolor=COLORS["lamp"],
                    edgecolor="#333333", zorder=4,
                )
                axis.add_patch(dot)
                shipped_dots.append(dot)
                to_remove.append(item)
            else:
                item["stage"] = next_stage

    def dispatch_assembly(frame):
        in_flight = any(
            item["kind"] == "component" and item["stage"] == "to_assembly"
            for item in items
        )
        if not in_flight and all(bins[component] for component in COMPONENTS) \
                and frame % 12 == 0:
            for component in COMPONENTS:
                bins[component] -= 1
                items.append({
                    "type": component, "kind": "component",
                    "x": X_BIN, "y": LANE_Y[component],
                    "stage": "to_assembly",
                })

    def emit_lamp():
        nonlocal in_flight_to_assembly
        if in_flight_to_assembly >= len(COMPONENTS):
            in_flight_to_assembly -= len(COMPONENTS)
            items.append({
                "type": "lamp", "kind": "lamp",
                "x": X_ASSEMBLY + 0.5, "y": LAMP_Y,
                "assembly_defect": random.random() < 0.02,
                "electrical_defect": random.random() < 0.02,
                "stage": "to_final_qc",
            })

    def render():
        for item in items:
            radius = 0.22 if item["kind"] == "lamp" else 0.17
            patch = Circle(
                (item["x"], item["y"]), radius,
                facecolor=COLORS[item["type"]],
                edgecolor="#222222", linewidth=1, zorder=5,
            )
            axis.add_patch(patch)
            artists.append(patch)
        for component in COMPONENTS:
            for index in range(min(bins[component], 4)):
                patch = Circle(
                    (X_BIN - 0.25 + (index % 2) * 0.25,
                     LANE_Y[component] - 0.2 + (index // 2) * 0.25),
                    0.09, facecolor=COLORS[component],
                    edgecolor="#333333", zorder=3,
                )
                axis.add_patch(patch)
                artists.append(patch)
            bin_labels[component].set_text(
                f"x{bins[component]}" if bins[component] else ""
            )

    def update(frame):
        for artist in artists:
            artist.remove()
        artists.clear()
        spawn_components()
        to_remove = []
        step_components(to_remove)
        step_lamps(to_remove)
        for item in to_remove:
            if item in items:
                items.remove(item)
        dispatch_assembly(frame)
        emit_lamp()
        render()

        made = counters["made"]
        counter.set_text(
            f"Components made: base {made['base']}  stem {made['stem']}  "
            f"LED {made['led_module']}  shade {made['shade']}     "
            f"Rejected: {counters['rejected']}     "
            f"Packaged: {counters['shipped']}"
        )
        return [counter] + list(bin_labels.values()) + artists + shipped_dots

    animation = FuncAnimation(
        figure, update, frames=TOTAL_FRAMES, interval=50, blit=False
    )
    return figure, animation


if __name__ == "__main__":
    figure, animation = build_animation()
    animation.save("led_bedside_lamp.gif", writer=PillowWriter(fps=20))
    plt.close(figure)
    print("Saved animation to led_bedside_lamp.gif")
