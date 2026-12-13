"""Non-blocking InfluxDB writer shared by the HMI and container producer."""

from __future__ import annotations

import os
import queue
import threading
from typing import Mapping, Union

FieldValue = Union[float, int, str, bool]


class InfluxDBWriter(threading.Thread):
    """Write table-line samples without blocking production or the Tk UI."""

    def __init__(self, status_queue: queue.Queue, source: str):
        super().__init__(daemon=True, name=f"InfluxDBWriter-{source}")
        self._status_queue = status_queue
        self._source = source
        self._samples: queue.Queue = queue.Queue(maxsize=256)
        self._stop_requested = threading.Event()
        self._last_error = ""

    def push(self, fields: Mapping[str, FieldValue]) -> None:
        try:
            self._samples.put_nowait(dict(fields))
        except queue.Full:
            self._publish_status(
                "Telemetry queue is full; a sample was dropped.", error=True
            )

    def stop(self) -> None:
        self._stop_requested.set()

    def _publish_status(self, message: str, error: bool = False) -> None:
        self._status_queue.put(
            {"type": "influx_status", "message": message, "error": error}
        )

    def run(self) -> None:
        try:
            from influxdb_client import InfluxDBClient, Point
            from influxdb_client.client.write_api import SYNCHRONOUS
            from influxdb_client.rest import ApiException
        except ImportError as exc:
            self._publish_status(
                f"InfluxDB client unavailable: {exc}. Install requirements.txt.",
                error=True,
            )
            return

        url = os.getenv("INFLUX_URL", "http://localhost:8086")
        token = os.getenv("INFLUX_TOKEN", "table-e10-local-token")
        org = os.getenv("INFLUX_ORG", "table-e10")
        bucket = os.getenv("INFLUX_BUCKET", "table-production")
        client = InfluxDBClient(url=url, token=token, org=org, timeout=5000)
        write_api = client.write_api(write_options=SYNCHRONOUS)
        connected = False
        try:
            while not self._stop_requested.is_set():
                try:
                    fields = self._samples.get(timeout=0.25)
                except queue.Empty:
                    continue
                point = Point("table_line").tag("line", "table-e10").tag(
                    "source", self._source
                )
                for name, value in fields.items():
                    point = point.field(name, value)
                try:
                    write_api.write(bucket=bucket, record=point)
                except (ApiException, OSError, ValueError) as exc:
                    message = f"InfluxDB write failed: {exc}"
                    if message != self._last_error:
                        self._publish_status(message, error=True)
                        self._last_error = message
                    connected = False
                    continue
                if not connected:
                    self._publish_status("Connected to InfluxDB.")
                    self._last_error = ""
                    connected = True
        finally:
            write_api.close()
            client.close()
