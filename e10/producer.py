"""Headless wooden-table simulator that publishes telemetry for Grafana."""

from __future__ import annotations

import queue
import random
import signal
import threading
import time

from prod import ProductionLine
from telemetry import InfluxDBWriter
from thermal import (
    CURING_MIN_C,
    CURING_SETPOINT_C,
    FinishCuringOven,
)

PRODUCTION_INTERVAL_SECONDS = 8.0
HEATER_TRIP_PROBABILITY = 0.002
HEATER_TRIP_TICKS = (35, 55)


def main() -> None:
    stop_event = threading.Event()
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop_event.set())

    telemetry_status = queue.Queue()
    writer = InfluxDBWriter(telemetry_status, source="table-e10")
    writer.start()
    line = ProductionLine()
    oven = FinishCuringOven()
    heater_trip_remaining = 0
    tables_total = 0
    next_production_at = time.monotonic()
    print("Table E10 telemetry producer started; Ctrl+C to stop.")

    try:
        while not stop_event.is_set():
            if heater_trip_remaining:
                heater_enabled = False
                heater_trip_remaining -= 1
            elif random.random() < HEATER_TRIP_PROBABILITY:
                heater_enabled = False
                heater_trip_remaining = random.randint(*HEATER_TRIP_TICKS) - 1
            else:
                heater_enabled = True

            reading = oven.step(heater_enabled)
            if not reading.fault and time.monotonic() >= next_production_at:
                if line.produce_one() is not None:
                    tables_total += 1
                next_production_at = (
                    time.monotonic() + PRODUCTION_INTERVAL_SECONDS
                )

            rejected_total = sum(
                station.rejected
                for station in (
                    *line.makers.values(),
                    *line.qcs.values(),
                    line.assembly,
                    line.final_qc,
                    line.finish_inspection,
                )
            )
            state = "Fault" if reading.fault else (
                "Productive" if tables_total else "Standby"
            )
            writer.push({
                "curing_temp_c": reading.temperature_c,
                "curing_setpoint_c": CURING_SETPOINT_C,
                "curing_min_c": CURING_MIN_C,
                "heater_output_pct": reading.heater_output_pct,
                "heater_on": int(reading.heater_enabled),
                "fault": int(reading.fault),
                "tables_total": tables_total,
                "rejected_total": rejected_total,
                "state": state,
            })
            print(
                f"temp={reading.temperature_c:5.2f} C  "
                f"heater={reading.heater_output_pct:5.1f}%  "
                f"fault={int(reading.fault)}  tables={tables_total}  "
                f"rejected={rejected_total}",
                flush=True,
            )
            while True:
                try:
                    status = telemetry_status.get_nowait()
                except queue.Empty:
                    break
                level = "ERROR" if status.get("error") else "INFO"
                print(f"[InfluxDB {level}] {status['message']}", flush=True)
            stop_event.wait(1.0)
    finally:
        writer.stop()
        writer.join(timeout=3.0)
        while True:
            try:
                status = telemetry_status.get_nowait()
            except queue.Empty:
                break
            level = "ERROR" if status.get("error") else "INFO"
            print(f"[InfluxDB {level}] {status['message']}", flush=True)
        print("Table E10 telemetry producer stopped.")


if __name__ == "__main__":
    main()
