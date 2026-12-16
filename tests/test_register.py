import csv
import io
import unittest

from pleharness.contracts import Fact, Requirement
from pleharness.evidence import resolve_purchasing
from pleharness.extractors import extract_document
from pleharness.register import (
    MemoClaimError, MissingEvidenceError, build_register, evidence_coverage,
    render_register_csv, render_register_markdown, render_verified_memo,
    verify_rendered_memo,
)


class RegisterMemoTests(unittest.TestCase):
    def setUp(self):
        raw = {
            "records": [{"id": "R2", "status": "issued", "demand": 23}],
            "suppliers": [{"id": "A", "size": 8, "cents": 310}],
        }
        res = resolve_purchasing(raw)
        self.instance = res.instance
        self.reqs = self.instance.requirements
        self.facts = self.instance.facts

    def test_coverage_and_register(self):
        self.assertEqual(evidence_coverage(self.reqs, self.facts), [])
        rows = build_register(self.reqs, document="Issued brief", items_bound="order")
        self.assertEqual(len(rows), 5)
        data = render_register_csv(rows)
        parsed = list(csv.reader(io.StringIO(data.decode())))
        self.assertEqual(parsed[0], ["req_id", "document", "clause", "requirement",
                                     "value", "unit", "items_bound"])
        self.assertEqual(len(parsed), 6)
        md = render_register_markdown(rows)
        self.assertIn("R-ISSUED-SOURCE", md)
        self.assertIn("Issued brief", md)

    def test_missing_evidence_rejected(self):
        reqs = list(self.reqs) + [Requirement(id="R-MISSING", text="Unsupported claim",
                                              binding=True, source_ids=["missing:doc"],
                                              check_id="custom")]
        self.assertEqual(evidence_coverage(reqs, self.facts), ["R-MISSING"])
        with self.assertRaises(MissingEvidenceError) as ctx:
            render_verified_memo([("PURPOSE", ["x"])], requirements=reqs, facts=self.facts,
                                 required_claims=["x"])
        self.assertEqual(ctx.exception.requirement_ids, ["R-MISSING"])
        with self.assertRaises(MissingEvidenceError):
            build_register([Requirement(id="BAD", text="x", binding=True, check_id="other")],
                           document="d")

    def test_verified_memo_preserves_headings_and_claims(self):
        sections = [
            ("PURPOSE", ["Verify the issued order against the demand."]),
            ("FINDINGS", ["Demand is 23 units. Total cost is 930 cents at 310 cents per pack."]),
            ("DISPOSITION", ["ACCEPT the order."]),
        ]
        claims = ["Demand is 23 units.", "Total cost is 930 cents", "ACCEPT the order."]
        data = render_verified_memo(sections, requirements=self.reqs, facts=self.facts,
                                    required_claims=claims, title="Memo")
        doc = extract_document("memo.docx", data)
        lines = doc.text.splitlines()
        self.assertLess(lines.index("PURPOSE"), lines.index("FINDINGS"))
        self.assertLess(lines.index("FINDINGS"), lines.index("DISPOSITION"))
        self.assertEqual(verify_rendered_memo(data, required_headings=["PURPOSE", "FINDINGS", "DISPOSITION"],
                                              required_claims=claims), [])

    def test_negated_or_missing_claim_rejected(self):
        sections = [("PURPOSE", ["Verify."]), ("FINDINGS", ["There is no evidence of compliance."])]
        with self.assertRaises(MemoClaimError):
            render_verified_memo(sections, requirements=self.reqs, facts=self.facts,
                                 required_claims=["Verify."], forbidden_claims=["no evidence"])
        with self.assertRaises(MemoClaimError):
            render_verified_memo([("PURPOSE", ["Incomplete memo."])], requirements=self.reqs,
                                 facts=self.facts, required_claims=["ACCEPT the order."])
        findings = verify_rendered_memo(
            __import__("pleharness.register", fromlist=["render_docx"]).render_docx(
                [("FINDINGS", ["x"]), ("PURPOSE", ["y"])]),
            required_headings=["PURPOSE", "FINDINGS"], required_claims=[])
        self.assertTrue(any(f["code"] == "MISSING_HEADING" for f in findings))


if __name__ == "__main__":
    unittest.main()
