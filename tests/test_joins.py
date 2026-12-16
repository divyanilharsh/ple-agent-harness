import unittest

from pleharness.joins import (
    Entity, UnitError, check_joins, convert_unit, parse_dxf_text,
)


DXF = "\n".join([
    "0", "TEXT", "8", "S-DECK", "1", "Z2 12.5 ft",
    "0", "TEXT", "8", "S-WALL", "1", "Z3 4 ft",
])


class JoinTests(unittest.TestCase):
    def setUp(self):
        self.entities = parse_dxf_text(DXF)
        self.schedule = [{"id": "Z2", "quantity": 12.5, "unit": "ft"},
                         {"id": "Z3", "quantity": 4, "unit": "ft"}]
        self.narrative = "Zone summary:\nZ2 forms 12.5 ft\nZ3 forms 4 ft"
        self.layers = {"Z2": "S-DECK", "Z3": "S-WALL"}

    def test_parse_and_clean_join(self):
        self.assertEqual([(e.tag, e.layer, e.unit, e.quantity) for e in self.entities],
                         [("Z2", "S-DECK", "ft", 12.5), ("Z3", "S-WALL", "ft", 4.0)])
        rep = check_joins(self.entities, self.schedule, self.narrative,
                          expected_layers=self.layers)
        self.assertTrue(rep.ok, rep.findings)
        self.assertEqual(rep.matched, ["Z2", "Z3"])

    def test_unit_conversion_and_dimension_mismatch(self):
        self.assertAlmostEqual(convert_unit(12.5, "ft", "in"), 150.0)
        self.assertAlmostEqual(convert_unit(50.8, "mm", "in"), 2.0)
        with self.assertRaises(UnitError):
            convert_unit(1, "ft", "kip")
        e = [Entity(tag="Z2", layer="S-DECK", unit="ft", quantity=12.5)]
        s = [{"id": "Z2", "quantity": 150.0, "unit": "in"}]
        rep = check_joins(e, s, "Z2 forms 150 in", expected_layers={"Z2": "S-DECK"})
        self.assertTrue(rep.ok, rep.findings)

    def test_mutations_tag_layer_unit_narrative(self):
        # tag missing
        rep = check_joins(self.entities, self.schedule[1:], self.narrative)
        self.assertIn("MISSING_TAG", {f["code"] for f in rep.findings})
        # layer altered
        bad_layers = {"Z2": "WRONG", "Z3": "S-WALL"}
        rep = check_joins(self.entities, self.schedule, self.narrative, expected_layers=bad_layers)
        self.assertIn("LAYER_MISMATCH", {f["code"] for f in rep.findings})
        # unit dimension altered
        bad_sched = [{"id": "Z2", "quantity": 12.5, "unit": "kip"},
                     {"id": "Z3", "quantity": 4, "unit": "ft"}]
        rep = check_joins(self.entities, bad_sched, self.narrative)
        self.assertIn("UNIT_MISMATCH", {f["code"] for f in rep.findings})
        # narrative number altered
        rep = check_joins(self.entities, self.schedule,
                          "Z2 forms 99 ft\nZ3 forms 4 ft", expected_layers=self.layers)
        self.assertIn("NARRATIVE_MISMATCH", {f["code"] for f in rep.findings})
        # drawing quantity altered
        geo = [Entity("Z2", "S-DECK", "ft", 13.5), Entity("Z3", "S-WALL", "ft", 4)]
        rep = check_joins(geo, self.schedule, self.narrative, expected_layers=self.layers)
        self.assertIn("QUANTITY_MISMATCH", {f["code"] for f in rep.findings})


if __name__ == "__main__":
    unittest.main()
