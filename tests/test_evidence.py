import unittest

from pleharness.contracts import SourceSpan  # noqa: F401 - imported for interface coverage
from pleharness.evidence import (
    AuthorityGraph, ResolutionError, SourceRecord, parse_task_contract,
    resolve_purchasing, validate_purchasing_input,
)


class EvidenceTests(unittest.TestCase):
    def test_contract_extraction_changes_paths(self):
        instruction = (
            "Read /app/data/request.json. Pick one supplier and cover the issued demand "
            "with whole packs at minimum cents. Write the verified order to /app/drop/out.csv."
        )
        c = parse_task_contract(instruction, "/app")
        self.assertEqual(c.output_paths, ["/app/drop/out.csv"])
        self.assertEqual(c.input_paths, ["/app/data/request.json"])
        self.assertEqual(c.capability, "min_cost_pack_purchasing")
        self.assertEqual(c.deliverables[0]["media_type"], "text/csv")

    def test_resolve_new_identifiers_and_demand(self):
        raw = {
            "records": [
                {"id": "OLD-9", "status": "superseded", "demand": 41},
                {"id": "NEW-7", "status": "issued", "demand": 17},
            ],
            "suppliers": [
                {"id": "S1", "size": 6, "cents": 205},
                {"id": "S2", "size": 10, "cents": 333},
            ],
        }
        res = resolve_purchasing(raw, instance_id="inst-new")
        self.assertEqual(res.instance.data["source_record"], "NEW-7")
        self.assertEqual(res.instance.data["demand"], 17)
        self.assertEqual([s["id"] for s in res.instance.data["suppliers"]], ["S1", "S2"])
        self.assertEqual(len(res.instance.requirements), 5)
        fact_ids = {f.id for f in res.facts}
        self.assertIn("demand", fact_ids)
        self.assertIn("supplier.S2.cents", fact_ids)

    def test_conflicting_active_records_return_explicit_error(self):
        raw = {
            "records": [
                {"id": "R1", "status": "issued", "demand": 19},
                {"id": "R2", "status": "issued", "demand": 23},
            ],
            "suppliers": [{"id": "A", "size": 8, "cents": 310}],
        }
        with self.assertRaises(ResolutionError) as ctx:
            resolve_purchasing(raw)
        self.assertEqual(ctx.exception.code, "SOURCE_CONFLICT")

    def test_no_active_record_is_unknown(self):
        raw = {
            "records": [{"id": "R1", "status": "superseded", "demand": 19}],
            "suppliers": [{"id": "A", "size": 8, "cents": 310}],
        }
        with self.assertRaises(ResolutionError) as ctx:
            resolve_purchasing(raw)
        self.assertEqual(ctx.exception.code, "UNKNOWN")

    def test_validation_rejects_bad_inputs(self):
        good = {
            "records": [{"id": "R1", "status": "issued", "demand": 5}],
            "suppliers": [{"id": "A", "size": 2, "cents": 10}],
        }
        validate_purchasing_input(good)
        bad_cases = []
        x = dict(good); x["suppliers"] = [{"id": "A", "size": 0, "cents": 10}]; bad_cases.append(x)
        x = dict(good); x["suppliers"] = [{"id": "A", "size": 2, "cents": 10}, {"id": "A", "size": 3, "cents": 12}]; bad_cases.append(x)
        x = dict(good); x["records"] = [{"id": "1bad", "status": "issued", "demand": 5}]; bad_cases.append(x)
        x = dict(good); x["records"] = [{"id": "R1", "status": "draft", "demand": 5}]; bad_cases.append(x)
        for raw in bad_cases:
            with self.assertRaises(ResolutionError):
                validate_purchasing_input(raw)

    def test_authority_graph_precedence_and_conflict(self):
        g = AuthorityGraph()
        g.add(SourceRecord(id="d1", project="A", status="superseded", revision="0"))
        g.add(SourceRecord(id="d2", project="A", status="issued", revision="1", confidence=0.95))
        g.add(SourceRecord(id="d3", project="B", status="issued", revision="1"))
        active, conflicts = g.governing("A")
        self.assertEqual([r.id for r in active], ["d2"])
        self.assertEqual(conflicts, [])
        g.add(SourceRecord(id="d4", project="A", status="issued", revision="2", confidence=0.5))
        active, conflicts = g.governing("A")
        self.assertEqual(active, [])
        self.assertEqual([r.id for r in conflicts], ["d2", "d4"])
        self.assertEqual([r.id for r in g.low_confidence()], ["d4"])
        with self.assertRaises(ValueError):
            g.add(SourceRecord(id="d2", project="A", status="issued"))


if __name__ == "__main__":
    unittest.main()
