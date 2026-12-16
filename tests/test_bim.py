import unittest

from pleharness.bim import (
    CalibrationError, Transform, calibrate, clearance_check,
    generate_ifc4_building, parse_ifc_model, reconcile_points,
    run_generator_deterministic, verify_bim,
)


class BimTests(unittest.TestCase):
    def test_shifted_grid_calibration(self):
        local = [(0.0, 0.0), (10.0, 0.0), (10.0, 20.0), (0.0, 20.0)]
        world = [(x + 0.15, y - 0.075) for x, y in local]  # 150 mm / 75 mm offset
        res = reconcile_points(local, world, tolerance=1e-9)
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(res["transform"].scale, 1.0, places=9)
        self.assertAlmostEqual(res["transform"].dx, 0.15, places=9)
        self.assertAlmostEqual(res["transform"].dy, -0.075, places=9)
        self.assertAlmostEqual(res["max_residual"], 0.0, places=9)
        # scale error (mm-as-m): world = local/1000 -> recovers 0.001
        world_mm = [(x / 1000.0, y / 1000.0) for x, y in local]
        res = reconcile_points(local, world_mm, tolerance=1e-9)
        self.assertAlmostEqual(res["transform"].scale, 0.001, places=9)
        with self.assertRaises(CalibrationError):
            calibrate([(0, 0)], [(0, 0)])

    def test_generate_parse_verify_and_mutations(self):
        spec = {
            "id": "DH1", "type": "data_hall", "phase": 1,
            "footprint": [[10.0, 10.0], [50.0, 10.0], [50.0, 35.0], [10.0, 35.0]],
            "height_m": 9.0, "storeys": 2,
        }
        ifc = generate_ifc4_building(spec)
        self.assertEqual(ifc, generate_ifc4_building(spec))  # deterministic
        parsed = parse_ifc_model(ifc)
        self.assertEqual(parsed["schema"], "IFC4")
        self.assertEqual(parsed["unit"], "METRE")
        b = parsed["buildings"][0]
        self.assertEqual(b["id"], "DH1")
        self.assertEqual(b["type"], "data_hall")
        self.assertEqual(b["phase"], 1)
        self.assertEqual(b["height_m"], 9.0)
        self.assertEqual(b["storeys"], 2)
        self.assertEqual(b["footprint"], spec["footprint"])
        self.assertAlmostEqual(b["gfa_m2"], 2000.0)
        expected = dict(spec, gfa_m2=2000.0)
        self.assertEqual(verify_bim(ifc, expected), [])
        # mutations: phase, coordinates, unit scale
        bad_phase = ifc.replace("IFCINTEGER(1)", "IFCINTEGER(2)")
        self.assertIn("PHASE_MISMATCH", {f["code"] for f in verify_bim(bad_phase, expected)})
        bad_coord = ifc.replace("(10.0,10.0)", "(11.0,10.0)")
        self.assertIn("COORD_MISMATCH", {f["code"] for f in verify_bim(bad_coord, expected)})
        bad_unit = ifc.replace("$,.METRE.)", "$,.MILLI.)")
        self.assertIn("UNIT_SCALE", {f["code"] for f in verify_bim(bad_unit, expected)})

    def test_clearance_checks(self):
        footprint = [(0, 0), (10, 0), (10, 10), (0, 10)]
        obstacle = [(12, 0), (20, 0), (20, 10), (12, 10)]  # 2 m gap
        ok = clearance_check(footprint, [obstacle], min_clearance=1.0)
        self.assertTrue(ok["ok"])
        self.assertAlmostEqual(ok["min_distance"], 2.0)
        too_close = [(10.5, 0), (20, 0), (20, 10), (10.5, 10)]
        bad = clearance_check(footprint, [too_close], min_clearance=1.0)
        self.assertIn("CLEARANCE_VIOLATION", {f["code"] for f in bad["findings"]})
        overlap = [(5, 0), (15, 0), (15, 10), (5, 10)]
        clash = clearance_check(footprint, [overlap], min_clearance=1.0)
        self.assertIn("HARD_CLASH", {f["code"] for f in clash["findings"]})

    def test_deterministic_clean_scratch_run(self):
        code = (
            "import sys\n"
            "data = 'ISO-10303-21;\\nFILE_SCHEMA;(IFC4);\\n'\n"
            "open('model.ifc', 'w', encoding='utf-8').write(data)\n"
        )
        res = run_generator_deterministic(code, timeout_sec=30)
        self.assertTrue(res["identical"])
        self.assertIn(b"IFC4", res["bytes"])
        self.assertTrue(res["within_timeout"])
        with self.assertRaises(RuntimeError):
            run_generator_deterministic("pass\n", timeout_sec=5)


if __name__ == "__main__":
    unittest.main()
