"""Optional InfluxDB metrics publisher."""

from __future__ import annotations

import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class InfluxPublisher:
    def __init__(self) -> None:
        self.url = os.getenv("INFLUX_URL", "http://localhost:8086")
        self.token = os.getenv("INFLUX_TOKEN", "ledlamp-super-secret-token")
        self.org = os.getenv("INFLUX_ORG", "ledlamp-org")
        self.bucket = os.getenv("INFLUX_BUCKET", "ledlamp")

    def write(self, measurement: str, fields: dict, tags: dict | None = None) -> None:
        tag_text = ""
        if tags:
            tag_text = "," + ",".join(
                f"{key}={str(value).replace(' ', '\\\\ ')}"
                for key, value in tags.items()
            )
        field_text = ",".join(
            f"{key}={value}i" if isinstance(value, int) else f"{key}={value}"
            for key, value in fields.items()
        )
        line = f"{measurement}{tag_text} {field_text}"
        params = urlencode({"org": self.org, "bucket": self.bucket, "precision": "ms"})
        request = Request(
            f"{self.url}/api/v2/write?{params}",
            data=line.encode("utf-8"),
            method="POST",
            headers={"Authorization": f"Token {self.token}"},
        )
        try:
            with urlopen(request, timeout=2):
                pass
        except Exception:
            pass
