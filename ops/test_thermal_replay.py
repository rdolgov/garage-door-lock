import unittest

from ops.thermal_replay import ThermalGate


class ThermalGateTests(unittest.TestCase):
    def test_pause_has_hysteresis_and_resumes_only_after_cooling(self):
        gate=ThermalGate()
        self.assertIsNone(gate.observe(84.9,0))
        self.assertEqual(gate.observe(85.,1),'pause')
        self.assertIsNone(gate.observe(84.,2))
        self.assertEqual(gate.observe(82.,3),'resume')
        self.assertIsNone(gate.paused_at)
        self.assertEqual(gate.observe(85.1,4),'pause')

    def test_hot_pause_is_bounded(self):
        gate=ThermalGate(maximum_pause=10.)
        gate.observe(85.,0)
        with self.assertRaisesRegex(RuntimeError,'did not cool'):gate.observe(84.,10)

    def test_invalid_readings_and_unsafe_limits_fail(self):
        for temperature in (float('nan'),float('inf'),-1,0,130):
            with self.assertRaises(ValueError):ThermalGate().observe(temperature,0)
        with self.assertRaises(ValueError):ThermalGate(limit=90.)
        with self.assertRaises(ValueError):ThermalGate(resume=85.)


if __name__ == '__main__':unittest.main()
