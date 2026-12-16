import unittest

from pleharness.contracts import (
    ContractError, validate_proposal, validate_receipt, validate_verdict,
)


class ContractTests(unittest.TestCase):
    def test_valid_proposals(self):
        valid = [
            {"call_id": "c1", "tool": "inspect_workspace", "args": {"root": "workspace", "cursor": 0}},
            {"call_id": "c2", "tool": "search_records", "args": {"scope": "workspace", "query": "demand", "limit": 5}},
            {"call_id": "c3", "tool": "read_span", "args": {"handle": "h1", "start": 0, "length": 100}},
            {"call_id": "c4", "tool": "propose_facts", "args": {"facts": [
                {"id": "f1", "source_ids": ["s1"], "unit": "units", "value": 23, "status": "observed"}]}},
            {"call_id": "c5", "tool": "propose_plan", "args": {"steps": [
                {"id": "s1", "capability": "min_cost_pack_purchasing", "requires": []}]}},
            {"call_id": "c6", "tool": "run_solver", "args": {"capability": "c", "instance": "i"}},
            {"call_id": "c7", "tool": "render_candidate", "args": {"candidate": "cand-1", "template": "t"}},
            {"call_id": "c8", "tool": "inspect_findings", "args": {"candidate": "cand-1"}},
            {"call_id": "c9", "tool": "query_app", "args": {"tool": "x", "arguments_handle": "h"}},
            {"call_id": "c10", "tool": "propose_action", "args": {
                "intent": "i", "target": "t", "payload_handle": "h", "evidence_ids": ["e1"]}},
        ]
        for obj in valid:
            self.assertIs(validate_proposal(obj), obj)

    def test_invalid_proposals(self):
        bad = [
            {"call_id": "c", "tool": "exec", "args": {}},  # raw shell not allowed
            {"call_id": "c", "tool": "inspect_workspace", "args": {"root": "workspace", "cursor": 0}, "extra": 1},
            {"call_id": "", "tool": "inspect_workspace", "args": {"root": "workspace", "cursor": 0}},
            {"call_id": "c", "tool": "search_records", "args": {"scope": "s", "query": "q", "limit": 21}},
            {"call_id": "c", "tool": "read_span", "args": {"handle": "h", "start": -1, "length": 5}},
            {"call_id": "c", "tool": "propose_facts", "args": {"facts": [
                {"id": "f1", "source_ids": [], "unit": "u", "value": 1, "status": "observed"}]}},
            {"call_id": "c", "tool": "propose_action", "args": {
                "intent": "i", "target": "t", "payload_handle": "h", "evidence_ids": []}},
        ]
        for obj in bad:
            with self.assertRaises(ContractError):
                validate_proposal(obj)

    def test_verdict_rules(self):
        base = {
            "candidate": "cand-1", "instance": "inst", "files": ["/app/out/order.csv"],
            "checks_run": ["schema"], "verdict": "pass", "findings": [],
        }
        self.assertIs(validate_verdict(base), base)
        bad_hard = dict(base, findings=[{
            "code": "TOTAL", "severity": "hard", "check": "total", "locator": "f",
            "expected": "930", "observed": "929", "owner": "author", "status": "failed",
        }])
        with self.assertRaises(ContractError):
            validate_verdict(bad_hard)
        bad_unknown_field = dict(base, extra=1)
        with self.assertRaises(ContractError):
            validate_verdict(bad_unknown_field)
        no_checks = dict(base, checks_run=[])
        with self.assertRaises(ContractError):
            validate_verdict(no_checks)

    def test_receipt_rules(self):
        base = {
            "intent": "create", "target": "wp", "operation": "create",
            "precondition": "absent", "key": "k1", "postcondition": "exists",
            "state": "planned", "observation": None,
        }
        self.assertIs(validate_receipt(base), base)
        confirmed_missing_obs = dict(base, state="confirmed", observation=None)
        with self.assertRaises(ContractError):
            validate_receipt(confirmed_missing_obs)
        confirmed = dict(base, state="confirmed", observation="wp-12")
        self.assertIs(validate_receipt(confirmed), confirmed)


if __name__ == "__main__":
    unittest.main()
