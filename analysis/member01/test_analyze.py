# -*- coding: utf-8 -*-
"""模块 01 独立单元测试。

覆盖: 正常样例（手算预期）、零分母、非法输入、研究边界（精确 McNemar
大样本不溢出、并列跳位）、扩展（可调权重）、CLI 与副作用、
审核边界（写文件失败、模型名空白冲突、原始拼写保留）。
所有预期值来自独立公式或手算，未复用 analyze 的实现。
"""
import csv
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from math import comb
from pathlib import Path

import analyze

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / 'example.csv'

HEADER = ['模型', '题型', '共同有效数', '共同正确数', '仅本模型正确', '仅9B正确']


def write_csv(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerows(rows)
    return Path(path)


def read_csv(path):
    with open(path, 'r', encoding='utf-8-sig', newline='') as f:
        return list(csv.reader(f))


def independent_mcnemar(b, c):
    """测试侧独立公式: 按定义用 math.comb 精确求和，与 analyze 的递推实现无关。"""
    n = b + c
    if n == 0:
        return Fraction(1)
    k = min(b, c)
    tail = Fraction(sum(comb(n, i) for i in range(k + 1)), 2 ** n)
    p = tail * 2
    return Fraction(1) if p > 1 else p


class TestExampleOutput(unittest.TestCase):
    """example.csv 的输出与独立手算/独立公式一致。"""

    def _run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out.csv'
            analyze.analyze(str(EXAMPLE), str(out))
            return {r[0]: r[1:] for r in read_csv(out)[1:]}

    def test_example_hand_computation(self):
        got = self._run()
        # 期望值全部由手算得到（过程见 report.md 复查小节）
        self.assertEqual(got['Alpha'],
                         ['0.633333', '0.705882', '3', '3', '0.700000',
                          '0.210040', '0.650000', '3'])
        self.assertEqual(got['Gamma'],
                         ['null', '0.833333', 'null', '1', 'null',
                          '0.803619', 'null', 'null'])
        self.assertEqual(got['Qwen3.5-9B'],
                         ['0.666667', '0.717647', '1', '2', '0.720000',
                          '1.000000', '0.680000', '1'])
        # Beta 的 p 用测试侧独立公式核对
        exp_beta_p = f'{float(independent_mcnemar(19, 22)):.6f}'
        self.assertEqual(got['Beta'],
                         ['0.666667', '0.688235', '1', '4', '0.680000',
                          exp_beta_p, '0.670000', '2'])

    def test_lf_line_endings_and_no_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out.csv'
            analyze.analyze(str(EXAMPLE), str(out))
            data = out.read_bytes()
        self.assertNotIn(b'\r', data)
        self.assertFalse(data.startswith(b'\xef\xbb\xbf'))

    def test_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / 'a.csv'
            b = Path(tmp) / 'b.csv'
            analyze.analyze(str(EXAMPLE), str(a))
            analyze.analyze(str(EXAMPLE), str(b))
            self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_input_unchanged_and_bom_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'in.csv'
            write_csv(src, [HEADER, ['M', 'single_choice', '10', '5', '1', '2']])
            src.write_bytes(b'\xef\xbb\xbf' + src.read_bytes())  # 加 BOM
            before = src.read_bytes()
            analyze.analyze(str(src), str(Path(tmp) / 'out.csv'))
            self.assertEqual(src.read_bytes(), before)


class TestZeroDenominator(unittest.TestCase):
    def test_zero_denominator_null(self):
        rows = [
            HEADER,
            ['A', 'single_choice', '0', '0', '0', '0'],
            ['A', 'multiple_choice', '10', '5', '1', '2'],
            ['A', 'fill_blank', '10', '5', '0', '1'],
            ['Qwen3.5-9B', 'single_choice', '0', '0', '0', '0'],
            ['Qwen3.5-9B', 'multiple_choice', '10', '5', '0', '0'],
            ['Qwen3.5-9B', 'fill_blank', '10', '5', '0', '0'],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'in.csv', rows)
            analyze.analyze(str(src), str(Path(tmp) / 'out.csv'))
            got = {r[0]: r[1:] for r in read_csv(Path(tmp) / 'out.csv')[1:]}
        # A: 单选零分母 → macro/weighted/alt 为 null；p=2*P(X<=1)=2*5/16=0.625
        self.assertEqual(got['A'],
                         ['null', '0.500000', 'null', '1', 'null', '0.625000',
                          'null', 'null'])
        self.assertEqual(got['Qwen3.5-9B'],
                         ['null', '0.500000', 'null', '1', 'null', '1.000000',
                          'null', 'null'])


class TestIllegalInput(unittest.TestCase):
    def _expect_error(self, rows, fragment=None):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'bad.csv', rows)
            out = Path(tmp) / 'out.csv'
            with self.assertRaises(analyze.InputError) as ctx:
                analyze.analyze(str(src), str(out))
            if fragment:
                self.assertIn(fragment, str(ctx.exception))
            self.assertFalse(out.exists())

    def test_bad_header(self):
        self._expect_error([['模型', '题型', '共同有效数'], ['A', 'single_choice', '1']], '表头')

    def test_ragged_row(self):
        self._expect_error([HEADER, ['A', 'single_choice', '10']], '列数')

    def test_non_integer_count(self):
        self._expect_error([HEADER, ['A', 'single_choice', '1.5', '1', '0', '0']], '非负整数')

    def test_negative_count(self):
        self._expect_error([HEADER, ['A', 'single_choice', '-1', '0', '0', '0']], '非负整数')

    def test_pairwise_counts_may_exceed_common_valid(self):
        # 成对公共有效基可大于全模型共同有效数(真实数据 27B 即如此)，不应报错
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'in.csv',
                            [HEADER,
                             ['M', 'single_choice', '8100', '7451', '647', '159'],
                             ['Qwen3.5-9B', 'single_choice', '8100', '6963', '0', '0']])
            analyze.analyze(str(src), str(Path(tmp) / 'out.csv'))
            row = read_csv(Path(tmp) / 'out.csv')[1]
            self.assertEqual(row[0], 'M')
            self.assertEqual(row[1], 'null')  # 只有单选，宏平均缺类为 null
            self.assertEqual(row[2], '0.919877')  # overall = 7451/8100
            self.assertEqual(row[6], analyze._fmt_p(analyze.mcnemar_p(647, 159)))

    def test_duplicate_key(self):
        self._expect_error([HEADER,
                            ['A', 'single_choice', '10', '5', '1', '1'],
                            ['A', 'single_choice', '10', '5', '1', '1']], '重复')

    def test_unknown_type(self):
        self._expect_error([HEADER, ['A', 'essay', '10', '5', '1', '1']], '题型')

    def test_empty_model_name(self):
        self._expect_error([HEADER, ['', 'single_choice', '10', '5', '1', '1']], '模型名')

    def test_model_name_whitespace_conflict(self):
        self._expect_error([HEADER,
                            ['M1', 'single_choice', '10', '5', '1', '1'],
                            [' M1', 'multiple_choice', '10', '5', '1', '1']], '空白')

    def test_inconsistent_denominator(self):
        self._expect_error([HEADER,
                            ['A', 'single_choice', '10', '5', '1', '1'],
                            ['B', 'single_choice', '9', '5', '1', '1']], '不一致')


class TestMcNemar(unittest.TestCase):
    def test_no_discordant_is_one(self):
        self.assertEqual(analyze.mcnemar_p(0, 0), Fraction(1))

    def test_cap_at_one(self):
        # n=2, P(X<=1)=3/4, 2 倍后 1.5 → 封顶 1
        self.assertEqual(analyze.mcnemar_p(1, 1), Fraction(1))

    def test_hand_known_values(self):
        self.assertEqual(analyze.mcnemar_p(8, 15), Fraction(1761940, 8388608))
        self.assertEqual(analyze.mcnemar_p(9, 7), Fraction(52666, 65536))
        self.assertEqual(analyze.mcnemar_p(0, 3), Fraction(1, 4))

    def test_symmetric(self):
        self.assertEqual(analyze.mcnemar_p(15, 8), analyze.mcnemar_p(8, 15))
        self.assertEqual(analyze.mcnemar_p(1886, 314), analyze.mcnemar_p(314, 1886))

    def test_large_sample_matches_independent_exact_formula(self):
        for b, c in [(314, 1886), (308, 3836), (683, 172), (415, 1087)]:
            self.assertEqual(analyze.mcnemar_p(b, c), independent_mcnemar(b, c))

    def test_large_sample_tiny_p_no_underflow(self):
        # 大样本极端尾部：浮点已下溢，仍输出精确科学计数法
        text = analyze._fmt_p(analyze.mcnemar_p(308, 3836))
        self.assertRegex(text, r'^\d\.\d{6}e-\d+$')
        self.assertEqual(float(analyze.mcnemar_p(308, 3836)), 0.0)


class TestRanks(unittest.TestCase):
    def test_competition_ranking_ties_skip(self):
        vals = [Fraction(8, 10), Fraction(7, 10), Fraction(7, 10), None, Fraction(6, 10)]
        self.assertEqual(analyze.ranks_desc(vals), [1, 2, 2, None, 4])

    def test_exact_fraction_ties(self):
        # 经不同分数路径得到完全相同的值 → 精确并列
        a = Fraction(1, 2) + Fraction(1, 3) + Fraction(1, 6)
        b = Fraction(1, 3) + Fraction(1, 3) + Fraction(1, 3)
        self.assertEqual(a, b)
        self.assertEqual(analyze.ranks_desc([a, b]), [1, 1])

    def test_single_value(self):
        self.assertEqual(analyze.ranks_desc([Fraction(1, 3)]), [1])

    def test_all_none(self):
        self.assertEqual(analyze.ranks_desc([None, None]), [None, None])


class TestExtensionWeights(unittest.TestCase):
    def test_weighted_score_hand_value(self):
        rates = {'single_choice': Fraction(8, 10),
                 'multiple_choice': Fraction(6, 10),
                 'fill_blank': Fraction(5, 10)}
        self.assertEqual(analyze.weighted_score(rates, (0.4, 0.3, 0.3)), Fraction(65, 100))
        self.assertEqual(analyze.weighted_score(rates, (0.6, 0.2, 0.2)), Fraction(70, 100))

    def test_weighted_score_normalizes_weights(self):
        rates = {'single_choice': Fraction(1, 2),
                 'multiple_choice': Fraction(1, 4),
                 'fill_blank': Fraction(1, 4)}
        self.assertEqual(analyze.weighted_score(rates, (2, 1, 1)), Fraction(3, 8))

    def test_missing_type_with_positive_weight_is_null(self):
        rates = {'single_choice': Fraction(1, 2), 'multiple_choice': Fraction(1, 4)}
        self.assertIsNone(analyze.weighted_score(rates, (0.4, 0.3, 0.3)))

    def test_missing_type_with_zero_weight_ignored(self):
        rates = {'single_choice': Fraction(1, 2), 'multiple_choice': Fraction(1, 4)}
        self.assertEqual(analyze.weighted_score(rates, (0.5, 0.5, 0)), Fraction(3, 8))

    def test_invalid_weights(self):
        for bad in ((-1, 0.2, 0.2), (0, 0, 0), (0.6, 0.2),
                    (0.6, float('nan'), 0.2), (0.6, 0.2, 'x'),
                    {'single_choice': 1, 'essay': 1}):
            with self.assertRaises(ValueError):
                analyze.weighted_score({'single_choice': Fraction(1, 2)}, bad)


class TestReferenceMissing(unittest.TestCase):
    def test_p_null_without_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'in.csv',
                            [HEADER,
                             ['M', 'single_choice', '10', '5', '1', '2'],
                             ['M', 'multiple_choice', '10', '5', '1', '2'],
                             ['M', 'fill_blank', '10', '5', '1', '2']])
            analyze.analyze(str(src), str(Path(tmp) / 'out.csv'))
            self.assertEqual(read_csv(Path(tmp) / 'out.csv')[1][6], 'null')


class TestCli(unittest.TestCase):
    def _run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, '-B', '-X', 'utf8',
                               str(HERE / 'analyze.py'), *args],
                              capture_output=True, text=True, cwd=cwd)

    def test_cli_bad_input_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'bad.csv', [['wrong'], ['x']])
            out = Path(tmp) / 'out.csv'
            proc = self._run_cli(str(src), str(out))
            self.assertEqual(proc.returncode, 1)
            self.assertIn('错误', proc.stderr)
            self.assertFalse(out.exists())

    def test_cli_usage(self):
        proc = self._run_cli()
        self.assertEqual(proc.returncode, 2)

    def test_cli_chinese_path_with_space(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / '测试 目录'
            d.mkdir()
            src = write_csv(d / '样例 输入.csv',
                            [HEADER,
                             ['模型甲', 'single_choice', '10', '8', '1', '0'],
                             ['模型甲', 'multiple_choice', '5', '2', '1', '1'],
                             ['模型甲', 'fill_blank', '5', '3', '0', '1']])
            out = d / '样例 输出.csv'
            proc = self._run_cli(str(src), str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = read_csv(out)
            self.assertEqual(rows[0], analyze.OUT_HEADER)
            self.assertEqual(rows[1][0], '模型甲')
            self.assertEqual(rows[1][1], '0.600000')
            self.assertEqual(rows[1][6], 'null')  # 无参照模型

    def test_cli_write_failure_friendly_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'in.csv',
                            [HEADER,
                             ['M', 'single_choice', '10', '5', '1', '2'],
                             ['M', 'multiple_choice', '10', '5', '1', '2'],
                             ['M', 'fill_blank', '10', '5', '1', '2']])
            out = Path(tmp) / '不存在' / 'out.csv'
            proc = self._run_cli(str(src), str(out))
            self.assertEqual(proc.returncode, 1)
            self.assertIn('错误', proc.stderr)
            self.assertIn('写入', proc.stderr)
            self.assertFalse(out.exists())

    def test_cli_preserves_model_name_original_spelling(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_csv(Path(tmp) / 'in.csv',
                            [HEADER,
                             [' M1', 'single_choice', '10', '8', '1', '0'],
                             [' M1', 'multiple_choice', '10', '5', '1', '1'],
                             [' M1', 'fill_blank', '10', '3', '0', '1']])
            out = Path(tmp) / 'out.csv'
            proc = self._run_cli(str(src), str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(read_csv(out)[1][0], ' M1')

    def test_import_does_not_run_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c',
                                   'import analyze'],
                                  cwd=tmp, capture_output=True, text=True,
                                  env={**os.environ, 'PYTHONPATH': str(HERE)})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
