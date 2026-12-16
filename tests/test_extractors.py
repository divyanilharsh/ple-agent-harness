import io
import json
import unittest
import zipfile

from pleharness.evidence import AuthorityGraph, SourceRecord
from pleharness.extractors import (
    CorpusIndex, ExtractionError, extract_document,
)
from pleharness.register import render_docx


def make_xlsx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml",
                   '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<si><t>Demand</t></si><si><t>Pump head</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<sheetData><row><c t="s"><v>0</v></c><c><v>23</v></c></row>'
                   '<row><c t="s"><v>1</v></c><c><v>42.5</v></c></row></sheetData></worksheet>')
    return buf.getvalue()


class ExtractorTests(unittest.TestCase):
    def test_docx_roundtrip(self):
        data = render_docx([("PURPOSE", ["Verify demand."]),
                            ("FINDINGS", ["Total cost is 930 cents."])], title="Memo")
        doc = extract_document("output/memo.docx", data)
        self.assertGreaterEqual(doc.confidence, 0.9)
        lines = doc.text.splitlines()
        self.assertIn("PURPOSE", lines)
        self.assertIn("FINDINGS", lines)
        self.assertLess(lines.index("PURPOSE"), lines.index("FINDINGS"))
        self.assertTrue(any("930 cents" in l for l in lines))

    def test_xlsx_stdlib_fallback(self):
        doc = extract_document("book.xlsx", make_xlsx_bytes())
        self.assertIn("Demand,23", doc.text)
        self.assertIn("Pump head,42.5", doc.text)
        self.assertGreaterEqual(doc.confidence, 0.9)

    def test_csv_eml_json(self):
        doc = extract_document("data.csv", b"a,b\n1,2\n")
        self.assertIn("a,b", doc.text)
        eml = (b"From: a@example.com\nTo: b@example.com\nSubject: Test\n"
               b"Content-Type: text/plain\n\nHello team\n")
        doc = extract_document("mail.eml", eml)
        self.assertIn("Subject: Test", doc.text)
        self.assertIn("Hello team", doc.text)
        doc = extract_document("x.json", json.dumps({"a": 1}).encode())
        self.assertEqual(json.loads(doc.text), {"a": 1})

    def test_low_confidence_unsupported_and_invalid_docx(self):
        doc = extract_document("scan.bin", b"\x00\x01\x02")
        self.assertEqual(doc.confidence, 0.0)
        self.assertIn("unsupported_binary", doc.warnings)
        with self.assertRaises(ExtractionError):
            extract_document("bad.docx", b"not a zip")

    def test_index_retrieval_governing_and_low_confidence(self):
        idx = CorpusIndex()
        idx.add_document("projA/spec.txt", b"Pump head shall be 42.5 m.\nOther note.\n",
                         project="A", status="issued", revision="2")
        idx.add_document("projA/old.txt", b"Pump head was 30 m in the old draft.\n",
                         project="A", status="superseded", revision="1")
        idx.add_document("projB/study.txt", b"Pump head 99 m for other building.\n",
                         project="B", status="issued")
        idx.add_document("projA/scan.pdf", b"not really a pdf", project="A", status="issued")
        hits = idx.search("pump head", scope="projA", limit=5)
        self.assertEqual(hits[0].handle, "projA/spec.txt")
        self.assertEqual(len(hits), 1)  # superseded excluded from governing search
        self.assertEqual(idx.docs["projA/scan.pdf"].confidence, 0.0)
        self.assertIn("pdf_invalid_signature", idx.docs["projA/scan.pdf"].warnings)
        # Authority graph excludes misfiled project and flags low-confidence OCR.
        g = AuthorityGraph()
        for handle, project, status in (("projA/spec.txt", "A", "issued"),
                                        ("projA/old.txt", "A", "superseded"),
                                        ("projB/study.txt", "B", "issued"),
                                        ("projA/scan.pdf", "A", "issued")):
            conf = idx.docs[handle].confidence
            g.add(SourceRecord(id=handle, project=project, status=status, confidence=conf))
        active, conflicts = g.governing("A")
        # Two equally binding active records return conflict (unknown), not a silent pick.
        self.assertEqual(active, [])
        self.assertEqual([r.id for r in conflicts], ["projA/scan.pdf", "projA/spec.txt"])
        self.assertEqual([r.id for r in g.low_confidence()], ["projA/scan.pdf"])
        active_b, conflicts_b = g.governing("B")
        self.assertEqual([r.id for r in active_b], ["projB/study.txt"])


if __name__ == "__main__":
    unittest.main()
