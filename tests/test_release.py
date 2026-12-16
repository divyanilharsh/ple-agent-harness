import json
import tempfile
import unittest
from pathlib import Path

from pleharness.release import (
    ReleaseReport, build_manifest, release_checklist, validate_release,
    write_manifest,
)


def make_entry(root: Path, with_artifacts: bool = True) -> tuple[Path, Path]:
    (root / "submission.yaml").write_text(
        "name: test-harness\n"
        "model_api: google-cloud/gemini-4-argon\n"
        "serve: /opt/harness/venv/bin/python {src}/serve.py\n",
        encoding="utf-8")
    (root / "serve.py").write_text("print('serve')\n", encoding="utf-8")
    (root / "requirements.txt").write_text("openai==3.26.1\nwebsockets==15.0.1\n", encoding="utf-8")
    art = root / "artifacts"
    art.mkdir()
    (art / "task1").mkdir()
    (art / "task1" / "order.csv").write_bytes(b"source,supplier,packs,units,cents\nR2,A,3,24,930\n")
    if with_artifacts:
        write_manifest(root, art)
    return art, art / "manifest.json"


class ReleaseTests(unittest.TestCase):
    def test_valid_entry_ready(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            art, manifest = make_entry(root)
            report = validate_release(root)
            self.assertTrue(report.ready_to_submit, report.findings)
            self.assertEqual(report.live_checks_pending,
                             ["build", "model", "listen", "smoke", "cancel"])
            self.assertTrue(all(isinstance(c, dict) for c in report.checks))
            checklist = release_checklist()
            self.assertTrue(any(c["status"] == "requires_live_environment" for c in checklist))

    def test_stale_manifest_detected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            make_entry(root)
            (root / "serve.py").write_text("print('changed after export')\n", encoding="utf-8")
            report = validate_release(root)
            self.assertFalse(report.ready_to_submit)
            codes = {(f.get("check"), f["code"]) for f in report.findings}
            self.assertIn(("artifacts_manifest", "CHECK_FAILED"), codes)
            stale = next(c for c in report.checks if c["name"] == "artifacts_manifest")
            self.assertIn("stale manifest", stale["detail"])

    def test_secret_and_forbidden_file_detected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            make_entry(root)
            fake = "sk" + "-" + "A" * 28
            (root / "leak.py").write_text(f"TOKEN = '{fake}'\n", encoding="utf-8")
            report = validate_release(root)
            self.assertFalse(report.ready_to_submit)
            self.assertTrue(any(f.get("check") == "secrets" for f in report.findings))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            make_entry(root)
            (root / "plane").mkdir()
            (root / "plane" / "plan.md").write_text("plan", encoding="utf-8")
            # plane is excluded from scanning entirely; ensure no failure from it
            report = validate_release(root)
            self.assertTrue(report.ready_to_submit, report.findings)
            (root / "local.env").write_text("X=1", encoding="utf-8")
            report = validate_release(root)
            self.assertFalse(report.ready_to_submit)
            self.assertTrue(any(f.get("check") == "isolation" for f in report.findings))

    def test_oversized_artifact_and_missing_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            art, manifest = make_entry(root)
            m = json.loads(manifest.read_text())
            m["artifacts"]["files"]["task1/huge.csv"] = {
                "size": 100 << 20, "sha256": "0" * 64}
            manifest.write_text(json.dumps(m))
            report = validate_release(root)
            self.assertFalse(report.ready_to_submit)
            self.assertTrue(any(f.get("check") == "artifact_limits" for f in report.findings))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            make_entry(root, with_artifacts=False)
            report = validate_release(root)
            self.assertFalse(report.ready_to_submit)
            self.assertTrue(any(f.get("check") == "artifacts" for f in report.findings))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            art, manifest = make_entry(root)
            (art / "task1" / "order.csv").write_bytes(b"tampered")
            report = validate_release(root)
            self.assertFalse(report.ready_to_submit)
            self.assertTrue(any(f.get("check") == "artifact_hashes" for f in report.findings))

    def test_build_manifest_hash_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            root.mkdir()
            make_entry(root)
            m1 = build_manifest(root)
            (root / "README.md").write_text("docs")
            m2 = build_manifest(root)
            self.assertNotEqual(m1["harness_digest"], m2["harness_digest"])


if __name__ == "__main__":
    unittest.main()
