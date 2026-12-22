"""模块 04 独立测试：所有预期值均由手算或独立公式给出，不复用实现自身。"""
from __future__ import annotations

import csv
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path

import analyze

HERE = Path(__file__).resolve().parent
HEADER = ['模型', '应测', '有效正确', '有效答错', '漏答', '未尝试', '请求失败', '无法解析', '格式错误', '严格匹配正确']
OUTPUT_HEADER = [
    'model', 'coverage', 'normalized', 'strict', 'lower', 'upper',
    'anomaly_rate', 'gap', 'scenario_50', 'top_anomaly_share',
    'loss_incorrect_share', 'loss_anomaly_share', 'interval_width',
]


def row(model, expected, correct, wrong, missing, not_attempted, failed, unparsed, invalid, strict):
    return [model, str(expected), str(correct), str(wrong), str(missing),
            str(not_attempted), str(failed), str(unparsed), str(invalid), str(strict)]


def run_cli(input_path, output_path, *extra):
    return subprocess.run(
        [sys.executable, '-B', '-X', 'utf8', str(HERE / 'analyze.py'),
         str(input_path), str(output_path), *extra],
        capture_output=True, text=True, encoding='utf-8',
    )


def read_rows(path):
    with Path(path).open(encoding='utf-8', newline='') as f:
        return list(csv.reader(f))


class NormalAndBoundary(unittest.TestCase):
    def test_normal_row_matches_hand_calculation(self):
        # 样例模型A：应测20 正确8 答错6 异常6(=1+1+2+1+1) 严格4，有效数14，失分12
        out = analyze.analyze_table([HEADER, row('样例模型A', 20, 8, 6, 1, 1, 2, 1, 1, 4)])
        self.assertEqual(out, [[
            '样例模型A',
            '0.700000',   # coverage = 14/20
            '0.571429',   # normalized = 8/14
            '0.285714',   # strict = 4/14
            '0.400000',   # lower = 8/20
            '0.700000',   # upper = (8+6)/20
            '0.300000',   # anomaly_rate = 6/20
            '0.285714',   # gap = normalized - strict = 4/14
            '0.550000',   # scenario_50 = (8 + 0.5*6)/20
            '0.333333',   # 最常见异常 请求失败=2，占 2/6
            '0.500000',   # 有效答错占失分 6/12
            '0.500000',   # 异常占失分 6/12
            '0.300000',   # interval_width = upper - lower = 6/20
        ]])

    def test_zero_valid_denominator_returns_null_and_extreme_bounds(self):
        # 样例模型C：5 题全部异常，有效数=0 -> normalized/strict/gap 为 null
        out = analyze.analyze_table([HEADER, row('样例模型C', 5, 0, 0, 1, 2, 0, 2, 0, 0)])[0]
        self.assertEqual(out[0], '样例模型C')
        self.assertEqual(out[1:6], ['0.000000', 'null', 'null', '0.000000', '1.000000'])
        self.assertEqual(out[7], 'null')                          # gap
        self.assertEqual(out[8], '0.500000')                      # (0+2.5)/5
        self.assertEqual(out[9], '0.400000')                      # 最多异常 2/5
        self.assertEqual(out[10:12], ['0.000000', '1.000000'])    # 失分全部来自异常
        self.assertEqual(out[12], '1.000000')

    def test_zero_expected_denominator_all_null(self):
        # 样例模型D：应测=0 -> 所有比率列为 null，模型名保留
        out = analyze.analyze_table([HEADER, row('模型 D（含空格）', 0, 0, 0, 0, 0, 0, 0, 0, 0)])[0]
        self.assertEqual(out[0], '模型 D（含空格）')
        self.assertEqual(out[1:], ['null'] * 12)

    def test_no_anomaly_interval_degenerates_and_no_loss_null(self):
        # 样例模型B：10 题全对，无异常 -> lower=upper=1，区间宽度0；失分为0时占比 null
        out = analyze.analyze_table([HEADER, row('样例模型B', 10, 10, 0, 0, 0, 0, 0, 0, 6)])[0]
        self.assertEqual(out[1:6], ['1.000000', '1.000000', '0.600000', '1.000000', '1.000000'])
        self.assertEqual(out[6], '0.000000')   # anomaly_rate
        self.assertEqual(out[7], '0.400000')   # gap
        self.assertEqual(out[8], '1.000000')   # scenario_50
        self.assertEqual(out[9], 'null')       # 无异常时 top_anomaly_share 为 null
        self.assertEqual(out[10:12], ['null', 'null'])
        self.assertEqual(out[12], '0.000000')  # interval_width

    def test_top_anomaly_share_with_tie(self):
        # 模型E：异常 [0,0,0,2,1]，最多为无法解析=2，2/3
        out = analyze.analyze_table([HEADER, row('model-E_tie', 8, 3, 2, 0, 0, 0, 2, 1, 1)])[0]
        self.assertEqual(out[9], '0.666667')

    def test_independent_recompute_coverage_and_upper(self):
        # 独立公式复算：应测25，有效正确10，有效答错8，异常 [2,1,1,2,1]=7，严格5
        # coverage 也可写成 (25 - 7) / 25；upper 也可写成 1 - 8/25
        n, correct, wrong, anomalies = 25, 10, 8, 7
        cov = Fraction(n - anomalies, n)
        upper = Fraction(1) - Fraction(wrong, n)
        dec = lambda f: format((Decimal(f.numerator) / Decimal(f.denominator)).quantize(
            Decimal('0.000001'), rounding=ROUND_HALF_UP), 'f')
        out = analyze.analyze_table(
            [HEADER, row('独立复算', n, correct, wrong, 2, 1, 1, 2, 1, 5)])[0]
        self.assertEqual(out[1], dec(cov))
        self.assertEqual(out[1], '0.720000')
        self.assertEqual(out[4], '0.400000')          # lower = 10/25
        self.assertEqual(out[5], dec(upper))
        self.assertEqual(out[5], '0.680000')
        self.assertEqual(out[2], '0.555556')          # 10/18
        self.assertEqual(out[3], '0.277778')          # 5/18
        self.assertEqual(out[7], '0.277778')          # gap = 5/18
        self.assertEqual(out[8], '0.540000')          # (10 + 3.5)/25
        self.assertEqual(out[12], '0.280000')         # width = 7/25


class ValidationAndIO(unittest.TestCase):
    def test_rejects_unbalanced_counts_via_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'bad.csv'
            dst = Path(tmp) / 'out.csv'
            src.write_text(','.join(HEADER) + '\n' + ','.join(row('X', 10, 2, 2, 1, 0, 0, 0, 0, 1)) + '\n',
                           encoding='utf-8')
            proc = run_cli(src, dst)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('计数不平衡', proc.stderr)
            self.assertFalse(dst.exists())

    def test_rejects_invalid_tables(self):
        good = row('A', 10, 4, 3, 0, 0, 0, 2, 1, 2)
        cases = {
            '表头不符': [['模型', '应测'], good],
            '重复模型': [HEADER, good, good],
            '负数': [HEADER, row('A', 10, 4, 3, -1, 0, 0, 3, 1, 2)],
            '小数': [HEADER, row('A', 10, 4.5, 3, 0, 0, 0, 2, 0.5, 2)],
            '非数字': [HEADER, row('A', '十', 4, 3, 0, 0, 0, 2, 1, 2)],
            '严格正确超过有效正确': [HEADER, row('A', 10, 4, 3, 0, 0, 0, 2, 1, 5)],
            '列数不符': [HEADER, good[:-1]],
            '模型名为空': [HEADER, row('  ', 10, 4, 3, 0, 0, 0, 2, 1, 2)],
            '只有表头': [HEADER],
        }
        for name, table in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(analyze.InputError):
                    analyze.analyze_table(table)

    def test_bom_crlf_and_path_with_chinese_and_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / '中文 目录'
            folder.mkdir()
            src = folder / '输入 数据.csv'
            dst = folder / '输出 结果.csv'
            src.write_bytes(('\ufeff' + ','.join(HEADER) + '\r\n' +
                             ','.join(row('样例 模型', 5, 2, 1, 0, 0, 0, 1, 1, 1)) + '\r\n').encode('utf-8'))
            proc = run_cli(src, dst)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(read_rows(dst), [
                OUTPUT_HEADER,
                ['样例 模型', '0.600000', '0.666667', '0.333333', '0.400000', '0.800000',
                 '0.400000', '0.333333', '0.600000', '0.500000', '0.333333', '0.666667', '0.400000'],
            ])

    def test_example_output_is_lf_no_bom_and_keeps_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'example_result.csv'
            proc = run_cli(HERE / 'example.csv', dst)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = dst.read_bytes()
            self.assertNotIn(b'\r', data)
            self.assertFalse(data.startswith(b'\xef\xbb\xbf'))
            rows = read_rows(dst)
            self.assertEqual(rows[0], OUTPUT_HEADER)
            self.assertEqual([r[0] for r in rows[1:]],
                             ['样例模型A', '样例模型B', '样例模型C', '模型 D（含空格）', 'model-E_tie'])

    def test_example_result_file_matches_cli_output(self):
        # 仓库中的 example_result.csv 必须能由 example.csv 精确复现
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'fresh.csv'
            self.assertEqual(run_cli(HERE / 'example.csv', dst).returncode, 0)
            self.assertEqual(dst.read_bytes(), (HERE / 'example_result.csv').read_bytes())

    def test_scenario_50_is_midpoint_of_bounds(self):
        rows = read_rows(HERE / 'example_result.csv')
        idx = {name: i for i, name in enumerate(rows[0])}
        for r in rows[1:]:
            lo, mid, hi = r[idx['lower']], r[idx['scenario_50']], r[idx['upper']]
            if lo == 'null':
                self.assertEqual(mid, 'null')
                self.assertEqual(hi, 'null')
                continue
            d = lambda s: Decimal(s)
            self.assertTrue(d(lo) <= d(mid) <= d(hi), r[0])
            self.assertEqual((d(lo) + d(hi)) / 2, d(mid), r[0])

    def test_cli_usage_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, '-B', '-X', 'utf8', str(HERE / 'analyze.py')],
                capture_output=True, text=True, encoding='utf-8')
            self.assertNotEqual(proc.returncode, 0)
            missing = run_cli(Path(tmp) / '不存在.csv', Path(tmp) / 'out.csv')
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn('找不到输入文件', missing.stderr)

    def test_out_of_range_ratio_raises_input_error(self):
        # 比率越界时应抛 InputError（而非 AssertionError），便于统一按非法输入非零退出
        with self.assertRaises(analyze.InputError):
            analyze._fmt(Fraction(3, 2))
        with self.assertRaises(analyze.InputError):
            analyze._fmt(Fraction(-1, 2))

    def test_import_has_no_side_effects(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, '-B', '-X', 'utf8', '-c', 'import analyze'],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
                env={**__import__('os').environ, 'PYTHONPATH': str(HERE)})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertTrue(callable(analyze.main))


class ExtensionTests(unittest.TestCase):
    def test_recovery_scenario_formula_and_bounds(self):
        # 扩展：异常恢复比例 50%，补偿数 = 0.5 * 异常数（独立手算）
        # 应测 12，有效正确 4，有效答错 3，异常 5，严格 2
        out = analyze.analyze_table([HEADER, row('扩展', 12, 4, 3, 1, 1, 1, 1, 1, 2)])[0]
        self.assertEqual(out[4], '0.333333')   # lower = 4/12
        self.assertEqual(out[5], '0.750000')   # upper = 9/12
        self.assertEqual(out[8], '0.541667')   # (4 + 2.5)/12 = 6.5/12
        self.assertEqual(out[7], '0.285714')   # gap = 4/7 - 2/7 = 2/7
        self.assertEqual(out[9], '0.200000')   # 五类各1个，top=1/5
        self.assertEqual(out[10], '0.375000')  # 3/8
        self.assertEqual(out[11], '0.625000')  # 5/8
        self.assertEqual(out[12], '0.416667')  # width = 5/12

    def test_two_third_and_thirds_loss_split_sums_to_one(self):
        rows = read_rows(HERE / 'example_result.csv')
        idx = {name: i for i, name in enumerate(rows[0])}
        for r in rows[1:]:
            a, b = r[idx['loss_incorrect_share']], r[idx['loss_anomaly_share']]
            if a == 'null':
                self.assertEqual(b, 'null')
            else:
                self.assertEqual(Decimal(a) + Decimal(b), Decimal('1.000000'), r[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)