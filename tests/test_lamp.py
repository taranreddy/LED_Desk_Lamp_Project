import random
import unittest

from lamp import ProductionLine, LampType, Component, QualityControl, Quality
from mes import MES, LineStatus
from work_orders import WorkOrder, DEFAULT_PARTS


class LampProductionTests(unittest.TestCase):
    def test_default_line_assembles_complete_lamp(self):
        random.seed(7)
        line = ProductionLine(
            lamp_type=LampType.STANDARD,
            order_number=1,
            order_name="Test Lamp",
            part_variants=DEFAULT_PARTS,
            defect_multipliers={"base": 0.0, "led_module": 0.0,
                                "arm": 0.0, "shade": 0.0},
        )
        for _ in range(20):
            line.refill_bins()
            lamp = line.assemble_one()
            if lamp is not None:
                self.assertTrue(lamp.is_complete())
                self.assertTrue(lamp.packaged)
                return
        self.fail("No lamp was assembled")

    def test_mes_counts_production_and_target(self):
        order = WorkOrder(1, "Test Lamp", 2, dict(DEFAULT_PARTS))
        mes = MES()
        mes.configure([order])
        mes.set_status(1, LineStatus.RUNNING)
        self.assertFalse(mes.record_produced(1))
        self.assertTrue(mes.record_produced(1))
        self.assertEqual(mes.data(1).produced, 2)
        self.assertEqual(mes.data(1).status, LineStatus.DONE)

    def test_rejected_component_is_not_accepted(self):
        component = Component("base", 1, Quality.DEFECTIVE)
        qc = QualityControl("QC base")
        self.assertIsNone(qc.process(component))


if __name__ == "__main__":
    unittest.main()
