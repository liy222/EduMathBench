"""模块 05 的测试。预期值按定义手算，不调用被测实现。"""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HEADER = (
    "较小规模B,较大规模B,题型,五档共同有效,两档都对,从错到对,从对到错,两档都错,"
    "小模型精度,大模型精度,小模型全轮秒数,大模型全轮秒数"
)


def write_case(path, rows):
    lines = [HEADER] + [",".join(str(cell) for cell in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def read_result(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def run_cli(source, target):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "analyze.py", str(source), str(target)],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )


class AnalyzeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def analyze(self, rows):
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        done = run_cli(source, target)
        self.assertEqual(done.returncode, 0, done.stderr)
        return read_result(target)

    def test_net_macro_and_regressions(self):
        # 6/40、3/20、-2/10 三档；宏平均 = (0.15+0.15-0.2)/3 = 1/30，
        # 回退 4+2+3 = 9，秒差 130-100 = 30。
        rows = [
            ("S", "M", "single_choice", 40, 20, 10, 4, 6, "bf16", "bf16", 100, 130),
            ("S", "M", "multiple_choice", 20, 5, 5, 2, 8, "bf16", "bf16", 100, 130),
            ("S", "M", "fill_blank", 10, 2, 1, 3, 4, "bf16", "bf16", 100, 130),
        ]
        row = self.analyze(rows)[0]
        self.assertAlmostEqual(float(row["net_macro"]), 1 / 30, places=9)
        self.assertEqual(row["regressions"], "9")
        self.assertAlmostEqual(float(row["seconds_delta"]), 30.0, places=6)
        self.assertEqual(row["transition_total"], "70")
        self.assertEqual(row["wrong_to_right"], "16")
        self.assertEqual(row["right_to_wrong"], "9")

    def test_zero_denominator_keeps_null(self):
        # 单选分母为 0，缺一类不给宏平均；回退率仍按有分母的题型算 7/(15+6)。
        rows = [
            ("A", "B", "single_choice", 0, 0, 0, 0, 0, "fp16", "fp16", 10, 12),
            ("A", "B", "multiple_choice", 30, 10, 5, 5, 10, "fp16", "fp16", 10, 12),
            ("A", "B", "fill_blank", 20, 4, 2, 2, 12, "fp16", "fp16", 10, 12),
        ]
        row = self.analyze(rows)[0]
        self.assertEqual(row["net_macro"], "null")
        self.assertEqual(row["regressions"], "7")
        self.assertAlmostEqual(float(row["regression_rate"]), 1 / 3, places=9)
        self.assertEqual(row["warning"], "severe")

    def test_small_sample_single_type(self):
        # 只有一类题型：净提升可算但没有宏平均，回退数照常。
        rows = [("X", "Y", "single_choice", 10, 5, 3, 1, 1, "bf16", "bf16", 5, 9)]
        row = self.analyze(rows)[0]
        self.assertEqual(row["net_macro"], "null")
        self.assertEqual(row["regressions"], "1")
        self.assertAlmostEqual(float(row["seconds_delta"]), 4.0, places=6)

    def test_rejects_inconsistent_quad(self):
        rows = [("S", "M", "single_choice", 40, 20, 10, 4, 5, "bf16", "bf16", 100, 130)]
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        done = run_cli(source, target)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("四格之和", done.stderr)

    def test_rejects_wrong_header(self):
        path = self.tmp / "in.csv"
        path.write_text(
            HEADER.replace("较小规模B", "小模型") + "\n"
            "S,M,single_choice,1,1,0,0,0,bf16,bf16,1,2\n",
            encoding="utf-8", newline="\n",
        )
        done = run_cli(path, self.tmp / "out.csv")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("表头", done.stderr)

    def test_seconds_taken_once(self):
        # 三行重复同一组秒数，秒差应为 260-200=60，而不是三倍。
        rows = [
            ("S", "M", "single_choice", 10, 4, 2, 1, 3, "bf16", "bf16", 200, 260),
            ("S", "M", "multiple_choice", 5, 2, 1, 0, 2, "bf16", "bf16", 200, 260),
            ("S", "M", "fill_blank", 5, 1, 1, 1, 2, "bf16", "bf16", 200, 260),
        ]
        row = self.analyze(rows)[0]
        self.assertAlmostEqual(float(row["seconds_delta"]), 60.0, places=6)

    def test_warning_levels(self):
        # 第一跳回退 9/36 触发 severe；第二跳无回退，记为 ok。
        rows = [
            ("S", "M", "single_choice", 40, 20, 10, 4, 6, "bf16", "bf16", 100, 130),
            ("S", "M", "multiple_choice", 20, 5, 5, 2, 8, "bf16", "bf16", 100, 130),
            ("S", "M", "fill_blank", 10, 2, 1, 3, 4, "bf16", "bf16", 100, 130),
            ("M", "L", "single_choice", 40, 30, 2, 0, 8, "bf16", "bf16", 130, 90),
            ("M", "L", "multiple_choice", 20, 10, 0, 0, 10, "bf16", "bf16", 130, 90),
            ("M", "L", "fill_blank", 10, 3, 0, 0, 7, "bf16", "bf16", 130, 90),
        ]
        rows_out = self.analyze(rows)
        self.assertEqual([r["warning"] for r in rows_out], ["severe", "ok"])

    def test_boundary_conflict_detected(self):
        # 中间档 M 作为大模型答对 20+10=30，作为小模型只有 24+4=28。
        rows = [
            ("S", "M", "single_choice", 40, 20, 10, 4, 6, "bf16", "bf16", 100, 130),
            ("S", "M", "multiple_choice", 20, 5, 5, 2, 8, "bf16", "bf16", 100, 130),
            ("S", "M", "fill_blank", 10, 2, 1, 3, 4, "bf16", "bf16", 100, 130),
            ("M", "L", "single_choice", 40, 24, 8, 4, 4, "bf16", "bf16", 130, 90),
            ("M", "L", "multiple_choice", 20, 8, 4, 2, 6, "bf16", "bf16", 130, 90),
            ("M", "L", "fill_blank", 10, 3, 2, 0, 5, "bf16", "bf16", 130, 90),
        ]
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        done = run_cli(source, target)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("中间档冲突", done.stderr)
        self.assertIn("single_choice", done.stderr)
        self.assertNotIn("multiple_choice", done.stderr)

    def test_output_format(self):
        rows = [
            ("S", "M", "single_choice", 10, 4, 2, 1, 3, "bf16", "bf16", 200, 260),
            ("M", "L", "single_choice", 10, 4, 1, 1, 4, "bf16", "bf16", 260, 240),
        ]
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        self.assertEqual(run_cli(source, target).returncode, 0)
        raw = target.read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertTrue(raw.endswith(b"\n"))
        lines = raw.decode("utf-8").splitlines()
        self.assertTrue(lines[0].startswith(
            "small,large,net_macro,regressions,seconds_delta"))
        self.assertEqual([line.split(",")[:2] for line in lines[1:]],
                         [["S", "M"], ["M", "L"]])

    def test_import_does_not_run_main(self):
        done = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", "import analyze; print('ok')"],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "ok")

    def test_unknown_type_rejected(self):
        # 题型写错不应被静默忽略，否则该行会从合计里凭空消失。
        rows = [
            ("S", "M", "single_choice", 10, 4, 2, 1, 3, "bf16", "bf16", 200, 260),
            ("S", "M", "judgment", 10, 5, 1, 1, 3, "bf16", "bf16", 200, 260),
        ]
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        done = run_cli(source, target)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("题型", done.stderr)
        self.assertFalse(target.exists())

    def test_non_finite_or_negative_seconds_rejected(self):
        # inf、nan、负秒都不该混进秒差，114.5 反超出有限数，全按非法输入处理。
        for bad in ("inf", "nan", "-5", "Infinity"):
            rows = [
                ("S", "M", "single_choice", 10, 4, 2, 1, 3, "bf16", "bf16", bad, 260),
            ]
            source = self.tmp / "in.csv"
            target = self.tmp / "out.csv"
            write_case(source, rows)
            done = run_cli(source, target)
            self.assertNotEqual(done.returncode, 0, f"{bad} 应被拒绝")
            self.assertIn("秒数", done.stderr)

    def test_precision_must_agree_within_pair(self):
        # 同一 (小,大) 组合的精度标签必须一致，不能让后一行覆盖前一行。
        rows = [
            ("S", "M", "single_choice", 10, 4, 2, 1, 3, "fp16", "bf16", 200, 260),
            ("S", "M", "multiple_choice", 10, 4, 2, 1, 3, "bf16", "bf16", 200, 260),
        ]
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        done = run_cli(source, target)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("精度", done.stderr)

    def test_missing_seconds_on_first_row_is_not_overwritten(self):
        # 首行留空、后两行有值时，整组按缺测处理，而不是悄悄取后面的值。
        rows = [
            ("S", "M", "single_choice", 10, 4, 2, 1, 3, "bf16", "bf16", "", ""),
            ("S", "M", "multiple_choice", 10, 4, 2, 1, 3, "bf16", "bf16", 200, 260),
            ("S", "M", "fill_blank", 10, 4, 2, 1, 3, "bf16", "bf16", 200, 260),
        ]
        source = self.tmp / "in.csv"
        target = self.tmp / "out.csv"
        write_case(source, rows)
        done = run_cli(source, target)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("全轮秒数不一致", done.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
