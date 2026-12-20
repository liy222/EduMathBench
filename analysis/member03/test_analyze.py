#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模块 03 analyze.py 的独立单元测试（仅标准库 unittest）。

预期值均由手工公式/独立分数计算得到，不调用被测实现自身作为预期。
覆盖：正常计算、零分母、异常输入、研究边界（混合错误不重复计入总错误）、
扩展任务（互斥/包含两套统计 + 替代分摊比例）、输出确定性与 CLI 端到端。
"""

import csv
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import analyze

HEADER = ",".join(analyze.REQUIRED_HEADER)


def write_csv(tmpdir, name, text):
    path = Path(tmpdir) / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def run_main(argv):
    """调用 analyze.main 并捕获 SystemExit 码。"""
    try:
        code = analyze.main(argv)
    except SystemExit as exc:  # main 内部正常返回 2，这里兜底
        code = exc.code
    return code


class NormalMetricsTest(unittest.TestCase):
    """正常输入：exact、micro_f1 与诊断比例的手算值。"""

    def test_normal_basic_metrics(self):
        # n=10：全对4、仅漏选2、仅多选1、混合3；TP=12 FP=5 FN=8。
        row = "T1,10,4,2,1,3,12,5,8"
        with tempfile.TemporaryDirectory() as tmp:
            inp = write_csv(tmp, "in.csv", HEADER + "\n" + row + "\n")
            out = str(Path(tmp) / "out.csv")
            results = analyze.analyze_file(inp, out)

        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertEqual(r["model"], "T1")
        # exact = 4/10
        self.assertAlmostEqual(r["exact"], 0.4, places=10)
        # micro_f1 = 2*12/(2*12+5+8) = 24/37
        self.assertAlmostEqual(r["micro_f1"], 24 / 37, places=10)
        # 有效答错 = 10-4 = 6
        self.assertAlmostEqual(r["wrong_rate"], 0.6, places=10)
        # 互斥三套：2/6, 1/6, 3/6
        self.assertAlmostEqual(r["miss_only_share"], 2 / 6, places=10)
        self.assertAlmostEqual(r["extra_only_share"], 1 / 6, places=10)
        self.assertAlmostEqual(r["mixed_share"], 3 / 6, places=10)
        # 包含两套：(2+3)/6、(1+3)/6
        self.assertAlmostEqual(r["miss_inclusive_share"], 5 / 6, places=10)
        self.assertAlmostEqual(r["extra_inclusive_share"], 4 / 6, places=10)
        # 50/50 分摊：(2+1.5)/6、(1+1.5)/6
        self.assertAlmostEqual(r["miss_split_half"], 3.5 / 6, places=10)
        self.assertAlmostEqual(r["extra_split_half"], 2.5 / 6, places=10)
        # 扩展 2/3 分摊：(2+2)/6、(1+1)/6
        self.assertAlmostEqual(r["miss_split_alt23"], 4 / 6, places=10)
        self.assertAlmostEqual(r["extra_split_alt23"], 2 / 6, places=10)


class ZeroDenominatorTest(unittest.TestCase):
    """零分母：全对零错误、共同有效数为 0 都必须输出 null 而不是崩溃。"""

    def test_zero_error_and_zero_n(self):
        # Beta：8 题全对，TP=16；Delta：共同有效数 0。
        text = HEADER + "\n" + "Beta,8,8,0,0,0,16,0,0\n" + "Delta,0,0,0,0,0,0,0,0\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = write_csv(tmp, "in.csv", text)
            out = str(Path(tmp) / "out.csv")
            results = analyze.analyze_file(inp, out)
            raw = Path(out).read_text(encoding="utf-8")

        beta, delta = results
        # 全对零错误：exact=1，micro_f1=1（选项分母 2*16），错误比例全部 null。
        self.assertEqual(beta["exact"], 1.0)
        self.assertEqual(beta["micro_f1"], 1.0)
        self.assertEqual(beta["wrong_rate"], 0.0)
        for col in ("miss_only_share", "extra_only_share", "mixed_share",
                    "miss_inclusive_share", "extra_inclusive_share",
                    "miss_split_half", "extra_split_half",
                    "miss_split_alt23", "extra_split_alt23"):
            self.assertIsNone(beta[col], f"零错误时 {col} 应为 null")
        # n=0：exact 与 micro_f1 分母均为 0，全部 null。
        self.assertIsNone(delta["exact"])
        self.assertIsNone(delta["micro_f1"])
        self.assertIsNone(delta["wrong_rate"])
        self.assertIn("Delta,null,null", raw)
        # 输出中 null 为小写。
        self.assertIn(",null,", raw)


class InvalidInputTest(unittest.TestCase):
    """异常输入：坏表头、非整数、分区不平、重复键、缺文件均非零退出并说明原因。"""

    def _expect_exit2(self, text=None, path=None):
        with tempfile.TemporaryDirectory() as tmp:
            if path is None:
                path = write_csv(tmp, "bad.csv", text)
            out = str(Path(tmp) / "out.csv")
            code = run_main([path, out])
            self.assertEqual(code, 2)
            self.assertFalse(Path(out).exists())

    def test_bad_header(self):
        self._expect_exit2("模型,共同有效数\nA,1\n")

    def test_non_numeric_count(self):
        self._expect_exit2(HEADER + "\nA,10,4,2,1,3,12,5,abc\n")

    def test_partition_mismatch(self):
        # 4+2+1+2=9 != 10
        self._expect_exit2(HEADER + "\nA,10,4,2,1,2,12,5,8\n")

    def test_duplicate_model(self):
        self._expect_exit2(HEADER + "\nA,10,4,2,1,3,12,5,8\nA,10,4,2,1,3,12,5,8\n")

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = run_main([str(Path(tmp) / "nope.csv"), str(Path(tmp) / "o.csv")])
            self.assertEqual(code, 2)

    def test_wrong_argc(self):
        self.assertEqual(run_main(["only_one_arg"]), 2)


class ResearchBoundaryTest(unittest.TestCase):
    """研究边界：混合错误在总错误题数中只计一次；选项级与题目级口径区分。"""

    def test_mixed_counted_once_in_total_wrong(self):
        # 与正常样例同构：wrong=6 = 2+1+3，混合不重复计入总错误。
        record = analyze.compute_model({
            "模型": "T1", "共同有效数": 10, "全对": 4,
            "仅漏选": 2, "仅多选": 1, "漏选且多选": 3,
            "TP": 12, "FP": 5, "FN": 8,
        })
        # 互斥三套之和必须恰为 1。
        exclusive_sum = (record["miss_only_share"] + record["extra_only_share"]
                         + record["mixed_share"])
        self.assertAlmostEqual(exclusive_sum, 1.0, places=10)
        # 包含两套之和 = 1 + 混合占比（混合在两侧各计一次，设计使然，可大于 1）。
        inclusive_sum = record["miss_inclusive_share"] + record["extra_inclusive_share"]
        self.assertAlmostEqual(inclusive_sum, 1.0 + record["mixed_share"], places=10)
        self.assertGreater(inclusive_sum, 1.0)

    def test_hand_built_option_set_mixed_demo(self):
        # 自编选项集合演示（不使用真实题目）：正确答案 {A,C}，模型作答 {A,B}。
        # TP=1（A 正确选中），FP=1（B 多选），FN=1（C 漏选）；该题是 1 道混合错误，
        # 在题目级总错误中只计 1 次，在选项级 micro-F1 中按 2TP/(2TP+FP+FN) 计算。
        record = analyze.compute_model({
            "模型": "DemoMixed", "共同有效数": 1, "全对": 0,
            "仅漏选": 0, "仅多选": 0, "漏选且多选": 1,
            "TP": 1, "FP": 1, "FN": 1,
        })
        self.assertEqual(record["exact"], 0.0)
        self.assertAlmostEqual(record["micro_f1"], 2 / (2 + 1 + 1), places=10)
        self.assertEqual(record["mixed_share"], 1.0)
        # 同一道混合题同时进入“包含漏选”和“包含多选”，但总错误题数仍为 1。
        self.assertEqual(record["miss_inclusive_share"], 1.0)
        self.assertEqual(record["extra_inclusive_share"], 1.0)


class ExtensionTest(unittest.TestCase):
    """扩展任务：互斥/包含两套统计 + 另选分摊比例（2/3）并与 50/50 比较。"""

    def test_dual_sets_and_alternative_ratio(self):
        # n=8，全对0：仅漏选1、仅多选1、混合6；TP=10 FP=7 FN=9。
        record = analyze.compute_model({
            "模型": "Ext", "共同有效数": 8, "全对": 0,
            "仅漏选": 1, "仅多选": 1, "漏选且多选": 6,
            "TP": 10, "FP": 7, "FN": 9,
        })
        # 互斥套：1/8、1/8、6/8
        self.assertAlmostEqual(record["miss_only_share"], 1 / 8, places=10)
        self.assertAlmostEqual(record["extra_only_share"], 1 / 8, places=10)
        self.assertAlmostEqual(record["mixed_share"], 6 / 8, places=10)
        # 包含套：(1+6)/8、(1+6)/8
        self.assertAlmostEqual(record["miss_inclusive_share"], 7 / 8, places=10)
        self.assertAlmostEqual(record["extra_inclusive_share"], 7 / 8, places=10)
        # 50/50 基线：(1+3)/8、(1+3)/8 = 0.5/0.5
        self.assertAlmostEqual(record["miss_split_half"], 0.5, places=10)
        self.assertAlmostEqual(record["extra_split_half"], 0.5, places=10)
        # 扩展 2/3 偏向遗漏：(1+4)/8=5/8，(1+2)/8=3/8，二者之和为 1。
        self.assertAlmostEqual(record["miss_split_alt23"], 5 / 8, places=10)
        self.assertAlmostEqual(record["extra_split_alt23"], 3 / 8, places=10)
        self.assertAlmostEqual(
            record["miss_split_alt23"] + record["extra_split_alt23"], 1.0, places=10
        )
        # 替代比例确实改变了归属结论（敏感性），而非与基线相同。
        self.assertNotAlmostEqual(record["miss_split_alt23"], record["miss_split_half"])

    def test_extension_zero_error_no_division(self):
        # 零错误时扩展列同样为 null，不发生除零。
        record = analyze.compute_model({
            "模型": "Perfect", "共同有效数": 3, "全对": 3,
            "仅漏选": 0, "仅多选": 0, "漏选且多选": 0,
            "TP": 6, "FP": 0, "FN": 0,
        })
        self.assertEqual(record["micro_f1"], 1.0)
        for col in ("miss_split_half", "extra_split_half",
                    "miss_split_alt23", "extra_split_alt23"):
            self.assertIsNone(record[col])


class DeterminismAndCliTest(unittest.TestCase):
    """输出确定性、LF 行尾、表头前缀与 CLI 端到端。"""

    def test_deterministic_lf_and_header(self):
        text = HEADER + "\nA,10,4,2,1,3,12,5,8\nB,8,8,0,0,0,16,0,0\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = write_csv(tmp, "in.csv", text)
            out1 = str(Path(tmp) / "o1.csv")
            out2 = str(Path(tmp) / "o2.csv")
            analyze.analyze_file(inp, out1)
            analyze.analyze_file(inp, out2)
            b1 = Path(out1).read_bytes()
            b2 = Path(out2).read_bytes()
            self.assertEqual(b1, b2)  # 同输入两次结果字节一致
            self.assertNotIn(b"\r\n", b1)  # 固定 LF
            self.assertTrue(b1.startswith(b"model,exact,micro_f1,"))
            self.assertTrue(b1.split(b"\n", 1)[0].startswith(b"model,exact,micro_f1"))
            self.assertNotIn(tmp.encode("utf-8"), b1)  # 不含本地路径

    def test_cli_subprocess_end_to_end(self):
        text = HEADER + "\nA,10,4,2,1,3,12,5,8\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = write_csv(tmp, "in.csv", text)
            out = str(Path(tmp) / "out.csv")
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8",
                 str(Path(__file__).parent / "analyze.py"), inp, out],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            rows = list(csv.reader(io.StringIO(Path(out).read_text(encoding="utf-8"))))
            self.assertEqual(rows[0][:3], ["model", "exact", "micro_f1"])
            self.assertEqual(rows[1][0], "A")
            self.assertAlmostEqual(float(rows[1][1]), 0.4, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
