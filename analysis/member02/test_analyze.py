#!/usr/bin/env python3
"""Independent unit tests for the module 02 analysis script."""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import analyze

HEADER = "模型,学科,学段,两模型共同有效数,共同答对,仅9B正确,仅7B正确,共同答错\n"
HERE = Path(__file__).resolve().parent


class AnalyzeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "输入 表.csv"
        self.dst = self.root / "结果 表.csv"

    def write(self, text, path=None):
        (path or self.src).write_text(text, encoding="utf-8")

    def read_rows(self, path=None):
        with (path or self.dst).open(encoding="utf-8", newline="") as handle:
            return list(csv.reader(handle))

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(HERE / "analyze.py"), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_normal_multi_row_preserves_order_and_values(self):
        # Hand calculation: (2-1)/10=0.1, (4-2)/20=0.1, (1-0)/4=0.25.
        self.write(HEADER
                   + "9B vs 7B,数学,初中,10,4,2,1,3\n"
                   + "9B vs 7B,数学,高中,20,8,4,2,6\n"
                   + "9B vs 7B,物理,高中,4,1,1,0,2\n")
        analyze.analyze(self.src, self.dst)
        self.assertEqual(self.read_rows(), [
            ["subject", "stage", "n", "delta"],
            ["数学", "初中", "10", "0.1"],
            ["数学", "高中", "20", "0.1"],
            ["物理", "高中", "4", "0.25"],
        ])

    def test_zero_denominator_outputs_null(self):
        self.write(HEADER + "9B vs 7B,化学,初中,0,0,0,0,0\n")
        analyze.analyze(self.src, self.dst)
        self.assertEqual(self.read_rows()[1], ["化学", "初中", "0", "null"])

    def test_negative_delta_and_repeated_subject_across_stages(self):
        # (0-3)/8 = -0.375; same subject with different stage is a distinct row.
        self.write(HEADER
                   + "9B vs 7B,语文,初中,8,4,0,3,1\n"
                   + "9B vs 7B,语文,高中,5,2,1,0,2\n")
        analyze.analyze(self.src, self.dst)
        rows = self.read_rows()
        self.assertEqual(rows[1], ["语文", "初中", "8", "-0.375"])
        self.assertEqual(rows[2], ["语文", "高中", "5", "0.2"])

    def test_bom_input_and_lf_output_without_bom(self):
        text = HEADER + "9B vs 7B,历史,初中,4,1,1,0,2\n"
        self.src.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
        analyze.analyze(self.src, self.dst)
        raw = self.dst.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", raw)
        self.assertEqual(raw.decode("utf-8"),
                         "subject,stage,n,delta\n历史,初中,4,0.25\n")

    def test_invalid_header_rejected(self):
        self.write("模型,学科,学段,共同有效数,共同答对,仅9B正确,仅7B正确,共同答错\n"
                   "9B vs 7B,数学,初中,10,4,2,1,3\n")
        with self.assertRaises(analyze.InputError):
            analyze.analyze(self.src, self.dst)
        self.assertFalse(self.dst.exists())

    def test_four_cells_do_not_sum_to_denominator(self):
        self.write(HEADER + "9B vs 7B,数学,初中,10,4,2,1,2\n")
        with self.assertRaises(analyze.InputError):
            analyze.analyze(self.src, self.dst)
        self.assertFalse(self.dst.exists())

    def test_negative_or_non_integer_counts_rejected(self):
        bad_rows = [
            "9B vs 7B,数学,初中,10,4,-1,4,3\n",
            "9B vs 7B,数学,初中,10,4,2,1.5,2.5\n",
            "9B vs 7B,数学,初中,10,4,2.0,1,3\n",
        ]
        for line in bad_rows:
            with self.subTest(line=line):
                self.write(HEADER + line)
                with self.assertRaises(analyze.InputError):
                    analyze.analyze(self.src, self.dst)

    def test_duplicate_subject_stage_key_rejected(self):
        self.write(HEADER
                   + "9B vs 7B,数学,初中,10,4,2,1,3\n"
                   + "9B vs 7B,数学,初中,5,2,1,0,2\n")
        with self.assertRaises(analyze.InputError):
            analyze.analyze(self.src, self.dst)

    def test_missing_value_or_empty_field_rejected(self):
        self.write(HEADER + "9B vs 7B,,初中,10,4,2,1,3\n")
        with self.assertRaises(analyze.InputError):
            analyze.analyze(self.src, self.dst)
        self.write(HEADER + "9B vs 7B,数学,初中,10,4,,1,5\n")
        with self.assertRaises(analyze.InputError):
            analyze.analyze(self.src, self.dst)

    def test_cli_success_and_determinism(self):
        self.write(HEADER
                   + "9B vs 7B,数学,初中,10,4,2,1,3\n"
                   + "9B vs 7B,化学,初中,0,0,0,0,0\n")
        out2 = self.root / "第二次.csv"
        first = self.run_cli(str(self.src), str(self.dst))
        second = self.run_cli(str(self.src), str(out2))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.dst.read_bytes(), out2.read_bytes())
        self.assertEqual(first.stdout, "")

    def test_cli_invalid_input_exits_nonzero_with_reason(self):
        self.write(HEADER + "9B vs 7B,数学,初中,10,4,2,1,3\n")
        bad = self.root / "bad.csv"
        self.write("wrong,header\n", bad)
        proc = self.run_cli(str(bad), str(self.dst))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("输入错误", proc.stderr)
        self.assertFalse(self.dst.exists())

    def test_output_cannot_overwrite_input(self):
        self.write(HEADER + "9B vs 7B,数学,初中,10,4,2,1,3\n")
        original = self.src.read_bytes()
        with self.assertRaises(analyze.InputError):
            analyze.analyze(self.src, self.src)
        self.assertEqual(self.src.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
