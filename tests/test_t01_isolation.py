import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PINNED_COMMIT = "5cf736f8b6e6f28eea71cae52de0c3bedaa88fa2"
KEY_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
]


class T01IsolationTests(unittest.TestCase):
    def test_pinned_record_and_model_declaration(self):
        pinned = (REPO / "PINNED_KIT.md").read_text(encoding="utf-8")
        self.assertIn(PINNED_COMMIT, pinned)
        sub = (REPO / "submission.yaml").read_text(encoding="utf-8")
        m = re.search(r"^model_api:\s*(\S+)", sub, re.M)
        self.assertIsNotNone(m)
        self.assertTrue(m.group(1).startswith("google-cloud/"))
        self.assertIn("serve.py", sub)

    def test_requirements_pinned(self):
        lines = [l.strip() for l in (REPO / "requirements.txt").read_text().splitlines()
                 if l.strip() and not l.strip().startswith("#")]
        self.assertTrue(lines)
        for line in lines:
            self.assertIn("==", line, line)

    def test_no_sensitive_or_plan_files_tracked(self):
        if not (REPO / ".git").exists():
            self.skipTest("not a git checkout")
        out = subprocess.check_output(["git", "-C", str(REPO), "ls-files"], text=True)
        tracked = [l for l in out.splitlines() if l]
        self.assertTrue(tracked)
        for rel in tracked:
            self.assertFalse(rel.startswith("plane/"), rel)
            self.assertFalse(rel.endswith(".env") or rel.endswith("local.env"), rel)
            self.assertNotIn("artifacts/", rel)
            p = REPO / rel
            if p.is_file() and p.suffix in (".py", ".md", ".yaml", ".yml", ".txt", ".json"):
                text = p.read_text(encoding="utf-8", errors="ignore")
                for pat in KEY_PATTERNS:
                    self.assertIsNone(pat.search(text), f"secret-like token in {rel}")

    def test_plan_ignored(self):
        gitignore = (REPO / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("plane/", gitignore)


if __name__ == "__main__":
    unittest.main()
