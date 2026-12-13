import unittest
from unittest.mock import patch

from prod import COMPONENT_NAMES, ProductionLine
from thermal import CURING_MIN_C, FinishCuringOven


class ProductionLineTests(unittest.TestCase):
    def test_produce_one_returns_a_finished_packaged_table(self):
        line = ProductionLine()
        with patch("prod.random.random", return_value=0.99):
            table = line.produce_one()

        self.assertIsNotNone(table)
        self.assertTrue(table.is_complete())
        self.assertTrue(table.finished)
        self.assertTrue(table.packaged)
        self.assertEqual(set(table.components), set(COMPONENT_NAMES))
        self.assertEqual(line.shipped, [table])


class FinishCuringOvenTests(unittest.TestCase):
    def test_disabled_heater_triggers_low_temperature_fault(self):
        oven = FinishCuringOven()
        with patch("thermal.random.uniform", return_value=0.0):
            reading = None
            for _ in range(40):
                reading = oven.step(heater_enabled=False)

        self.assertIsNotNone(reading)
        self.assertTrue(reading.fault)
        self.assertLess(reading.temperature_c, CURING_MIN_C)
        self.assertEqual(reading.heater_output_pct, 0.0)

    def test_step_rejects_non_positive_interval(self):
        oven = FinishCuringOven()
        with self.assertRaises(ValueError):
            oven.step(heater_enabled=True, dt=0)


if __name__ == "__main__":
    unittest.main()
