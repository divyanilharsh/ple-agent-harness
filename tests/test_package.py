import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from pleharness.package import (
    build_archive, dependents, formula_dependencies, is_placeholder,
    recalculate_workbook, validate_archive, validate_csv_bytes,
    verify_live_formulas, write_workbook_with_formulas,
)


def make_dup_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", b"one")
        z.writestr("a.txt", b"two")
    return buf.getvalue()


class PackageTests(unittest.TestCase):
    def test_archive_build_and_validation(self):
        data = build_archive({"order.csv": "a,b\n1,2\n", "README.md": "x"})
        findings, files = validate_archive(data, required_files=["order.csv"],
                                           allowed_paths=["order.csv", "README.md"])
        self.assertEqual(findings, [])
        self.assertEqual(files["order.csv"], b"a,b\n1,2\n")
        # Duplicate entries
        findings, _ = validate_archive(make_dup_zip())
        self.assertIn("DUPLICATE_ENTRY", {f["code"] for f in findings})
        # unsafe names
        with self.assertRaises(ValueError):
            build_archive({"../evil.txt": b"x"})
        with self.assertRaises(ValueError):
            build_archive({"/abs.txt": b"x"})
        with self.assertRaises(ValueError):
            build_archive({"A.txt": b"1", "a.txt": b"2"})
        # unexpected file
        findings, _ = validate_archive(data, allowed_paths=["order.csv"])
        self.assertIn("UNEXPECTED_FILE", {f["code"] for f in findings})
        # missing required
        findings, _ = validate_archive(data, required_files=["missing.txt"])
        self.assertIn("MISSING_FILE", {f["code"] for f in findings})

    def test_archive_symlink_and_caps(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            info = zipfile.ZipInfo("link.txt")
            info.external_attr = (0o120777 << 16)
            z.writestr(info, b"target")
        findings, _ = validate_archive(buf.getvalue())
        self.assertIn("SYMLINK", {f["code"] for f in findings})
        data = build_archive({"a.txt": b"x" * 100, "b.txt": b"y" * 100})
        findings, _ = validate_archive(data, max_files=1)
        self.assertIn("FILE_COUNT", {f["code"] for f in findings})
        findings, _ = validate_archive(data, max_file_bytes=50)
        self.assertIn("FILE_TOO_LARGE", {f["code"] for f in findings})

    def test_csv_vocab_placeholder_duplicates(self):
        csv_data = (b"id,stage,quantity\nA,HYDRO,10\nA,TBD,TBD\nA,BOGUS,1e999\n")
        findings, rows = validate_csv_bytes(
            csv_data, required_headers=["id", "stage", "quantity"],
            numeric_columns=["quantity"], unique_key="id",
            closed_values={"stage": {"HYDRO", "FLUSH"}})
        codes = {f["code"] for f in findings}
        self.assertIn("PLACEHOLDER", codes)
        self.assertIn("NON_FINITE", codes)
        self.assertIn("DUPLICATE_KEY", codes)
        self.assertIn("CLOSED_VOCAB", codes)
        self.assertEqual(len(rows), 3)
        findings, _ = validate_csv_bytes(b"id,quantity\nA,1\n", required_headers=["id", "stage"])
        self.assertIn("MISSING_HEADER", {f["code"] for f in findings})
        self.assertTrue(is_placeholder("TBD"))
        self.assertTrue(is_placeholder(float("nan")))
        self.assertFalse(is_placeholder("12.5"))

    def test_live_workbook_formulas_and_staleness(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "calc.xlsx"
            write_workbook_with_formulas(path, {"Sheet1": [
                ["Item", "Rate", "Qty", "Ext"],
                ["A", 10, 2, "=B2*C2"],
                ["B", 5, 3, "=B3*C3"],
                ["Total", "", "", "=SUM(D2:D3)"],
            ]})
            deps = formula_dependencies(path)
            self.assertEqual(deps["Sheet1!D2"], {"Sheet1!B2", "Sheet1!C2"})
            self.assertIn("Sheet1!D2", dependents(deps, "Sheet1!B2"))
            self.assertIn("Sheet1!D4", dependents(deps, "Sheet1!B2"))
            findings = verify_live_formulas(
                path, formula_cells=["Sheet1!D2", "Sheet1!D3", "Sheet1!D4"],
                input_changes={"Sheet1!B2": 20},
                expected_outputs={"Sheet1!D2": 40, "Sheet1!D3": 15, "Sheet1!D4": 55})
            self.assertEqual(findings, [])
            # wrong expected -> recalc mismatch catches stale/independent values
            findings = verify_live_formulas(
                path, formula_cells=["Sheet1!D2"],
                input_changes={"Sheet1!B2": 20},
                expected_outputs={"Sheet1!D2": 999})
            self.assertIn("RECALC_MISMATCH", {f["code"] for f in findings})
            # hard-coded value where formula expected
            findings = verify_live_formulas(
                path, formula_cells=["Sheet1!B2"],
                input_changes={}, expected_outputs={})
            self.assertIn("NOT_FORMULA", {f["code"] for f in findings})
            values = recalculate_workbook(path)
            self.assertEqual(values["Sheet1!D4"], 35.0)


if __name__ == "__main__":
    unittest.main()
