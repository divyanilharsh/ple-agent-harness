import unittest

from pleharness.engineering import (
    ConvergenceError, check_diaphragm, check_footing, check_pipe,
    check_scenarios, check_voltage_drop, converge_friction,
)
from pleharness.joins import UnitError


class EngineeringTests(unittest.TestCase):
    def test_civil_footing_positive_boundary_mutation(self):
        ok = check_footing(load=100, length=10, width=10, allowable_bearing=2000)
        self.assertTrue(ok["ok"], ok)
        self.assertAlmostEqual(ok["results"]["bearing_pressure_psf"], 1000.0)
        boundary = check_footing(load=200, length=10, width=10, allowable_bearing=2000)
        self.assertTrue(boundary["ok"])  # exact boundary passes
        bad = check_footing(load=300, length=10, width=10, allowable_bearing=2000)
        self.assertFalse(bad["ok"])
        self.assertIn("BEARING_EXCEEDED", {f["code"] for f in bad["findings"]})
        # unit conversion: dimensions in inches and allowable in kPa
        conv = check_footing(load=100, length=120, width=120, dim_unit="in",
                             allowable_bearing=95.76, bearing_unit="kPa")
        self.assertTrue(conv["ok"])
        self.assertAlmostEqual(conv["results"]["area_sf"], 100.0)
        with self.assertRaises(UnitError):
            check_footing(load=100, length=10, width=10, allowable_bearing=2000,
                          dim_unit="kip")
        settle = check_footing(load=100, length=10, width=10, allowable_bearing=2000,
                               settlement_in=1.2, settlement_limit_in=1.0)
        self.assertIn("SETTLEMENT_EXCEEDED", {f["code"] for f in settle["findings"]})

    def test_mechanical_pipe_and_convergence(self):
        res = converge_friction(0.0005, 100000)
        self.assertTrue(res["converged"])
        self.assertLessEqual(res["residual"], res["tolerance"])
        self.assertGreater(res["friction_factor"], 0.01)
        with self.assertRaises(ConvergenceError):
            converge_friction(0.0005, 100000, max_iter=0)
        ok = check_pipe(flow=80, diameter=2, length=100, available_head_ft=100)
        self.assertTrue(ok["ok"], ok)
        bad = check_pipe(flow=80, diameter=2, length=100, available_head_ft=0.01)
        self.assertFalse(bad["ok"])
        self.assertIn("HEAD_EXCEEDED", {f["code"] for f in bad["findings"]})
        vel = check_pipe(flow=200, diameter=2, length=10, max_velocity_fps=10)
        self.assertIn("VELOCITY_EXCEEDED", {f["code"] for f in vel["findings"]})
        conv = check_pipe(flow=80, diameter=50.8, diameter_unit="mm", length=100)
        self.assertAlmostEqual(conv["results"]["diameter_in"], 2.0, places=6)
        with self.assertRaises(UnitError):
            check_pipe(flow=80, flow_unit="lps", diameter=2, length=100)
        scenarios = check_scenarios(check_pipe, [
            {"flow": 80, "diameter": 2, "length": 100, "available_head_ft": 100},
            {"flow": 80, "diameter": 2, "length": 100, "available_head_ft": 0.01},
        ])
        self.assertFalse(scenarios["ok"])
        self.assertEqual(len(scenarios["runs"]), 2)

    def test_electrical_voltage_drop_boundary_and_mutation(self):
        ok = check_voltage_drop(length=100, current=20, resistance=0.5, reactance=0.1,
                                pf=0.9, voltage=240, limit_pct=3.0)
        self.assertTrue(ok["ok"], ok)
        pct = ok["results"]["voltage_drop_pct"]
        boundary = check_voltage_drop(length=100, current=20, resistance=0.5, reactance=0.1,
                                      pf=0.9, voltage=240, limit_pct=pct)
        self.assertTrue(boundary["ok"])
        bad = check_voltage_drop(length=100, current=200, resistance=0.5, reactance=0.1,
                                 pf=0.9, voltage=240, limit_pct=3.0)
        self.assertIn("VOLTAGE_DROP_EXCEEDED", {f["code"] for f in bad["findings"]})
        with self.assertRaises(UnitError):
            check_voltage_drop(length=100, current=20, resistance=0.5, r_unit="ohm/m",
                               voltage=240)
        conv = check_voltage_drop(length=30.48, length_unit="m", current=20,
                                  resistance=0.5, reactance=0.1, pf=0.9, voltage=240)
        self.assertAlmostEqual(conv["results"]["length_ft"], 100.0)
        self.assertAlmostEqual(conv["results"]["voltage_drop_pct"], pct, places=6)

    def test_structural_diaphragm_positive_boundary_mutation(self):
        ok = check_diaphragm(shear=10, length=20, capacity_plf=500)
        self.assertTrue(ok["ok"], ok)
        self.assertAlmostEqual(ok["results"]["unit_shear_plf"], 500.0)
        bad = check_diaphragm(shear=12, length=20, capacity_plf=500)
        self.assertIn("UNIT_SHEAR_EXCEEDED", {f["code"] for f in bad["findings"]})
        defl = check_diaphragm(shear=10, length=20, capacity_plf=500,
                               deflection_in=0.7, deflection_limit_in=0.55)
        self.assertIn("DEFLECTION_EXCEEDED", {f["code"] for f in defl["findings"]})
        conv = check_diaphragm(shear=10000, shear_unit="lb", length=20,
                               capacity_plf=500)
        self.assertTrue(conv["ok"])
        with self.assertRaises(UnitError):
            check_diaphragm(shear=10, length=20, length_unit="kip", capacity_plf=500)


if __name__ == "__main__":
    unittest.main()
