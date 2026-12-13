"""Generate an animated GIF of the LED desk-lamp production flow."""

import random

from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.patches import Circle, FancyBboxPatch
import matplotlib.pyplot as plt


COMPONENTS = ["base", "led_module", "arm", "shade"]
COLORS = {
    "base": "#42a5f5",
    "led_module": "#ffeb3b",
    "arm": "#ab47bc",
    "shade": "#26a69a",
    "lamp": "#ffca28",
}
LANE_Y = {"base": 8, "led_module": 6, "arm": 4, "shade": 2}
X_MAKE, X_QC, X_BIN = 1.5, 3.5, 5.5
X_ASSEMBLY, X_TEST, X_PACK, X_SHIP = 8.0, 10.0, 12.0, 14.0

random.seed(42)
fig, ax = plt.subplots(figsize=(12, 5.5), dpi=80)
ax.set_xlim(0, 15.5)
ax.set_ylim(-1, 10)
ax.set_aspect("equal")
ax.axis("off")
fig.patch.set_facecolor("#f7f9fc")
ax.text(7.75, 9.5, "LED Desk-Lamp Production Line",
        ha="center", fontsize=18, weight="bold")


def station(x, y, width, height, label, color):
    box = FancyBboxPatch((x-width/2, y-height/2), width, height,
                         boxstyle="round,pad=0.04",
                         facecolor=color, edgecolor="#333")
    ax.add_patch(box)
    ax.text(x, y, label, ha="center", va="center", fontsize=8, weight="bold")


for component, y in LANE_Y.items():
    station(X_MAKE, y, 1.3, 0.9, f"Make\n{component}", "#fff3cd")
    station(X_QC, y, 1.0, 0.9, "QC", "#cce5ff")
    station(X_BIN, y, 1.0, 0.9, "Bin", "#fffacd")
    ax.plot([X_MAKE + 0.65, X_BIN - 0.5], [y, y],
            color="#bbb")
    ax.plot([X_BIN + 0.5, X_ASSEMBLY - 0.9], [y, 5], color="#bbb")

station(X_ASSEMBLY, 5, 1.8, 5, "Assembly", "#ffe4e1")
station(X_TEST, 5, 1.2, 0.9, "Electrical\nTest", "#d1ecf1")
station(X_PACK, 5, 1.2, 0.9, "Pack", "#d4edda")
station(X_SHIP, 5, 1.5, 6, "Shipped", "#e8f5e9")
ax.plot([X_ASSEMBLY + 0.9, X_TEST - 0.6], [5, 5], color="#bbb")
ax.plot([X_TEST + 0.6, X_PACK - 0.6], [5, 5], color="#bbb")
ax.plot([X_PACK + 0.6, X_SHIP - 0.75], [5, 5], color="#bbb")

counter = ax.text(7.75, -0.55, "", ha="center", fontsize=11, weight="bold")


def main():
    random.seed(42)
    bin_counts = {name: 0 for name in COMPONENTS}
    items = []
    rejected = 0
    shipped = 0
    frame_artists = []

    def update(frame):
        nonlocal rejected, shipped
        for artist in frame_artists:
            artist.remove()
        frame_artists.clear()

        if frame % 18 == 0:
            for name in COMPONENTS:
                if random.random() < 0.7:
                    bin_counts[name] += 1

        if frame % 25 == 0 and all(count > 0 for count in bin_counts.values()):
            for name in COMPONENTS:
                bin_counts[name] -= 1
            shipped += 1
        if frame % 31 == 0 and random.random() < 0.12:
            rejected += 1

        for name, y in LANE_Y.items():
            for i in range(min(bin_counts[name], 4)):
                dot = Circle((X_BIN - 0.25 + (i % 2)*0.25,
                              y - 0.2 + (i // 2)*0.25),
                             0.09, facecolor=COLORS[name], edgecolor="#333")
                ax.add_patch(dot)
                frame_artists.append(dot)
        counter.set_text(f"Shipped: {shipped}    Rejected: {rejected}")
        return [counter] + frame_artists

    animation = FuncAnimation(fig, update, frames=260, interval=50)
    animation.save("led_lamp_production_line.gif",
                   writer=PillowWriter(fps=20))


if __name__ == "__main__":
    main()
