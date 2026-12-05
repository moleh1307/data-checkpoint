import os
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import data_checkpoint as checkpoint


ROOT = Path(__file__).resolve().parent
CLEAN_CSV = "order_id,order_date,amount\nA,2024-02-29,0\nB,2024-03-01,10000\n"


class AuditTests(unittest.TestCase):
    def test_clean_input_has_no_findings(self):
        report = checkpoint.audit_csv(StringIO(CLEAN_CSV))
        self.assertIn("**Findings** 0 · **Affected records** 0", report)
        self.assertIn("## Needs human review\n\nNone.", report)

    def test_missing_column_leaves_dependent_checks_for_review(self):
        report = checkpoint.audit_csv(StringIO("order_id,order_date\nA,2024-02-29\n"))
        self.assertIn("**Findings** 0", report)
        self.assertIn("Skipped required because column amount is missing.", report)
        self.assertIn("Skipped numeric-range because column amount is missing.", report)

    def test_false_candidate_appears_only_under_human_review(self):
        claim = checkpoint.Finding(checkpoint.Rule("numeric-range", "amount"), (1,))
        with patch.object(checkpoint, "propose_findings", return_value=[claim]):
            report = checkpoint.audit_csv(StringIO(CLEAN_CSV))
        verified, for_review = report.split("## Needs human review")
        self.assertIn("**Findings** 0", verified)
        self.assertNotIn("numeric-range", verified)
        self.assertIn("Could not verify numeric-range on amount for records 1.", for_review)

    def test_duplicate_verification_requires_the_full_group(self):
        source = StringIO(
            "order_id,order_date,amount\n"
            "D,2024-02-29,1\nD,2024-02-29,2\nD,2024-02-29,3\n"
        )
        data = checkpoint.read_csv(source)
        invalid = [
            checkpoint.Finding(checkpoint.DUPLICATE_KEY, (1, 2)),
            checkpoint.Finding(checkpoint.DUPLICATE_KEY, (1, 2, 2)),
            checkpoint.Finding(checkpoint.DUPLICATE_KEY, (1, 2, 4)),
            checkpoint.Finding(checkpoint.Rule("unregistered", "order_id"), (1,)),
        ]
        complete = checkpoint.Finding(checkpoint.DUPLICATE_KEY, (1, 2, 3))
        verified, for_review = checkpoint.verify_findings(data, [*invalid, complete])
        self.assertEqual(verified, [complete])
        self.assertEqual(for_review, invalid)

    def test_non_decimal_amounts_and_non_iso_dates_are_flagged(self):
        source = StringIO(
            "order_id,order_date,amount\n"
            "A,2024-2-29,NaN\nB,20240229,1e2\nC,2024-02-29,-0.01\n"
        )
        report = checkpoint.audit_csv(source)
        self.assertIn("**Findings** 5 · **Affected records** 3", report)
        for record in (1, 2):
            self.assertIn(f"| date-format | order_date | 1 | {record} |", report)
        for record in (1, 2, 3):
            self.assertIn(f"| numeric-range | amount | 1 | {record} |", report)


class CommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.report = self.directory / "report.md"

    def run_cli(self, *arguments):
        return subprocess.run(
            [sys.executable, "-m", "data_checkpoint", *map(str, arguments)],
            cwd=ROOT,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_demo_is_repeatable_and_preserves_the_fixture(self):
        fixture = ROOT / "demo_orders.csv"
        original = fixture.read_bytes()
        result = self.run_cli("demo", "--report", self.report)
        self.assertEqual(result.returncode, 0, result.stderr)
        first_report = self.report.read_bytes()
        text = first_report.decode()
        self.assertIn("**Data records** 6", text)
        self.assertIn("**Findings** 4 · **Affected records** 5", text)
        for expected in (
            "| required | amount | 1 | 2 |",
            "| duplicate-key | order_id | 2 | 3, 4 |",
            "| date-format | order_date | 1 | 5 |",
            "| numeric-range | amount | 1 | 6 |",
        ):
            self.assertIn(expected, text)
        self.assertIn("## Needs human review\n\nNone.", text)

        result = self.run_cli("demo", "--report", self.report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.report.read_bytes(), first_report)
        self.assertEqual(fixture.read_bytes(), original)

    def test_check_accepts_bom_and_quoted_multiline_records(self):
        source = self.directory / "orders.csv"
        original = (
            '\ufefforder_id,order_date,amount,note\r\n'
            'A,2024-02-29,0,"line 1\r\nline 2"\r\n'
            '\r\nB,2024-02-30,10000,\r\n'
        ).encode()
        source.write_bytes(original)
        result = self.run_cli("check", source, "--report", self.report)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = self.report.read_text(encoding="utf-8")
        self.assertIn("| date-format | order_date | 1 | 2 |", report)
        self.assertEqual(source.read_bytes(), original)

    def test_report_cannot_replace_the_input_or_a_hardlink_to_it(self):
        source = self.directory / "orders.csv"
        source.write_text(CLEAN_CSV, encoding="utf-8")
        self.report.hardlink_to(source)

        for destination in (source, self.report):
            with self.subTest(destination=destination.name):
                result = self.run_cli("check", source, "--report", destination)
                self.assertEqual(result.returncode, 2)
                self.assertIn("report path must differ", result.stderr)
                self.assertEqual(source.read_text(encoding="utf-8"), CLEAN_CSV)
                self.assertEqual(destination.read_text(encoding="utf-8"), CLEAN_CSV)

    def test_malformed_csv_preserves_an_existing_report(self):
        source = self.directory / "orders.csv"
        source.write_text(CLEAN_CSV + "C,2024-03-01\n", encoding="utf-8")
        self.report.write_text("Previous report\n", encoding="utf-8")
        result = self.run_cli("check", source, "--report", self.report)
        self.assertEqual(result.returncode, 2)
        self.assertIn("CSV record 3 has 2 fields. Expected 3.", result.stderr)
        self.assertEqual(self.report.read_text(encoding="utf-8"), "Previous report\n")


if __name__ == "__main__":
    unittest.main()
