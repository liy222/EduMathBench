"""模块 06 的独立测试：预期值用 Fraction 手算，不调用实现自身。"""
from __future__ import annotations

import csv
import io
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import analyze

HEADER = analyze.HEADER


def write_table(folder, name, rows, bom=False):
    """写自定义输入；bom=True 时模拟带 BOM 的文件。"""
    path = Path(folder) / name
    text = io.StringIO()
    writer = csv.writer(text, lineterminator='\n')
    writer.writerow(HEADER)
    writer.writerows(rows)
    data = text.getvalue().encode('utf-8')
    if bom:
        data = b'\xef\xbb\xbf' + data
    path.write_bytes(data)
    return path


def run_table(folder, rows, bom=False):
    source = write_table(folder, 'in.csv', rows, bom=bom)
    target = Path(folder) / 'out.csv'
    analyze.run(source, target)
    with target.open(encoding='utf-8', newline='') as handle:
        table = list(csv.reader(handle))
    header, body = table[0], table[1:]
    return header, [dict(zip(header, row)) for row in body]


def six(value):
    """六位小数的报告值，模拟原始汇总表的呈现精度。"""
    return f'{float(value):.6f}'


class NormalCaseTest(unittest.TestCase):
    def test_recompute_uses_unrounded_ratios(self):
        # 9/18=1/2；(2/3+1/5+1/2)/3=41/90
        rows = [
            ['m', 'single_choice', 10, 6, 3, 1, 9, six(Fraction(2, 3)), six(Fraction(1, 2)), six(Fraction(41, 90))],
            ['m', 'multiple_choice', 5, 1, 4, 0, 5, six(Fraction(1, 5)), six(Fraction(1, 2)), six(Fraction(41, 90))],
            ['m', 'fill_blank', 5, 2, 2, 1, 4, six(Fraction(1, 2)), six(Fraction(1, 2)), six(Fraction(41, 90))],
        ]
        with tempfile.TemporaryDirectory() as folder:
            header, body = run_table(folder, rows, bom=True)
        self.assertEqual(header[:4], ['model', 'macro', 'overall', 'passed'])
        self.assertEqual(len(body), 1)
        row = body[0]
        self.assertEqual(row['passed'], 'true')
        self.assertAlmostEqual(float(row['macro']), float(Fraction(41, 90)), places=9)
        self.assertAlmostEqual(float(row['overall']), 0.5, places=9)
        self.assertEqual(row['count_ok'], '1')

    def test_zero_valid_gives_null_macro(self):
        # 总体 4/7，宏平均因填空零有效而为 null
        rows = [
            ['z', 'single_choice', 4, 3, 1, 0, 4, six(Fraction(3, 4)), six(Fraction(4, 7)), 'null'],
            ['z', 'multiple_choice', 3, 1, 2, 0, 3, six(Fraction(1, 3)), six(Fraction(4, 7)), 'null'],
            ['z', 'fill_blank', 2, 0, 0, 2, 0, 'null', six(Fraction(4, 7)), 'null'],
        ]
        with tempfile.TemporaryDirectory() as folder:
            _, body = run_table(folder, rows)
        row = body[0]
        self.assertEqual(row['macro'], 'null')
        self.assertAlmostEqual(float(row['overall']), float(Fraction(4, 7)), places=9)
        self.assertEqual(row['passed'], 'true')

    def test_null_is_not_replaced_by_zero(self):
        rows = [
            ['z', 'single_choice', 4, 3, 1, 0, 4, six(Fraction(3, 4)), six(Fraction(4, 7)), '0'],
            ['z', 'multiple_choice', 3, 1, 2, 0, 3, six(Fraction(1, 3)), six(Fraction(4, 7)), '0'],
            ['z', 'fill_blank', 2, 0, 0, 2, 0, 'null', six(Fraction(4, 7)), '0'],
        ]
        with tempfile.TemporaryDirectory() as folder:
            _, body = run_table(folder, rows)
        self.assertEqual(body[0]['macro'], 'null')
        self.assertEqual(body[0]['passed'], 'false')
        self.assertEqual(body[0]['locate'], 'macro')

    def test_missing_type_also_propagates_null(self):
        rows = [
            ['p', 'single_choice', 6, 3, 3, 0, 6, '0.5', '0.5', 'null'],
            ['p', 'multiple_choice', 4, 2, 2, 0, 4, '0.5', '0.5', 'null'],
        ]
        with tempfile.TemporaryDirectory() as folder:
            _, body = run_table(folder, rows)
        self.assertEqual(body[0]['macro'], 'null')
        self.assertAlmostEqual(float(body[0]['overall']), 0.5, places=9)
        self.assertEqual(body[0]['passed'], 'true')


class FaultDetectionTest(unittest.TestCase):
    def test_count_mismatch_is_located(self):
        rows = [
            ['c', 'single_choice', 10, 7, 2, 0, 10, '0.7', '0.7', six(Fraction(7, 10))],
            ['c', 'multiple_choice', 5, 3, 2, 0, 5, '0.6', '0.7', six(Fraction(7, 10))],
            ['c', 'fill_blank', 5, 4, 1, 0, 5, '0.8', '0.7', six(Fraction(7, 10))],
        ]
        # 单选行 7+2+0=9，与应测 10 不符；宏平均 (0.7+0.6+0.8)/3=0.7
        with tempfile.TemporaryDirectory() as folder:
            header, body = run_table(folder, rows)
        self.assertIn('locate', header)
        self.assertEqual(body[0]['passed'], 'false')
        self.assertEqual(body[0]['count_ok'], '0')
        self.assertIn('count', body[0]['locate'])

    def test_abnormal_count_in_denominator_is_caught(self):
        # 报告把异常题留在分母：有效=应测，题型率=正确/应测
        rows = [
            ['d', 'single_choice', 10, 6, 2, 2, 10, '0.6', six(Fraction(12, 20)), six(Fraction(12, 60))],
            ['d', 'multiple_choice', 5, 3, 1, 1, 5, '0.6', six(Fraction(12, 20)), six(Fraction(12, 60))],
            ['d', 'fill_blank', 5, 3, 0, 2, 5, '0.6', six(Fraction(12, 20)), six(Fraction(12, 60))],
        ]
        # 实算：有效 8/4/3，总正确 12，总体 12/15=0.8，宏平均 (0.75+0.75+1)/3=5/6
        with tempfile.TemporaryDirectory() as folder:
            _, body = run_table(folder, rows)
        row = body[0]
        self.assertEqual(row['passed'], 'false')
        self.assertAlmostEqual(float(row['overall']), 0.8, places=9)
        self.assertAlmostEqual(float(row['macro']), float(Fraction(5, 6)), places=9)
        self.assertIn('valid', row['locate'])
        self.assertIn('type_rate', row['locate'])
        self.assertIn('overall', row['locate'])
        self.assertIn('macro', row['locate'])

    def test_tolerance_boundary(self):
        base = [
            ['t', 'single_choice', 3, 1, 2, 0, 3, None, None, None],
            ['t', 'multiple_choice', 7, 1, 6, 0, 7, None, None, None],
            ['t', 'fill_blank', 9, 1, 8, 0, 9, None, None, None],
        ]
        exact = {0: Fraction(1, 3), 1: Fraction(1, 7), 2: Fraction(1, 9)}
        overall = Fraction(3, 19)
        macro = (Fraction(1, 3) + Fraction(1, 7) + Fraction(1, 9)) / 3
        for delta, expected in ((1e-7, 'true'), (2e-6, 'false')):
            rows = [list(row) for row in base]
            for index, row in enumerate(rows):
                row[7] = repr(float(exact[index]) + delta)
                row[8] = repr(float(overall) + delta)
                row[9] = repr(float(macro) + delta)
            with tempfile.TemporaryDirectory() as folder:
                _, body = run_table(folder, rows)
            self.assertEqual(body[0]['passed'], expected)
            if expected == 'true':
                # 未按六位小数报告的偏差仍要提示
                self.assertEqual(body[0]['round_ok'], '0')

    def test_exact_tolerance_boundary_is_stable(self):
        # 十进制差恰为 1e-6：不算“超过”，不因浮点表示方向而改变判定
        def table(single, fill):
            return [
                ['e', 'single_choice', 10, 2, 8, 0, 10, single, '0.533333', '0.533333'],
                ['e', 'multiple_choice', 10, 5, 5, 0, 10, '0.5', '0.533333', '0.533333'],
                ['e', 'fill_blank', 10, 9, 1, 0, 10, fill, '0.533333', '0.533333'],
            ]
        for single, fill in (('0.200001', '0.9'), ('0.2', '0.900001')):
            with self.subTest(single=single, fill=fill), tempfile.TemporaryDirectory() as folder:
                _, body = run_table(folder, table(single, fill))
            self.assertEqual(body[0]['passed'], 'true')
        with tempfile.TemporaryDirectory() as folder:
            _, body = run_table(folder, table('0.200002', '0.9'))
        self.assertEqual(body[0]['passed'], 'false')
        self.assertIn('type_rate', body[0]['locate'])


class InputBoundaryTest(unittest.TestCase):
    def test_illegal_inputs_exit_nonzero(self):
        cases = {
            'unknown type': [['x', 'essay', 1, 1, 0, 0, 1, '1', '1', '1']],
            'negative count': [['x', 'single_choice', 1, -1, 2, 0, 1, '1', '1', '1']],
            'duplicate key': [
                ['x', 'single_choice', 1, 1, 0, 0, 1, '1', '1', '1'],
                ['x', 'single_choice', 1, 1, 0, 0, 1, '1', '1', '1'],
            ],
        }
        for label, rows in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as folder:
                source = write_table(folder, 'bad.csv', rows)
                target = Path(folder) / 'out.csv'
                code = analyze.main([str(source), str(target)])
                self.assertEqual(code, 1, label)
                self.assertFalse(target.exists(), label)

    def test_bad_header_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'bad.csv'
            path.write_text('model,type\na,b\n', encoding='utf-8')
            self.assertEqual(analyze.main([str(path), str(Path(folder) / 'o.csv')]), 1)

    def test_usage_without_arguments(self):
        self.assertEqual(analyze.main([]), 2)


class OutputContractTest(unittest.TestCase):
    def test_lf_only_and_deterministic(self):
        rows = [
            ['o', 'single_choice', 8, 6, 1, 1, 7, six(Fraction(6, 7)), six(Fraction(10, 13)), six(Fraction(11, 14))],
            ['o', 'multiple_choice', 4, 2, 2, 0, 4, '0.5', six(Fraction(10, 13)), six(Fraction(11, 14))],
            ['o', 'fill_blank', 2, 2, 0, 0, 2, '1', six(Fraction(10, 13)), six(Fraction(11, 14))],
        ]
        # 总体 (6+2+2)/(7+4+2)=10/13；宏平均 (6/7+1/2+1)/3=11/14
        with tempfile.TemporaryDirectory() as folder:
            source = write_table(folder, 'in.csv', rows)
            first = Path(folder) / 'a.csv'
            second = Path(folder) / 'b.csv'
            analyze.run(source, first)
            analyze.run(source, second)
            data = first.read_bytes()
            again = second.read_bytes()
        self.assertNotIn(b'\r', data)
        self.assertEqual(data, again)
        self.assertTrue(data.endswith(b'\n'))


if __name__ == '__main__':
    unittest.main()