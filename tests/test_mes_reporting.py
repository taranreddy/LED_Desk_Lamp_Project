import queue
import random
import re
import tempfile
import threading
import unittest
from pathlib import Path

from hmi import InstrumentedLine
from mes import LineStatus, MES
from prod import BedsideLamp, Component, Quality
from reporting import create_production_report
from work_orders import DEFAULT_PARTS, WorkOrder


def _test_lamp(order_number=1):
    parts = {
        name: Component(
            name=name,
            serial=serial,
            quality=Quality.OK,
            variant=DEFAULT_PARTS[name],
            machine=f"TEST-{name.upper()}",
        )
        for serial, name in enumerate(DEFAULT_PARTS, start=1)
    }
    return BedsideLamp(
        serial=1,
        components=parts,
        packaged=True,
        order_number=order_number,
        order_name="Test batch",
    )


class MesReportingTests(unittest.TestCase):
    def test_part_variant_applies_its_quality_multiplier(self):
        parts = dict(DEFAULT_PARTS)
        parts["base"] = "Cast-Iron Stability Base"
        order = WorkOrder(1, "Stable base", 1, parts)

        self.assertEqual(order.multipliers()["base"], 0.55)

    def test_instrumented_line_records_target_and_genealogy(self):
        order = WorkOrder(1, "Smoke test", 1, dict(DEFAULT_PARTS))
        mes = MES()
        mes.configure([order])
        events = queue.Queue()
        random.seed(42)

        InstrumentedLine(
            order, events, threading.Event(), mes
        ).run_until_done()

        data = mes.data(order.order_number)
        self.assertEqual(data.produced, 1)
        self.assertEqual(data.status, LineStatus.DONE)
        self.assertEqual(len(mes.genealogy), 1)
        self.assertEqual(mes.genealogy[0].order_name, order.name)
        self.assertTrue(any(event[0] == "shipped" for event in list(events.queue)))

    def test_reconfiguration_archives_prior_order_totals(self):
        mes = MES()
        first = WorkOrder(1, "First", 2, dict(DEFAULT_PARTS))
        mes.configure([first])
        mes.set_status(1, LineStatus.STOPPED)
        mes.record_produced(1)
        mes.record_rejected(1, "LED module", "QC", "Electrical defect")
        mes.record_genealogy(_test_lamp())

        mes.configure([WorkOrder(1, "Second", 3, dict(DEFAULT_PARTS))])
        snapshot = mes.report_snapshot()

        self.assertEqual(snapshot["total_target"], 5)
        self.assertEqual(snapshot["total_produced"], 1)
        self.assertEqual(snapshot["total_rejected"], 1)
        self.assertEqual(snapshot["orders"][0]["name"], "First")
        self.assertEqual(snapshot["orders"][0]["status"], "Stopped")
        self.assertEqual(snapshot["genealogy"][0]["components"][0]["serial"], 1)

    def test_pdf_contains_session_summary_and_valid_cross_reference(self):
        mes = MES()
        order = WorkOrder(1, "Classic bedside", 1, dict(DEFAULT_PARTS))
        mes.configure([order])
        lamp = _test_lamp()
        mes.record_genealogy(lamp)
        mes.record_produced(1)
        snapshot = mes.report_snapshot()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "production.pdf"
            create_production_report(snapshot, str(path))
            pdf = path.read_bytes()

        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(b"Packaged lamps: 1", pdf)
        self.assertIn(b"Standard Weighted Base", pdf)
        xref_offset = int(re.search(rb"startxref\n(\d+)", pdf).group(1))
        self.assertEqual(pdf[xref_offset:xref_offset + 4], b"xref")
        self.assertTrue(pdf.endswith(b"%%EOF\n"))


if __name__ == "__main__":
    unittest.main()
